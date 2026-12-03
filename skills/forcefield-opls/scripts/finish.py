#!/usr/bin/env python3
"""finish.py -- the end of a forcefield-opls run.

  finish.py verify <outdir>   the checks of work/final.lmp. Exit 0 PASS, 1 FAIL (outputs renamed
                              *.QUARANTINE), 2 usage, 10 NEEDS_DECISION: the only failure is a
                              charge leftover of at most 0.5 e; .job/charge_leftover holds the numbers
  finish.py tidy <outdir>     after a PASS: final.lmp at the top, the rest in details/, work/ removed
  finish.py report <outdir>   write details/REPORT.md from what is on disk, on success and failure
  finish.py bench --whole <a.lmp> --fragmented <b.lmp> [--tolerance T] [--detailed]
                              compare two LAMMPS data files instance by instance
  finish.py charge <file.lmp> <formal charge> <label>
                              exit 0 when the charges of <file.lmp> add up to the formal charge within
                              0.001 e, 1 when not (both numbers printed, <label> first), 2 usage
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
import importlib.util

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "lib"))
import check_charges  # noqa: E402
sys.path.insert(0, str(HERE.parents[1] / "structure-convert" / "scripts"))
from molio import lammps_full  # noqa: E402
_spec = importlib.util.spec_from_file_location("stitch", HERE / "12_stitch_v2.py")
stitch = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(stitch)


# ============================================================================
# verify_final.py: verify_final.py <outdir>
# ============================================================================

verify_DELIVERABLES = ["final.lmp", "final.mol2", "final.data", "final.FF.txt"]

verify_MAX_LEFTOVER = 0.5      # e; a larger miss is an error in the charges, not a leftover

def verify_net_formal_charge(outdir):
    """the identity check's net formal charge (.job/net_charge), or None"""
    p = Path(outdir) / ".job" / "net_charge"
    try:
        return int(p.read_text().strip())
    except (OSError, ValueError):
        return None

def verify_crosscheck_ligpargen(work, final_lmp, improper_style):
    """Whole route only: compare our file against LigParGen's own.

    On the whole route LigParGen wrote a LAMMPS file for this exact molecule, so
    there are two independent routes to the same answer -- its file, and ours
    (VMD topology + FF.txt lookup). Push its output through the same compressor
    and compare instance by instance.

    Returns (ok, detail) or None when the check does not apply.
    """
    raw = work / "whole.lammps.lmp"
    if not raw.is_file():
        return None
    opls = Path(__file__).resolve().parent
    merge, bench = opls / "06_index_merge.py", opls / "finish.py"
    if not (merge.is_file() and bench.is_file()):
        return None

    tmp = work / ".xcheck"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    cleanup = tmp
    shutil.copy(raw, tmp / "whole.lmp")
    env = dict(os.environ, OPLS_OUTDIR=str(tmp), OPLS_PREFIX_NAME="XCK")
    r = subprocess.run(["python3", str(merge), "whole.lmp"],
                       cwd=tmp, env=env, capture_output=True, text=True)
    reduced = tmp / "lammps" / "whole_reduced.lmp"
    if r.returncode != 0 or not reduced.is_file():
        return (None, "could not compress LigParGen's output for comparison")

    # The comparator exits non-zero when it finds mismatches, which is the very
    # thing being asked about -- so judge it by whether it printed counts, not by
    # its exit code.
    r = subprocess.run(["python3", str(bench), "bench", "--whole", str(reduced),
                        "--fragmented", str(final_lmp)], capture_output=True, text=True)

    per = {m[0]: (int(m[1]), int(m[2])) for m in re.findall(
        r"^(ATOM|BOND|ANGLE|DIHEDRAL|IMPROPER)_MISMATCH: (\d+)/(\d+)", r.stdout, re.M)}
    if not per:
        return (None, "the comparator printed no per-section counts")

    # Impropers are only comparable when they were not deliberately replaced:
    # LigParGen writes cvff, and the harmonic option overrides it on purpose.
    kinds = ["ATOM", "BOND", "ANGLE", "DIHEDRAL"]
    if improper_style == "cvff":
        kinds.append("IMPROPER")
    bad = {k: per[k] for k in kinds if k in per and per[k][0] != 0}
    tot = sum(per[k][1] for k in kinds if k in per)
    if bad:
        return (False, "differs from LigParGen's own output: "
                       + ", ".join(f"{v[0]}/{v[1]} {k.lower()}s" for k, v in bad.items()))
    shutil.rmtree(cleanup, ignore_errors=True)
    note = "" if improper_style == "cvff" else " (impropers excluded: style overridden)"
    return (True, f"identical to LigParGen's own output, {tot} instances{note}")

def verify_verify(outdir):
    outdir = Path(outdir)
    work = outdir / "work"
    plan = json.loads((outdir / ".job" / "plan.json").read_text())
    expect = plan["structure"]["atoms"]
    final = work / "final.lmp"

    checks = []      # (label, ok, detail)
    checks_charge = verify_CHARGE

    def add(label, ok, detail):
        checks.append((label, bool(ok), detail))

    if not final.is_file():
        add("final.lmp exists", False, "missing — the finalize step produced nothing")
        return checks, False
    try:
        d = lammps_full.read(final)
    except (lammps_full.DataError, ValueError) as e:
        add("final.lmp reads as atom_style full", False, str(e))
        return checks, False

    # 1. atom count
    got = d.header.get("atoms", -1)
    add("atom count", got == expect,
        f"{got} in final.lmp, {expect} in the structure"
        + ("" if got == expect else "  <- the structure and the force field disagree"))

    # 2. sections. Which ones a file must have depends on the molecule: a 3-atom
    #    molecule has no dihedral (that needs a 4-atom path) and no improper (that
    #    needs an atom with three neighbours), so demanding all eleven fails a
    #    perfectly good water. The header declares the counts; a section is
    #    required exactly when its count is non-zero.
    #
    #    A count of zero is not taken on trust -- check 2b below compares the
    #    impropers actually present against what the topology says there should
    #    be, so a section silently lost cannot pass as "this molecule has none".
    counts = {kind: d.header.get(kind, 0) for kind in ("bonds", "angles", "dihedrals", "impropers")}
    required = ["Masses", "Pair Coeffs", "Atoms"]
    for kind, pair in (("bonds", ("Bond Coeffs", "Bonds")),
                       ("angles", ("Angle Coeffs", "Angles")),
                       ("dihedrals", ("Dihedral Coeffs", "Dihedrals")),
                       ("impropers", ("Improper Coeffs", "Impropers"))):
        if counts[kind]:
            required.extend(pair)
    missing = [s for s in required if s != "Atoms" and s not in d.sections]
    absent = [k for k, v in counts.items() if not v]
    add("sections", not missing,
        (f"all {len(required)} present"
         + (f"; no {', '.join(absent)} in this molecule" if absent else ""))
        if not missing else "MISSING: " + ", ".join(missing))

    # 2b. the improper count must be what the structure implies. An improper needs
    #     a central atom with exactly three neighbours, so those atoms count them.
    #
    #     Derived from the structure this file was made from, not from a number
    #     stored at plan time: a polymer run parameterizes a short basis first and
    #     verifies that, then verifies the full chain, and the two have different
    #     counts. A stored number describes only one of them.
    expect_imp = None
    st = (plan.get("structure") or {}).get("path")
    if st and Path(st).is_file() and Path(st).suffix.lower() == ".mol2":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import opls_plan as planmod
        expect_imp = planmod.improper_sites(st)
    if expect_imp is not None:
        add("improper count", counts["impropers"] == expect_imp,
            f"{counts['impropers']} present, {expect_imp} implied by the topology")

    # 3. masses. A mass of exactly 12.000 means VMD's isotope-rounded value
    #    survived and the LigParGen atomic weights were never applied.
    bad_mass = []
    for tid, rest in d.coeffs("Masses"):
        f = rest.partition("#")[0].split()
        if f:
            try:
                if abs(float(f[0]) - 12.000) < 1e-9:
                    bad_mass.append(tid)
            except ValueError:
                pass
    add("masses", not bad_mass,
        "no isotope-rounded values" if not bad_mass
        else f"type(s) {', '.join(bad_mass)} have mass exactly 12.000 (carbon must be 12.011)")

    # 4. charges (lib/check_charges.py): the molecule adds up to its net formal charge within 0.001 e, H positive,
    #    O negative, F negative. Per-fragment CM1A-LBCC leaves a leftover; that is the user's call (exit 10).
    netq = verify_net_formal_charge(outdir)
    res = check_charges.check(str(final), netq if netq is not None else 0, ask_h=False)
    for label, status, detail in res["items"]:
        add(f"charges: {label}", status in ("ok", "warn"),
            ("warning: " if status == "warn" else "") + detail
            + (" (net formal charge not known; 0 assumed)" if label == "system total" and netq is None else ""))
    checks_charge["total"], checks_charge["expected"] = res["total"], netq if netq is not None else 0

    # 5. misses
    # 12_stitch_v2.py writes "R=<n>", then one "<kind> misses (N):" header per
    # section, then one "<kind> inconsistencies (N):" header per section, each
    # followed by up to 100/50 sample items. Counting non-blank lines therefore
    # counts 11 headers as instances, truncates at the sample cap, and folds
    # inconsistencies -- which the stitcher resolved -- into the zero-filled
    # total. Read the counts out of the "misses" headers instead.
    misses = work / "final.lmp.MISSES.txt"
    n_miss = 0
    if misses.is_file():
        n_miss = sum(int(m) for m in
                     re.findall(r"^\S+ misses \((\d+)\):", misses.read_text(), re.M))
    add("no missed instances", not misses.is_file(),
        "no MISSES file" if not misses.is_file()
        else f"final.lmp.MISSES.txt reports {n_miss} zero-filled instance(s) — "
             f"those terms carry no force field and are physically meaningless")

    # 5b. LAMMPS refuses to read a data file whose atoms sit outside the box.
    bounds = {ax: tuple(d.box[f"{ax}lo {ax}hi"][:2]) for ax in "xyz" if f"{ax}lo {ax}hi" in d.box}
    outside = 0
    if len(bounds) == 3:
        for a in d.atoms:
            if any(not (bounds[ax][0] <= v <= bounds[ax][1]) for ax, v in zip("xyz", (a.x, a.y, a.z))):
                outside += 1
    add("box contains atoms", len(bounds) == 3 and outside == 0,
        "all atoms inside the declared box" if len(bounds) == 3 and outside == 0
        else (f"{outside} atom(s) outside the box — LAMMPS will refuse to read this"
              if len(bounds) == 3 else "no box bounds found in the file"))

    # 6. improper_style harmonic takes atom I as the centre, so every quadruplet's
    #    first atom must be bonded to the other three. Read that off the Bonds
    #    section rather than trusting a log line from the step that sets it.
    bonded = {frozenset(ids) for _, _, ids, _ in d.rows("Bonds")}
    impropers = d.rows("Impropers")
    bad_imp, n_imp = [], len(impropers)
    for rid, _, (a, b, c, e), _ in impropers:
        if not all(frozenset((a, x)) in bonded for x in (b, c, e)):
            bad_imp.append(rid)
    #    finalize.py moves the centre to position 1 on both styles, so this must hold either
    #    way; what differs is the consequence of it not holding.
    _style = plan.get("improper_style", "harmonic")
    _why = ("wrong physics under improper_style harmonic, which takes atom I as "
            "the centre" if _style == "harmonic" else
            "under cvff the four atoms define the angle, so a mis-ordered "
            "quadruplet measures a different one")
    add("improper centres", not bad_imp,
        f"all {n_imp} have the central atom at position 1"
        if not bad_imp else
        f"{len(bad_imp)} of {n_imp} impropers do NOT have their central atom at "
        f"position 1 (first offending id: {bad_imp[0]}) — {_why}")

    # Duplicate impropers: same four atoms listed twice is double-counted energy.
    seen, dup = set(), 0
    for _, _, ids, _ in impropers:
        k = (ids[0], frozenset(ids[1:]))
        if k in seen:
            dup += 1
        seen.add(k)
    add("no duplicate impropers", dup == 0,
        "none" if dup == 0 else f"{dup} duplicate quadruplet(s) — energy double-counted")

    # 7. whole route only: an independent comparison against the source
    # Only when LigParGen produced this very molecule. A chain assembled from a
    # stored basis was never given to it, so there is nothing to compare against.
    if plan.get("route") == "whole" and not plan.get("from_bundle"):
        xc = verify_crosscheck_ligpargen(work, final, plan.get("improper_style", "harmonic"))
        if xc is not None:
            ok, detail = xc
            if ok is None:
                print(f"  (cross-check skipped: {detail})")
            else:
                add("matches LigParGen", ok, detail)

    return checks, all(c[1] for c in checks)

verify_CHARGE = {}

def verify_leftover_only(checks):
    """True when every failed check is a charge total and the miss is a leftover (at most MAX_LEFTOVER)"""
    failed = [c[0] for c in checks if not c[1]]
    if not failed or any(f not in ("charges: molecule totals", "charges: system total") for f in failed):
        return False
    return "total" in verify_CHARGE and abs(verify_CHARGE["total"] - verify_CHARGE["expected"]) <= verify_MAX_LEFTOVER

def verify_quarantine(outdir):
    work = Path(outdir) / "work"
    moved = []
    for name in verify_DELIVERABLES:
        p = work / name
        if p.is_file():
            q = p.with_suffix(p.suffix + ".QUARANTINE")
            p.rename(q)
            moved.append(q.name)
    return moved

def verify_main():
    if len(sys.argv) != 2:
        print(__doc__.strip().split("\n\n")[0], file=sys.stderr)
        return 2
    outdir = sys.argv[1]
    checks, ok = verify_verify(outdir)

    width = max(len(c[0]) for c in checks)
    left = not ok and verify_leftover_only(checks)
    print(f"VERDICT: {'PASS' if ok else ('NEEDS_DECISION' if left else 'FAIL')}")
    for label, good, detail in checks:
        print(f"  {label:<{width}}  {'ok  ' if good else 'FAIL'}  {detail}")

    if left:
        q, n = verify_CHARGE["total"], verify_CHARGE["expected"]
        n_atoms = len(lammps_full.read(Path(outdir, "work", "final.lmp")).atoms)
        (Path(outdir) / ".job" / "charge_leftover").write_text(f"{q:+.4f} {n} {n_atoms}\n")
        print("")
        plan = json.loads((Path(outdir) / ".job" / "plan.json").read_text())
        route = plan.get("route")
        source = ("the stored basis of this polymer" if plan.get("from_bundle") else
                  {"standin": "the stand-ins", "fragmented": "the fragmented route",
                   "whole": "the whole-molecule run"}.get(route, f"the {route} route"))
        print(f"NEED: final.lmp adds up to {q:+.4f} e, but the molecule's net formal charge is {n} e: a leftover of "
              f"{q - n:+.4f} e from {source}.")
        print(f"NEED: Spread it evenly over all {n_atoms} atoms ({(n - q) / n_atoms:+.6f} e each) so the molecule "
              f"adds up to exactly {n} e? (yes = spread it / no = keep it; the outputs are then not usable as "
              f"they are)")
        print(f"On yes: opls.sh neutralize {Path(outdir).resolve()}")
        print("Outputs kept in work/ (not quarantined) until the user decides.")
        return 10

    if not ok:
        moved = verify_quarantine(outdir)
        print("")
        print("Outputs quarantined; they are NOT a usable force field:")
        for m in moved:
            print(f"  work/{m}")
        print("Do not hand these to the user as finished, and do not hand-edit them.")
    return 0 if ok else 1


# ============================================================================
# tidy.py: tidy.py <outdir>
# ============================================================================

tidy_DELIVERABLES = ["final.lmp", "final.mol2", "final.FF.txt"]

def tidy_main():
    if len(sys.argv) != 2:
        print(__doc__.strip().split("\n\n")[0], file=sys.stderr)
        return 2
    out = Path(sys.argv[1]).resolve()
    # The force field sits at the top. Everything else -- the mol2 and FF.txt it
    # came with, the input it was made from, every log -- goes into one folder
    # beside it, so the directory is the answer plus one place to look.
    work, logs, jobd = out / "work", out / "details" / "logs", out / ".job"
    ff, inp = out, out / "details" / "input"
    plan_path = out / ".job" / "plan.json"

    if not work.is_dir():
        print("nothing to tidy: no work/ directory")
        return 0
    missing = [d for d in tidy_DELIVERABLES if not (work / d).is_file()]
    if missing:
        print(f"refusing to tidy: {', '.join(missing)} not in work/", file=sys.stderr)
        return 3

    plan = json.loads(plan_path.read_text()) if plan_path.is_file() else {}
    ff.mkdir(exist_ok=True)
    inp.mkdir(parents=True, exist_ok=True)
    logs.mkdir(parents=True, exist_ok=True)

    # final.lmp is what was asked for; it sits at the top on its own. final.mol2
    # and final.FF.txt are how it was made, and go with the rest.
    shutil.move(str(work / "final.lmp"), str(ff / "final.lmp"))
    for d in tidy_DELIVERABLES:
        if d != "final.lmp" and (work / d).is_file():
            shutil.move(str(work / d), str(inp.parent / d))

    # On the whole route LigParGen ran on the molecule itself, so its output is a
    # ready-made export of it in nine other formats. On the fragmented route the
    # same files describe fragments, which is why they are only kept here.
    kept_lpg = 0
    if plan.get("route") == "whole":
        src = work / ".ligpargen_work" / "whole"
        if src.is_dir():
            lpg = inp.parent / "ligpargen"
            lpg.mkdir(exist_ok=True)
            stem = plan.get("molname") or "molecule"
            for f in sorted(src.iterdir()):
                if not f.is_file():
                    continue
                # "whole" is LigParGen's internal name for the single-molecule
                # run. Nothing inside the files refers to it, so renaming to the
                # molecule's name is safe and makes the directory self-explanatory.
                shutil.move(str(f), str(lpg / f.name.replace("whole", stem, 1)))
                kept_lpg += 1

    # the structure that was actually parameterized, plus prep's converted file
    #
    # plan.json stores an ABSOLUTE path, which is only inside this directory if
    # the plan was made here. A plan copied from elsewhere points at the original
    # run, and moving that file would reach outside the directory being tidied
    # and damage another run. Nothing outside `out` is ever touched.
    kept_inputs = []
    struct = plan.get("structure", {}).get("path")
    if struct:
        sp = Path(struct)
        inside = out in sp.parents
        if sp.is_file() and inside:
            dest = inp / sp.name
            shutil.move(str(sp), str(dest))
            kept_inputs.append(dest)
            plan.setdefault("structure", {})["path"] = str(dest)
        elif sp.is_file():
            print(f"  not touching {sp}: outside {out}", file=sys.stderr)
    prep_mol2 = (plan.get("provenance") or {}).get("prep")
    prepared = out / "prepared"
    if prepared.is_dir():
        for f in prepared.iterdir():
            if f.is_file() and not (inp / f.name).exists():
                shutil.move(str(f), str(inp / f.name))
                kept_inputs.append(inp / f.name)
        shutil.rmtree(prepared, ignore_errors=True)

    # every log in one place. The run writes into <outdir>/logs while it is going;
    # those move here too, or the directory it wrote into stays behind holding
    # them.
    run_logs = out / "logs"
    if run_logs.is_dir() and run_logs.resolve() != logs.resolve():
        for src in sorted(run_logs.iterdir()):
            if src.is_file():
                dest = logs / src.name
                if dest.exists():
                    dest = logs / f"run_{src.name}"
                shutil.move(str(src), str(dest))

    # every log of work/ but parameterized.log ("*.log" includes "*.vmd.log")
    for src in sorted(set(work.glob("*.log"))):
        if src.name == "parameterized.log":
            continue
        dest = logs / src.name
        if dest.exists():
            dest = logs / f"work_{src.name}"
        shutil.move(str(src), str(dest))
    slurm = work / ".slurm"
    if slurm.is_dir():
        for src in slurm.glob("*.log"):
            shutil.move(str(src), str(logs / f"ligpargen_job_{src.name}"))

    shutil.rmtree(work, ignore_errors=True)

    # scheduler plumbing: keep this run's, drop earlier attempts
    if jobd.is_dir():
        (jobd / "config.local.json").unlink(missing_ok=True)
        for kind, idfile in (("job", "jobid"), ("prep", "prep_jobid")):
            cur = (jobd / idfile).read_text().strip() if (jobd / idfile).is_file() else None
            for f in jobd.glob(f"{kind}_*"):
                stem = f.name[len(kind) + 1:].split(".")[0]
                if stem.isdigit() and stem != cur:
                    f.unlink()

    # nothing in plan.json may point at something that was removed
    if plan:
        plan.pop("workdir", None)
        plan.pop("design_json", None)
        for f in plan.get("fragments", []):
            f.pop("mol2", None)
        plan["forcefield_dir"] = str(ff)
        plan["tidied"] = True
        plan_path.write_text(json.dumps(plan, indent=2) + "\n")

    n = sum(1 for _ in out.rglob("*") if _.is_file())
    print(f"tidied: {n} files remain")
    for leftover in (out / "logs", out / "work", out / "forcefield", out / "input"):
        try:
            leftover.rmdir()
        except OSError:
            pass
    print("  final.lmp")
    print(f"  details/     {'  '.join(d for d in tidy_DELIVERABLES if d != 'final.lmp')}  input  logs")
    print(f"  input/       {'  '.join(p.name for p in kept_inputs) or '(none)'}")
    if kept_lpg:
        print(f"  ligpargen/   {kept_lpg} files — the molecule in every format LigParGen writes")
    print(f"  logs/        {sum(1 for _ in logs.iterdir())} files")
    return 0


# ============================================================================
# report.py: report.py <outdir>
# ============================================================================

def report_human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024

def report_tail(path, n=25):
    p = Path(path)
    if not p.is_file():
        return None
    lines = p.read_text(errors="replace").splitlines()
    return "\n".join(lines[-n:])

def report_main():
    if len(sys.argv) != 2:
        print(__doc__.strip().split("\n\n")[0], file=sys.stderr)
        return 2
    outdir = Path(sys.argv[1]).resolve()
    work, details = outdir / "work", outdir / "details"
    # A finished run is tidied: final.lmp at the top, the rest in details/, work/ removed.
    # A failed run keeps work/ and logs/ intact.
    tidied = (outdir / "final.lmp").is_file()
    logs = details / "logs" if (details / "logs").is_dir() else outdir / "logs"

    def where(name):
        if not tidied:
            return work / name
        return outdir / name if name == "final.lmp" else details / name
    plan = json.loads((outdir / ".job" / "plan.json").read_text())
    state = (outdir / ".job" / "STATE").read_text().strip() if (outdir / ".job" / "STATE").is_file() else "UNKNOWN"
    detail = (outdir / ".job" / "STATE.detail").read_text().strip() if (outdir / ".job" / "STATE.detail").is_file() else ""

    L = []
    A = L.append
    A(f"# OPLS-AA force field — {plan['molname']}")
    A("")
    A(f"**STATE: {state}**" + (f" — {detail}" if detail else ""))
    A("")
    A(f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} "
      f"by the `forcefield-opls` skill.")
    A("")

    # ── what was asked for ───────────────────────────────────────────────
    inp, st = plan["input"], plan.get("structure", {})
    A("## What was asked for")
    A("")
    A("| | |")
    A("|---|---|")
    A(f"| input | `{inp['path']}` |")
    A(f"| input size | {inp['atoms']} atoms ({inp['heavy']} heavy), {inp['formula']} |")
    A(f"| input sha256 | `{inp['sha256'][:16]}…` |")
    if plan["mode"] == "polymer":
        p = plan["polymer"]
        A(f"| mode | POLYMER — {p['n_monomers']}-mer built from HEAD={p['head']} "
          f"TAIL={p['tail']} (both supplied by the user) |")
        A(f"| geometry | regio={p['regio']}, tacticity={p['tacticity']}, "
          f"junction dihedral={p['junction_dihedral']:g}°, seed={p['seed']} |")
        A(f"| parameterized | {st.get('atoms')} atoms, {st.get('formula')} |")
    else:
        A("| mode | AS-IS — the input file was parameterized exactly as given |")
    A(f"| route | {plan['route'].upper()} — {plan['route_reason']} |")
    A(f"| charge model | {plan['charge_model']} ({plan.get('charge_model_source')}) |")
    _imp = plan.get("improper_style")
    A(f"| improper style | {_imp} — "
      + ("as LigParGen produces them (K, d, n)" if _imp == "cvff"
         else "no atom in this molecule has exactly three neighbours, so there is no improper to define"
         if _imp == "none"
         else "OPLS override, K=86.6 or 136.4 when any of the four atoms is O, chi0=0")
      + " |")
    A(f"| BOSS opt level | {plan['opt']} |")
    A("")

    if plan["route"] == "fragmented":
        A("### Fragments")
        A("")
        A("| fragment | atoms | cuts | resname | LigParGen output |")
        A("|---|---:|---:|---|---|")
        for f in plan["fragments"]:
            lmp = work / f"{f['name']}.lammps.lmp"
            got = (report_human(lmp.stat().st_size) if lmp.is_file()
                   else "stitched in, intermediate removed" if plan.get("tidied")
                   else "**missing**")
            A(f"| {f['name']} | {f.get('atoms','?')} | {f.get('n_cuts', f.get('cuts_n','?'))} "
              f"| {f['resname']} | {got} |")
        A("")
    if plan["route"] == "standin":
        A("### Stand-ins")
        A("")
        A("| stand-in | units | atoms | real side chains | LigParGen output |")
        A("|---|---|---:|---|---|")
        for f in plan["fragments"]:
            lmp = work / f["name"] / "whole.lammps.lmp"
            got = (report_human(lmp.stat().st_size) if lmp.is_file()
                   else "assembled in, intermediate removed" if plan.get("tidied")
                   else "**missing**")
            A(f"| {f['name']} | {'-'.join(str(u) for u in f['units'])} | {f['atoms']} "
              f"| {', '.join(f['real_chains']) or 'none'} | {got} |")
        A("")

    # ── net charge ───────────────────────────────────────────────────────
    nq = outdir / ".job" / "net_charge"
    if nq.is_file():
        A("## Net formal charge")
        A("")
        A(f"The identity check read a net formal charge of **{nq.read_text().strip()}** "
          f"from the structure.")
        A("")
        A("Confirm this matches the protonation state you intended before trusting "
          "the parameters — the charge comes from the structure alone and nothing "
          "downstream questions it.")
        A("")

    # ── verification ─────────────────────────────────────────────────────
    ver = logs / "verify.log"
    if ver.is_file():
        A("## Verification")
        A("")
        A("```")
        A(ver.read_text().rstrip())
        A("```")
        A("")
    spread = logs / "neutralize.log"
    if spread.is_file():
        A("## Charge leftover spread on the user's request")
        A("")
        A("```")
        A(spread.read_text().rstrip())
        A("```")
        A("")

    # ── deliverables ─────────────────────────────────────────────────────
    A("## Files")
    A("")
    wanted = ["final.lmp", "final.mol2", "final.FF.txt"]
    rows = []
    for name in wanted:
        p, q = where(name), work / (name + ".QUARANTINE")
        if p.is_file() and state == "NEEDS_DECISION":
            rows.append(f"| `{p}` | {report_human(p.stat().st_size)} | **waiting for the charge decision** |")
        elif p.is_file():
            rows.append(f"| `{p}` | {report_human(p.stat().st_size)} | ok |")
        elif q.is_file():
            rows.append(f"| `{q}` | {report_human(q.stat().st_size)} | **QUARANTINED** |")
        else:
            rows.append(f"| `{p}` | — | **missing** |")
    A("| path | size | status |")
    A("|---|---:|---|")
    L.extend(rows)
    A("")

    if state == "DONE":
        A("### Using it")
        A("")
        A("```")
        A(f"read_data {where('final.lmp')}")
        A("```")
        A("")
        A("Its coefficients are for pair_style lj/cut/coul/long, bond_style harmonic, "
          "angle_style harmonic, dihedral_style nharmonic and "
          + (f"improper_style {_imp}" if _imp in ("cvff", "harmonic") else "no impropers")
          + f". The charges are {plan['charge_model']}"
          + (" computed per fragment" if plan["route"] == "fragmented" else
             " from the stand-ins" if plan["route"] == "standin" else "")
          + (", with the leftover spread evenly on the user's request"
             if spread.is_file() else "")
          + ". DFT (CM5) charges come from the `dft-charges-v2` skill.")
        A("")
    else:
        A("## What went wrong")
        A("")
        A(f"`{detail}`" if detail else "See the logs below.")
        A("")
        A("The outputs above, if any, are **not** a usable force field. Do not "
          "hand-edit them and do not resubmit unchanged — read the log named in "
          "the failure and fix the cause.")
        A("")
        for label, path in [("job", logs / "job.log"),
                            ("identity check", logs / "identity.txt"),
                            ("finalize", logs / "finalize.log")]:
            t = report_tail(path)
            if t:
                A(f"### tail of {label} log")
                A("")
                A("```")
                A(t)
                A("```")
                A("")

    A("## Logs")
    A("")
    if logs.is_dir():
        for f in sorted(logs.iterdir()):
            if f.is_file():
                A(f"- `{f}` ({report_human(f.stat().st_size)})")
    A("")

    (outdir / "details").mkdir(exist_ok=True)
    (outdir / "details" / "REPORT.md").write_text("\n".join(L) + "\n")
    print(f"REPORT={outdir / 'details' / 'REPORT.md'}")
    return 0


# ============================================================================
# bench_whole_vs_fragmented.py: bench_whole_vs_fragmented.py — compare two LAMMPS data files
# ============================================================================

def bench_approx_equal(a, b, tol=1e-6):
    if a is None or b is None:
        return a == b
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        try:
            if abs(float(x) - float(y)) > tol:
                return False
        except (ValueError, TypeError):
            if x != y:
                return False
    return True

def bench_build_instance_coef_map(lmp, kind):
    """For each instance, return (canonical_atom_ids_tuple) → coef_tuple."""
    coeffs_key = {'bond': 'bond_coeffs', 'angle': 'angle_coeffs',
                  'dihedral': 'dihedral_coeffs', 'improper': 'improper_coeffs'}
    inst_key = {'bond': 'bonds', 'angle': 'angles',
                'dihedral': 'dihedrals', 'improper': 'impropers'}
    canon_fn = {'bond': stitch.canon_bond, 'angle': stitch.canon_angle,
                'dihedral': stitch.canon_dih, 'improper': stitch.canon_imp}
    out = {}
    for row in lmp[inst_key[kind]]:
        tid = row[0]
        atoms = row[1:]
        coef = lmp[coeffs_key[kind]].get(tid)
        out[canon_fn[kind](atoms)] = coef
    return out

def bench_build_atom_coef_map(lmp):
    """atom_id → (mass, pair_coef_tuple)."""
    out = {}
    for aid, a in lmp['atoms'].items():
        tid = a['type']
        mass = lmp['masses'].get(tid)
        pair = lmp['pair_coeffs'].get(tid)
        out[aid] = (mass, pair)
    return out

def bench_main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument('--whole', required=True)
    ap.add_argument('--fragmented', required=True)
    ap.add_argument('--tolerance', type=float, default=1e-6)
    ap.add_argument('--detailed', action='store_true')
    args = ap.parse_args()

    W = stitch.parse_lmp_full(args.whole)
    F = stitch.parse_lmp_full(args.fragmented)

    print(f"WHOLE: atoms={len(W['atoms'])} bonds={len(W['bonds'])} "
          f"angles={len(W['angles'])} dih={len(W['dihedrals'])} "
          f"imp={len(W['impropers'])}")
    print(f"FRAG : atoms={len(F['atoms'])} bonds={len(F['bonds'])} "
          f"angles={len(F['angles'])} dih={len(F['dihedrals'])} "
          f"imp={len(F['impropers'])}")

    # Counts first
    counts_ok = True
    for key in ['atoms', 'bonds', 'angles', 'dihedrals', 'impropers']:
        if len(W[key]) != len(F[key]):
            print(f"COUNT_MISMATCH: {key} whole={len(W[key])} frag={len(F[key])}")
            counts_ok = False

    # Atom-instance comparison
    wa = bench_build_atom_coef_map(W)
    fa = bench_build_atom_coef_map(F)
    atom_mismatch = 0
    for aid in wa:
        if aid not in fa:
            atom_mismatch += 1
            continue
        (wmass, wpair) = wa[aid]
        (fmass, fpair) = fa[aid]
        if not (bench_approx_equal((wmass,), (fmass,), args.tolerance) and
                bench_approx_equal(wpair, fpair, args.tolerance)):
            atom_mismatch += 1
            if args.detailed and atom_mismatch <= 3:
                print(f"  atom {aid}: whole=(m={wmass},p={wpair}) "
                      f"vs frag=(m={fmass},p={fpair})")
    print(f"ATOM_MISMATCH: {atom_mismatch}/{len(wa)}")

    # Bond/Angle/Dihedral/Improper instance comparison
    results = {'atoms': atom_mismatch}
    for kind in ['bond', 'angle', 'dihedral', 'improper']:
        w_inst = bench_build_instance_coef_map(W, kind)
        f_inst = bench_build_instance_coef_map(F, kind)
        mismatch = 0
        only_w = 0
        only_f = 0
        for k in w_inst:
            if k not in f_inst:
                only_w += 1
                continue
            if not bench_approx_equal(w_inst[k], f_inst[k], args.tolerance):
                mismatch += 1
                if args.detailed and mismatch <= 3:
                    print(f"  {kind} {k}: whole={w_inst[k]} frag={f_inst[k]}")
        for k in f_inst:
            if k not in w_inst:
                only_f += 1
        print(f"{kind.upper()}_MISMATCH: {mismatch}/{len(w_inst)}  "
              f"only_whole={only_w}  only_frag={only_f}")
        results[kind] = mismatch + only_w + only_f

    total = sum(results.values())
    print(f"TOTAL_INSTANCE_MISMATCHES={total}")
    sys.exit(0 if total == 0 and counts_ok else 1)


# ============================================================================
# charge: the charge total of one LigParGen output against its formal charge (each stand-in, each fragment)
# ============================================================================

def charge_main():
    if len(sys.argv) != 4:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    path, formal, label = sys.argv[1:4]
    try:
        q = int(formal)
    except ValueError:
        print(f"{label}: no formal charge to compare its charges with (given: '{formal}')")
        return 1
    try:
        total = sum(a.q for a in lammps_full.read(path).atoms)
    except (OSError, lammps_full.DataError, ValueError) as e:
        print(f"{label}: {path} does not read as a LAMMPS data file: {e}")
        return 1
    if abs(total - q) <= check_charges.MOL_TOL:
        print(f"{label}: LigParGen's charges add up to {total:+.4f} e, its formal charge {q} e")
        return 0
    print(f"{label}: LigParGen's charges add up to {total:+.4f} e, but its formal charge is {q} e")
    return 1


COMMANDS = {"verify": verify_main, "tidy": tidy_main, "report": report_main, "bench": bench_main,
            "charge": charge_main}


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(__doc__.strip(), file=sys.stderr)
        sys.exit(2)
    cmd = sys.argv.pop(1)
    sys.argv[0] = f"finish.py {cmd}"
    sys.exit(COMMANDS[cmd]())
