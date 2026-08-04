"""lammps_runner.py — LAMMPS scan input + SLURM submit generation.

Generates the verif1/mixed-style clean protocol (T=20 K Langevin, K=500 restraint,
30 000 + 20 000 steps + minimisation, no fluctuations).
"""
import os
import re
import shutil
from pathlib import Path
from string import Template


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
boundary         p p p
pair_style       lj/cut/coul/long 12.5
pair_modify      mix geometric tail yes
kspace_style     pppm 1.0e-4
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
i=1
for a1 in $$(seq -180 10 180); do
    mpirun -np 1 $$LMP -in opls.in -log $$i.out -var angle1 $$a1
    ((i=i+1))
done

# Extract per-step (angle, PE) into new.txt
echo "" > new.txt
for i in {1..37}; do
    awk '/final_result/ {getline; print $$2, $$3}' $$i.out >> new.txt
done
# Close the [0,360] loop in new.txt: ensure both endpoints exist so downstream
# code never needs wrap logic. The scan uses seq -180 10 180 → -180 and +180
# are both present (identical physically). The "360" alias of "0" can be added
# explicitly as a sentinel row at the end.
awk 'NF==2 && ($$1+0)==0 {print "360", $$2; exit}' new.txt >> new.txt
echo "DONE"
"""


def write_scan_inputs(out_dir, data_filename, scan_atoms,
                       T_init=20.0, K_max=500.0,
                       box_size=None, name="scan",
                       other_restraints=None,
                       keep_other_restraints_at_T0=True):
    """Write opls.in + submit.slurm for a 37-step torsion scan in out_dir.

    Parameters
    ----------
    out_dir : path; will be created if missing.
    data_filename : str; basename of the .data file (must be present in out_dir).
    scan_atoms : 4-tuple of atom IDs to restrain.
    T_init : initial velocity / Langevin start temperature (K). verification holds at 0 K.
    K_max  : maximum restraint K (fit ramps 0→K_max, verification holds at K_max).
    box_size : optional float (Å). If given, the data file in out_dir is rewritten
        with its box section set to a cubic [-box/2, box/2] in x, y, z.
    name : SLURM job name suffix.
    keep_other_restraints_at_T0 : if True, the OTHER-key-dihedral restraints
        applied during fit (Langevin heat) are kept live through verification
        (T=0 hold) and minimize. Default False = restraints removed at start
        of verification (original behavior).
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    a1, a2, a3, a4 = scan_atoms
    if box_size is not None:
        _rewrite_box_size(out_dir / data_filename, box_size)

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
        a1=a1, a2=a2, a3=a3, a4=a4,
        T_init=T_init, K_max=K_max,
        OTHER_RESTRAINTS_PHASE1=other_block,
        UNFIX_OTHER_RESTRAINTS=unfix_block,
    )
    (out_dir / "opls.in").write_text(opls_in)
    validate_opls_in(out_dir / "opls.in")

    slurm = Template(SLURM_TEMPLATE).substitute(
        name=name,
        slurm_partition_block=_slurm_partition_block(),
        module_block=_module_block(),
        lammps_fallback=_lammps_fallback(),
    )
    (out_dir / "submit.slurm").write_text(slurm)


def _molagent_config():
    """Effective molagent config, or {} when unavailable."""
    import json, os as _os
    path = _os.environ.get("MOLAGENT_EFFECTIVE_CONFIG")
    if not path or not _os.path.isfile(path):
        return {}
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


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
    import os as _os
    slurm = (_molagent_config().get("runner") or {}).get("slurm") or {}
    default_partition = slurm.get("default_partition") or ""
    account = slurm.get("account") or ""
    qos = slurm.get("qos") or ""

    override = (_os.environ.get("LAMMPS_PIPELINE_PARTITION") or "").strip()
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
    cfg = _molagent_config()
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
    return ((_molagent_config().get("binaries") or {}).get("lammps_fallback") or "")


def _rewrite_box_size(data_path, box_size):
    """In-place rewrite of the box-dimension lines in a LAMMPS data file:
        '<lo> <hi> xlo xhi'  '<lo> <hi> ylo yhi'  '<lo> <hi> zlo zhi'
    All three faces become [-box/2, +box/2].
    """
    box_path = Path(data_path)
    text = box_path.read_text().splitlines(keepends=True)
    half = box_size / 2.0
    out = []
    for line in text:
        s = line.strip()
        if "xlo xhi" in s:
            out.append(f"{-half:.6f} {half:.6f} xlo xhi\n")
        elif "ylo yhi" in s:
            out.append(f"{-half:.6f} {half:.6f} ylo yhi\n")
        elif "zlo zhi" in s:
            out.append(f"{-half:.6f} {half:.6f} zlo zhi\n")
        else:
            out.append(line)
    box_path.write_text("".join(out))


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
