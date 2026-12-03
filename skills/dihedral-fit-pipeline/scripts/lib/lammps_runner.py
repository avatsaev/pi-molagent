"""lammps_runner.py — LAMMPS scan inputs and the SLURM jobs of every stage.

Generates the verif1/mixed-style clean protocol (T=20 K Langevin, K=500 restraint,
30 000 + 20 000 steps + minimisation, no fluctuations). Settings come from molagent.json
through lib/molagent_config.py; jobs go out through lib/molagent_runner.py.
"""
import csv
import json
import math
import os
import re
import subprocess
import time
from pathlib import Path
from string import Template

from data_file import enclose_box, improper_style_of, parse_atoms  # also puts the package lib/ on the path
from dihedral_geom import compute_dihedral  # noqa: E402
import molagent_config  # noqa: E402
import molagent_runner  # noqa: E402


# Single molecule in vacuum, like the gas-phase DFT scan: non-periodic
# shrink-wrapped box and plain Coulomb over every atom pair. The LJ cutoff is
# the production value. The molecule's largest atom-atom distance must be
# below COUL_CUTOFF_A; write_scan_inputs() checks it.
LJ_CUTOFF_A = 12.5
COUL_CUTOFF_A = 30.0


# LAMMPS-side variables that legitimately appear as ${name} in the rendered
# opls.in (escaped via $${name} in the Python template). Anything else
# matching ${IDENTIFIER} after substitution is an unsubstituted Python token.
_LAMMPS_VARS_ALLOWED = {"angle1", "angle2", "poten"}


def validate_opls_in(path):
    """Sanity-check a rendered opls.in. Raises ValueError on:
      1. An unsubstituted Python ${TOKEN} that is not in _LAMMPS_VARS_ALLOWED.
      2. A `fix` line with fewer than 4 tokens.
      3. An `unfix` line with anything other than exactly 2 tokens.
    These three classes catch the failure modes seen so far (template
    substitution leaks into comments, mid-line truncation).
    """
    text = Path(path).read_text()
    issues = []
    for m in re.finditer(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", text):
        name = m.group(1)
        if name not in _LAMMPS_VARS_ALLOWED:
            issues.append(f"unsubstituted template token: ${{{name}}}")
    for ln, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        toks = s.split()
        if toks[0] == "unfix" and len(toks) != 2:
            issues.append(f"line {ln}: malformed unfix ({len(toks)} tokens): {s!r}")
        if toks[0] == "fix" and len(toks) < 4:
            issues.append(f"line {ln}: malformed fix ({len(toks)} tokens): {s!r}")
    if issues:
        raise ValueError(
            f"opls.in render failed validation at {path}:\n  - "
            + "\n  - ".join(issues)
        )


# ── canonical clean-scan opls.in template ───────────────────────────────
# Heat-then-minimize protocol:
#   step 1: velocity init at T_init; Langevin T_init→0; restrain K ramps 0→K_max
#   step 2: Langevin 0→0; restrain held at K_max
#   minimize, unfix restraint, print PE
OPLS_IN_TEMPLATE = """\
units            real
atom_style       full
dimension        3
newton           on
boundary         s s s
pair_style       lj/cut/coul/cut ${lj_cutoff} ${coul_cutoff}
pair_modify      mix geometric
bond_style       harmonic
angle_style      harmonic
improper_style   harmonic
dihedral_style   nharmonic
special_bonds    lj/coul 0.0 0.0 0.5

read_data        ${data_filename}

dielectric       1.0
neighbor         2.0 bin
neigh_modify     delay 0 every 1 check yes
timestep         1.0
run_style        verlet

variable angle2 equal "v_angle1+180"

variable poten equal pe
thermo_style custom step temp press etotal pe ke evdwl ecoul ebond eangle edihed eimp
thermo 5000

timestep 1
min_style cg

# Step 1: heat to T_init then Langevin T_init→0; SCANNED restraint ramps 0 → K_max
# Other key dihedrals are restrained at their starting (DFT) values to prevent
# thermal-motion drift to different local minima.
velocity all create ${T_init} 1231231 mom yes rot yes dist gaussian
fix NVE all nve
fix TFIX all langevin ${T_init} 0.0 100 24601
fix REST01 all restrain dihedral ${a1} ${a2} ${a3} ${a4} 0.0 ${K_max}  $${angle2}
${OTHER_RESTRAINTS_PHASE1}
run 30000

# Step 2: cool 0->0; SCANNED restraint held at K_max.
# Variant A: OTHER restraints REMOVED here (unfix lines below).
# Variant B: OTHER restraints HELD throughout T=0 hold + minimize (no unfix).
${UNFIX_OTHER_RESTRAINTS}
fix NVE all nve
fix TFIX all langevin 0.0 0.0 100 24601
fix REST01 all restrain dihedral ${a1} ${a2} ${a3} ${a4} ${K_max} ${K_max} $${angle2}
run 20000

minimize 1.0e-9 1.0e-9 100000 100000

# Dump dihedrals for sanity-check (drift sanity check).
compute D1 all property/local dtype datom1 datom2 datom3 datom4
compute D2 all dihedral/local phi
dump TMP all local 1 tmp.dump index c_D1[*] c_D2
dump_modify TMP append yes

unfix REST01
run 0
print "final_result $${angle1} $${poten}"
"""


SLURM_TEMPLATE = """\
#!/bin/bash
#SBATCH --job-name=dihfit_${name}
#SBATCH --output=slurm-%j.out
${slurm_partition_block}
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=1
#SBATCH --mem=4gb
#SBATCH --time=02:00:00

# LAMMPS module(s) from the config (cluster.extra_modules + binaries.lammps_module).
${module_block}
# Then pick whichever binary is available: lmp_mpi -> lmp -> configured fallback
# (binaries.lammps_fallback).
if command -v lmp_mpi >/dev/null 2>&1; then
    LMP=lmp_mpi
elif command -v lmp >/dev/null 2>&1; then
    LMP=lmp
elif [ -x "${lammps_fallback}" ]; then
    LMP="${lammps_fallback}"
else
    echo "ERROR: no LAMMPS binary. Set binaries.lammps_module or" >&2
    echo "       binaries.lammps_fallback in molagent.json." >&2
    exit 2
fi

cd $$SLURM_SUBMIT_DIR
# One LAMMPS run per DFT scan point, in DFT scan order: $$i.out is DFT step i-1.
i=1
for a1 in ${angle_list}; do
    mpirun -np 1 $$LMP -in opls.in -log $$i.out -var angle1 $$a1
    ((i=i+1))
done

# Extract per-step (angle, PE) into new.txt
: > new.txt
for i in $$(seq 1 ${n_angles}); do
    awk '/final_result/ {getline; print $$2, $$3}' $$i.out >> new.txt
done
echo "DONE"
"""


def scan_angles(run_root, scan_name):
    """Angles of one DFT scan in scan-step order, folded to [0, 360).

    LAMMPS replays exactly these angles. Read from the stage-00 copy of the
    scan CSV (actual_phi_deg, same convention as LAMMPS).
    """
    scans_dir = Path(run_root) / "00_inputs" / "dft_scans"
    path = scans_dir / f"{scan_name}_pes.csv"
    if not path.exists():
        path = scans_dir / f"{scan_name}.csv"
    rows = []
    with open(path) as f:
        for i, r in enumerate(csv.DictReader(f)):
            step = int(r["step"]) if r.get("step") else i
            a = float(r.get("actual_phi_deg") or r.get("constraint_angle_deg")
                      or r.get("angle_deg"))
            rows.append((step, a % 360.0))
    return [a for _, a in sorted(rows)]


def angle_key(angle_deg):
    """Key shared by a LAMMPS point and the DFT point it replays."""
    return round(angle_deg % 360.0, 3)


def restrained_dihedrals(run_root, key_quads):
    """Non-scanned dihedrals held at their DFT starting angle in every LAMMPS
    scan: the ring-free backbone dihedrals found by structure-analyze plus the
    MANIFEST.json `hold_dihedrals` given to stage 00."""
    run_root = Path(run_root)
    topology = json.loads((run_root / "00_inputs" / "topology.json").read_text())
    manifest = json.loads((run_root / "MANIFEST.json").read_text())
    quads = [tuple(q) for q in topology["structure"].get(
        "heavy_atom_backbone_dihedrals", key_quads)]
    for q in manifest.get("hold_dihedrals", []):
        if tuple(q) not in quads and tuple(q)[::-1] not in quads:
            quads.append(tuple(q))
    return quads


def other_restraint_targets(data_path, scanned_quad, quads):
    """[(quad, its dihedral angle in data_path)] of every quad that is not the scanned one: the angles the
    non-scanned dihedrals are held at."""
    atoms = parse_atoms(data_path)
    out = []
    for q in quads:
        if tuple(q) == tuple(scanned_quad) or tuple(q) == tuple(reversed(scanned_quad)):
            continue
        try:
            out.append((tuple(q), compute_dihedral(*[atoms[a][2:] for a in q])))
        except KeyError:
            continue
    return out


def check_coulomb_cutoff(data_path):
    """Stop unless every atom pair of the molecule is within COUL_CUTOFF_A."""
    xyz = [a[2:] for a in parse_atoms(data_path).values()]
    span = max(math.dist(p, q) for i, p in enumerate(xyz) for q in xyz[i + 1:])
    if span >= COUL_CUTOFF_A:
        raise SystemExit(
            f"ERROR: largest atom-atom distance {span:.1f} A in {data_path} is not "
            f"below the {COUL_CUTOFF_A:.1f} A Coulomb cutoff; ask the user which "
            f"cutoff to use.")
    return span


def write_scan_inputs(out_dir, data_filename, scan_atoms, angles,
                       T_init=20.0, K_max=500.0, name="scan",
                       other_restraints=None,
                       keep_other_restraints_at_T0=True):
    """Write opls.in + submit.slurm for a torsion scan over `angles` in out_dir.

    Parameters
    ----------
    out_dir : path; will be created if missing.
    data_filename : str; basename of the .data file (must be present in out_dir).
    scan_atoms : 4-tuple of atom IDs to restrain.
    angles : target angles (deg) of the scanned dihedral, one LAMMPS run each;
        normally scan_angles() of the DFT scan being replayed.
    T_init : initial velocity / Langevin start temperature (K). verification holds at 0 K.
    K_max  : maximum restraint K (fit ramps 0→K_max, verification holds at K_max).
    name : SLURM job name suffix.
    keep_other_restraints_at_T0 : if True, the OTHER-key-dihedral restraints
        applied during fit (Langevin heat) are kept live through verification
        (T=0 hold) and minimize. Default False = restraints removed at start
        of verification (original behavior).
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    a1, a2, a3, a4 = scan_atoms
    enclose_box(out_dir / data_filename)
    check_coulomb_cutoff(out_dir / data_filename)

    # Build OTHER restraints. NOTE: LAMMPS `fix restrain dihedral` uses
    # E = K*[1 + cos(n*phi - d)], minimum at phi = d + 180. So to restrain
    # phi → target_deg, write d = target_deg + 180 (mod 360).
    # fit: ramp OTHER restraints 0 → K_max (avoids step-0 torque blow-up
    # that crashes high-K_max runs). verification (variant B): re-fix at K_max held.
    other_fit, verification_held, unfix_only = [], [], []
    for i, (quad, target_deg) in enumerate(other_restraints or [], start=1):
        b1, b2, b3, b4 = quad
        rid = f"REST_OTHER{i:02d}"
        d_lammps = ((target_deg + 180.0 + 180.0) % 360.0) - 180.0
        other_fit.append(
            f"fix {rid} all restrain dihedral {b1} {b2} {b3} {b4} "
            f"0.0 {K_max} {d_lammps:.4f}"
        )
        verification_held.append(f"unfix {rid}")
        verification_held.append(
            f"fix {rid} all restrain dihedral {b1} {b2} {b3} {b4} "
            f"{K_max} {K_max} {d_lammps:.4f}"
        )
        unfix_only.append(f"unfix {rid}")
    other_block = "\n".join(other_fit) if other_fit else "# (no other-key-dihedral restraints)"
    if keep_other_restraints_at_T0:
        unfix_block = "\n".join(verification_held) if verification_held else "# (variant B: no OTHER restraints to re-fix)"
    else:
        unfix_block = "\n".join(unfix_only) if unfix_only else "# (no other restraints to unfix)"

    opls_in = Template(OPLS_IN_TEMPLATE).safe_substitute(
        data_filename=data_filename,
        lj_cutoff=LJ_CUTOFF_A, coul_cutoff=COUL_CUTOFF_A,
        a1=a1, a2=a2, a3=a3, a4=a4,
        T_init=T_init, K_max=K_max,
        OTHER_RESTRAINTS_PHASE1=other_block,
        UNFIX_OTHER_RESTRAINTS=unfix_block,
    )
    # the improper_style the data file names after "Improper Coeffs", else harmonic
    style = improper_style_of(out_dir / data_filename)
    if style:
        opls_in = opls_in.replace("\nimproper_style   harmonic\n", f"\nimproper_style   {style}\n")
    (out_dir / "opls.in").write_text(opls_in)
    validate_opls_in(out_dir / "opls.in")

    slurm = Template(SLURM_TEMPLATE).substitute(
        name=name,
        angle_list=" ".join(repr(float(a)) for a in angles),
        n_angles=len(angles),
        slurm_partition_block=_slurm_partition_block(),
        module_block=_module_block(),
        lammps_fallback=_lammps_fallback(),
    )
    (out_dir / "submit.slurm").write_text(slurm)


def _slurm_partition_block():
    """Return SLURM partition/qos/account directives, from molagent.json.

    Values come from runner.slurm.* (default_partition / qos / account); a
    directive is emitted only when its value is non-empty, so a site without
    accounting gets a partition line alone.

    LAMMPS_PIPELINE_PARTITION still selects WHICH partition is used:
      - unset            -> runner.slurm.default_partition (+ qos + account)
      - any other value  -> that partition name, taken literally, with the
                            configured account but no qos (a non-default
                            partition rarely accepts the default qos)
    """
    slurm = (molagent_config.config().get("runner") or {}).get("slurm") or {}
    default_partition = slurm.get("default_partition") or ""
    account = slurm.get("account") or ""
    qos = slurm.get("qos") or ""

    override = (os.environ.get("LAMMPS_PIPELINE_PARTITION") or "").strip()
    if override:
        partition, qos = override, ""
    else:
        partition = default_partition

    if not partition:
        raise SystemExit(
            "ERROR: no SLURM partition for the LAMMPS stage. Set "
            "runner.slurm.default_partition in molagent.json (then run "
            "/molagent:doctor), or export LAMMPS_PIPELINE_PARTITION=<name>.")

    lines = ["#SBATCH --partition=%s" % partition]
    if account:
        lines.append("#SBATCH --account=%s" % account)
    if qos:
        lines.append("#SBATCH --qos=%s" % qos)
    return "\n".join(lines)


def _module_block():
    """`module load` lines for the LAMMPS job, from the config.

    cluster.extra_modules first, then binaries.lammps_module. Emits nothing when
    no module is configured, in which case the job relies on lammps being on
    PATH (the template still falls back through lmp_mpi -> lmp).
    """
    cfg = molagent_config.config()
    cluster = cfg.get("cluster") or {}
    binaries = cfg.get("binaries") or {}
    load = cluster.get("module_load_cmd") or "module load"
    lines = ["%s %s 2>/dev/null || true" % (load, m)
             for m in (cluster.get("extra_modules") or [])]
    mod = binaries.get("lammps_module")
    if mod:
        lines.append("%s %s 2>/dev/null || true" % (load, mod))
    else:
        lines.append("# No binaries.lammps_module configured; relying on PATH. "
                     "Run `module avail lammps` and set it in molagent.json.")
    return "\n".join(lines)


def _lammps_fallback():
    """Absolute fallback binary from binaries.lammps_fallback, else empty."""
    return ((molagent_config.config().get("binaries") or {}).get("lammps_fallback") or "")


def parse_new_txt(path):
    """Read new.txt produced by the scan post-processing.
    Returns sorted list of (angle_deg, PE_kcal_per_mol).
    """
    out = []
    with open(path) as f:
        for line in f:
            s = line.strip()
            if not s: continue
            parts = s.split()
            try:
                a = float(parts[0]) % 360.0
                e = float(parts[1])
                out.append((a, e))
            except (ValueError, IndexError):
                continue
    return sorted(out)


def submit_dirs(specs, script="submit.slurm"):
    """Submit <dir>/<script> of every spec from its own directory; the specs that went out,
    each with its "job_id". A rejected job prints `[submit ERROR] <dir>: <sbatch stderr>`."""
    molagent_runner.preflight(molagent_config.slurm_defaults().get("account"))
    out = []
    for s in specs:
        try:
            jid = molagent_runner.submit_slurm(Path(s["dir"]) / script, cwd=s["dir"])
        except subprocess.CalledProcessError as e:
            print(f"[submit ERROR] {s['dir']}: {(e.stderr or '').strip()}")
            continue
        out.append({**s, "job_id": jid})
    return out


def wait_jobs(job_ids, poll, tag="wait"):
    """Return once none of job_ids is in the user's squeue."""
    pending = set(job_ids)
    while pending:
        out = subprocess.run(["squeue", "-h", "-o", "%i", "-u", subprocess.getoutput("whoami")],
                             capture_output=True, text=True)
        pending &= set(out.stdout.split())
        if pending:
            print(f"[{tag}] {len(pending)} jobs still queued/running...")
            time.sleep(poll)
