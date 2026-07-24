#!/usr/bin/env python3
# Pure-stdlib backbone-only conformer enumerator for pro_e_oeg (K=2).
# Generates 18 cells (2 monomer + 16 dimer) into ./mol2/ and ./data/.
# See ../RECAP.md for the enumeration logic and atom-role table.

import math
import os
import sys
from itertools import product

SOURCE_MOL2 = "pro_e_oeg.mol2"          # standalone self-test only (main()); the skill
OUT_BASE    = "backbone_get_test_out"   # injects roles + uses step02's builder instead

# Atom roles (mol2 numbering, 1-indexed) — see RECAP.md for chemistry.
BACKBONE_HEAVY = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 55, 56, 57, 58, 59, 60, 61, 62}
BACKBONE_H     = {12, 13, 14, 15, 71, 72, 73, 74}
TERMINAL_H     = {86, 87}                       # deleted, replaced by PBC bond
JUNCTION_ATOM  = 11                              # PRO_C7, sp3 — sidechain attaches here
JUNCTION_SIDECHAIN_NEIGHBORS = [16, 17]         # original sidechain bonds → become C-H caps
DIHEDRAL_ATOMS = (4, 2, 1, 55)                  # PRO_C3 - PRO_C4 - E_C4 - PRO_C3 (dihedral around bond 2-1)
BOND_AXIS_A    = 2
BOND_AXIS_B    = 1
# Atoms on the E-side of bond 2-1 (rotated when dihedral changes). Atom 87 deleted but listed for clarity.
E_SIDE_ATOMS_RAW = {1, 55, 56, 57, 58, 59, 60, 61, 62, 71, 72, 73, 74}
HEAD_ATOM      = 5     # PRO_C1 — terminal H 86 was here; PBC bond goes head ↔ tail_image
TAIL_ATOM      = 57    # E_C1 — terminal H 87 was here
# 3 sp2 carbons of the PRO thiophene used to define the conjugated ring-plane normal.
# After head-tail alignment along +X, the chain is rotated about X so this normal points +Z.
THIOPHENE_PLANE_ATOMS = (2, 4, 6)   # PRO_C4, PRO_C3, PRO_C2 — all sp2, all in the aromatic ring

PBC_BOND   = 1.55      # Å, OPLS C-C bond
PI_STACK_Z = 3.80      # Å, π-stack distance between thiophene plane centers
# Cell Z extent must accommodate atom envelope (dioxepine H atoms protrude ~2 Å from thiophene plane).
# Use validated v0 default 4.5 Å for monomer cells; 2× for dimer.
MONOMER_LZ = 4.5
DIMER_LZ   = 9.0
CH_BOND    = 1.09      # Å, sp3 C-H bond length for junction caps

# ---------- vector helpers (no numpy) ----------
def vsub(a, b):  return [a[0]-b[0], a[1]-b[1], a[2]-b[2]]
def vadd(a, b):  return [a[0]+b[0], a[1]+b[1], a[2]+b[2]]
def vscl(a, s):  return [a[0]*s,    a[1]*s,    a[2]*s]
def vdot(a, b):  return a[0]*b[0] + a[1]*b[1] + a[2]*b[2]
def vcross(a, b):
    return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]
def vnorm(a):    return math.sqrt(vdot(a, a))
def vunit(a):
    n = vnorm(a)
    return [a[0]/n, a[1]/n, a[2]/n] if n > 1e-12 else [0.0, 0.0, 0.0]

def rot_axis_matrix(axis, angle):
    """Rodrigues rotation matrix; axis need not be unit."""
    u = vunit(axis)
    c = math.cos(angle); s = math.sin(angle); t = 1 - c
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
    atoms, bonds, section = {}, [], None
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if s.startswith("@<TRIPOS>"):
                section = s[9:].lower(); continue
            if not s or s.startswith("#"): continue
            p = s.split()
            if section == "atom":
                aid = int(p[0])
                atoms[aid] = dict(name=p[1],
                                  x=float(p[2]), y=float(p[3]), z=float(p[4]),
                                  type=p[5],
                                  charge=float(p[8]) if len(p) >= 9 else 0.0)
            elif section == "bond":
                bonds.append((int(p[1]), int(p[2])))
    return atoms, bonds

# ---------- backbone monomer construction ----------
def build_monomer(include_sidechains=False):
    """Return (atoms, bonds, head_id, tail_id, e_side_ids, di_atoms, bond_a, bond_b).
    Atoms are renumbered 1..N. e_side_ids and di_atoms are in NEW numbering.

    include_sidechains: if False (default, backbone-only test), drop sidechain atoms
        and add 2 H caps on the junction atom.
        if True, keep ALL atoms (backbone + sidechain heavy + their H + ring H),
        do NOT add junction H caps. Terminal H (86, 87) are always dropped.
    """
    src_atoms, src_bonds = parse_mol2(SOURCE_MOL2)

    if include_sidechains:
        # Keep every atom EXCEPT terminal H caps (86, 87)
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
        # Junction H caps along original C-C(sidechain) direction at 1.09 Å
        j_pos = (src_atoms[JUNCTION_ATOM]["x"], src_atoms[JUNCTION_ATOM]["y"], src_atoms[JUNCTION_ATOM]["z"])
        next_id = len(atoms) + 1
        for sc in JUNCTION_SIDECHAIN_NEIGHBORS:
            sp = (src_atoms[sc]["x"], src_atoms[sc]["y"], src_atoms[sc]["z"])
            u = vunit(vsub(sp, j_pos))
            h = vadd(j_pos, vscl(u, CH_BOND))
            atoms.append(dict(id=next_id, old_id=-sc, name="PRO_H1", type="H",
                              x=h[0], y=h[1], z=h[2], charge=0.0))
            cap_ids.append(next_id); next_id += 1

    bonds = [(old2new[a], old2new[b]) for (a, b) in src_bonds if a in keep and b in keep]
    for cid in cap_ids:
        bonds.append((old2new[JUNCTION_ATOM], cid))

    head = old2new[HEAD_ATOM]; tail = old2new[TAIL_ATOM]
    e_side  = {old2new[o] for o in E_SIDE_ATOMS_RAW if o in old2new}
    di_atms = tuple(old2new[a] for a in DIHEDRAL_ATOMS)
    return atoms, bonds, head, tail, e_side, di_atms, old2new[BOND_AXIS_A], old2new[BOND_AXIS_B]

# ---------- conformer ops ----------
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

def set_dihedral(atoms, e_side, di, bond_a, bond_b, target_deg):
    p1, p2, p3, p4 = (get_pos(atoms, di[0]), get_pos(atoms, di[1]),
                      get_pos(atoms, di[2]), get_pos(atoms, di[3]))
    # Note: rotating p4 by +angle around the (p2→p3) axis decreases the dihedral by angle
    # (right-hand-rule of Rodrigues vs IUPAC dihedral-sign convention). So use current−target.
    delta = math.radians(dihedral(p1, p2, p3, p4) - target_deg)
    pa = get_pos(atoms, bond_a); pb = get_pos(atoms, bond_b)
    rotate_subset(atoms, e_side, pa, vsub(pb, pa), delta)

def rotate_all(atoms, p_axis, axis_vec, angle):
    R = rot_axis_matrix(axis_vec, angle)
    for a in atoms:
        p = [a["x"]-p_axis[0], a["y"]-p_axis[1], a["z"]-p_axis[2]]
        pr = matvec(R, p)
        a["x"], a["y"], a["z"] = pr[0]+p_axis[0], pr[1]+p_axis[1], pr[2]+p_axis[2]

def align_chain(atoms, head_id, tail_id, ring_plane_atoms=None):
    """Translate head→origin, rotate so head→tail is +X, then rotate around X
    so the conjugated thiophene-ring normal points +Z (so that π-stacking happens
    along Z onto the conjugated face, not onto the saturated fused rings)."""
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

    # Rotate around X-axis so the PRO thiophene-ring normal points +Z.
    if ring_plane_atoms is not None:
        pa = get_pos(atoms, ring_plane_atoms[0])
        pb = get_pos(atoms, ring_plane_atoms[1])
        pc = get_pos(atoms, ring_plane_atoms[2])
        n = vunit(vcross(vsub(pb, pa), vsub(pc, pa)))
        # Solve: rotate around +X by α so that new_ny = ny·cos(α) − nz·sin(α) = 0.
        # That gives α = atan2(ny, nz); resulting new_nz = √(ny²+nz²) > 0.
        theta = math.atan2(n[1], n[2])
        rotate_all(atoms, [0,0,0], [1,0,0], theta)
        # Verify sign — if normal now points -Z (rare numerical edge), flip 180° about X.
        n2 = vunit(vcross(vsub(get_pos(atoms, ring_plane_atoms[1]), get_pos(atoms, ring_plane_atoms[0])),
                          vsub(get_pos(atoms, ring_plane_atoms[2]), get_pos(atoms, ring_plane_atoms[0]))))
        if n2[2] < 0:
            rotate_all(atoms, [0,0,0], [1,0,0], math.pi)

def translate(atoms, dx, dy, dz):
    for a in atoms:
        a["x"] += dx; a["y"] += dy; a["z"] += dz

def flip_about_x(atoms, z_axis=0.0):
    """Rotate 180° about a line parallel to X passing through y=0, z=z_axis."""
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
    # take last token after underscore, then first alpha char
    tail = name.split("_")[-1]
    for ch in tail:
        if ch.isalpha(): return ch
    return "C"

def write_mol2(path, atoms, bonds, name):
    with open(path, "w") as f:
        f.write("@<TRIPOS>MOLECULE\n")
        f.write(name + "\n")
        f.write(f" {len(atoms)} {len(bonds)} 1 0 0\n")
        f.write("SMALL\nUSER_CHARGES\n\n\n")
        f.write("@<TRIPOS>ATOM\n")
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
        f.write(f" {len(atoms)} atoms\n")
        f.write(f" {len(bonds)} bonds\n")
        f.write(f" {len(type_names)} atom types\n")
        f.write(f" 1 bond types\n\n")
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

# ---------- cell builders ----------
def build_monomer_cell(d_deg, include_sidechains=False):
    atoms, bonds, head, tail, e_side, di, ba, bb = build_monomer(include_sidechains=include_sidechains)
    set_dihedral(atoms, e_side, di, ba, bb, d_deg)
    align_chain(atoms, head, tail, ring_plane_atoms=THIOPHENE_PLANE_ATOMS)
    tx = get_pos(atoms, tail)[0]
    lx = tx + PBC_BOND
    ys = [a["y"] for a in atoms]
    cy = (max(ys) + min(ys)) / 2
    for a in atoms: a["y"] -= cy
    ly = max(a["y"] for a in atoms) - min(a["y"] for a in atoms) + 4.0
    lz = MONOMER_LZ          # ensure dioxepine H protrusions fit inside cell
    bonds_all = bonds + [(head, tail)]   # PBC bond
    return atoms, bonds_all, lx, ly, lz

def build_dimer_cell(d1, d2, flip2, off_rings, include_sidechains=False):
    a1, b1, h1, t1, e1, di1, ba1, bb1 = build_monomer(include_sidechains=include_sidechains)
    set_dihedral(a1, e1, di1, ba1, bb1, d1)
    align_chain(a1, h1, t1, ring_plane_atoms=THIOPHENE_PLANE_ATOMS)
    tx1 = get_pos(a1, t1)[0]; lx = tx1 + PBC_BOND

    a2, b2, h2, t2, e2, di2, ba2, bb2 = build_monomer(include_sidechains=include_sidechains)
    set_dihedral(a2, e2, di2, ba2, bb2, d2)
    align_chain(a2, h2, t2, ring_plane_atoms=THIOPHENE_PLANE_ATOMS)
    translate(a2, 0, 0, PI_STACK_Z)
    if flip2:
        flip_about_x(a2, z_axis=PI_STACK_Z)
    if off_rings > 0:
        ring_spacing = lx / 2.0     # K=2
        translate(a2, ring_spacing * off_rings, 0, 0)
        for a in a2:
            while a["x"] >= lx: a["x"] -= lx
            while a["x"] <  0:  a["x"] += lx

    n1 = len(a1)
    atoms, bonds = merge(a1, b1, a2, b2)
    bonds.append((h1, t1))                   # PBC chain 1
    bonds.append((h2 + n1, t2 + n1))         # PBC chain 2
    ys = [a["y"] for a in atoms]; cy = (max(ys)+min(ys))/2
    zs = [a["z"] for a in atoms]; cz = (max(zs)+min(zs))/2
    for a in atoms: a["y"] -= cy; a["z"] -= cz
    ly = max(a["y"] for a in atoms) - min(a["y"] for a in atoms) + 4.0
    lz = DIMER_LZ            # 2 × monomer Lz to fit both chains + their H protrusions
    return atoms, bonds, lx, ly, lz

# ---------- main ----------
def main():
    out_mol2 = os.path.join(OUT_BASE, "mol2")
    out_data = os.path.join(OUT_BASE, "data")
    os.makedirs(out_mol2, exist_ok=True); os.makedirs(out_data, exist_ok=True)

    rows = []

    for d_deg, label in [(0.0, "M_AA"), (180.0, "M_AB")]:
        atoms, bonds, lx, ly, lz = build_monomer_cell(d_deg)
        write_mol2(os.path.join(out_mol2, f"{label}.mol2"), atoms, bonds, label)
        write_lmp(os.path.join(out_data, f"{label}.data"), atoms, bonds, lx, ly, lz, label)
        rows.append((label, len(atoms), len(bonds), lx, ly, lz, "monomer"))

    for d1, d2, f2, off in product([0.0, 180.0], [0.0, 180.0], [False, True], [0, 1]):
        c1 = "AA" if d1 == 0 else "AB"
        c2 = "AA" if d2 == 0 else "AB"
        label = f"D_{c1}_{c2}{'F' if f2 else ''}_off{off}"
        atoms, bonds, lx, ly, lz = build_dimer_cell(d1, d2, f2, off)
        write_mol2(os.path.join(out_mol2, f"{label}.mol2"), atoms, bonds, label)
        write_lmp(os.path.join(out_data, f"{label}.data"), atoms, bonds, lx, ly, lz, label)
        rows.append((label, len(atoms), len(bonds), lx, ly, lz, "dimer"))

    print(f"\n{'label':<22s}{'natoms':>7s}{'nbonds':>7s}{'Lx':>8s}{'Ly':>8s}{'Lz':>8s}  type")
    for r in rows:
        print(f"{r[0]:<22s}{r[1]:>7d}{r[2]:>7d}{r[3]:>8.3f}{r[4]:>8.3f}{r[5]:>8.3f}  {r[6]}")
    print(f"\nTotal: {len(rows)} cells")

    with open(os.path.join(OUT_BASE, "summary.csv"), "w") as f:
        f.write("label,natoms,nbonds,Lx,Ly,Lz,type\n")
        for r in rows:
            f.write(f"{r[0]},{r[1]},{r[2]},{r[3]:.4f},{r[4]:.4f},{r[5]:.4f},{r[6]}\n")

if __name__ == "__main__":
    main()
