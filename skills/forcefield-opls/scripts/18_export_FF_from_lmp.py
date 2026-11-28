#!/usr/bin/env python3
"""18_export_FF_from_lmp.py — extract a single, name-keyed FF.txt from a
stitched LAMMPS data file (final.lmp).

Input: `final.lmp` from either the whole or fragmented path of the
forcefield-opls. The file has atom chem-env names in Pair Coeffs comments
(always) and optionally in bonded-section comments (whole path only).

This script derives the chem-env name tuple for every bond / angle /
dihedral / improper type by:
  1. Parse Pair Coeffs → type_id → chem-env name.
  2. Parse Atoms      → atom_id → type_id (→ name via step 1).
  3. For every bonded instance, translate its atom IDs to names; group by
     type_id; emit one FF.txt line per type with coefficients + name tuple.

Both whole and fragmented paths produce identical bond/angle/dih/imp
coefficients (verified by LAMMPS single-point); the extracted FF.txt is
therefore the authoritative name-keyed table for either output.

Usage:
    18_export_FF_from_lmp.py <final.lmp> <FF_out.txt>

Output is a text file in the same format as the compressor's FF.txt:
    # Pair Coeffs
    ### merged
    <coefs> # <name>
    ...
    # Bond Coeffs
    ### merged
    <coefs> # <nameA>-<nameB>
    ...
"""
import re
import sys
from collections import OrderedDict


def parse_final_lmp(path):
    with open(path) as f:
        lines = f.readlines()
    def find(sec):
        for i, l in enumerate(lines):
            s = l.strip()
            if s == sec or s.startswith(sec + ' ') or s.startswith(sec + '\t'):
                j = i + 1
                while j < len(lines) and not lines[j].strip():
                    j += 1
                return j
        return None

    def read_block(start):
        if start is None: return []
        out = []
        j = start
        while j < len(lines):
            s = lines[j].strip()
            if not s:
                j += 1; continue
            if s[0].isalpha():
                break
            out.append(s)
            j += 1
        return out

    # Pair Coeffs: tid coefs... # name
    type_name = {}
    pair_coefs = {}
    for row in read_block(find('Pair Coeffs')):
        m = re.match(r'(\d+)\s+([^#]+?)(?:\s*#\s*(\S+))?\s*$', row)
        if m:
            tid = int(m.group(1))
            coefs = m.group(2).split()
            type_name[tid] = m.group(3) or ''
            pair_coefs[tid] = coefs

    # Atoms — id mol type q x y z ...
    atom_type = {}
    for row in read_block(find('Atoms')):
        p = row.split('#')[0].split()
        if len(p) >= 3 and p[0].isdigit():
            atom_type[int(p[0])] = int(p[2])

    def read_bonded(sec_coef, sec_inst, n_atoms):
        coef = {}
        for row in read_block(find(sec_coef)):
            p = row.split('#')[0].split()
            if p and p[0].isdigit():
                coef[int(p[0])] = p[1:]
        inst = {}  # type_id → representative tuple of atom_ids
        for row in read_block(find(sec_inst)):
            p = row.split('#')[0].split()
            if len(p) >= 2 + n_atoms and p[0].isdigit():
                tid = int(p[1])
                atoms = tuple(int(x) for x in p[2:2 + n_atoms])
                inst.setdefault(tid, atoms)
        return coef, inst

    bond_c,  bond_i  = read_bonded('Bond Coeffs',     'Bonds',     2)
    angle_c, angle_i = read_bonded('Angle Coeffs',    'Angles',    3)
    dih_c,   dih_i   = read_bonded('Dihedral Coeffs', 'Dihedrals', 4)
    imp_c,   imp_i   = read_bonded('Improper Coeffs', 'Impropers', 4)
    return (type_name, pair_coefs, atom_type,
            bond_c, bond_i, angle_c, angle_i, dih_c, dih_i, imp_c, imp_i)


def names_for(atom_ids, atom_type, type_name):
    return tuple(type_name.get(atom_type.get(a, -1), f'?{a}') for a in atom_ids)


def write_ff(path, data):
    (type_name, pair_coefs, atom_type,
     bond_c, bond_i, angle_c, angle_i, dih_c, dih_i, imp_c, imp_i) = data
    with open(path, 'w') as f:
        f.write('# Pair Coeffs\n\n### merged\n')
        for tid in sorted(pair_coefs):
            coefs = ' '.join(pair_coefs[tid])
            name = type_name.get(tid, '')
            f.write(f'{coefs} # {name}\n')
        for label, coef, inst, n in [('Bond', bond_c, bond_i, 2),
                                      ('Angle', angle_c, angle_i, 3),
                                      ('Dihedral', dih_c, dih_i, 4),
                                      ('Improper', imp_c, imp_i, 4)]:
            f.write(f'\n# {label} Coeffs\n\n### merged\n')
            for tid in sorted(coef):
                coefs = ' '.join(coef[tid])
                atoms = inst.get(tid)
                if atoms:
                    names = names_for(atoms, atom_type, type_name)
                    name_str = '-'.join(names)
                else:
                    name_str = '(unused)'
                f.write(f'{coefs} # {name_str}\n')


def main():
    if len(sys.argv) != 3:
        sys.exit('Usage: 18_export_FF_from_lmp.py <final.lmp> <FF_out.txt>')
    data = parse_final_lmp(sys.argv[1])
    write_ff(sys.argv[2], data)
    print(f'# extracted FF from {sys.argv[1]} → {sys.argv[2]}')
    tn, pc, _, bc, _, ac, _, dc, _, ic, _ = data
    print(f'#   types: pair={len(pc)} bond={len(bc)} angle={len(ac)} '
          f'dihedral={len(dc)} improper={len(ic)}')


if __name__ == '__main__':
    main()
