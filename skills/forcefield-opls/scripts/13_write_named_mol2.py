#!/usr/bin/env python3
"""
13_write_named_mol2.py — write a human-readable mol2 alongside the final .lmp.

Visual-verification companion for the stitched LAMMPS data file. The produced
mol2 has:
  - 3D coordinates from the final .lmp (identical to input mol2 geometry)
  - atom NAMES = the chem-env names assigned by the compressor (e.g. WHO_C7)
  - SYBYL atom types from the original input mol2
  - bond orders from the original input mol2 (preserves aromaticity)
  - charges from the final .lmp

Load this in Materials Studio / VMD / Avogadro to verify structure + see
which OPLS-AA type each atom has at a glance (cross-ref with FF.txt).

Usage:
    13_write_named_mol2.py <final.lmp> <original_input.mol2> <output.mol2>
"""
import sys
import argparse
import re
from pathlib import Path


def parse_final_lmp(path):
    """Pull out atoms (with charges + type ids) and type-name map from Pair Coeffs."""
    atoms = {}                 # aid → {mol, type_id, q, x, y, z}
    type_name = {}             # type_id → chem-env name
    with open(path) as f:
        lines = f.readlines()

    # Parse Pair Coeffs for type names (trailing # NAME comments)
    in_pair = False
    for line in lines:
        s = line.strip()
        if s.startswith('Pair Coeffs'):
            in_pair = True
            continue
        if in_pair:
            if not s:
                if type_name:
                    in_pair = False
                continue
            if s and s.split()[0].isdigit() and '#' in s:
                tid = int(s.split()[0])
                name = s.split('#', 1)[1].strip()
                type_name[tid] = name

    # Parse Atoms section
    in_atoms = False
    for line in lines:
        s = line.strip()
        if s.startswith('Atoms'):
            in_atoms = True
            continue
        if in_atoms:
            if not s:
                if atoms:
                    break
                continue
            p = s.split()
            if len(p) >= 7 and p[0].isdigit():
                atoms[int(p[0])] = {
                    'mol': int(p[1]), 'type_id': int(p[2]), 'q': float(p[3]),
                    'x': float(p[4]), 'y': float(p[5]), 'z': float(p[6]),
                }
    return atoms, type_name


def parse_mol2_bonds_and_sybyl(path):
    """Return (sybyl_per_atom_id, bonds_list) — bonds_list of dicts."""
    sybyl = {}
    bonds = []
    sec = None
    for line in open(path):
        t = line.strip()
        if t.startswith('@<TRIPOS>'):
            sec = t[len('@<TRIPOS>'):].strip()
            continue
        if not t:
            continue
        if sec == 'ATOM':
            p = t.split()
            if len(p) >= 6 and p[0].isdigit():
                sybyl[int(p[0])] = p[5]
        elif sec == 'BOND':
            p = t.split()
            if len(p) >= 4 and p[0].isdigit():
                bonds.append({'a': int(p[1]), 'b': int(p[2]), 'order': p[3]})
    return sybyl, bonds


def write_named_mol2(atoms, type_name, sybyl, bonds, out_path, title='stitched'):
    n_atoms = len(atoms)
    n_bonds = len(bonds)
    with open(out_path, 'w') as f:
        f.write(f'# Named mol2 written by 13_write_named_mol2.py\n')
        f.write('@<TRIPOS>MOLECULE\n')
        f.write(f'{title}\n')
        f.write(f' {n_atoms} {n_bonds} 0 0 0\n')
        f.write('SMALL\nUSER_CHARGES\n\n')
        f.write('@<TRIPOS>ATOM\n')
        for aid in sorted(atoms.keys()):
            a = atoms[aid]
            name = type_name.get(a['type_id'], f'T{a["type_id"]}')
            # mol2 atom-name col should be <=8 chars for most readers; trim if needed
            name_out = name if len(name) <= 8 else name[:8]
            sybyl_out = sybyl.get(aid, 'X')
            f.write(f' {aid:6d} {name_out:<8s} '
                    f'{a["x"]:12.6f} {a["y"]:12.6f} {a["z"]:12.6f} '
                    f'{sybyl_out:<8s} 1 RES {a["q"]:.6f}\n')
        f.write('@<TRIPOS>BOND\n')
        for i, b in enumerate(bonds, 1):
            f.write(f' {i:6d} {b["a"]:6d} {b["b"]:6d} {b["order"]}\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('final_lmp')
    ap.add_argument('original_mol2')
    ap.add_argument('output_mol2')
    args = ap.parse_args()

    atoms, type_name = parse_final_lmp(args.final_lmp)
    sybyl, bonds = parse_mol2_bonds_and_sybyl(args.original_mol2)
    title = Path(args.output_mol2).stem
    write_named_mol2(atoms, type_name, sybyl, bonds, args.output_mol2, title)
    print(f'# wrote {len(atoms)} atoms, {len(bonds)} bonds → {args.output_mol2}')
    missing = [tid for tid in set(a['type_id'] for a in atoms.values())
               if tid not in type_name]
    if missing:
        print(f'# WARNING: {len(missing)} type ids missing names (used T<id>): '
              f'{missing[:5]}')


if __name__ == '__main__':
    main()
