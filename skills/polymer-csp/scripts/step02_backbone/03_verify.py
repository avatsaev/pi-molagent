#!/usr/bin/env python3
"""
03_verify.py — regression + sanity gates for step 02.

Two modes:
  - pro_e_oeg: byte-equality vs a frozen 18-cell reference (only when that reference
    dir exists on this machine; otherwise falls through to the sanity check).
  - any other polymer: geometry sanity — PBC bond length within PBC_BOND ± 0.1 Å on
    ALL cells. NOTE: dihedral/π-stack/overlap are NOT checked here (left to LAMMPS
    minimize and the step04 crash gate); this is a light sanity pass, not a full
    validity gate, for a new polymer.

Writes:
  <workdir>/02_backbone/verification/{REPORT.md, STATUS.json}

Pure stdlib.
"""
import json
import math
import os
import subprocess
import sys

if len(sys.argv) < 2:
    print("Usage: 03_verify.py <workdir>", file=sys.stderr); sys.exit(1)
WORKDIR = os.path.realpath(sys.argv[1])
BB_DIR = os.path.join(WORKDIR, "02_backbone")
OUT_DIR = os.path.join(BB_DIR, "verification")
os.makedirs(OUT_DIR, exist_ok=True)

ROLES = json.load(open(os.path.join(BB_DIR, "backbone_roles.json")))
POLY = ROLES["polymer_name"]
K = ROLES["K"]
PI_STACK_Z = ROLES["constants"]["pi_stack_z"]
PBC_BOND = ROLES["constants"]["pbc_bond_length"]
PLANE_ATOMS = ROLES["ring_plane_atoms"]   # OLD atom IDs from monomer
DIHEDRAL_QS = [tuple(q) for q in ROLES["dihedral_quartets"]]

results = []


# ---------- regression mode (pro_e_oeg only) ----------
REF = "/xdisk/ssaiev/ssaiev1/ONR_2026/crystal/crystal_v2/backbone_get_test"
if POLY == "pro_e_oeg" and os.path.isdir(REF):
    pass_mol2 = fail_mol2 = 0
    pass_data = fail_data = 0
    fails = []
    for sub, ext in [("mol2", ".mol2"), ("data", ".data")]:
        ref_files = sorted(os.listdir(os.path.join(REF, sub)))
        for f in ref_files:
            if not f.endswith(ext): continue
            r = os.path.join(REF, sub, f)
            n = os.path.join(BB_DIR, sub, f)
            if not os.path.exists(n):
                fails.append(f"{sub}/{f}: MISSING");
                if ext == ".mol2": fail_mol2 += 1
                else: fail_data += 1
                continue
            rc = subprocess.run(["diff", "-q", r, n], capture_output=True).returncode
            if rc == 0:
                if ext == ".mol2": pass_mol2 += 1
                else: pass_data += 1
            else:
                if ext == ".mol2": fail_mol2 += 1
                else: fail_data += 1
                fails.append(f"{sub}/{f}: BYTE DIFF")
    results.append({
        "gate": "G_REGRESSION_pro_e_oeg",
        "pass": fail_mol2 == 0 and fail_data == 0,
        "mol2_pass": pass_mol2, "mol2_fail": fail_mol2,
        "data_pass": pass_data, "data_fail": fail_data,
        "first10_fails": fails[:10],
    })


# ---------- geometry sanity (all polymers) ----------
def parse_mol2_geom(path):
    atoms, bonds = {}, []
    section = None
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if s.startswith("@<TRIPOS>ATOM"): section = "atom"; continue
            if s.startswith("@<TRIPOS>BOND"): section = "bond"; continue
            if s.startswith("@<TRIPOS>"): section = None; continue
            if not s: continue
            if section == "atom":
                p = s.split()
                atoms[int(p[0])] = (float(p[2]), float(p[3]), float(p[4]), p[1])
            elif section == "bond":
                p = s.split()
                bonds.append((int(p[1]), int(p[2])))
    return atoms, bonds


def parse_box(path):
    box = {}
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if "xlo" in s and "xhi" in s:
                p = s.split(); box["x"] = (float(p[0]), float(p[1]))
            elif "ylo" in s and "yhi" in s:
                p = s.split(); box["y"] = (float(p[0]), float(p[1]))
            elif "zlo" in s and "zhi" in s:
                p = s.split(); box["z"] = (float(p[0]), float(p[1]))
                break
    return box


def vdist(a, b): return math.sqrt(sum((a[i]-b[i])**2 for i in range(3)))


def calc_dihedral(p1, p2, p3, p4):
    def vsub(a,b): return [a[i]-b[i] for i in range(3)]
    def cross(a,b): return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]
    def dot(a,b): return sum(a[i]*b[i] for i in range(3))
    b1=vsub(p2,p1); b2=vsub(p3,p2); b3=vsub(p4,p3)
    n1=cross(b1,b2); n2=cross(b2,b3)
    n=math.sqrt(dot(b2,b2)); b2u=[b2[i]/n for i in range(3)]
    m1=cross(n1,b2u)
    return math.degrees(math.atan2(dot(m1,n2), dot(n1,n2)))


# Sanity gate (ALL cells, monomer + dimer). Two checks:
#   (a) PBC bond ~1.55 Å per chain  — confirms the periodic repeat length is right.
#   (b) EVERY intramolecular bond within 0.9-3.0 Å (min-image) — catches mis-placed
#       atoms (e.g. junction caps left behind by a chain rotation) that check (a) alone
#       would miss. Upper bound 3.0 is lenient: only truly-broken bonds are flagged,
#       not moderate strain that LAMMPS minimize repairs.
mol2_dir = os.path.join(BB_DIR, "mol2")
data_dir = os.path.join(BB_DIR, "data")
sample_cells = sorted(os.listdir(mol2_dir))   # all cells

BOND_LO, BOND_HI = 0.9, 3.0

def _min_image_x(pp, pq, Lx):
    dx = pp[0] - pq[0]; dx -= Lx * round(dx / Lx)
    return math.sqrt(dx * dx + (pp[1] - pq[1]) ** 2 + (pp[2] - pq[2]) ** 2)

sanity_fails = []
for fname in sample_cells:
    name = fname[:-5]
    atoms, bonds = parse_mol2_geom(os.path.join(mol2_dir, fname))
    box = parse_box(os.path.join(data_dir, name + ".data"))
    Lx = box["x"][1] - box["x"][0]

    # (a) PBC bond length: must be 1.55 ± 0.1 Å for each chain. The PBC bond in mol2
    # is the LAST bond appended per chain (monomer: last bond; dimer: last 2 bonds).
    n_chains = 1 if name.startswith("M_") else 2
    for i in range(n_chains):
        p, q = bonds[-(n_chains - i)]
        d = _min_image_x(atoms[p][:3], atoms[q][:3], Lx)
        if abs(d - PBC_BOND) > 0.1:
            sanity_fails.append(f"{name} chain{i+1}: PBC bond = {d:.3f} (expected {PBC_BOND}±0.1)")

    # (b) every bond within 0.9-3.0 Å
    for (p, q) in bonds:
        db = _min_image_x(atoms[p][:3], atoms[q][:3], Lx)
        if db < BOND_LO or db > BOND_HI:
            sanity_fails.append(f"{name}: bond {p}-{q} = {db:.3f} A (outside {BOND_LO}-{BOND_HI})")

results.append({
    "gate": "G_SANITY_geometry",
    "pass": not sanity_fails,
    "n_cells_checked": len(sample_cells),
    "fails": sanity_fails[:10],
})


# ---------- aggregate ----------
overall = all(r["pass"] for r in results)
status = {
    "status": "PASS" if overall else "FAIL",
    "polymer": POLY,
    "K": K,
    "regression_run": POLY == "pro_e_oeg",
    "gates": results,
}
with open(os.path.join(OUT_DIR, "STATUS.json"), "w") as fh:
    json.dump(status, fh, indent=2)

md = [f"# Step 02 Verification — {POLY} (K={K})\n",
      f"**Overall:** {'PASS' if overall else 'FAIL'}\n"]
for r in results:
    md.append(f"- {'✓' if r['pass'] else '✗'} **{r['gate']}** — " +
              ", ".join(f"`{k}={v}`" for k, v in r.items()
                        if k not in ("gate", "pass")))
with open(os.path.join(OUT_DIR, "REPORT.md"), "w") as fh:
    fh.write("\n".join(md) + "\n")

print(json.dumps(status, indent=2))
if not overall: sys.exit(1)
