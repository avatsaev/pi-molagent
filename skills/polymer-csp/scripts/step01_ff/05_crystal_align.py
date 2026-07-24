#!/usr/bin/env python3
"""
05_crystal_align.py — build PBC-ready geometry from monomer mol2.

  1. Read input/polymer.mol2 + config.json (head/tail atom ids).
  2. Strip head and tail terminator atoms.
  3. Add PBC bond between anchor_head and anchor_tail.
  4. Generate angles (i-j-k), dihedrals (i-j-k-l), impropers (sp2 centers).
  5. Translate so anchor_head sits at origin.
  6. Rotate so (anchor_tail - anchor_head) is along +X.
  7. Size orthogonal box; X = anchor_tail.x + PBC_BOND_LENGTH.

Output (<workdir>/01_ff_generation/crystal_aligned/):
  raw_geom.data           — LAMMPS data (no coeffs; type 1 placeholder)
  atom_monomer_map.json   — new_atom_id → original monomer_atom_id
  geom_meta.json          — anchors, box, PBC bond info
  STATUS.json

Pure stdlib, login-node safe.
"""
import json
import math
import os
import sys
from collections import defaultdict

PBC_BOND_LENGTH = 1.55
BOX_PADDING_YZ = 4.0
OVERLAP_THRESHOLD = 0.7

SP2_SYBYL = {"C.2", "C.ar", "N.2", "N.ar", "N.pl3", "O.co2"}


# ---------- vector math (stdlib) ----------
def sub(a, b): return [a[i] - b[i] for i in range(3)]
def add(a, b): return [a[i] + b[i] for i in range(3)]
def dot(a, b): return sum(a[i] * b[i] for i in range(3))
def norm(a): return math.sqrt(dot(a, a))
def scale(a, s): return [a[i] * s for i in range(3)]
def cross(a, b): return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]
def normalize(a):
    n = norm(a)
    return [a[i] / n for i in range(3)] if n > 0 else [0.0, 0.0, 0.0]
def matvec(M, v):
    return [M[0][0]*v[0]+M[0][1]*v[1]+M[0][2]*v[2],
            M[1][0]*v[0]+M[1][1]*v[1]+M[1][2]*v[2],
            M[2][0]*v[0]+M[2][1]*v[1]+M[2][2]*v[2]]


def rotation_to_align(v_from, v_to):
    """Rodrigues: rotation matrix R such that R @ v_from is parallel to v_to (both unit)."""
    u = normalize(v_from); t = normalize(v_to)
    c = dot(u, t)
    if c > 0.999999:
        return [[1,0,0],[0,1,0],[0,0,1]]
    if c < -0.999999:
        # 180° — pick any perpendicular axis
        ax = cross(u, [1, 0, 0])
        if norm(ax) < 1e-6: ax = cross(u, [0, 1, 0])
        ax = normalize(ax)
    else:
        ax = normalize(cross(u, t))
    s = math.sqrt(max(0.0, 1.0 - c * c))
    x, y, z = ax
    C = 1 - c
    return [
        [c + x*x*C,     x*y*C - z*s, x*z*C + y*s],
        [y*x*C + z*s,   c + y*y*C,   y*z*C - x*s],
        [z*x*C - y*s,   z*y*C + x*s, c + z*z*C  ],
    ]


# ---------- mol2 parser ----------
def parse_mol2(path):
    atoms, bonds = [], []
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
                atoms.append({
                    "id": int(p[0]), "name": p[1],
                    "x": float(p[2]), "y": float(p[3]), "z": float(p[4]),
                    "sybyl": p[5],
                })
            elif section == "bond":
                p = s.split()
                bonds.append((int(p[1]), int(p[2])))  # (a, b); ignore order field
    return atoms, bonds


# ---------- topology generation ----------
def gen_angles(adj):
    """All unique j-centered angles i-j-k (i < k)."""
    out = []
    for j, nbrs in adj.items():
        nb = sorted(nbrs)
        for ix in range(len(nb)):
            for kx in range(ix + 1, len(nb)):
                out.append((nb[ix], j, nb[kx]))
    return out


def gen_dihedrals(adj):
    """All unique dihedrals i-j-k-l along bond j-k (j < k for canonical)."""
    out = set()
    for j in adj:
        for k in adj[j]:
            if j >= k: continue
            for i in adj[j]:
                if i == k: continue
                for l in adj[k]:
                    if l == j or l == i: continue
                    out.add((i, j, k, l))
    return sorted(out)


def gen_impropers(adj, sybyl_by_id):
    """For each sp2 atom with exactly 3 neighbors: improper (center, n1, n2, n3)."""
    out = []
    for c, nbrs in adj.items():
        if sybyl_by_id.get(c) not in SP2_SYBYL: continue
        nb = sorted(nbrs)
        if len(nb) != 3: continue
        out.append((c, nb[0], nb[1], nb[2]))
    return out


# ---------- main ----------
def main():
    if len(sys.argv) < 2:
        print("Usage: 05_crystal_align.py <workdir>", file=sys.stderr); sys.exit(1)
    WORKDIR = os.path.realpath(sys.argv[1])
    OUT_DIR = os.path.join(WORKDIR, "01_ff_generation", "crystal_aligned")
    os.makedirs(OUT_DIR, exist_ok=True)

    CONFIG = json.load(open(os.path.join(WORKDIR, "input", "config.json")))
    HEAD = int(CONFIG["head_atom_id"])
    TAIL = int(CONFIG["tail_atom_id"])
    MONO_MOL2 = os.path.join(WORKDIR, "input", "polymer.mol2")

    atoms, bonds = parse_mol2(MONO_MOL2)
    N = len(atoms)
    sybyl_by_id = {a["id"]: a["sybyl"] for a in atoms}

    # Bond adjacency on original monomer numbering
    adj_orig = defaultdict(set)
    for a, b in bonds:
        adj_orig[a].add(b); adj_orig[b].add(a)

    # Find anchors
    head_nbrs = [x for x in adj_orig[HEAD] if x != TAIL]
    tail_nbrs = [x for x in adj_orig[TAIL] if x != HEAD]
    if len(head_nbrs) != 1:
        print(f"ERROR: head atom {HEAD} has {len(head_nbrs)} non-tail neighbors (expected 1)", file=sys.stderr); sys.exit(1)
    if len(tail_nbrs) != 1:
        print(f"ERROR: tail atom {TAIL} has {len(tail_nbrs)} non-head neighbors (expected 1)", file=sys.stderr); sys.exit(1)
    anchor_head = head_nbrs[0]
    anchor_tail = tail_nbrs[0]
    print(f"  anchor_head (atom bonded to head H {HEAD}) = monomer atom {anchor_head}")
    print(f"  anchor_tail (atom bonded to tail H {TAIL}) = monomer atom {anchor_tail}")

    # Build kept atom list and renumbering
    kept_old_ids = [a["id"] for a in atoms if a["id"] != HEAD and a["id"] != TAIL]
    old_to_new = {old: i + 1 for i, old in enumerate(kept_old_ids)}
    new_to_old = {v: k for k, v in old_to_new.items()}

    # Build adjacency on NEW numbering, with PBC bond added
    adj_new = defaultdict(set)
    for a, b in bonds:
        if a in (HEAD, TAIL) or b in (HEAD, TAIL): continue
        na, nb = old_to_new[a], old_to_new[b]
        adj_new[na].add(nb); adj_new[nb].add(na)
    # PBC bond between anchors
    a_head_new = old_to_new[anchor_head]
    a_tail_new = old_to_new[anchor_tail]
    adj_new[a_head_new].add(a_tail_new)
    adj_new[a_tail_new].add(a_head_new)

    # Coords: translate so anchor_head at origin, then rotate
    coords = {old_to_new[a["id"]]: [a["x"], a["y"], a["z"]] for a in atoms if a["id"] in old_to_new}
    origin = list(coords[a_head_new])
    for k in coords:
        coords[k] = sub(coords[k], origin)
    v_axis = sub(coords[a_tail_new], coords[a_head_new])  # = coords[a_tail_new] now
    R = rotation_to_align(v_axis, [1.0, 0.0, 0.0])
    for k in coords:
        coords[k] = matvec(R, coords[k])

    # Translate atoms so anchor_head sits inside box (e.g., x=0)
    # (already there after rotation since anchor_head was origin)

    # X box: lock to Dx + PBC_BOND_LENGTH so PBC bond is correct.
    # Any atoms with x outside [0, Lx] get WRAPPED (periodic system; safe).
    Dx = coords[a_tail_new][0] - coords[a_head_new][0]
    x_lo = 0.0
    x_hi = Dx + PBC_BOND_LENGTH
    Lx = x_hi - x_lo
    for k in coords:
        x = coords[k][0]
        # wrap to [0, Lx)
        coords[k][0] = x - Lx * math.floor(x / Lx)
    ys = [c[1] for c in coords.values()]
    zs = [c[2] for c in coords.values()]
    y_lo = min(ys) - BOX_PADDING_YZ
    y_hi = max(ys) + BOX_PADDING_YZ
    z_lo = min(zs) - BOX_PADDING_YZ
    z_hi = max(zs) + BOX_PADDING_YZ

    # Topology generation
    angles = gen_angles(adj_new)
    dihedrals = gen_dihedrals(adj_new)
    # Need sybyl on NEW numbering for impropers
    sybyl_new = {old_to_new[a["id"]]: a["sybyl"] for a in atoms if a["id"] in old_to_new}
    impropers = gen_impropers(adj_new, sybyl_new)

    # Bond list (sorted, unique)
    bond_list = set()
    for j in adj_new:
        for k in adj_new[j]:
            if j < k:
                bond_list.add((j, k))
    bond_list = sorted(bond_list)

    # Overlap check
    overlaps = []
    new_ids = sorted(coords.keys())
    for i in range(len(new_ids)):
        for j in range(i + 1, len(new_ids)):
            a, b = new_ids[i], new_ids[j]
            if b in adj_new[a]: continue  # bonded
            d = norm(sub(coords[a], coords[b]))
            if d < OVERLAP_THRESHOLD:
                overlaps.append((a, b, round(d, 3)))

    # --------- Write raw_geom.data ---------
    N_ATOMS = len(kept_old_ids)
    # PBC bond length: minimum image of (anchor_tail - anchor_head)
    dx = coords[a_tail_new][0] - coords[a_head_new][0]
    dx -= Lx * round(dx / Lx)
    dy = coords[a_tail_new][1] - coords[a_head_new][1]
    dz = coords[a_tail_new][2] - coords[a_head_new][2]
    pbc_actual = math.sqrt(dx*dx + dy*dy + dz*dz)

    out_lines = []
    out_lines.append("# raw geometry from 05_crystal_align.py (no coeffs)")
    out_lines.append("")
    out_lines.append(f"{N_ATOMS} atoms")
    out_lines.append(f"{len(bond_list)} bonds")
    out_lines.append(f"{len(angles)} angles")
    out_lines.append(f"{len(dihedrals)} dihedrals")
    out_lines.append(f"{len(impropers)} impropers")
    out_lines.append("")
    out_lines.append("1 atom types")
    out_lines.append("1 bond types")
    out_lines.append("1 angle types")
    out_lines.append("1 dihedral types")
    out_lines.append("1 improper types")
    out_lines.append("")
    out_lines.append(f"{x_lo:.6f} {x_hi:.6f} xlo xhi")
    out_lines.append(f"{y_lo:.6f} {y_hi:.6f} ylo yhi")
    out_lines.append(f"{z_lo:.6f} {z_hi:.6f} zlo zhi")
    out_lines.append("")
    out_lines.append("Masses")
    out_lines.append("")
    out_lines.append("1 1.000000 # placeholder")
    out_lines.append("")
    out_lines.append("Atoms # full")
    out_lines.append("")
    name_by_old = {a["id"]: a["name"] for a in atoms}
    sybyl_by_old = {a["id"]: a["sybyl"] for a in atoms}
    for new_id in new_ids:
        old = new_to_old[new_id]
        c = coords[new_id]
        out_lines.append(
            f"{new_id} 1 1 0.000000 {c[0]:.6f} {c[1]:.6f} {c[2]:.6f}  "
            f"# monomer_id={old} {name_by_old[old]} {sybyl_by_old[old]}"
        )
    out_lines.append("")
    out_lines.append("Bonds")
    out_lines.append("")
    for i, (a, b) in enumerate(bond_list, 1):
        mark = "  # PBC" if (a == a_head_new and b == a_tail_new) or (a == a_tail_new and b == a_head_new) else ""
        out_lines.append(f"{i} 1 {a} {b}{mark}")
    out_lines.append("")
    out_lines.append("Angles")
    out_lines.append("")
    for i, (a, b, c) in enumerate(angles, 1):
        out_lines.append(f"{i} 1 {a} {b} {c}")
    out_lines.append("")
    out_lines.append("Dihedrals")
    out_lines.append("")
    for i, (a, b, c, d) in enumerate(dihedrals, 1):
        out_lines.append(f"{i} 1 {a} {b} {c} {d}")
    out_lines.append("")
    out_lines.append("Impropers")
    out_lines.append("")
    for i, (a, b, c, d) in enumerate(impropers, 1):
        out_lines.append(f"{i} 1 {a} {b} {c} {d}")
    out_lines.append("")

    with open(os.path.join(OUT_DIR, "raw_geom.data"), "w") as fh:
        fh.write("\n".join(out_lines))

    # --------- Write atom_monomer_map.json ---------
    with open(os.path.join(OUT_DIR, "atom_monomer_map.json"), "w") as fh:
        json.dump({str(k): v for k, v in new_to_old.items()}, fh, indent=2)

    # --------- Write geom_meta.json ---------
    meta = {
        "anchor_head_new_id": a_head_new,
        "anchor_tail_new_id": a_tail_new,
        "anchor_head_original_monomer_id": anchor_head,
        "anchor_tail_original_monomer_id": anchor_tail,
        "box": {"xlo": x_lo, "xhi": x_hi, "ylo": y_lo, "yhi": y_hi, "zlo": z_lo, "zhi": z_hi},
        "Lx": x_hi - x_lo, "Ly": y_hi - y_lo, "Lz": z_hi - z_lo,
        "PBC_bond_length_actual": round(pbc_actual, 6),
        "PBC_bond_length_target": PBC_BOND_LENGTH,
        "anchor_head_coord": [round(x, 6) for x in coords[a_head_new]],
        "anchor_tail_coord": [round(x, 6) for x in coords[a_tail_new]],
    }
    with open(os.path.join(OUT_DIR, "geom_meta.json"), "w") as fh:
        json.dump(meta, fh, indent=2)

    # --------- STATUS.json ---------
    pbc_in_range = abs(pbc_actual - PBC_BOND_LENGTH) <= 0.05
    status = {
        "status": "PASS" if pbc_in_range and not overlaps else "FAIL",
        "n_atoms": N_ATOMS,
        "n_bonds": len(bond_list),
        "n_angles": len(angles),
        "n_dihedrals": len(dihedrals),
        "n_impropers": len(impropers),
        "PBC_bond_actual": round(pbc_actual, 4),
        "PBC_bond_target": PBC_BOND_LENGTH,
        "overlaps_count": len(overlaps),
        "overlaps_first5": overlaps[:5],
        "box_Lx": round(x_hi - x_lo, 4),
    }
    with open(os.path.join(OUT_DIR, "STATUS.json"), "w") as fh:
        json.dump(status, fh, indent=2)
    print(json.dumps(status, indent=2))
    if status["status"] == "FAIL":
        sys.exit(1)


if __name__ == "__main__":
    main()
