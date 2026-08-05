#!/usr/bin/env python3
"""run_vasp.py — ONE orchestrator for both VASP tiers (loose screen, tight final).

Stages 07 (loose) and 08 (tight) differ ONLY by INCAR template + a few SLURM tags,
so they share this one script (RULE-of-least-surprise, anti-overthinking review).

    run_vasp.py --tier {loose,tight} --workdir W --action {prep,submit,monitor,harvest}

Flow:
  prep     build per-struct VASP dirs (POSCAR/POTCAR/INCAR/KPOINTS/run.sh)
  submit   sbatch each run.sh, record job ids
  monitor  squeue + convergence scan -> status table
  harvest  parse OUTCARs -> results_<tier>.csv (gid,e_at,VOL,converged,n_steps)

POSCARs ALWAYS go through PIPELINE/lib/write_poscar.py so species order is locked to
the concatenated POTCAR (Critic C2). Loose input = LAMMPS relaxed.data (from
06_dedupe/distinct.csv). Tight input = loose top CONTCARs (already POTCAR-ordered;
copied forward and re-asserted).

Orchestration is pure stdlib + shell calls to sbatch/squeue (RULE #0 login-safe).
The VASP jobs themselves run on SLURM.
"""
import argparse
import csv
import json
import math
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
LIB = os.path.join(HERE, "..", "lib")
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.join(HERE, "..", "..", "scripts", "step07_vasp"))
import write_poscar as wp          # noqa: E402
import kpoints_rule as kpr         # noqa: E402

# POTCAR library (user's validated location, from crystal/vasp/prepare_vasp.py).
PP_DIR = "/xdisk/ssaiev/ssaiev1/ONR_2026/crystal/vasp/potpaw_PBE.64"
# Deterministic species order: present elements filtered through this preference.
# Generalizes the project's C,H,O,S convention to N/F/Cl/Br/etc. POTCAR is built in
# THIS order and the same order is asserted into every POSCAR.
PREFERRED_ORDER = ["C", "H", "B", "N", "O", "F", "Si", "P", "S", "Cl", "Br", "I",
                   "Na", "Mg", "Al", "K"]

TIER_TEMPLATE = {"loose": "tier_A.INCAR.template", "tight": "tier_B.INCAR.template"}
TIER_SLURM = {  # from run_template.sh header + notes/HISTORY.md
    # Walltime is what SLURM ENCUMBERS against the allocation at submit (HIGH-1).
    # Reference 85-atom relaxations finished in 3-8 h (loose) / <1.6 h (tight), so
    # 24/120 h were 3-75x padding that held ~90% of the group allocation hostage.
    #
    # `mem` and `time` here are per-tier FLOORS only. The ACTUAL request SCALES with the
    # atom count (see slurm_for): the 85-atom foundation fit in 80gb/12h, but a 466-atom
    # K=5 dimer at 64 ranks OOM-kills at 80gb (VASP peaked ~150-180gb; each rank holds
    # wavefunctions) and is too slow to relax in 12h. Fixed per-tier resources are the
    # single biggest universality gap for large cells — so we scale both to atoms.
    "loose": {"ntasks": 64, "time": "12:00:00", "mem": "80gb"},
    "tight": {"ntasks": 90, "time": "48:00:00", "mem": "200gb"},
}
# Resource scaling with cell size. Calibrated on this run's OUTCARs: a converged
# 231-atom monomer (NBANDS 420, NKPTS 8) peaked at ~1.13 gb/rank x 64 = ~72gb
# (0.31 gb/atom MEASURED). 0.6 gb/atom -> ~278gb for a 462-atom dimer. The headroom is
# ~1.9x at the monomer point but DECAYS with N (memory ~ NBANDS*NPW ~ N^2, partly
# offset by fewer k-points on the doubled backbone axis) -> est. dimer peak ~150gb,
# so ~1.8x. This coefficient is VALIDATED by a single-dimer canary before any full
# batch (do NOT submit 50+ dimers blind). Standard node = 94 usable cores / ~503 gb;
# group cap ~16998 gb (~16.6 TB) + 3290 CPUs — SLURM auto-QUEUES to both, so these
# numbers set throughput, not a cap we can breach. Cap per job < node ceiling.
MEM_PER_ATOM_GB = 0.6
MEM_CAP_GB = 440            # < 503 gb node; ~730 atoms is the single-node ceiling here
# Walltime: big K=5 dimers relax SLOWLY (~26 h mean, some >42 h) — a short clock, not a
# settings problem, is why most didn't finish. Give the loose relaxation a long fixed
# clock; SLURM releases the reservation the instant a job finishes early, so smaller cells
# aren't penalized. The tight tier stays scaled.
LOOSE_WALLTIME = "160:00:00"
H_PER_ATOM = 0.09          # tight tier: DFT/step ~O(N^2)
TIME_CAP_H = {"tight": 96}
TEMPLATES_DIR = os.path.join(HERE, "..", "..", "scripts", "step07_vasp")


def slurm_for(tier, natoms):
    """Per-tier SLURM resources with memory AND walltime scaled to the cell size.

    Fixed per-tier resources OOM-kill or time-out big cells (a 466-atom K=5 dimer needs
    far more than the 80gb/12h that fit the 85-atom foundation). Request ~MEM_PER_ATOM_GB
    per atom and ~H_PER_ATOM per atom, never below the tier floor, never above the node /
    partition ceiling. ntasks stays per-tier. natoms<=0 falls back to the tier floors.
    """
    s = dict(TIER_SLURM[tier])
    if natoms and natoms > 0:
        mem_floor = int(s["mem"].rstrip("gb"))
        s["mem"] = f"{min(MEM_CAP_GB, max(mem_floor, math.ceil(natoms * MEM_PER_ATOM_GB)))}gb"
        if tier == "loose":
            s["time"] = LOOSE_WALLTIME      # fixed long clock for the slow big-cell relax
        else:
            time_floor = int(s["time"].split(":")[0])
            hours = min(TIME_CAP_H[tier], max(time_floor, math.ceil(natoms * H_PER_ATOM)))
            s["time"] = f"{hours:02d}:00:00"
    return s


def elements_in_structure(relaxed_data):
    """Present element set from a LAMMPS relaxed.data (via write_poscar parsing)."""
    box, atoms, type_mass = wp.parse_lmp(relaxed_data)
    present = set()
    for _, t, *_ in atoms:
        present.add(wp.closest_element(type_mass[t]))
    return present


def species_order(present):
    order = [e for e in PREFERRED_ORDER if e in present]
    missing = present - set(order)
    if missing:
        raise SystemExit(f"elements {sorted(missing)} not in PREFERRED_ORDER — "
                         f"add them (and confirm a POTCAR exists in {PP_DIR})")
    return order


def build_potcar(order, out_path):
    with open(out_path, "w") as out:
        for e in order:
            p = os.path.join(PP_DIR, e, "POTCAR")
            if not os.path.isfile(p):
                raise SystemExit(f"POTCAR missing for {e}: {p}")
            with open(p) as fh:
                out.write(fh.read())


def _molagent_config():
    """Effective molagent config, or {} when unavailable."""
    path = os.environ.get("MOLAGENT_EFFECTIVE_CONFIG")
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _job_env():
    """Config-derived blocks for run_template.sh.

    Allocation from runner.slurm.* (a directive only when its value is non-empty),
    modules from cluster.extra_modules + binaries.vasp_module, the library path
    from cluster.extra_ld_library_path, and the executable from binaries.vasp.
    """
    cfg = _molagent_config()
    slurm = (cfg.get("runner") or {}).get("slurm") or {}
    cluster = cfg.get("cluster") or {}
    binaries = cfg.get("binaries") or {}

    # These stages run for hours to days, so they take the CSP-specific partition
    # when one is set, else the global default.
    skill = ((cfg.get("skills") or {}).get("polymer_csp") or {})
    partition = skill.get("default_partition") or slurm.get("default_partition") or ""
    if not partition:
        raise SystemExit(
            "ERROR: no SLURM partition for the VASP stage. Set "
            "skills.polymer_csp.default_partition or "
            "runner.slurm.default_partition in molagent.json, then run "
            "/molagent:doctor.")
    alloc = ["#SBATCH --partition=%s" % partition]
    if slurm.get("account"):
        alloc.append("#SBATCH --account=%s" % slurm["account"])
    if slurm.get("qos"):
        alloc.append("#SBATCH --qos=%s" % slurm["qos"])

    load = cluster.get("module_load_cmd") or "module load"
    mods = ["%s %s" % (load, m) for m in (cluster.get("extra_modules") or [])]
    vmod = binaries.get("vasp_module")
    if vmod:
        mods.append("%s %s" % (load, vmod))
    else:
        mods.append("# No binaries.vasp_module configured; relying on the VASP "
                    "binary being on PATH. VASP builds are site-specific and "
                    "usually licensed: run `module avail vasp` and set the key.")

    ld = cluster.get("extra_ld_library_path") or ""
    ld_block = ("export LD_LIBRARY_PATH=%s:$LD_LIBRARY_PATH" % ld) if ld else \
               "# cluster.extra_ld_library_path not set (no extra library path needed)"

    return {
        "ALLOC_BLOCK": "\n".join(alloc),
        "MODULE_BLOCK": "\n".join(mods),
        "LD_BLOCK": ld_block,
        "VASP_BIN": binaries.get("vasp") or "vasp_std",
    }


def render_runsh(tier, jobname, out_path, natoms):
    tmpl = open(os.path.join(TEMPLATES_DIR, "run_template.sh")).read()
    s = slurm_for(tier, natoms)
    txt = (tmpl.replace("{JOBNAME}", jobname)
               .replace("{NTASKS}", str(s["ntasks"]))
               .replace("{TIME}", s["time"])
               .replace("{MEM}", s["mem"]))
    for key, val in _job_env().items():
        txt = txt.replace("{%s}" % key, val)
    with open(out_path, "w") as fh:
        fh.write(txt)


def reorder_contcar(in_path, out_path, order):
    """Copy a CONTCAR/POSCAR forward, re-emitting species in `order`; assert match."""
    L = open(in_path).readlines()
    species = L[5].split()
    counts = [int(c) for c in L[6].split()]
    ctype = L[7].strip()
    idx, by = 0, {}
    body = L[8:8 + sum(counts)]
    for sp, c in zip(species, counts):
        for _ in range(c):
            by.setdefault(sp, []).append(body[idx]); idx += 1
    present = set(by)
    out_species = [e for e in order if e in present]
    missing = present - set(order)
    if missing:
        raise AssertionError(f"{in_path}: {sorted(missing)} not in order {order}")
    out = [L[0].rstrip("\n"), L[1].rstrip("\n"), L[2].rstrip("\n"),
           L[3].rstrip("\n"), L[4].rstrip("\n"),
           "  " + "  ".join(out_species),
           "  " + "  ".join(str(len(by[e])) for e in out_species), ctype]
    for e in out_species:
        out.extend(x.rstrip("\n") for x in by[e])
    with open(out_path, "w") as fh:
        fh.write("\n".join(out) + "\n")
    assert open(out_path).readlines()[5].split() == out_species


def read_input_list(workdir, tier, input_csv=None):
    if input_csv:
        src = input_csv
    elif tier == "loose":
        src = os.path.join(workdir, "06_dedupe", "distinct.csv")
    else:
        src = os.path.join(workdir, "07_vasp", "loose", "tight_input.csv")
    if not os.path.exists(src):
        sys.exit(f"missing input list {src}")
    return list(csv.DictReader(open(src))), src


def base_dir(workdir, tier, outdir=None):
    """Where the per-struct VASP dirs live. --outdir lets the recall gate relax its
    adversarial rejects straight into 09_recall_gate/vasp_loose/ instead of the
    default 07_vasp/<tier>/ (which is reserved for the funnel's own candidates)."""
    return outdir if outdir else os.path.join(workdir, "07_vasp", tier)


def _max_force(outdir):
    """Max |force| (eV/A) over atoms in the LAST ionic step of OUTCAR (streaming, low
    memory). Large sentinel if unparseable -> treated as 'not healthy to continue'."""
    outcar = os.path.join(outdir, "OUTCAR")
    if not os.path.exists(outcar):
        return 1e9
    last, cur, skip = [], None, 0
    with open(outcar, errors="replace") as fh:
        for line in fh:
            if "TOTAL-FORCE" in line:
                cur, skip = [], 1
                continue
            if cur is not None:
                if skip:                      # the dashed header line after TOTAL-FORCE
                    skip = 0
                    continue
                p = line.split()
                if len(p) == 6:
                    try:
                        cur.append(max(abs(float(p[3])), abs(float(p[4])), abs(float(p[5]))))
                    except ValueError:
                        last, cur = cur, None
                else:                         # end of the force block
                    last, cur = cur, None
    return max(last) if last else 1e9


def _contcar_ok(cc):
    """A CONTCAR is a usable restart seed only if COMPLETE: a parseable counts line and at
    least 8+natoms body lines. Guards a mid-write truncation (a walltime-killed job — the
    exact target population) that would otherwise IndexError in reorder_contcar and, under
    `set -e`, abort the whole pipeline (Critic #3)."""
    try:
        L = open(cc).readlines()
        natoms = sum(int(x) for x in L[6].split())
        return natoms > 0 and len(L) >= 8 + natoms
    except (IndexError, ValueError, OSError):
        return False


def _restart_candidate(d):
    """True if a non-converged loose dir is a HEALTHY walltime-kill that should CONTINUE
    from its own CONTCAR (vs a fresh draw). Gate (design agents): non-trivial + COMPLETE
    CONTCAR, sane e_at (-8 < e_at < -3), and max|F| < 1.0 eV/A. SCF-diverged/garbage cells
    fail the sane-e_at gate -> fresh draw, so we never re-seed a cell that just re-diverges."""
    cc = os.path.join(d, "CONTCAR")
    if not (os.path.exists(cc) and os.path.getsize(cc) > 500 and _contcar_ok(cc)):
        return False
    e_at, _vol, _n, reached = _converged(d)
    if reached or e_at is None or not (-8.0 < e_at < -3.0):
        return False
    return _max_force(d) < 1.0


def prep(workdir, tier, input_csv=None, outdir=None, force=False):
    rows, src = read_input_list(workdir, tier, input_csv)
    out_base = base_dir(workdir, tier, outdir)
    os.makedirs(out_base, exist_ok=True)
    incar_tmpl = open(os.path.join(TEMPLATES_DIR, TIER_TEMPLATE[tier])).read()
    done = kept = 0
    for r in rows:
        gid = r["gid"]
        d = os.path.join(out_base, gid)
        # Resumability (HIGH-5): never overwrite an already-converged relaxation with a
        # fresh unrelaxed POSCAR. --force reprocesses everything.
        if not force and _converged(d)[3]:
            kept += 1
            continue
        os.makedirs(d, exist_ok=True)
        poscar = os.path.join(d, "POSCAR")
        potcar = os.path.join(d, "POTCAR")
        if tier == "loose":
            rdata = r["relaxed_data"]
            order = species_order(elements_in_structure(rdata))
            build_potcar(order, potcar)
            if _restart_candidate(d):
                # CONTINUE a healthy walltime-killed relaxation from its own CONTCAR
                # (saves the 100-200 ionic steps already done). KPOINTS is recomputed
                # below from the restarted (relaxed) cell. Diverged cells fail the gate.
                reorder_contcar(os.path.join(d, "CONTCAR"), poscar, order)
                natoms = sum(int(c) for c in open(poscar).readlines()[6].split())
            else:
                box, atoms, tm = wp.parse_lmp(rdata)
                wp.write_poscar(poscar, box, atoms, tm, order, title=gid)
                natoms = len(atoms)
        else:
            # First tight attempt seeds from the loose CONTCAR (tight_input); a retry
            # CONTINUES from this tight dir's own partial CONTCAR, so a promoted slow
            # relaxer accumulates tight steps instead of restarting every retry (else it
            # never converges and gets dropped at tier_B). A diverged tight attempt fails
            # the gate -> re-seed from the loose CONTCAR (a fresh SCF draw) (Critic #2).
            contcar = os.path.join(d, "CONTCAR") if _restart_candidate(d) else r["contcar"]
            lines = open(contcar).readlines()
            species = lines[5].split()
            order = species_order(set(species))
            build_potcar(order, potcar)
            reorder_contcar(contcar, poscar, order)
            natoms = sum(int(c) for c in lines[6].split())
        kpr.write_kpoints(kpr.compute_kmesh(poscar)[0], os.path.join(d, "KPOINTS"))
        with open(os.path.join(d, "INCAR"), "w") as fh:
            fh.write(incar_tmpl.replace("SYSTEM = tier_A_screening", f"SYSTEM = {gid}")
                              .replace("SYSTEM = tier_B_production", f"SYSTEM = {gid}"))
        render_runsh(tier, f"v_{tier[0]}_{gid[:20]}", os.path.join(d, "run.sh"), natoms)
        done += 1
    msg = f"  prepped {done} {tier} dirs under {out_base}"
    if kept:
        msg += f" (kept {kept} already-converged; --force to redo)"
    print(msg)


def _queued_jobids():
    q = subprocess.run(["squeue", "-u", os.environ.get("USER", ""), "-h", "-o", "%A"],
                       capture_output=True, text=True)
    return set(q.stdout.split()) if q.returncode == 0 else set()


def submit(workdir, tier, input_csv=None, outdir=None, force=False):
    out_base = base_dir(workdir, tier, outdir)
    jf = os.path.join(out_base, "jobs.json")
    jobs = json.load(open(jf)) if os.path.exists(jf) else {}   # keep prior ids (resume)
    running = _queued_jobids()
    cand = sorted(d for d in os.listdir(out_base)
                  if os.path.isfile(os.path.join(out_base, d, "run.sh")))
    attempted = failed = submitted = skipped = 0
    for gid in cand:
        d = os.path.join(out_base, gid)
        # HIGH-5: don't resubmit something already converged or still in the queue.
        if not force and _converged(d)[3]:
            skipped += 1
            continue
        if not force and jobs.get(gid) in running:
            print(f"  [skip] {gid}: job {jobs[gid]} still queued")
            skipped += 1
            continue
        attempted += 1
        res = subprocess.run(["sbatch", "run.sh"], cwd=d,
                             capture_output=True, text=True)
        if res.returncode != 0:
            failed += 1
            print(f"  [ERR] sbatch {gid}: {res.stderr.strip()}", file=sys.stderr)
            continue
        m = re.search(r"(\d+)", res.stdout)
        if not m:
            failed += 1
            print(f"  [ERR] sbatch {gid}: no jobid in '{res.stdout.strip()}'",
                  file=sys.stderr)
            continue
        jobs[gid] = m.group(1)
        submitted += 1
        print(f"  submitted {gid} -> job {jobs[gid]}")
    with open(jf, "w") as fh:
        json.dump(jobs, fh, indent=2)
    print(f"  submitted {submitted}, skipped {skipped} (converged/queued), "
          f"{len(cand)} candidate dirs -> {jf}")
    # HIGH-2: a swallowed sbatch rejection silently shrinks the search. Fail loud.
    if failed:
        sys.exit(f"ERROR: {failed}/{attempted} sbatch calls FAILED (allocation limit? "
                 f"see stderr). Not proceeding — rerun --action submit after fixing.")


def _converged(workdir_dir):
    """Parse OUTCAR -> (e_at, vol, n_steps, reached).

    e_at uses the LAST 'energy(sigma->0)' via line.split()[-1] — IDENTICAL to the
    validated reference parse (check_distinct.py / recall_gate.py) so the loose-screen
    scale and the recall-gate scale are the same quantity (Critic HIGH #1/#2).
    """
    outcar = os.path.join(workdir_dir, "OUTCAR")
    if not os.path.exists(outcar):
        return None, None, 0, False
    e_at = vol = None
    n_steps = 0
    nions = None
    reached = False
    with open(outcar, errors="replace") as fh:
        for line in fh:
            if "reached required accuracy" in line:
                reached = True
            elif "NIONS" in line and nions is None:
                nions = int(line.split()[-1])
            elif "energy  without entropy" in line:
                try:
                    e = float(line.split()[-1])
                except ValueError:
                    e = None
                if e is not None and nions:
                    e_at = e / nions
            elif "volume of cell" in line:
                try:
                    vol = float(line.split()[-1])
                except ValueError:
                    pass
            elif "- Iteration" in line:
                n_steps += 1
    return e_at, vol, n_steps, reached


def monitor(workdir, tier, input_csv=None, outdir=None, force=False):
    out_base = base_dir(workdir, tier, outdir)
    jf = os.path.join(out_base, "jobs.json")
    jobs = json.load(open(jf)) if os.path.exists(jf) else {}
    running = set()
    q = subprocess.run(["squeue", "-u", os.environ.get("USER", ""), "-h", "-o", "%A"],
                       capture_output=True, text=True)
    if q.returncode == 0:
        running = set(q.stdout.split())
    n_done = n_run = n_other = 0
    for gid, jid in sorted(jobs.items()):
        d = os.path.join(out_base, gid)
        e_at, vol, nstep, reached = _converged(d)
        state = ("RUNNING" if jid in running
                 else "DONE" if reached else "PENDING/FAILED")
        if state == "DONE": n_done += 1
        elif state == "RUNNING": n_run += 1
        else: n_other += 1
        print(f"  {gid:<40} job {jid or '-':<10} {state}")
    total = len(jobs)
    print(f"\n  {n_done}/{total} done, {n_run} running, {n_other} pending/failed")
    if total and n_done + n_other == total and n_done / total < 0.80:
        print(f"  [GATE] convergence {n_done}/{total} < 80% — STOP, inspect "
              f"before ranking (Analysis Discipline: no ranking on partial data)",
              file=sys.stderr)


def harvest(workdir, tier, input_csv=None, outdir=None, force=False):
    out_base = base_dir(workdir, tier, outdir)
    # HIGH-3: the denominator MUST be the structures we INTENDED to relax, not the
    # ones that happened to leave an OUTCAR. A row is emitted for every intended gid;
    # a missing/failed job shows converged=False, e_at=None, and drags the gate down
    # — instead of vanishing and inflating the convergence fraction.
    intended, _ = read_input_list(workdir, tier, input_csv)
    rows = []
    for r0 in intended:
        gid = r0["gid"]
        d = os.path.join(out_base, gid)
        e_at, vol, nstep, reached = _converged(d)
        rows.append({"gid": gid, "e_at": e_at, "VOL": vol,
                     "converged": bool(reached), "n_steps": nstep})
    rows.sort(key=lambda r: (r["e_at"] is None, r["e_at"]))
    out_csv = os.path.join(out_base, f"results_{tier}.csv")
    with open(out_csv, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["gid", "e_at", "VOL", "converged", "n_steps"])
        w.writeheader()
        for r in rows:
            w.writerow(r)
    n_conv = sum(1 for r in rows if r["converged"])
    n_missing = sum(1 for r in rows if r["e_at"] is None)
    print(f"  harvested {len(rows)} intended ({n_conv} converged, "
          f"{n_missing} no-OUTCAR) -> {out_csv}")
    if rows and n_conv / len(rows) < 0.80:
        print(f"  [GATE] only {n_conv}/{len(rows)} converged (<80%) — STOP, inspect",
              file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tier", required=True, choices=["loose", "tight"])
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--action", required=True,
                    choices=["prep", "submit", "monitor", "harvest"])
    ap.add_argument("--input", default=None,
                    help="override the input CSV (default: 06_dedupe/distinct.csv "
                         "for loose, 07_vasp/loose/tight_input.csv for tight)")
    ap.add_argument("--outdir", default=None,
                    help="override the output base dir (default: 07_vasp/<tier>). "
                         "Used by the recall gate to relax rejects into "
                         "09_recall_gate/vasp_loose/")
    ap.add_argument("--force", action="store_true",
                    help="reprocess/resubmit even already-converged or still-queued "
                         "dirs (default: skip them, so --from is resumable)")
    args = ap.parse_args()
    wd = os.path.realpath(args.workdir)
    outdir = os.path.realpath(args.outdir) if args.outdir else None
    {"prep": prep, "submit": submit, "monitor": monitor, "harvest": harvest}[
        args.action](wd, args.tier, args.input, outdir, args.force)


if __name__ == "__main__":
    main()
