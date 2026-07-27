#!/usr/bin/env python3
"""01_merge_ff.py — apply step01 polymer FF to every step03 conformer.

For each conformer in <workdir>/03_sidechain/method_A/out_data/<cell>/struct_NNN.data:
  1. Read step03 conformer coords + bonds (no FF)
  2. Re-derive atom_id → old_id mapping by re-building the cell via step02
  3. Map old_id → polymer FF type via monomer_atom_assignments.json
  4. Write crystal_out.data with step01 FF coefficients + step03 geometry

Output:
  <workdir>/04_lammps/crystal_data/method_A/<cell>/struct_NNN.data

Pure stdlib.
"""
import argparse
import importlib.util
import json
import os
import sys


ap = argparse.ArgumentParser()
ap.add_argument("workdir")
ap.add_argument("--methods", nargs="+", default=["A"], help="methods to merge")
ap.add_argument("--cells", nargs="+", default=None, help="cell labels (default: all)")
ap.add_argument("--max-per-cell", type=int, default=None, help="cap structs per cell (smoke)")
args = ap.parse_args()
WORKDIR = os.path.realpath(args.workdir)

# Paths
STEP01_DATA = os.path.join(WORKDIR, "01_ff_generation", "final", "polymer.data")
ASSIGNMENTS = json.load(open(os.path.join(WORKDIR, "01_ff_generation", "polymer_ff",
                                          "monomer_atom_assignments.json")))
ROLES_SC = json.load(open(os.path.join(WORKDIR, "03_sidechain", "sidechain_roles.json")))
N_ATOMS_PC = ROLES_SC["n_atoms_per_chain"]

OUT_BASE = os.path.join(WORKDIR, "04_lammps", "crystal_data")
os.makedirs(OUT_BASE, exist_ok=True)


# ---------- step02 module for cell reconstruction (gives atom_id → old_id) ----------
STEP02 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "step02_backbone",
                      "02_backbone_gen.py")
saved_argv = sys.argv[:]
sys.argv = ["02_backbone_gen.py", WORKDIR]
spec = importlib.util.spec_from_file_location("step02_bg", os.path.abspath(STEP02))
step02_bg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(step02_bg)
sys.argv = saved_argv


# ---------- step02 cell label parser ----------
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "step03_sidechain", "lib"))
from cell_label_parser import parse_label


# ---------- parse step01 polymer.data: extract FF sections ----------
def read_data_sections(path):
    """Return dict with raw lines per section + header info."""
    sections = {}
    current = None
    header_lines = []
    with open(path) as fh:
        lines = fh.read().split("\n")
    in_header = True
    for line in lines:
        s = line.strip()
        if s in ("Masses", "Pair Coeffs", "Bond Coeffs", "Angle Coeffs",
                 "Dihedral Coeffs", "Improper Coeffs", "Atoms # full",
                 "Atoms", "Bonds", "Angles", "Dihedrals", "Impropers"):
            current = s.split("#")[0].strip()
            sections[current] = []
            in_header = False
            continue
        if in_header:
            header_lines.append(line)
        elif current is not None:
            sections[current].append(line)
    return header_lines, sections


def parse_atoms_section(lines):
    """Return list of (id, type_id, charge, x, y, z, name)."""
    out = []
    for line in lines:
        s = line.strip()
        if not s: continue
        parts = s.split("#")
        p = parts[0].split()
        name = parts[1].strip().split()[0] if len(parts) > 1 else ""
        out.append({
            "id": int(p[0]), "mol": int(p[1]), "type": int(p[2]),
            "charge": float(p[3]), "x": float(p[4]), "y": float(p[5]), "z": float(p[6]),
            "name": name,
        })
    return out


def parse_type_map(masses_lines):
    """Return dict: type_name → type_id from Masses comments like '1 12.011 # DI_C1'."""
    out = {}
    for line in masses_lines:
        s = line.strip()
        if not s: continue
        parts = s.split("#")
        tid = int(parts[0].split()[0])
        if len(parts) > 1:
            name = parts[1].strip().split()[0]
            out[name] = tid
    return out


print(f"  reading step01 FF: {STEP01_DATA}")
step01_header, step01_sec = read_data_sections(STEP01_DATA)
step01_atoms = parse_atoms_section(step01_sec["Atoms"])
type_name_to_id = parse_type_map(step01_sec["Masses"])

# Fix: step01's polymer.data has placeholder masses (1.0). The REAL masses
# live in opls_dimer/final.lmp. Read them and overwrite the Masses section.
DIMER_LMP = os.path.join(WORKDIR, "01_ff_generation", "opls_dimer", "final.lmp")
real_mass_by_name = {}
if os.path.exists(DIMER_LMP):
    with open(DIMER_LMP) as fh:
        in_masses = False
        for line in fh:
            s = line.strip()
            if s == "Masses": in_masses = True; continue
            if in_masses:
                if not s: continue
                if s in ("Pair Coeffs", "Atoms") or s.startswith("Pair") or s.startswith("Atom"): break
                parts = s.split("#")
                tokens = parts[0].split()
                if len(tokens) < 2: continue
                try:
                    m = float(tokens[1])
                except ValueError:
                    continue
                if len(parts) > 1:
                    name = parts[1].strip().split()[0]
                    real_mass_by_name[name] = m

# Rewrite Masses section in step01_sec with real values
new_masses = []
for line in step01_sec.get("Masses", []):
    if not line.strip(): new_masses.append(line); continue
    parts = line.strip().split("#")
    tid_part = parts[0].split()
    tid = tid_part[0]
    name = parts[1].strip().split()[0] if len(parts) > 1 else None
    if name and name in real_mass_by_name:
        new_masses.append(f"{tid} {real_mass_by_name[name]:.6f} # {name}")
    else:
        new_masses.append(line)
step01_sec["Masses"] = new_masses

print(f"  step01 FF: {len(type_name_to_id)} types, {len(step01_atoms)} reference atoms")
print(f"  patched {len(real_mass_by_name)} masses from opls_dimer/final.lmp")


# ---------- step01 IMPROPERS in monomer old-id space (for direct copy) ----------
# Impropers are NOT re-detected from the conformer bond graph (an sp2 center is a
# chemistry fact the graph can't give). Instead we reuse step01's VERIFIED improper
# list — built from the trusted FF skill — and copy it onto each conformer chain via
# the old_id link. This carries step01's exact atom-sets AND type-ids, so it is
# generic (no hardcoded type names) and lossless (no type-id collapse).
_amm_path = os.path.join(WORKDIR, "01_ff_generation", "crystal_aligned",
                         "atom_monomer_map.json")
STEP01_NEW2OLD = {int(k): int(v) for k, v in json.load(open(_amm_path)).items()}
STEP01_IMPROPERS_OID = []   # list of (type_id, [center_oid, n1_oid, n2_oid, n3_oid])
for _line in step01_sec.get("Impropers", []):
    _q = _line.split()
    if len(_q) < 6:
        continue
    try:
        _oids = [STEP01_NEW2OLD[int(_q[i])] for i in (2, 3, 4, 5)]  # A1(center) A2 A3 A4
    except KeyError:
        continue   # improper atom not in the monomer map (should not happen)
    STEP01_IMPROPERS_OID.append((int(_q[1]), _oids))
N_PC = ROLES_SC["n_atoms_per_chain"]
print(f"  step01 impropers to copy per chain: {len(STEP01_IMPROPERS_OID)}")


# ---------- parse step03 conformer data: coords + bonds only ----------
def parse_step03(path):
    """Return (atoms list with id/name/x/y/z, bonds list, box dict)."""
    box = {}
    atoms = []
    bonds = []
    section = None
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if "xlo xhi" in s: box["xlo"], box["xhi"] = float(s.split()[0]), float(s.split()[1])
            elif "ylo yhi" in s: box["ylo"], box["yhi"] = float(s.split()[0]), float(s.split()[1])
            elif "zlo zhi" in s: box["zlo"], box["zhi"] = float(s.split()[0]), float(s.split()[1])
            elif s.startswith("Atoms"): section = "atoms"; continue
            elif s == "Bonds": section = "bonds"; continue
            elif s in ("Angles", "Masses", "Velocities"): section = None; continue
            elif section == "atoms" and s:
                parts = s.split("#")
                p = parts[0].split()
                name = parts[1].strip().split()[0] if len(parts) > 1 else ""
                atoms.append({"id": int(p[0]), "name": name,
                              "x": float(p[4]), "y": float(p[5]), "z": float(p[6])})
            elif section == "bonds" and s:
                p = s.split()
                bonds.append((int(p[2]), int(p[3])))
    return atoms, bonds, box


# ---------- atom_id → old_id via step02 rebuild ----------
def build_reference_map(label):
    """Return list of old_ids per atom_id (1-indexed). Uses step02 builder."""
    cfg = parse_label(label)
    if cfg["kind"] == "monomer":
        ats, _, _, _, _ = step02_bg.build_monomer_cell(cfg["rot1"], include_sidechains=True)
    else:
        ats, _, _, _, _ = step02_bg.build_dimer_cell(cfg["rot1"], cfg["rot2"],
                                                     cfg["flip2"], cfg["off"],
                                                     include_sidechains=True)
    out = {}
    for a in ats:
        out[a["id"]] = a["old_id"]
    return out, len(ats)


# ---------- build cache: label → atom_id → polymer FF type_id + charge ----------
# Wait: monomer_atom_assignments uses monomer-atom-id 1..85. For dimer cells,
# atoms come in 2 chains. Chain 1: atom_id ∈ [1..N_PC], old_id ∈ monomer atoms.
# Chain 2: atom_id ∈ [N_PC+1..2*N_PC], old_id ∈ monomer atoms again. So same
# polymer-FF type for the same old_id either chain.
def conformer_to_ff_types(label):
    refmap, n_atoms = build_reference_map(label)
    atom_type_name = {}
    atom_charge = {}
    for aid, oid in refmap.items():
        # oid can be negative (junction cap H) — shouldn't appear in
        # include_sidechains=True mode. If it does, use generic CH.
        if oid is None or oid < 0 or str(oid) not in ASSIGNMENTS:
            atom_type_name[aid] = "DI_H1"   # fallback aliphatic H
            atom_charge[aid] = 0.0
            continue
        a = ASSIGNMENTS[str(oid)]
        atom_type_name[aid] = a["type_name"]
        atom_charge[aid] = a["charge"]
    return atom_type_name, atom_charge, n_atoms, refmap


# ---------- write merged crystal_out.data ----------
def write_crystal_data(out_path, step03_atoms, step03_bonds, box,
                       atom_type_name, atom_charge, refmap):
    n_atoms = len(step03_atoms)
    # Validate
    if n_atoms != len(atom_type_name):
        raise RuntimeError(f"atom count mismatch: data has {n_atoms}, "
                           f"reference has {len(atom_type_name)}")

    # Derive ANGLES, DIHEDRALS, IMPROPERS topology from bonds.
    # Bonds we have. Angles/dihedrals/impropers come from step01 monomer + duplication.
    # Simplest: derive them via bond graph traversal here.
    from collections import defaultdict
    adj = defaultdict(set)
    for p, q in step03_bonds:
        adj[p].add(q); adj[q].add(p)

    # angles: i-j-k where i-j and j-k bonded, i<k
    angles_topo = []
    for j in adj:
        nb = sorted(adj[j])
        for ix in range(len(nb)):
            for kx in range(ix + 1, len(nb)):
                angles_topo.append((nb[ix], j, nb[kx]))
    # dihedrals: i-j-k-l along j-k bond, j<k, i!=k, l!=j, i!=l
    dih_topo = set()
    for j in adj:
        for k in adj[j]:
            if j >= k: continue
            for i in adj[j]:
                if i == k: continue
                for l in adj[k]:
                    if l == j or l == i: continue
                    dih_topo.add((i, j, k, l))
    dih_topo = sorted(dih_topo)
    # impropers: NOT re-detected here — they are copied from step01's verified list
    # onto each chain via old_id, below (see imp_typed).

    # ---------- bond/angle/dihedral/improper TYPES via step01 lookup ----------
    # Build step01 type-pair maps from Bond/Angle/Dihedral/Improper Coeff comments
    step01_bond_kv = {}      # frozenset(name pair) → step01_type_id
    for line in step01_sec.get("Bond Coeffs", []):
        s = line.strip()
        if not s or "#" not in s: continue
        bid = int(s.split()[0])
        tag = s.split("#", 1)[1].strip().split()[0]  # e.g. DI_C1-DI_C1
        a, b = tag.split("-")
        step01_bond_kv[(a, b)] = bid
        step01_bond_kv[(b, a)] = bid

    step01_angle_kv = {}
    for line in step01_sec.get("Angle Coeffs", []):
        s = line.strip()
        if not s or "#" not in s: continue
        aid = int(s.split()[0])
        tag = s.split("#", 1)[1].strip().split()[0]
        a, b, c = tag.split("-")
        step01_angle_kv[(a, b, c)] = aid
        step01_angle_kv[(c, b, a)] = aid

    step01_dih_kv = {}
    for line in step01_sec.get("Dihedral Coeffs", []):
        s = line.strip()
        if not s or "#" not in s: continue
        did = int(s.split()[0])
        tag = s.split("#", 1)[1].strip().split()[0]
        a, b, c, d = tag.split("-")
        step01_dih_kv[(a, b, c, d)] = did
        step01_dih_kv[(d, c, b, a)] = did

    # Now type each topology element
    missing_bonds = missing_ang = missing_dih = missing_imp = 0

    def type_bond(p, q):
        nonlocal missing_bonds
        a = atom_type_name[p]; b = atom_type_name[q]
        if (a, b) in step01_bond_kv: return step01_bond_kv[(a, b)]
        missing_bonds += 1
        return 1

    def type_angle(p, q, r):
        nonlocal missing_ang
        names = (atom_type_name[p], atom_type_name[q], atom_type_name[r])
        if names in step01_angle_kv: return step01_angle_kv[names]
        missing_ang += 1
        return 1

    def type_dih(p, q, r, s):
        nonlocal missing_dih
        names = (atom_type_name[p], atom_type_name[q], atom_type_name[r], atom_type_name[s])
        if names in step01_dih_kv: return step01_dih_kv[names]
        missing_dih += 1
        return 1

    bonds_typed = [(type_bond(p, q), p, q) for p, q in step03_bonds]
    angles_typed = [(type_angle(*t), *t) for t in angles_topo]
    dih_typed = [(type_dih(*t), *t) for t in dih_topo]

    # Impropers: copy step01's verified list onto each chain via old_id. The conformer
    # is n_chains contiguous blocks of N_PC atoms; within each block old_id->atom_id is
    # a bijection. Each improper carries step01's exact type-id (lossless).
    imp_typed = []
    n_chains = n_atoms // N_PC
    for ci in range(n_chains):
        old2atom = {refmap[aid]: aid
                    for aid in range(ci * N_PC + 1, (ci + 1) * N_PC + 1)}
        for tid, oids in STEP01_IMPROPERS_OID:
            try:
                a4 = [old2atom[o] for o in oids]
            except KeyError:
                missing_imp += 1   # a step01 improper atom absent from this chain
                continue
            imp_typed.append((tid, a4[0], a4[1], a4[2], a4[3]))

    # Step01's type counts: count LINES in each Coeffs section (not unique values
    # in our dedup'd maps, since multiple step01 lines can share atom-set keys
    # but be distinct types).
    def count_nonempty(section_lines):
        return sum(1 for L in section_lines if L.strip() and "#" in L)

    n_atom_types = len(type_name_to_id)
    n_bond_types = count_nonempty(step01_sec.get("Bond Coeffs", []))
    n_angle_types = count_nonempty(step01_sec.get("Angle Coeffs", []))
    n_dih_types = max(1, count_nonempty(step01_sec.get("Dihedral Coeffs", [])))
    n_imp_types = max(1, count_nonempty(step01_sec.get("Improper Coeffs", [])))

    # Write file
    L = []
    L.append("LAMMPS data — step04 FF-merged crystal\n")
    L.append(f" {n_atoms} atoms")
    L.append(f" {len(step03_bonds)} bonds")
    L.append(f" {len(angles_topo)} angles")
    L.append(f" {len(dih_topo)} dihedrals")
    L.append(f" {len(imp_typed)} impropers\n")
    L.append(f" {n_atom_types} atom types")
    L.append(f" {n_bond_types} bond types")
    L.append(f" {n_angle_types} angle types")
    L.append(f" {n_dih_types} dihedral types")
    L.append(f" {n_imp_types} improper types\n")
    # Auto-expand box dims if conformer atoms have <0.5 Å margin in any dir
    # (a crowded Z edge would otherwise cause a LAMMPS NPT blowup).
    MARGIN = 0.5
    box_x = (box['xlo'], box['xhi'])
    box_y = (box['ylo'], box['yhi'])
    box_z = (box['zlo'], box['zhi'])
    xs = [a['x'] for a in step03_atoms]
    ys = [a['y'] for a in step03_atoms]
    zs = [a['z'] for a in step03_atoms]
    def expand(box_lo, box_hi, vals):
        lo, hi = box_lo, box_hi
        if min(vals) < lo + MARGIN: lo = min(vals) - MARGIN
        if max(vals) > hi - MARGIN: hi = max(vals) + MARGIN
        return lo, hi
    box_y = expand(*box_y, ys)
    box_z = expand(*box_z, zs)
    L.append(f" {box_x[0]:.6f} {box_x[1]:.6f} xlo xhi")
    L.append(f" {box_y[0]:.6f} {box_y[1]:.6f} ylo yhi")
    L.append(f" {box_z[0]:.6f} {box_z[1]:.6f} zlo zhi\n")

    # Verbatim copy of step01 Coeffs sections — same type IDs
    for section in ("Masses", "Pair Coeffs", "Bond Coeffs", "Angle Coeffs",
                    "Dihedral Coeffs", "Improper Coeffs"):
        if section in step01_sec:
            L.append(f"{section}\n")
            for line in step01_sec[section]:
                if line.strip(): L.append(line)
            L.append("")

    # Atoms — use step03 coords, step01 type-IDs
    L.append("Atoms # full\n")
    for a in step03_atoms:
        tn = atom_type_name[a["id"]]
        tid = type_name_to_id[tn]
        q = atom_charge[a["id"]]
        L.append(f"{a['id']} 1 {tid} {q:.6f} {a['x']:.6f} {a['y']:.6f} {a['z']:.6f} # {tn}")
    L.append("")

    L.append("Bonds\n")
    for i, (tid, p, q) in enumerate(bonds_typed, 1):
        L.append(f"{i} {tid} {p} {q}")
    L.append("")

    if angles_typed:
        L.append("Angles\n")
        for i, (tid, p, q, r) in enumerate(angles_typed, 1):
            L.append(f"{i} {tid} {p} {q} {r}")
        L.append("")

    if dih_typed:
        L.append("Dihedrals\n")
        for i, (tid, p, q, r, s) in enumerate(dih_typed, 1):
            L.append(f"{i} {tid} {p} {q} {r} {s}")
        L.append("")

    if imp_typed:
        L.append("Impropers\n")
        for i, (tid, p, q, r, s) in enumerate(imp_typed, 1):
            L.append(f"{i} {tid} {p} {q} {r} {s}")
        L.append("")

    with open(out_path, "w") as fh:
        fh.write("\n".join(L))

    return {"missing_bonds": missing_bonds, "missing_angles": missing_ang,
            "missing_dihedrals": missing_dih, "missing_impropers": missing_imp,
            "n_atoms": n_atoms, "n_bonds": len(step03_bonds),
            "n_angles": len(angles_topo), "n_dihedrals": len(dih_topo),
            "n_impropers": len(imp_typed)}


# ---------- main loop ----------
SC_DIR = os.path.join(WORKDIR, "03_sidechain")
all_results = []
for method in args.methods:
    method_dir = os.path.join(SC_DIR, f"method_{method}", "out_data")
    if not os.path.isdir(method_dir): continue
    cells = sorted(os.listdir(method_dir))
    if args.cells: cells = [c for c in cells if c in args.cells]
    for cell in cells:
        atom_type_name, atom_charge, n_ref, refmap = conformer_to_ff_types(cell)
        cell_in_dir = os.path.join(method_dir, cell)
        cell_out_dir = os.path.join(OUT_BASE, f"method_{method}", cell)
        os.makedirs(cell_out_dir, exist_ok=True)
        structs = sorted(f for f in os.listdir(cell_in_dir) if f.endswith(".data"))
        if args.max_per_cell:
            structs = structs[: args.max_per_cell]
        for sf in structs:
            sid = sf.replace(".data", "")
            in_path = os.path.join(cell_in_dir, sf)
            out_path = os.path.join(cell_out_dir, sf)
            ats, bds, box = parse_step03(in_path)
            stats = write_crystal_data(out_path, ats, bds, box, atom_type_name, atom_charge, refmap)
            stats.update({"method": method, "cell": cell, "struct": sid})
            all_results.append(stats)

# Summary
total = len(all_results)
ok = sum(1 for r in all_results
         if r["missing_bonds"] == 0 and r["missing_angles"] == 0
         and r["missing_dihedrals"] == 0 and r["missing_impropers"] == 0)
print(f"  merged {total} structures, {ok} with zero missing FF entries")
if total != ok:
    miss_b = sum(r["missing_bonds"] for r in all_results)
    miss_a = sum(r["missing_angles"] for r in all_results)
    miss_d = sum(r["missing_dihedrals"] for r in all_results)
    miss_i = sum(r["missing_impropers"] for r in all_results)
    print(f"  total missing — bonds: {miss_b}, angles: {miss_a}, "
          f"dihedrals: {miss_d}, impropers: {miss_i}")

# Status
status = {"status": "PASS" if ok == total else "FAIL_MISSING_FF",
          "total": total, "ok": ok}
with open(os.path.join(WORKDIR, "04_lammps", "01_merge_ff_STATUS.json"), "w") as fh:
    json.dump(status, fh, indent=2)
print(f"  wrote to {OUT_BASE}/")

# Fail LOUD: any missing FF term means the step01 OPLS force field does not cover
# the conformer topology, so LAMMPS would rank on a wrong FF (missing terms silently
# default to coeff type 1). Halt the pipeline instead of producing a corrupt ranking.
if ok != total:
    print(f"ERROR: {total - ok}/{total} merged structures have missing FF terms "
          f"(see 01_merge_ff_STATUS.json). The step01 dimer FF does not cover the "
          f"conformer topology — do NOT trust the energy ranking. Aborting step04.",
          file=sys.stderr)
    sys.exit(1)
