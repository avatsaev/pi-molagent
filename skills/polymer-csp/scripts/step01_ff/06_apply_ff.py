#!/usr/bin/env python3
"""
06_apply_ff.py — apply polymer FF to aligned raw geometry, produce final.data.

Inputs:
  <workdir>/01_ff_generation/crystal_aligned/{raw_geom.data, atom_monomer_map.json}
  <workdir>/01_ff_generation/polymer_ff/{polymer_FF.txt, monomer_atom_assignments.json,
                                         polymer_charges.json}
  <workdir>/01_ff_generation/opls_dimer/final.FF.txt   (full FF reference, fallback)

Outputs (<workdir>/01_ff_generation/final/):
  polymer.data       — LAMMPS data file ready for production
  type_index.json    — compressed type names → type ids
  STATUS.json

Pure stdlib, login-node safe.
"""
import json
import os
import sys
from collections import OrderedDict
from itertools import permutations

if len(sys.argv) < 2:
    print("Usage: 06_apply_ff.py <workdir>", file=sys.stderr); sys.exit(1)

WORKDIR = os.path.realpath(sys.argv[1])
OUT_DIR = os.path.join(WORKDIR, "01_ff_generation", "final")
os.makedirs(OUT_DIR, exist_ok=True)

CA = os.path.join(WORKDIR, "01_ff_generation", "crystal_aligned")
PF = os.path.join(WORKDIR, "01_ff_generation", "polymer_ff")
OD = os.path.join(WORKDIR, "01_ff_generation", "opls_dimer")

raw_data = os.path.join(CA, "raw_geom.data")
atom_map = json.load(open(os.path.join(CA, "atom_monomer_map.json")))  # new_id → old_id
assignments = json.load(open(os.path.join(PF, "monomer_atom_assignments.json")))
charges = json.load(open(os.path.join(PF, "polymer_charges.json")))
FF_PATH = os.path.join(PF, "polymer_FF.txt")
FF_FALLBACK = os.path.join(OD, "final.FF.txt")


def parse_ff(path):
    """Return dict: pair[name]→str, bond[(a,b)]→str, etc."""
    out = {"pair": {}, "bond": {}, "angle": {}, "dihedral": {}, "improper": {}, "mass": {}}
    section = None
    with open(path) as fh:
        for raw in fh:
            line = raw.rstrip("\n"); s = line.strip()
            if not s: continue
            if s.startswith("# Pair Coeffs"):     section = "pair"; continue
            if s.startswith("# Bond Coeffs"):     section = "bond"; continue
            if s.startswith("# Angle Coeffs"):    section = "angle"; continue
            if s.startswith("# Dihedral Coeffs"): section = "dihedral"; continue
            if s.startswith("# Improper Coeffs"): section = "improper"; continue
            if s.startswith("# Masses"):          section = "mass"; continue
            if s.startswith("###") or s.startswith("#"): continue
            if "#" not in line: continue
            coef, comment = line.split("#", 1)
            coef = coef.strip()
            tag = comment.strip().split()[0]
            tokens = tag.split("-")
            if section == "pair":               out["pair"][tokens[0]] = coef
            elif section == "bond" and len(tokens) == 2:     out["bond"][tuple(tokens)] = coef
            elif section == "angle" and len(tokens) == 3:    out["angle"][tuple(tokens)] = coef
            elif section == "dihedral" and len(tokens) == 4: out["dihedral"][tuple(tokens)] = coef
            elif section == "improper" and len(tokens) == 4: out["improper"][tuple(tokens)] = coef
            elif section == "mass":             out["mass"][tokens[0]] = coef
    return out


ff = parse_ff(FF_PATH)
ff_full = parse_ff(FF_FALLBACK)
for k, v in ff_full["mass"].items(): ff["mass"].setdefault(k, v)

# Masses fix: forcefield-opls's FF.txt export (finalize.py export-ff) drops Masses when extracting
# FF text. Read real element masses directly from opls_dimer/final.lmp instead of
# falling back to 1.0 placeholder. Without this, LAMMPS density is ~10× too low.
DIMER_LMP = os.path.join(OD, "final.lmp")
if os.path.exists(DIMER_LMP):
    with open(DIMER_LMP) as fh:
        in_mass = False
        for line in fh:
            s = line.strip()
            if s == "Masses": in_mass = True; continue
            if in_mass:
                if not s: continue
                if s.startswith(("Pair", "Atoms")): break
                parts = s.split("#")
                tokens = parts[0].split()
                if len(tokens) < 2: continue
                try: m = float(tokens[1])
                except ValueError: continue
                if len(parts) > 1:
                    name = parts[1].strip().split()[0]
                    ff["mass"][name] = m
for k, v in ff_full["pair"].items(): ff["pair"].setdefault(k, v)


# ----------------------------------------------------------
# Parse raw_geom.data
# ----------------------------------------------------------
def parse_raw_data(path):
    with open(path) as fh: lines = fh.read().split("\n")
    header, box = {}, {}
    atoms, bonds, angles, dihedrals, impropers = [], [], [], [], []
    section = None
    for line in lines:
        s = line.strip()
        if not s: continue
        if s.endswith("atoms"):     header["n_atoms"] = int(s.split()[0]); continue
        if s.endswith("bonds"):     header["n_bonds"] = int(s.split()[0]); continue
        if s.endswith("angles"):    header["n_angles"] = int(s.split()[0]); continue
        if s.endswith("dihedrals"): header["n_dihedrals"] = int(s.split()[0]); continue
        if s.endswith("impropers"): header["n_impropers"] = int(s.split()[0]); continue
        if "xlo xhi" in s: box["xlo"], box["xhi"] = float(s.split()[0]), float(s.split()[1]); continue
        if "ylo yhi" in s: box["ylo"], box["yhi"] = float(s.split()[0]), float(s.split()[1]); continue
        if "zlo zhi" in s: box["zlo"], box["zhi"] = float(s.split()[0]), float(s.split()[1]); continue
        if s.startswith("Atoms"): section = "atoms"; continue
        if s == "Bonds": section = "bonds"; continue
        if s == "Angles": section = "angles"; continue
        if s == "Dihedrals": section = "dihedrals"; continue
        if s == "Impropers": section = "impropers"; continue
        if section == "atoms":
            p = s.split("#")[0].split()
            atoms.append({"id": int(p[0]), "x": float(p[4]), "y": float(p[5]), "z": float(p[6])})
        elif section == "bonds":
            p = s.split("#")[0].split()
            bonds.append((int(p[2]), int(p[3])))
        elif section == "angles":
            p = s.split()
            angles.append((int(p[2]), int(p[3]), int(p[4])))
        elif section == "dihedrals":
            p = s.split()
            dihedrals.append((int(p[2]), int(p[3]), int(p[4]), int(p[5])))
        elif section == "impropers":
            p = s.split()
            impropers.append((int(p[2]), int(p[3]), int(p[4]), int(p[5])))
    return header, box, atoms, bonds, angles, dihedrals, impropers


header, box, atoms, bonds, angles, dihedrals, impropers = parse_raw_data(raw_data)

# Atom type + charge from monomer mapping
atom_type_name = {}
atom_charge = {}
for a in atoms:
    new_id = a["id"]
    old_id = str(atom_map[str(new_id)])
    asg = assignments[old_id]
    atom_type_name[new_id] = asg["type_name"]
    atom_charge[new_id] = charges[old_id]

# Atom type index in order of first appearance
atom_type_index = OrderedDict()
for a in atoms:
    n = atom_type_name[a["id"]]
    if n not in atom_type_index:
        atom_type_index[n] = len(atom_type_index) + 1


def find_bond_key(p):
    a, b = atom_type_name[p[0]], atom_type_name[p[1]]
    if (a, b) in ff["bond"]: return (a, b)
    if (b, a) in ff["bond"]: return (b, a)
    return None


def find_angle_key(t):
    a, b, c = atom_type_name[t[0]], atom_type_name[t[1]], atom_type_name[t[2]]
    if (a, b, c) in ff["angle"]: return (a, b, c)
    if (c, b, a) in ff["angle"]: return (c, b, a)
    return None


def find_dih_key(q):
    a, b, c, d = (atom_type_name[q[0]], atom_type_name[q[1]],
                  atom_type_name[q[2]], atom_type_name[q[3]])
    if (a, b, c, d) in ff["dihedral"]: return (a, b, c, d)
    if (d, c, b, a) in ff["dihedral"]: return (d, c, b, a)
    return None


def find_imp_key(q):
    center = atom_type_name[q[0]]
    others = [atom_type_name[q[1]], atom_type_name[q[2]], atom_type_name[q[3]]]
    for perm in permutations(others):
        key = (center,) + perm
        if key in ff["improper"]: return key
    return None


bond_keys = [find_bond_key(b) for b in bonds]
angle_keys = [find_angle_key(t) for t in angles]
dih_keys = [find_dih_key(q) for q in dihedrals]
imp_keys = [find_imp_key(q) for q in impropers]

missing_bonds = [b for b, k in zip(bonds, bond_keys) if k is None]
missing_angles = [t for t, k in zip(angles, angle_keys) if k is None]
missing_dih = [q for q, k in zip(dihedrals, dih_keys) if k is None]
missing_imp = [q for q, k in zip(impropers, imp_keys) if k is None]

bond_type_index = OrderedDict()
for k in bond_keys:
    if k and k not in bond_type_index: bond_type_index[k] = len(bond_type_index) + 1
angle_type_index = OrderedDict()
for k in angle_keys:
    if k and k not in angle_type_index: angle_type_index[k] = len(angle_type_index) + 1
dih_type_index = OrderedDict()
for k in dih_keys:
    if k and k not in dih_type_index: dih_type_index[k] = len(dih_type_index) + 1
imp_type_index = OrderedDict()
for k in imp_keys:
    if k and k not in imp_type_index: imp_type_index[k] = len(imp_type_index) + 1


# ----------------------------------------------------------
# Write polymer.data
# ----------------------------------------------------------
L = []
L.append("LAMMPS data file from 06_apply_ff.py")
L.append("")
L.append(f"{len(atoms)} atoms")
L.append(f"{len(bonds)} bonds")
L.append(f"{len(angles)} angles")
L.append(f"{len(dihedrals)} dihedrals")
L.append(f"{len(impropers)} impropers")
L.append("")
L.append(f"{len(atom_type_index)} atom types")
L.append(f"{max(1, len(bond_type_index))} bond types")
L.append(f"{max(1, len(angle_type_index))} angle types")
if dihedrals: L.append(f"{max(1, len(dih_type_index))} dihedral types")
if impropers: L.append(f"{max(1, len(imp_type_index))} improper types")
L.append("")
L.append(f"{box['xlo']:.6f} {box['xhi']:.6f} xlo xhi")
L.append(f"{box['ylo']:.6f} {box['yhi']:.6f} ylo yhi")
L.append(f"{box['zlo']:.6f} {box['zhi']:.6f} zlo zhi")
L.append("")

L.append("Masses")
L.append("")
for name, tid in atom_type_index.items():
    m = ff["mass"].get(name, "1.0")
    L.append(f"{tid} {m} # {name}")
L.append("")

L.append("Pair Coeffs")
L.append("")
for name, tid in atom_type_index.items():
    p = ff["pair"].get(name, "0.0 0.0")
    L.append(f"{tid} {p} # {name}")
L.append("")

L.append("Bond Coeffs")
L.append("")
for k, tid in bond_type_index.items():
    L.append(f"{tid} {ff['bond'][k]} # {'-'.join(k)}")
L.append("")

L.append("Angle Coeffs")
L.append("")
for k, tid in angle_type_index.items():
    L.append(f"{tid} {ff['angle'][k]} # {'-'.join(k)}")
L.append("")

if dih_type_index:
    L.append("Dihedral Coeffs"); L.append("")
    for k, tid in dih_type_index.items():
        L.append(f"{tid} {ff['dihedral'][k]} # {'-'.join(k)}")
    L.append("")

if imp_type_index:
    L.append("Improper Coeffs"); L.append("")
    for k, tid in imp_type_index.items():
        L.append(f"{tid} {ff['improper'][k]} # {'-'.join(k)}")
    L.append("")

L.append("Atoms # full")
L.append("")
for a in atoms:
    tid = atom_type_index[atom_type_name[a["id"]]]
    q = atom_charge[a["id"]]
    L.append(f"{a['id']} 1 {tid} {q:.6f} {a['x']:.6f} {a['y']:.6f} {a['z']:.6f}  # {atom_type_name[a['id']]}")
L.append("")

L.append("Bonds")
L.append("")
for i, (b, k) in enumerate(zip(bonds, bond_keys), 1):
    tid = bond_type_index[k] if k else 1
    L.append(f"{i} {tid} {b[0]} {b[1]}")
L.append("")

L.append("Angles")
L.append("")
for i, (t, k) in enumerate(zip(angles, angle_keys), 1):
    tid = angle_type_index[k] if k else 1
    L.append(f"{i} {tid} {t[0]} {t[1]} {t[2]}")
L.append("")

if dihedrals:
    L.append("Dihedrals"); L.append("")
    for i, (q, k) in enumerate(zip(dihedrals, dih_keys), 1):
        tid = dih_type_index[k] if k else 1
        L.append(f"{i} {tid} {q[0]} {q[1]} {q[2]} {q[3]}")
    L.append("")

if impropers:
    L.append("Impropers"); L.append("")
    for i, (q, k) in enumerate(zip(impropers, imp_keys), 1):
        tid = imp_type_index[k] if k else 1
        L.append(f"{i} {tid} {q[0]} {q[1]} {q[2]} {q[3]}")
    L.append("")

with open(os.path.join(OUT_DIR, "polymer.data"), "w") as fh:
    fh.write("\n".join(L))


# ----------------------------------------------------------
# type_index.json + STATUS.json
# ----------------------------------------------------------
with open(os.path.join(OUT_DIR, "type_index.json"), "w") as fh:
    json.dump({
        "atom":     [[n, v] for n, v in atom_type_index.items()],
        "bond":     [["-".join(k), v] for k, v in bond_type_index.items()],
        "angle":    [["-".join(k), v] for k, v in angle_type_index.items()],
        "dihedral": [["-".join(k), v] for k, v in dih_type_index.items()],
        "improper": [["-".join(k), v] for k, v in imp_type_index.items()],
    }, fh, indent=2)

total_q = sum(atom_charge.values())
status = {
    "status": "PASS" if not (missing_bonds or missing_angles or missing_dih or missing_imp) else "FAIL",
    "n_atoms": len(atoms),
    "n_atom_types": len(atom_type_index),
    "n_bond_types": len(bond_type_index),
    "n_angle_types": len(angle_type_index),
    "n_dihedral_types": len(dih_type_index),
    "n_improper_types": len(imp_type_index),
    "total_charge": round(total_q, 6),
    "missing_bonds": len(missing_bonds),
    "missing_angles": len(missing_angles),
    "missing_dihedrals": len(missing_dih),
    "missing_impropers": len(missing_imp),
}
if missing_bonds:  status["missing_bonds_first5"]    = [[b, [atom_type_name[b[0]], atom_type_name[b[1]]]] for b in missing_bonds[:5]]
if missing_angles: status["missing_angles_first5"]   = [[t, [atom_type_name[x] for x in t]] for t in missing_angles[:5]]
if missing_dih:    status["missing_dihedrals_first5"] = [[q, [atom_type_name[x] for x in q]] for q in missing_dih[:5]]
if missing_imp:    status["missing_impropers_first5"] = [[q, [atom_type_name[x] for x in q]] for q in missing_imp[:5]]

with open(os.path.join(OUT_DIR, "STATUS.json"), "w") as fh:
    json.dump(status, fh, indent=2, default=str)
print(json.dumps(status, indent=2, default=str))
if status["status"] == "FAIL":
    sys.exit(1)
