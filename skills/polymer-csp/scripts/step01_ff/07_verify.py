#!/usr/bin/env python3
"""
07_verify.py — gates G1-G6 on the final crystal polymer.data.

  G1: all expected output files exist (structure_analyze, dimer, opls_dimer,
      polymer_ff, crystal_aligned, final)
  G2: charge neutrality |Σq| <= 0.01 e
  G3: PBC bond length 1.55 +/- 0.05 Å
  G4: no atom overlaps (min image distance < 0.7 Å for non-bonded pairs)
  G5: LAMMPS single-point energy runs clean (no MISSING coeffs)
       → submits SLURM job, waits, parses log
  G6: SP energy components are finite (no NaN/Inf)

Inputs:
  <workdir>/01_ff_generation/{...}/STATUS.json
  <workdir>/01_ff_generation/final/polymer.data
  <workdir>/01_ff_generation/crystal_aligned/geom_meta.json

Outputs (<workdir>/01_ff_generation/verification/):
  REPORT.md
  sp.in, sp.slurm, sp.out, sp.log
  STATUS.json

Pure stdlib for G1-G4 + G6; G5 = SLURM submit and wait.
"""
import json
import math
import os
import re
import subprocess
import sys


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


def _slurm_defaults():
    """runner.slurm.* defaults for the CLI flags below."""
    s = (_molagent_config().get("runner") or {}).get("slurm") or {}
    return (s.get("default_partition") or "", s.get("account") or "", s.get("qos") or "")


def _module_block():
    """`module load` lines from cluster.extra_modules + binaries.lammps_module."""
    cfg = _molagent_config()
    cluster = cfg.get("cluster") or {}
    load = cluster.get("module_load_cmd") or "module load"
    lines = ["%s %s" % (load, m) for m in (cluster.get("extra_modules") or [])]
    mod = (cfg.get("binaries") or {}).get("lammps_module")
    if mod:
        lines.append("%s %s" % (load, mod))
    else:
        lines.append("# No binaries.lammps_module configured; relying on PATH.")
    return "\n".join(lines)
import time

if len(sys.argv) < 2:
    print("Usage: 07_verify.py <workdir>", file=sys.stderr); sys.exit(1)

WORKDIR = os.path.realpath(sys.argv[1])
SK_DIR = os.path.join(WORKDIR, "01_ff_generation")
OUT_DIR = os.path.join(SK_DIR, "verification")
os.makedirs(OUT_DIR, exist_ok=True)

results = []

# ------------------ G1: file existence ------------------
EXPECTED = [
    "structure_analyze/report.json",
    "dimer/dimer.mol2",
    "opls_dimer/final.lmp",
    "opls_dimer/final.FF.txt",
    "opls_dimer/STATUS.json",
    "polymer_ff/monomer_atom_assignments.json",
    "polymer_ff/polymer_charges.json",
    "polymer_ff/polymer_FF.txt",
    "polymer_ff/STATUS.json",
    "crystal_aligned/raw_geom.data",
    "crystal_aligned/atom_monomer_map.json",
    "crystal_aligned/geom_meta.json",
    "crystal_aligned/STATUS.json",
    "final/polymer.data",
    "final/type_index.json",
    "final/STATUS.json",
]
missing = [p for p in EXPECTED if not os.path.exists(os.path.join(SK_DIR, p))]
results.append({"gate": "G1_files_exist", "pass": not missing, "missing": missing})


# ------------------ G2: charge neutrality ------------------
def parse_data_atoms(path):
    """Yield (id, type, charge, x, y, z) from LAMMPS Atoms # full section."""
    section = None
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if not s: continue
            if s.startswith("Atoms"): section = "atoms"; continue
            if s in ("Bonds", "Velocities", "Angles", "Dihedrals", "Impropers",
                     "Pair Coeffs", "Bond Coeffs", "Angle Coeffs",
                     "Dihedral Coeffs", "Improper Coeffs", "Masses"):
                section = None; continue
            if section == "atoms":
                p = s.split("#")[0].split()
                yield (int(p[0]), int(p[2]), float(p[3]),
                       float(p[4]), float(p[5]), float(p[6]))


def parse_data_box(path):
    box = {}
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if "xlo xhi" in s: box["xlo"], box["xhi"] = float(s.split()[0]), float(s.split()[1])
            elif "ylo yhi" in s: box["ylo"], box["yhi"] = float(s.split()[0]), float(s.split()[1])
            elif "zlo zhi" in s: box["zlo"], box["zhi"] = float(s.split()[0]), float(s.split()[1])
            elif s.startswith("Masses"): break
    return box


def parse_data_bonds(path):
    section = None
    bonds = []
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if not s: continue
            if s == "Bonds": section = "bonds"; continue
            if s in ("Angles", "Dihedrals", "Impropers"): section = None; continue
            if section == "bonds":
                p = s.split()
                bonds.append((int(p[2]), int(p[3])))
    return bonds


DATA = os.path.join(SK_DIR, "final", "polymer.data")
atoms_full = list(parse_data_atoms(DATA))
total_q = sum(a[2] for a in atoms_full)
results.append({
    "gate": "G2_charge_neutrality",
    "pass": abs(total_q) <= 0.01,
    "total_charge": round(total_q, 6),
    "tol": 0.01,
})


# ------------------ G3: PBC bond length ------------------
meta = json.load(open(os.path.join(SK_DIR, "crystal_aligned", "geom_meta.json")))
pbc_actual = meta["PBC_bond_length_actual"]
results.append({
    "gate": "G3_PBC_bond_length",
    "pass": abs(pbc_actual - 1.55) <= 0.05,
    "PBC_actual": pbc_actual,
    "PBC_target": 1.55,
})


# ------------------ G4: no overlaps (min image) ------------------
box = parse_data_box(DATA)
Lx, Ly, Lz = box["xhi"] - box["xlo"], box["yhi"] - box["ylo"], box["zhi"] - box["zlo"]
bonds = set()
for a, b in parse_data_bonds(DATA):
    bonds.add((a, b)); bonds.add((b, a))

OVERLAP_TOL = 0.7
overlaps = []
coords = {a[0]: (a[3], a[4], a[5]) for a in atoms_full}
ids = sorted(coords.keys())
for i in range(len(ids)):
    for j in range(i + 1, len(ids)):
        a, b = ids[i], ids[j]
        if (a, b) in bonds: continue
        dx = coords[a][0] - coords[b][0]; dx -= Lx * round(dx / Lx)
        dy = coords[a][1] - coords[b][1]; dy -= Ly * round(dy / Ly)
        dz = coords[a][2] - coords[b][2]; dz -= Lz * round(dz / Lz)
        d = math.sqrt(dx*dx + dy*dy + dz*dz)
        if d < OVERLAP_TOL:
            overlaps.append([a, b, round(d, 3)])
results.append({
    "gate": "G4_no_overlaps",
    "pass": not overlaps,
    "n_overlaps": len(overlaps),
    "overlaps_first5": overlaps[:5],
})


# ------------------ G5: LAMMPS single-point ------------------
SP_IN = os.path.join(OUT_DIR, "sp.in")
SP_SLURM = os.path.join(OUT_DIR, "sp.slurm")
SP_OUT = os.path.join(OUT_DIR, "sp.out")
SP_LOG = os.path.join(OUT_DIR, "sp.log")

with open(SP_IN, "w") as fh:
    fh.write(f"""# Single-point energy on polymer.data
units           real
atom_style      full
dimension       3
newton          on
boundary        p p p

pair_style      lj/cut/coul/cut 10.0
bond_style      harmonic
angle_style     harmonic
dihedral_style  nharmonic
improper_style  harmonic
special_bonds   lj/coul 0.0 0.0 0.5

read_data       {DATA}

thermo_style    custom step pe ke ebond eangle edihed eimp evdwl ecoul
thermo          1

variable        myPE   equal pe
variable        myBond equal ebond
variable        myAng  equal eangle
variable        myDih  equal edihed
variable        myImp  equal eimp
variable        myVdwl equal evdwl
variable        myCoul equal ecoul

run             0 post no
print "SP_DONE PE=${{myPE}} BOND=${{myBond}} ANG=${{myAng}} DIH=${{myDih}} IMP=${{myImp}} VDWL=${{myVdwl}} COUL=${{myCoul}}"
""")

_p, _a, _q = _slurm_defaults()
if not _p:
    sys.exit("ERROR: no SLURM partition. Set runner.slurm.default_partition in "
             "molagent.json, then run /molagent:doctor.")
_alloc = "#SBATCH --partition=%s" % _p
if _a:
    _alloc += "\n#SBATCH --account=%s" % _a
if _q:
    _alloc += "\n#SBATCH --qos=%s" % _q
_mods = _module_block()

with open(SP_SLURM, "w") as fh:
    fh.write(f"""#!/bin/bash
#SBATCH --job-name=cryst_sp
#SBATCH --output={SP_OUT}
#SBATCH --error={SP_OUT}
#SBATCH --time=00:05:00
#SBATCH --nodes=1
#SBATCH --ntasks=4
{_alloc}

{_mods}
cd {OUT_DIR}
mpirun -np 4 lmp_mpi -in {SP_IN} -log {SP_LOG}
""")

print("[G5] submitting LAMMPS SP...")
sub = subprocess.run(["sbatch", "--parsable", SP_SLURM],
                     capture_output=True, text=True, check=True)
job_id = sub.stdout.strip().split(";")[0]
print(f"  job id = {job_id}")

# Wait
start = time.time()
while True:
    st = subprocess.run(
        ["sacct", "-j", job_id, "--format=State", "--noheader", "--parsable2"],
        capture_output=True, text=True
    )
    state = st.stdout.splitlines()[0].strip() if st.stdout else ""
    if state == "COMPLETED": break
    if state in ("FAILED", "TIMEOUT", "CANCELLED", "OUT_OF_MEMORY", "NODE_FAIL"):
        results.append({"gate": "G5_lammps_sp", "pass": False, "state": state, "job_id": job_id})
        break
    if time.time() - start > 600:
        results.append({"gate": "G5_lammps_sp", "pass": False, "state": "TIMEOUT_300s", "job_id": job_id})
        break
    time.sleep(10)

# Parse log if it exists
g5 = next((r for r in results if r["gate"] == "G5_lammps_sp"), None)
sp_pe = sp_bond = sp_ang = sp_dih = sp_imp = sp_vdwl = sp_coul = None
sp_done = False
missing_coeff = False
if os.path.exists(SP_LOG):
    txt = open(SP_LOG).read()
    if "SP_DONE" in txt:
        sp_done = True
        m = re.search(r"SP_DONE PE=([-\d.eE+]+) BOND=([-\d.eE+]+) ANG=([-\d.eE+]+) "
                      r"DIH=([-\d.eE+]+) IMP=([-\d.eE+]+) VDWL=([-\d.eE+]+) COUL=([-\d.eE+]+)", txt)
        if m:
            sp_pe, sp_bond, sp_ang, sp_dih, sp_imp, sp_vdwl, sp_coul = [float(x) for x in m.groups()]
    if re.search(r"missing|MISSING|No (bond|angle|dihedral|improper) coefficients", txt):
        missing_coeff = True

if g5 is None:
    results.append({
        "gate": "G5_lammps_sp",
        "pass": sp_done and not missing_coeff,
        "job_id": job_id,
        "SP_DONE": sp_done,
        "missing_coeff_reported": missing_coeff,
    })

# ------------------ G6: energies finite ------------------
def is_finite(x): return x is not None and not (math.isnan(x) or math.isinf(x))
energies = {"PE": sp_pe, "BOND": sp_bond, "ANG": sp_ang, "DIH": sp_dih,
            "IMP": sp_imp, "VDWL": sp_vdwl, "COUL": sp_coul}
all_finite = all(is_finite(v) for v in energies.values())
results.append({
    "gate": "G6_energies_finite",
    "pass": all_finite,
    "energies": {k: round(v, 4) if v is not None else None for k, v in energies.items()},
})


# ------------------ Aggregate ------------------
overall_pass = all(r["pass"] for r in results)
status = {
    "status": "PASS" if overall_pass else "FAIL",
    "gates": results,
    "polymer_data": DATA,
}
with open(os.path.join(OUT_DIR, "STATUS.json"), "w") as fh:
    json.dump(status, fh, indent=2)

# Markdown report
md = ["# Verification Report\n"]
md.append(f"**Overall**: {'PASS' if overall_pass else 'FAIL'}\n")
for r in results:
    tick = "✓" if r["pass"] else "✗"
    md.append(f"- {tick} **{r['gate']}** — " +
              ", ".join(f"`{k}={v}`" for k, v in r.items()
                        if k not in ("gate", "pass")))
md.append("")
with open(os.path.join(OUT_DIR, "REPORT.md"), "w") as fh:
    fh.write("\n".join(md))

print(json.dumps(status, indent=2))
if not overall_pass:
    sys.exit(1)
