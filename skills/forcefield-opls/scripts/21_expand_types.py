#!/usr/bin/env python3
"""21_expand_types.py — expand a compressed LAMMPS data file so that every
atom has its own unique atom type, bond/angle/dihedral/improper types are
unique per instance. Used to prepare a stitched-fragmented file for
re-compression via 06_index_merge.py (which requires one-atom-per-type
input, the same form LigParGen emits for a whole molecule).

The expansion copies each instance's coefficient into a freshly numbered
type so the physics is unchanged — only the type bookkeeping becomes
"blown up". 06_index_merge can then apply whole-molecule chem-env naming.

Usage:
    21_expand_types.py <in.lmp> <out.lmp>
"""
import re
import sys
from collections import OrderedDict


def read_lmp(path):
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
    def block(start):
        out = []
        j = start
        if j is None: return out
        while j < len(lines):
            s = lines[j].strip()
            if not s: j += 1; continue
            if s[0].isalpha(): break
            out.append(s); j += 1
        return out

    masses = {}
    for row in block(find('Masses')):
        p = row.split('#')[0].split()
        if p and p[0].isdigit():
            masses[int(p[0])] = float(p[1])
    pair = {}
    for row in block(find('Pair Coeffs')):
        p = row.split('#')[0].split()
        if p and p[0].isdigit():
            pair[int(p[0])] = tuple(p[1:])
    bondc = {}
    for row in block(find('Bond Coeffs')):
        p = row.split('#')[0].split()
        if p and p[0].isdigit():
            bondc[int(p[0])] = tuple(p[1:])
    anglec = {}
    for row in block(find('Angle Coeffs')):
        p = row.split('#')[0].split()
        if p and p[0].isdigit():
            anglec[int(p[0])] = tuple(p[1:])
    dihc = {}
    for row in block(find('Dihedral Coeffs')):
        p = row.split('#')[0].split()
        if p and p[0].isdigit():
            dihc[int(p[0])] = tuple(p[1:])
    impc = {}
    for row in block(find('Improper Coeffs')):
        p = row.split('#')[0].split()
        if p and p[0].isdigit():
            impc[int(p[0])] = tuple(p[1:])
    atoms = []  # list of (aid, mol, tid, q, x, y, z)
    for row in block(find('Atoms')):
        p = row.split('#')[0].split()
        if len(p) >= 7 and p[0].isdigit():
            atoms.append((int(p[0]), int(p[1]), int(p[2]),
                          float(p[3]), float(p[4]), float(p[5]), float(p[6])))

    def read_bonded(sec, n):
        out = []
        for row in block(find(sec)):
            p = row.split()
            if len(p) >= 2 + n and p[0].isdigit():
                out.append((int(p[0]), int(p[1]),
                            tuple(int(x) for x in p[2:2 + n])))
        return out
    bonds = read_bonded('Bonds', 2)
    angles = read_bonded('Angles', 3)
    dihs = read_bonded('Dihedrals', 4)
    imps = read_bonded('Impropers', 4)
    box = {}
    for line in lines:
        for k in ('xlo xhi', 'ylo yhi', 'zlo zhi'):
            if k in line:
                p = line.split()
                box[k.split()[0]] = float(p[0]); box[k.split()[1]] = float(p[1])
    return dict(masses=masses, pair=pair, bondc=bondc, anglec=anglec,
                dihc=dihc, impc=impc, atoms=atoms,
                bonds=bonds, angles=angles, dihs=dihs, imps=imps, box=box)


def expand(lmp):
    """Give every atom its own type, every bonded instance its own type."""
    new_masses = {}
    new_pair = {}
    atom_new_tid = {}
    for idx, (aid, mol, tid, q, x, y, z) in enumerate(lmp['atoms'], 1):
        atom_new_tid[aid] = idx
        new_masses[idx] = lmp['masses'][tid]
        new_pair[idx] = lmp['pair'][tid]
    new_bondc, new_bonds = {}, []
    for i, (_, tid, ids) in enumerate(lmp['bonds'], 1):
        new_bondc[i] = lmp['bondc'][tid]
        new_bonds.append((i, i, ids))
    new_anglec, new_angles = {}, []
    for i, (_, tid, ids) in enumerate(lmp['angles'], 1):
        new_anglec[i] = lmp['anglec'][tid]
        new_angles.append((i, i, ids))
    new_dihc, new_dihs = {}, []
    for i, (_, tid, ids) in enumerate(lmp['dihs'], 1):
        new_dihc[i] = lmp['dihc'][tid]
        new_dihs.append((i, i, ids))
    new_impc, new_imps = {}, []
    for i, (_, tid, ids) in enumerate(lmp['imps'], 1):
        new_impc[i] = lmp['impc'][tid]
        new_imps.append((i, i, ids))
    return dict(masses=new_masses, pair=new_pair, bondc=new_bondc,
                anglec=new_anglec, dihc=new_dihc, impc=new_impc,
                atoms=[(aid, mol, atom_new_tid[aid], q, x, y, z)
                       for aid, mol, tid, q, x, y, z in lmp['atoms']],
                bonds=new_bonds, angles=new_angles, dihs=new_dihs,
                imps=new_imps, box=lmp['box'])


def write_lmp(path, lmp):
    a = lmp
    with open(path, 'w') as f:
        f.write('LAMMPS data file (expanded by 21_expand_types.py)\n\n')
        f.write(f' {len(a["atoms"])} atoms\n')
        f.write(f' {len(a["bonds"])} bonds\n')
        f.write(f' {len(a["angles"])} angles\n')
        f.write(f' {len(a["dihs"])} dihedrals\n')
        f.write(f' {len(a["imps"])} impropers\n\n')
        f.write(f' {len(a["masses"])} atom types\n')
        f.write(f' {len(a["bondc"])} bond types\n')
        f.write(f' {len(a["anglec"])} angle types\n')
        f.write(f' {len(a["dihc"])} dihedral types\n')
        f.write(f' {len(a["impc"])} improper types\n\n')
        b = a['box']
        f.write(f' {b["xlo"]:.6f} {b["xhi"]:.6f} xlo xhi\n')
        f.write(f' {b["ylo"]:.6f} {b["yhi"]:.6f} ylo yhi\n')
        f.write(f' {b["zlo"]:.6f} {b["zhi"]:.6f} zlo zhi\n\n')
        f.write('Masses\n\n')
        for tid in sorted(a['masses']):
            f.write(f' {tid} {a["masses"][tid]}\n')
        for label, d in [('Pair', a['pair']),
                          ('Bond', a['bondc']),
                          ('Angle', a['anglec']),
                          ('Dihedral', a['dihc']),
                          ('Improper', a['impc'])]:
            f.write(f'\n{label} Coeffs\n\n')
            for tid in sorted(d):
                f.write(f' {tid} {" ".join(d[tid])}\n')
        f.write('\nAtoms\n\n')
        for aid, mol, tid, q, x, y, z in a['atoms']:
            f.write(f' {aid} {mol} {tid} {q:.6f} {x:.6f} {y:.6f} {z:.6f}\n')
        for label, items, n in [('Bonds', a['bonds'], 2),
                                 ('Angles', a['angles'], 3),
                                 ('Dihedrals', a['dihs'], 4),
                                 ('Impropers', a['imps'], 4)]:
            f.write(f'\n{label}\n\n')
            for idx, tid, ids in items:
                f.write(f' {idx} {tid} {" ".join(str(x) for x in ids)}\n')


def main():
    lmp = read_lmp(sys.argv[1])
    exp = expand(lmp)
    write_lmp(sys.argv[2], exp)
    print(f'# expanded: {len(lmp["atoms"])} atoms, now {len(exp["masses"])} atom types '
          f'({len(exp["bondc"])} bond types, {len(exp["anglec"])} angle types, '
          f'{len(exp["dihc"])} dihedral types, {len(exp["impc"])} improper types)')


if __name__ == '__main__':
    main()
