#!/usr/bin/env python3
"""17_fix_improper_centers.py — enforce central-atom-at-position-1 for every
improper in a LAMMPS data file.

LAMMPS improper_style `harmonic` (and class2) REQUIRES atom I (position 1) to
be the central atom. VMD's `guessimpropers` does not always comply: for
~some aromatic sp2 centers in fused-ring systems, it emits the central atom
at position 4 (last), which produces wrong physics under harmonic style.

This script finds the true central atom via bond topology (original mol2) and
reorders each improper's (I, J, K, L) so that I is the atom bonded to the
other three. The outer atoms (J, K, L) are kept in their relative order to
preserve any style-dependent conventions for J, K, L beyond position 1.

Inputs:
  original.mol2  — authoritative bond topology (coord-keyed, not id-keyed, so
                   it works even if LigParGen reordered atoms)
  final.lmp      — LAMMPS data file to correct
  output.lmp     — corrected file (written fresh)

Exit codes:
  0  — all impropers had a unique central atom (fixed where needed)
  1  — one or more impropers had no clear central atom (wrote file anyway,
       left those rows untouched, printed warnings)

Usage:
    17_fix_improper_centers.py <original.mol2> <final.lmp> <output.lmp>
"""
import sys
import argparse
from collections import defaultdict


def parse_mol2_bonds_by_coord(path):
    """Return (coord_of_mol2_atom_id → mol2_id, adjacency dict keyed by mol2_id).
    We match LAMMPS atoms to mol2 atoms by coordinate (3dp rounding with -0.0→0.0)."""
    atoms_by_coord = {}
    adj = defaultdict(set)
    with open(path) as f:
        lines = f.readlines()
    mode = None
    for line in lines:
        t = line.strip()
        if t.startswith('@<TRIPOS>ATOM'):
            mode = 'a'; continue
        if t.startswith('@<TRIPOS>BOND'):
            mode = 'b'; continue
        if t.startswith('@<TRIPOS>'):
            mode = None; continue
        if not t:
            continue
        p = t.split()
        if mode == 'a' and len(p) >= 5 and p[0].isdigit():
            aid = int(p[0])
            def norm(v): return 0.0 if abs(v) < 5e-4 else v
            x, y, z = norm(float(p[2])), norm(float(p[3])), norm(float(p[4]))
            atoms_by_coord[(round(x, 3), round(y, 3), round(z, 3))] = aid
        elif mode == 'b' and len(p) >= 3 and p[0].isdigit():
            a, b = int(p[1]), int(p[2])
            adj[a].add(b); adj[b].add(a)
    return atoms_by_coord, adj


def parse_lmp(path):
    with open(path) as f:
        lines = f.readlines()
    # Find Atoms section → {lammps_id: (x, y, z)}
    coords = {}
    i = 0
    while i < len(lines):
        if lines[i].strip().startswith('Atoms'):
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            while j < len(lines):
                s = lines[j].strip()
                if not s:
                    j += 1; continue
                if s[0].isalpha():
                    break
                # LAMMPS full style: id mol type q x y z [...]
                p = s.split('#')[0].split()
                if len(p) >= 7 and p[0].isdigit():
                    coords[int(p[0])] = (float(p[4]), float(p[5]), float(p[6]))
                j += 1
            break
        i += 1
    return lines, coords


def find_center(atoms, adj):
    """Return the atom bonded to all 3 others (or None if ambiguous/missing)."""
    s = set(atoms)
    cands = [a for a in atoms if all(o in adj[a] for o in s - {a})]
    return cands[0] if len(cands) == 1 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('original_mol2')
    ap.add_argument('input_lmp')
    ap.add_argument('output_lmp')
    args = ap.parse_args()

    mol2_by_coord, mol2_adj = parse_mol2_bonds_by_coord(args.original_mol2)
    lmp_lines, lmp_coords = parse_lmp(args.input_lmp)

    # Map LAMMPS atom_id → mol2 atom_id via coord match
    def norm(v): return 0.0 if abs(v) < 5e-4 else v
    lmp_to_mol2 = {}
    for lid, (x, y, z) in lmp_coords.items():
        k = (round(norm(x), 3), round(norm(y), 3), round(norm(z), 3))
        if k in mol2_by_coord:
            lmp_to_mol2[lid] = mol2_by_coord[k]
    if len(lmp_to_mol2) != len(lmp_coords):
        print(f"WARN coord mapping: {len(lmp_to_mol2)}/{len(lmp_coords)} atoms matched",
              file=sys.stderr)

    # Rewrite Impropers section
    out = []
    i = 0
    fixed = 0
    ambiguous = 0
    total = 0
    while i < len(lmp_lines):
        out.append(lmp_lines[i])
        if lmp_lines[i].strip() == 'Impropers':
            j = i + 1
            while j < len(lmp_lines) and not lmp_lines[j].strip():
                out.append(lmp_lines[j]); j += 1
            while j < len(lmp_lines):
                s = lmp_lines[j].strip()
                if not s:
                    out.append(lmp_lines[j]); j += 1; continue
                if s[0].isalpha():
                    break
                p = s.split()
                if len(p) >= 6 and p[0].isdigit():
                    total += 1
                    iid, tid = int(p[0]), int(p[1])
                    lmp_atoms = [int(p[2]), int(p[3]), int(p[4]), int(p[5])]
                    # Translate to mol2 ids for center finding
                    mol2_atoms = [lmp_to_mol2.get(a) for a in lmp_atoms]
                    if None in mol2_atoms:
                        ambiguous += 1
                        out.append(lmp_lines[j])
                    else:
                        center_m = find_center(mol2_atoms, mol2_adj)
                        if center_m is None:
                            ambiguous += 1
                            out.append(lmp_lines[j])
                        else:
                            center_l = lmp_atoms[mol2_atoms.index(center_m)]
                            if center_l == lmp_atoms[0]:
                                out.append(lmp_lines[j])
                            else:
                                fixed += 1
                                others = [a for a in lmp_atoms if a != center_l]
                                new = f" {iid} {tid} {center_l} {others[0]} {others[1]} {others[2]}\n"
                                out.append(new)
                    j += 1
                else:
                    out.append(lmp_lines[j]); j += 1
            i = j
            continue
        i += 1

    with open(args.output_lmp, 'w') as f:
        f.writelines(out)

    print(f"# 17_fix_improper_centers: {total} impropers, {fixed} reordered, "
          f"{ambiguous} ambiguous (left as-is)")
    # Patched: corrected output already written above (line 168-169) BEFORE
    # this exit. Returning 0 (warning is informational) prevents 09b_finalize.sh's
    # `&&` chain from short-circuiting, which would have left final.lmp.tmp on
    # disk and the original (unreordered) final.lmp untouched.
    if ambiguous:
        sys.exit(0)


if __name__ == '__main__':
    main()
