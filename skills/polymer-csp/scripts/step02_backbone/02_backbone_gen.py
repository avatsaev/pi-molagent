#!/usr/bin/env python3
"""
02_backbone_gen.py — unified backbone-conformer enumerator for K ∈ {1, 2, 3}.

Reads:
  <workdir>/input/polymer.mol2
  <workdir>/02_backbone/backbone_roles.json   (from 01_derive_backbone_roles.py)

Writes:
  <workdir>/02_backbone/mol2/<label>.mol2
  <workdir>/02_backbone/data/<label>.data
  <workdir>/02_backbone/summary.csv
  <workdir>/02_backbone/STATUS.json

Cell counts:
  K=1: 1 monomer + 4 dimer (flip × {slip 0, slip Lx/2}) = 5 cells
  K=2: 2 monomer + 16 dimer = 18 cells (regression target for pro_e_oeg)
  K=3: 4 monomer + 64 dimer = 68 cells

Pure stdlib.
"""
import json
import math
import os
import sys
from itertools import product

if len(sys.argv) < 2:
    print("Usage: 02_backbone_gen.py <workdir>", file=sys.stderr); sys.exit(1)
WORKDIR = os.path.realpath(sys.argv[1])
OUT_DIR = os.path.join(WORKDIR, "02_backbone")
MOL2_DIR = os.path.join(OUT_DIR, "mol2"); os.makedirs(MOL2_DIR, exist_ok=True)
DATA_DIR = os.path.join(OUT_DIR, "data"); os.makedirs(DATA_DIR, exist_ok=True)

ROLES = json.load(open(os.path.join(OUT_DIR, "backbone_roles.json")))
SOURCE_MOL2 = os.path.join(WORKDIR, "input", "polymer.mol2")

K            = ROLES["K"]
HEAD_ATOM    = ROLES["head_anchor"]
TAIL_ATOM    = ROLES["tail_anchor"]
TERMINAL_H   = set(ROLES["terminal_h_atoms"])
BACKBONE_HEAVY = set(ROLES["backbone_heavy_atoms"])
BACKBONE_H   = set(ROLES["backbone_h_atoms"])
JUNCTION_ATOMS = ROLES["junction_atoms"]
JUNCTION_SC  = {int(k): v for k, v in ROLES["junction_sidechain_neighbors"].items()}
DIHEDRAL_QS  = [tuple(q) for q in ROLES["dihedral_quartets"]]      # K-1 quartets for K>=2; 1 for K=1
INTER_BONDS  = [tuple(b) for b in ROLES["inter_ring_bonds"]]       # K-1 bonds for K>=2; 0 for K=1
TAIL_SIDE_SUBSETS = [set(s) for s in ROLES["tail_side_subsets"]]   # one per dihedral (K>=2)
PLANE_ATOMS  = tuple(ROLES["ring_plane_atoms"])

C = ROLES["constants"]
PBC_BOND   = C["pbc_bond_length"]
PI_STACK_Z = C["pi_stack_z"]
MONOMER_LZ = C["monomer_lz"]
DIMER_LZ   = C["dimer_lz"]
CH_BOND    = C["ch_bond_length"]
LY_BUFFER  = C["ly_buffer"]


# ---------- vector math ----------
def vsub(a, b):  return [a[0]-b[0], a[1]-b[1], a[2]-b[2]]
def vadd(a, b):  return [a[0]+b[0], a[1]+b[1], a[2]+b[2]]
def vscl(a, s):  return [a[0]*s, a[1]*s, a[2]*s]
def vdot(a, b):  return a[0]*b[0] + a[1]*b[1] + a[2]*b[2]
def vcross(a, b):
    return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]
def vnorm(a):    return math.sqrt(vdot(a, a))
def vunit(a):
    n = vnorm(a)
    return [a[0]/n, a[1]/n, a[2]/n] if n > 1e-12 else [0.0, 0.0, 0.0]
def rot_axis_matrix(axis, angle):
    u = vunit(axis); c, s = math.cos(angle), math.sin(angle); t = 1 - c
    x, y, z = u
    return [[t*x*x + c,    t*x*y - s*z, t*x*z + s*y],
            [t*x*y + s*z,  t*y*y + c,   t*y*z - s*x],
            [t*x*z - s*y,  t*y*z + s*x, t*z*z + c]]
def matvec(M, v):
    return [M[0][0]*v[0]+M[0][1]*v[1]+M[0][2]*v[2],
            M[1][0]*v[0]+M[1][1]*v[1]+M[1][2]*v[2],
            M[2][0]*v[0]+M[2][1]*v[1]+M[2][2]*v[2]]
def dihedral(p1, p2, p3, p4):
    b1 = vsub(p2, p1); b2 = vsub(p3, p2); b3 = vsub(p4, p3)
    n1 = vcross(b1, b2); n2 = vcross(b2, b3)
    m1 = vcross(n1, vunit(b2))
    return math.degrees(math.atan2(vdot(m1, n2), vdot(n1, n2)))


# ---------- mol2 parsing ----------
def parse_mol2(path):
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
                atoms[int(p[0])] = {
                    "name": p[1], "x": float(p[2]), "y": float(p[3]), "z": float(p[4]),
                    "type": p[5],
                    "charge": float(p[8]) if len(p) >= 9 else 0.0,
                }
            elif section == "bond":
                p = s.split()
                bonds.append((int(p[1]), int(p[2])))
    return atoms, bonds


# ---------- monomer build ----------
def build_monomer(include_sidechains=False):
    """Construct atoms+bonds+roles for a single monomer (terminal H stripped).
    Returns: atoms, bonds, head_new, tail_new, tail_side_subsets_new (list),
             dihedral_quartets_new (list of 4-tuples in new IDs),
             inter_ring_bond_pairs_new (list of (A,B) in new IDs)
    """
    src_atoms, src_bonds = parse_mol2(SOURCE_MOL2)

    if include_sidechains:
        keep = set(src_atoms.keys()) - TERMINAL_H
    else:
        keep = BACKBONE_HEAVY | BACKBONE_H
    keep_sorted = sorted(keep)
    old2new = {old: new for new, old in enumerate(keep_sorted, start=1)}

    atoms = []
    for old in keep_sorted:
        a = dict(src_atoms[old])
        a["id"] = old2new[old]; a["old_id"] = old
        atoms.append(a)

    cap_ids = []
    if not include_sidechains:
        next_id = len(atoms) + 1
        for j in JUNCTION_ATOMS:
            if j not in old2new: continue
            j_pos = (src_atoms[j]["x"], src_atoms[j]["y"], src_atoms[j]["z"])
            for sc in JUNCTION_SC[j]:
                sp = (src_atoms[sc]["x"], src_atoms[sc]["y"], src_atoms[sc]["z"])
                u = vunit(vsub(sp, j_pos))
                h = vadd(j_pos, vscl(u, CH_BOND))
                atoms.append(dict(id=next_id, old_id=-sc, name="PRO_H1", type="H",
                                  x=h[0], y=h[1], z=h[2], charge=0.0))
                cap_ids.append((next_id, j)); next_id += 1

    bonds = [(old2new[a], old2new[b]) for (a, b) in src_bonds if a in keep and b in keep]
    for cid, j in cap_ids:
        bonds.append((old2new[j], cid))

    head_new = old2new[HEAD_ATOM]
    tail_new = old2new[TAIL_ATOM]

    # Translate roles to NEW numbering
    di_new = [tuple(old2new[a] for a in q) for q in DIHEDRAL_QS]
    inter_new = [(old2new[A], old2new[B]) for (A, B) in INTER_BONDS]
    tss_new = [{old2new[o] for o in subset if o in old2new}
               for subset in TAIL_SIDE_SUBSETS]
    # A junction cap is a rigid substituent on its junction atom, so it must rotate
    # WITH the junction when a dihedral rotates that side of the chain. set_dihedral
    # only moves the tail-side subset; add each cap to every subset that contains its
    # junction (without this the caps are left behind and end up far from the backbone
    # whenever a real dihedral rotation is applied — the K>=4 mis-capping bug).
    for cid, j in cap_ids:
        jn = old2new[j]
        for subset in tss_new:
            if jn in subset:
                subset.add(cid)
    return atoms, bonds, head_new, tail_new, tss_new, di_new, inter_new


# ---------- geometry ops ----------
def get_pos(atoms, aid):
    for a in atoms:
        if a["id"] == aid: return [a["x"], a["y"], a["z"]]
    raise KeyError(aid)


def rotate_subset(atoms, subset_ids, p_axis, axis_vec, angle):
    R = rot_axis_matrix(axis_vec, angle)
    for a in atoms:
        if a["id"] in subset_ids:
            p = [a["x"]-p_axis[0], a["y"]-p_axis[1], a["z"]-p_axis[2]]
            pr = matvec(R, p)
            a["x"], a["y"], a["z"] = pr[0]+p_axis[0], pr[1]+p_axis[1], pr[2]+p_axis[2]


def rotate_all(atoms, p_axis, axis_vec, angle):
    R = rot_axis_matrix(axis_vec, angle)
    for a in atoms:
        p = [a["x"]-p_axis[0], a["y"]-p_axis[1], a["z"]-p_axis[2]]
        pr = matvec(R, p)
        a["x"], a["y"], a["z"] = pr[0]+p_axis[0], pr[1]+p_axis[1], pr[2]+p_axis[2]


def set_dihedral(atoms, subset, di, bond_a, bond_b, target_deg):
    p1, p2, p3, p4 = (get_pos(atoms, di[0]), get_pos(atoms, di[1]),
                      get_pos(atoms, di[2]), get_pos(atoms, di[3]))
    delta = math.radians(dihedral(p1, p2, p3, p4) - target_deg)
    pa = get_pos(atoms, bond_a); pb = get_pos(atoms, bond_b)
    rotate_subset(atoms, subset, pa, vsub(pb, pa), delta)


def align_chain(atoms, head_id, tail_id, plane_atoms_new):
    h = get_pos(atoms, head_id)
    for a in atoms:
        a["x"] -= h[0]; a["y"] -= h[1]; a["z"] -= h[2]
    t = get_pos(atoms, tail_id)
    src = vunit(t); tgt = [1.0, 0.0, 0.0]
    axis = vcross(src, tgt)
    if vnorm(axis) < 1e-9:
        if vdot(src, tgt) < 0:
            rotate_all(atoms, [0,0,0], [0,1,0], math.pi)
    else:
        ang = math.acos(max(-1.0, min(1.0, vdot(src, tgt))))
        rotate_all(atoms, [0,0,0], axis, ang)
    if plane_atoms_new is not None:
        pa = get_pos(atoms, plane_atoms_new[0])
        pb = get_pos(atoms, plane_atoms_new[1])
        pc = get_pos(atoms, plane_atoms_new[2])
        n = vunit(vcross(vsub(pb, pa), vsub(pc, pa)))
        theta = math.atan2(n[1], n[2])
        rotate_all(atoms, [0,0,0], [1,0,0], theta)
        n2 = vunit(vcross(vsub(get_pos(atoms, plane_atoms_new[1]), get_pos(atoms, plane_atoms_new[0])),
                          vsub(get_pos(atoms, plane_atoms_new[2]), get_pos(atoms, plane_atoms_new[0]))))
        if n2[2] < 0:
            rotate_all(atoms, [0,0,0], [1,0,0], math.pi)


def translate(atoms, dx, dy, dz):
    for a in atoms:
        a["x"] += dx; a["y"] += dy; a["z"] += dz


def flip_about_x(atoms, z_axis=0.0):
    for a in atoms:
        a["y"] = -a["y"]
        a["z"] = 2*z_axis - a["z"]


def merge(atoms_a, bonds_a, atoms_b, bonds_b):
    off = max(a["id"] for a in atoms_a)
    new_b = [dict(a, id=a["id"]+off) for a in atoms_b]
    new_bb = [(p+off, q+off) for (p, q) in bonds_b]
    return atoms_a + new_b, bonds_a + new_bb


# ---------- writers ----------
ELEM_MASS = {"C": 12.011, "H": 1.008, "S": 32.06, "O": 15.999, "N": 14.007}
def elem_of(name):
    tail = name.split("_")[-1]
    for ch in tail:
        if ch.isalpha(): return ch
    return "C"


def write_mol2(path, atoms, bonds, name):
    with open(path, "w") as f:
        f.write("@<TRIPOS>MOLECULE\n" + name + "\n")
        f.write(f" {len(atoms)} {len(bonds)} 1 0 0\n")
        f.write("SMALL\nUSER_CHARGES\n\n\n@<TRIPOS>ATOM\n")
        for a in atoms:
            f.write(f"{a['id']:>4d} {a['name']:<8s}"
                    f"{a['x']:>10.4f}{a['y']:>10.4f}{a['z']:>10.4f}"
                    f" {a['type']:<6s} 1 BB {a['charge']:>10.4f}\n")
        f.write("@<TRIPOS>BOND\n")
        for i, (p, q) in enumerate(bonds, 1):
            f.write(f"{i:>4d}{p:>5d}{q:>5d} 1\n")
        f.write("@<TRIPOS>SUBSTRUCTURE\n1 BB 1 **** **** BB\n")


def write_lmp(path, atoms, bonds, lx, ly, lz, comment=""):
    type_names = []
    for a in atoms:
        if a["name"] not in type_names: type_names.append(a["name"])
    nm2t = {n: i+1 for i, n in enumerate(type_names)}
    with open(path, "w") as f:
        f.write(f"LAMMPS data file. Backbone-only, no FF coeffs. {comment}\n\n")
        f.write(f" {len(atoms)} atoms\n {len(bonds)} bonds\n")
        f.write(f" {len(type_names)} atom types\n 1 bond types\n\n")
        f.write(f" 0.000000 {lx:.6f} xlo xhi\n")
        f.write(f" {-ly/2:.6f} {ly/2:.6f} ylo yhi\n")
        f.write(f" {-lz/2:.6f} {lz/2:.6f} zlo zhi\n\n")
        f.write("Masses\n\n")
        for n in type_names:
            f.write(f" {nm2t[n]} {ELEM_MASS.get(elem_of(n), 12.0):.4f} # {n}\n")
        f.write("\nAtoms # full\n\n")
        for a in atoms:
            f.write(f"{a['id']:>4d} 1 {nm2t[a['name']]:>3d} {a['charge']:>10.6f}"
                    f" {a['x']:>12.6f} {a['y']:>12.6f} {a['z']:>12.6f}"
                    f" # {a['name']}\n")
        f.write("\nBonds\n\n")
        for i, (p, q) in enumerate(bonds, 1):
            f.write(f"{i:>4d} 1 {p:>4d} {q:>4d}\n")


# ---------- per-chain rotamer ----------
def apply_rotamer(atoms, rotamer, di_new, inter_new, tss_new):
    """Apply K-1 intra-monomer dihedrals (K=2: 1 dihedral; K=3: 2 dihedrals)
    in TAIL→HEAD order to avoid head-side dihedral wrecking tail-side ones."""
    # K=1: rotamer is empty tuple → no intra dihedrals to set
    for k in reversed(range(len(rotamer))):
        d_deg = rotamer[k]
        A, B = inter_new[k]
        set_dihedral(atoms, tss_new[k], di_new[k], A, B, d_deg)


def rotamer_label(rotamer):
    """Label convention: ring 0 is always 'A' (the reference orientation);
    each subsequent dihedral state appends 'A' (0°) or 'B' (180°).
    K=1 → 'A', K=2 → 'AA'/'AB', K=3 → 'AAA'/'AAB'/'ABA'/'ABB'."""
    chars = ["A"]
    for d in rotamer:
        chars.append("A" if d == 0 else "B")
    return "".join(chars)


# ---------- cell builders ----------
def build_monomer_cell(rotamer, include_sidechains=False):
    atoms, bonds, head, tail, tss, di, inter = build_monomer(include_sidechains)
    plane_new = tuple({a["old_id"]: a["id"] for a in atoms}[p] for p in PLANE_ATOMS)
    apply_rotamer(atoms, rotamer, di, inter, tss)
    align_chain(atoms, head, tail, plane_new)
    tx = get_pos(atoms, tail)[0]
    lx = tx + PBC_BOND
    ys = [a["y"] for a in atoms]
    cy = (max(ys) + min(ys)) / 2
    for a in atoms: a["y"] -= cy
    ly = max(a["y"] for a in atoms) - min(a["y"] for a in atoms) + LY_BUFFER
    lz = MONOMER_LZ
    bonds_all = bonds + [(head, tail)]
    return atoms, bonds_all, lx, ly, lz


def build_dimer_cell(rot1, rot2, flip2, off_rings, include_sidechains=False):
    a1, b1, h1, t1, tss1, di1, inter1 = build_monomer(include_sidechains)
    plane1 = tuple({a["old_id"]: a["id"] for a in a1}[p] for p in PLANE_ATOMS)
    apply_rotamer(a1, rot1, di1, inter1, tss1)
    align_chain(a1, h1, t1, plane1)
    tx1 = get_pos(a1, t1)[0]
    lx = tx1 + PBC_BOND

    a2, b2, h2, t2, tss2, di2, inter2 = build_monomer(include_sidechains)
    plane2 = tuple({a["old_id"]: a["id"] for a in a2}[p] for p in PLANE_ATOMS)
    apply_rotamer(a2, rot2, di2, inter2, tss2)
    align_chain(a2, h2, t2, plane2)
    translate(a2, 0, 0, PI_STACK_Z)
    if flip2:
        flip_about_x(a2, z_axis=PI_STACK_Z)
    if off_rings > 0:
        # Slip step: K=1 uses Lx/2 (half-spacing); K>=2 uses Lx/K (ring-spacing).
        if K == 1:
            slip_unit = lx / 2.0
        else:
            slip_unit = lx / K
        translate(a2, slip_unit * off_rings, 0, 0)
        # Wrap whole chain as one molecule (NOT per-atom). Compute centroid X;
        # if outside [0, lx], shift the entire chain by ±lx until centroid is in.
        cx = sum(a["x"] for a in a2) / len(a2)
        while cx >= lx:
            for a in a2: a["x"] -= lx
            cx -= lx
        while cx < 0:
            for a in a2: a["x"] += lx
            cx += lx

    n1 = len(a1)
    atoms, bonds = merge(a1, b1, a2, b2)
    bonds.append((h1, t1))                  # PBC chain 1
    bonds.append((h2 + n1, t2 + n1))        # PBC chain 2
    ys = [a["y"] for a in atoms]; cy = (max(ys)+min(ys))/2
    zs = [a["z"] for a in atoms]; cz = (max(zs)+min(zs))/2
    for a in atoms: a["y"] -= cy; a["z"] -= cz
    ly = max(a["y"] for a in atoms) - min(a["y"] for a in atoms) + LY_BUFFER
    lz = DIMER_LZ
    return atoms, bonds, lx, ly, lz


# ---------- main: K-dispatch ----------
def main():
    # Rotamers per chain: each of the K-1 inter-ring dihedrals is 0 or 180 deg.
    # Generic for any K (reproduces K=1 -> [()], K=2 -> 2, K=3 -> 4 exactly).
    # The slip offset itself is applied per-K in build_dimer_cell (lx/K), so
    # SLIP here is only the level (0 or 1).
    ROTAMERS = list(product([0.0, 180.0], repeat=K - 1))
    SLIP = [0, 1]

    rows = []

    # Monomer cells (always valid: the box is sized to the single chain's length).
    rot_lx = {}
    for rot in ROTAMERS:
        label = f"M_{rotamer_label(rot)}"
        atoms, bonds, lx, ly, lz = build_monomer_cell(rot)
        rot_lx[rot] = lx
        write_mol2(os.path.join(MOL2_DIR, f"{label}.mol2"), atoms, bonds, label)
        write_lmp(os.path.join(DATA_DIR, f"{label}.data"), atoms, bonds, lx, ly, lz, label)
        rows.append((label, len(atoms), len(bonds), lx, ly, lz, "monomer"))

    # Dimer cells. A periodic cell has ONE Lx, so both chains must share the same
    # repeat length. Skip rotamer pairs whose monomer lengths differ by more than the
    # PBC-bond tolerance: those cells are physically impossible (the second chain's
    # backbone bond across the boundary would be broken). Length-matched rotamers stay
    # (identical for K<=3, where all rotamers are ~the same length; matters at K>=4).
    PBC_LEN_TOL = 0.1
    n_dimer_skipped = 0
    for rot1, rot2, f2, off in product(ROTAMERS, ROTAMERS, [False, True], SLIP):
        if abs(rot_lx[rot1] - rot_lx[rot2]) > PBC_LEN_TOL:
            n_dimer_skipped += 1
            continue
        c1 = rotamer_label(rot1); c2 = rotamer_label(rot2)
        label = f"D_{c1}_{c2}{'F' if f2 else ''}_off{off}"
        atoms, bonds, lx, ly, lz = build_dimer_cell(rot1, rot2, f2, off)
        write_mol2(os.path.join(MOL2_DIR, f"{label}.mol2"), atoms, bonds, label)
        write_lmp(os.path.join(DATA_DIR, f"{label}.data"), atoms, bonds, lx, ly, lz, label)
        rows.append((label, len(atoms), len(bonds), lx, ly, lz, "dimer"))

    # summary.csv
    with open(os.path.join(OUT_DIR, "summary.csv"), "w") as f:
        f.write("label,natoms,nbonds,Lx,Ly,Lz,type\n")
        for r in rows:
            f.write(f"{r[0]},{r[1]},{r[2]},{r[3]:.4f},{r[4]:.4f},{r[5]:.4f},{r[6]}\n")

    # STATUS.json
    status = {
        "status": "PASS",
        "K": K,
        "cell_count": len(rows),
        "n_monomer_cells": len(ROTAMERS),
        "n_dimer_cells": len(rows) - len(ROTAMERS),
        "n_dimer_enumerated": len(ROTAMERS) * len(ROTAMERS) * 2 * len(SLIP),
        "n_dimer_skipped_length_mismatch": n_dimer_skipped,
        "pbc_len_tol": PBC_LEN_TOL,
    }
    with open(os.path.join(OUT_DIR, "STATUS.json"), "w") as f:
        json.dump(status, f, indent=2)

    # Print summary
    print(f"\n{'label':<22s}{'natoms':>7s}{'nbonds':>7s}{'Lx':>8s}{'Ly':>8s}{'Lz':>8s}  type")
    for r in rows:
        print(f"{r[0]:<22s}{r[1]:>7d}{r[2]:>7d}{r[3]:>8.3f}{r[4]:>8.3f}{r[5]:>8.3f}  {r[6]}")
    print(f"\nK={K}, total {len(rows)} cells")


if __name__ == "__main__":
    main()
