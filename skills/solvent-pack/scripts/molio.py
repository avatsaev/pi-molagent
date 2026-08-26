#!/usr/bin/env python3
"""
Format-preserving molecule I/O for solvent-pack.

Reads mol2, pdb and xyz into the dict shape that
``packer_core.parse_lammps_data()`` returns, so the packing engine never learns
the file format. Writes the packed system back out in the format it came from,
restoring atom names, atom types, bond orders and residue fields from the
template molecule.

Pure stdlib. No force field is invented: a molecule read from mol2/pdb/xyz
carries empty Coeffs, which is why such a system can never be written as a
LAMMPS data file.
"""

import os
import re
import sys

# Atomic masses, IUPAC 2021 standard atomic weights, amu.
# Needed only so a density can be converted to a box edge or a count.
ATOMIC_MASS = {
    'H': 1.008, 'He': 4.0026, 'Li': 6.94, 'Be': 9.0122, 'B': 10.81,
    'C': 12.011, 'N': 14.007, 'O': 15.999, 'F': 18.998, 'Ne': 20.180,
    'Na': 22.990, 'Mg': 24.305, 'Al': 26.982, 'Si': 28.085, 'P': 30.974,
    'S': 32.06, 'Cl': 35.45, 'Ar': 39.95, 'K': 39.098, 'Ca': 40.078,
    'Sc': 44.956, 'Ti': 47.867, 'V': 50.942, 'Cr': 51.996, 'Mn': 54.938,
    'Fe': 55.845, 'Co': 58.933, 'Ni': 58.693, 'Cu': 63.546, 'Zn': 65.38,
    'Ga': 69.723, 'Ge': 72.630, 'As': 74.922, 'Se': 78.971, 'Br': 79.904,
    'Kr': 83.798, 'Rb': 85.468, 'Sr': 87.62, 'Y': 88.906, 'Zr': 91.224,
    'Nb': 92.906, 'Mo': 95.95, 'Ru': 101.07, 'Rh': 102.91, 'Pd': 106.42,
    'Ag': 107.87, 'Cd': 112.41, 'In': 114.82, 'Sn': 118.71, 'Sb': 121.76,
    'Te': 127.60, 'I': 126.90, 'Xe': 131.29, 'Cs': 132.91, 'Ba': 137.33,
    'Pt': 195.08, 'Au': 196.97, 'Hg': 200.59, 'Tl': 204.38, 'Pb': 207.2,
    'Bi': 208.98,
}

# Two-letter symbols must be tested before one-letter ones when guessing.
_TWO_LETTER = sorted((e for e in ATOMIC_MASS if len(e) == 2), key=len, reverse=True)

GEOMETRY_FORMATS = ('mol2', 'pdb', 'xyz')
ALL_FORMATS = ('lammps',) + GEOMETRY_FORMATS

_EXT_MAP = {
    '.mol2': 'mol2',
    '.pdb': 'pdb', '.ent': 'pdb',
    '.xyz': 'xyz',
    '.data': 'lammps', '.lmp': 'lammps', '.lammps': 'lammps',
}


class FormatError(Exception):
    """Raised when a file cannot be read as the format it claims to be."""


# ----------------------------------------------------------------------
#  FORMAT DETECTION
# ----------------------------------------------------------------------

def detect_format(path):
    """Return 'lammps' | 'mol2' | 'pdb' | 'xyz' for *path*.

    Extension decides; content confirms. A file whose content contradicts its
    extension is an error, never a silent reinterpretation.
    """
    ext = os.path.splitext(path)[1].lower()
    claimed = _EXT_MAP.get(ext)

    with open(path, 'r', errors='replace') as f:
        head = [next(f, '') for _ in range(60)]
    blob = ''.join(head)

    if '@<TRIPOS>' in blob:
        found = 'mol2'
    elif re.search(r'^(ATOM  |HETATM|CRYST1)', blob, re.M):
        found = 'pdb'
    elif re.search(r'^\s*\d+\s+atoms\s*$', blob, re.M) or 'LAMMPS' in head[0]:
        found = 'lammps'
    elif _looks_like_xyz(head):
        found = 'xyz'
    else:
        found = None

    if claimed is None and found is None:
        raise FormatError(
            f"{path}: unrecognised format. Supported: .mol2, .pdb, .xyz, "
            f".data/.lmp (LAMMPS)."
        )
    if claimed and found and claimed != found:
        raise FormatError(
            f"{path}: extension says {claimed} but the content looks like "
            f"{found}. Fix the file or rename it; the packer will not guess."
        )
    return found or claimed


def _looks_like_xyz(head):
    if not head or not head[0].strip().isdigit():
        return False
    n = int(head[0].strip())
    if n < 1 or len(head) < 3:
        return False
    parts = head[2].split()
    if len(parts) < 4:
        return False
    try:
        float(parts[1]), float(parts[2]), float(parts[3])
    except ValueError:
        return False
    return True


def element_of(token):
    """Best-effort element symbol from a mol2 atom type, pdb name or xyz symbol."""
    t = token.split('.')[0].strip()
    if not t:
        return 'X'
    t = re.sub(r'[^A-Za-z]', '', t)
    if not t:
        return 'X'
    cap = t[0].upper() + t[1:].lower()
    if cap in ATOMIC_MASS:
        return cap
    for e in _TWO_LETTER:
        if cap.startswith(e):
            return e
    one = t[0].upper()
    return one if one in ATOMIC_MASS else 'X'


def mass_of(element):
    if element not in ATOMIC_MASS:
        raise FormatError(
            f"no atomic mass known for element '{element}'. A density cannot be "
            f"converted to a box without it. Give an explicit box instead."
        )
    return ATOMIC_MASS[element]


# ----------------------------------------------------------------------
#  READERS
# ----------------------------------------------------------------------

def read_molecule(path):
    """Read a geometry file into (data, meta).

    *data* is shaped exactly like ``packer_core.parse_lammps_data()`` output.
    *meta* carries everything needed to write the same format back out.
    """
    fmt = detect_format(path)
    if fmt == 'lammps':
        raise FormatError(
            "read_molecule() handles mol2/pdb/xyz only; LAMMPS data files go "
            "through packer_core.parse_lammps_data()."
        )
    reader = {'mol2': _read_mol2, 'pdb': _read_pdb, 'xyz': _read_xyz}[fmt]
    records, bonds, box = reader(path)

    if not records:
        raise FormatError(f"{path}: no atoms found.")

    # One type ID per distinct (type token, element) pair, in order of appearance.
    type_ids, masses = {}, []
    for r in records:
        key = (r['type_token'], r['element'])
        if key not in type_ids:
            type_ids[key] = len(type_ids) + 1
            masses.append((type_ids[key], mass_of(r['element']),
                           f"# {r['type_token']}"))

    atoms, atom_meta = [], []
    for i, r in enumerate(records, start=1):
        tid = type_ids[(r['type_token'], r['element'])]
        atoms.append({
            'id': i, 'mol': 1, 'type': tid, 'charge': r['charge'],
            'x': r['x'], 'y': r['y'], 'z': r['z'],
            'comment': f"# {r['name']}",
        })
        atom_meta.append(r)

    data = {
        'filename': os.path.basename(path),
        'filepath': os.path.abspath(path),
        'header': {},
        'box': box or {},
        'pair_coeffs': [], 'bond_coeffs': [], 'angle_coeffs': [],
        'dihedral_coeffs': [], 'improper_coeffs': [],
        'masses': masses,
        'atoms': atoms,
        'bonds': [{'id': k, 'type': 1, 'i': i, 'j': j}
                  for k, (i, j, _o) in enumerate(bonds, start=1)],
        'angles': [], 'dihedrals': [], 'impropers': [],
        'n_atom_types': len(type_ids),
        'n_bond_types': 1 if bonds else 0,
        'n_angle_types': 0, 'n_dihedral_types': 0, 'n_improper_types': 0,
    }
    meta = {
        'fmt': fmt,
        'source': os.path.abspath(path),
        'n_atoms': len(atoms),
        'atom_meta': atom_meta,
        'bond_meta': bonds,
        'mol_name': os.path.splitext(os.path.basename(path))[0],
    }
    return data, meta


def _read_mol2(path):
    section, records, bonds, box = None, [], [], None
    with open(path, 'r', errors='replace') as f:
        for line in f:
            s = line.strip()
            if s.startswith('@<TRIPOS>'):
                section = s[len('@<TRIPOS>'):].upper()
                continue
            if not s or section is None:
                continue
            if section == 'ATOM':
                p = s.split()
                if len(p) < 6:
                    raise FormatError(f"{path}: short ATOM line: {s!r}")
                type_token = p[5]
                records.append({
                    'name': p[1],
                    'type_token': type_token,
                    'element': element_of(type_token),
                    'x': float(p[2]), 'y': float(p[3]), 'z': float(p[4]),
                    'charge': float(p[8]) if len(p) > 8 else 0.0,
                    'subst_id': p[6] if len(p) > 6 else '1',
                    'subst_name': p[7] if len(p) > 7 else 'UNL',
                })
            elif section == 'BOND':
                p = s.split()
                if len(p) < 4:
                    raise FormatError(f"{path}: short BOND line: {s!r}")
                bonds.append((int(p[1]), int(p[2]), p[3]))
            elif section == 'CRYSIN':
                p = s.split()
                if len(p) >= 6:
                    box = _ortho_box(path, [float(v) for v in p[:6]])
                section = None
    return records, bonds, box


def _read_pdb(path):
    records, bonds, box = [], [], None
    serial_to_index = {}
    with open(path, 'r', errors='replace') as f:
        for line in f:
            rec = line[:6]
            if rec in ('ATOM  ', 'HETATM'):
                name = line[12:16].strip()
                elem = element_of(line[76:78].strip() or name)
                serial = int(line[6:11])
                serial_to_index[serial] = len(records) + 1
                records.append({
                    'name': name,
                    'type_token': elem,
                    'element': elem,
                    'x': float(line[30:38]), 'y': float(line[38:46]),
                    'z': float(line[46:54]),
                    'charge': 0.0,
                    'altloc': line[16:17],
                    'resname': line[17:20].strip() or 'UNL',
                    'chain': line[21:22].strip() or 'A',
                    'resseq': line[22:26].strip() or '1',
                    'occupancy': line[54:60].strip() or '1.00',
                    'bfactor': line[60:66].strip() or '0.00',
                    'record': rec,
                })
            elif rec == 'CONECT':
                nums = [line[i:i + 5].strip() for i in range(6, len(line.rstrip()), 5)]
                nums = [int(n) for n in nums if n.isdigit()]
                if len(nums) >= 2:
                    a = nums[0]
                    for b in nums[1:]:
                        if a < b:
                            bonds.append((a, b, '1'))
            elif rec == 'CRYST1':
                box = _ortho_box(path, [float(line[6:15]), float(line[15:24]),
                                        float(line[24:33]), float(line[33:40]),
                                        float(line[40:47]), float(line[47:54])])

    remapped = []
    for a, b, o in bonds:
        if a in serial_to_index and b in serial_to_index:
            remapped.append((serial_to_index[a], serial_to_index[b], o))
    return records, remapped, box


def _read_xyz(path):
    records = []
    with open(path, 'r', errors='replace') as f:
        lines = f.read().splitlines()
    if len(lines) < 2 or not lines[0].strip().isdigit():
        raise FormatError(f"{path}: first line must be the atom count.")
    n = int(lines[0].strip())
    comment = lines[1]
    if len(lines) < 2 + n:
        raise FormatError(f"{path}: header says {n} atoms, file has "
                          f"{max(0, len(lines) - 2)}.")
    for line in lines[2:2 + n]:
        p = line.split()
        if len(p) < 4:
            raise FormatError(f"{path}: short atom line: {line!r}")
        records.append({
            'name': p[0],
            'type_token': p[0],
            'element': element_of(p[0]),
            'x': float(p[1]), 'y': float(p[2]), 'z': float(p[3]),
            'charge': 0.0,
        })
    box = None
    m = re.search(r'Lattice="([^"]+)"', comment)
    if m:
        v = [float(x) for x in m.group(1).split()]
        if len(v) == 9:
            off = [v[1], v[2], v[3], v[5], v[6], v[7]]
            if any(abs(t) > 1e-6 for t in off):
                raise FormatError(f"{path}: non-orthorhombic Lattice in the xyz "
                                  f"comment. Triclinic boxes are not supported.")
            box = {'xlo': 0.0, 'xhi': v[0], 'ylo': 0.0, 'yhi': v[4],
                   'zlo': 0.0, 'zhi': v[8]}
    return records, [], box


def _ortho_box(path, cell):
    a, b, c, alpha, beta, gamma = cell
    if any(abs(ang - 90.0) > 1e-3 for ang in (alpha, beta, gamma)):
        raise FormatError(
            f"{path}: cell angles are {alpha}/{beta}/{gamma}. Only orthorhombic "
            f"boxes are supported; triclinic is hard-rejected across these skills."
        )
    return {'xlo': 0.0, 'xhi': a, 'ylo': 0.0, 'yhi': b, 'zlo': 0.0, 'zhi': c}


# ----------------------------------------------------------------------
#  WRITER
# ----------------------------------------------------------------------

def write_packed(combined, meta, out_path, n_mol):
    """Write a packed system back out in the template's own format.

    ``combined`` is what ``packer_core.pack_molecules()`` returns. Atoms are
    emitted contiguously per molecule, so placed atom *i* is template atom
    ``i % n_atoms`` and carries that atom's name, type and residue fields.
    Bonds are regenerated from the template rather than read back from the
    engine, so bond orders survive.
    """
    fmt = meta['fmt']
    n_at = meta['n_atoms']
    atoms = combined['atoms']
    if len(atoms) != n_mol * n_at:
        raise FormatError(
            f"packed atom count {len(atoms)} is not {n_mol} x {n_at}; refusing "
            f"to guess the mapping back to {fmt}."
        )
    box = combined['box']
    Lx = box['xhi'] - box['xlo']
    Ly = box['yhi'] - box['ylo']
    Lz = box['zhi'] - box['zlo']

    writer = {'mol2': _write_mol2, 'pdb': _write_pdb, 'xyz': _write_xyz}[fmt]
    writer(out_path, meta, atoms, n_mol, (Lx, Ly, Lz))
    return out_path


def _bonds_expanded(meta, n_mol):
    n_at = meta['n_atoms']
    for m in range(n_mol):
        off = m * n_at
        for (i, j, order) in meta['bond_meta']:
            yield i + off, j + off, order


def _write_mol2(path, meta, atoms, n_mol, L):
    n_at = meta['n_atoms']
    bonds = list(_bonds_expanded(meta, n_mol))
    with open(path, 'w') as f:
        f.write("@<TRIPOS>MOLECULE\n")
        f.write(f"{meta['mol_name']}_packed\n")
        f.write(f" {len(atoms)} {len(bonds)} {n_mol} 0 0\n")
        f.write("SMALL\nUSER_CHARGES\n\n")

        f.write("@<TRIPOS>ATOM\n")
        for k, a in enumerate(atoms):
            t = meta['atom_meta'][k % n_at]
            mol_idx = k // n_at + 1
            f.write(
                f"{k + 1:>7} {t['name']:<8}"
                f"{a['x']:>10.4f}{a['y']:>10.4f}{a['z']:>10.4f} "
                f"{t['type_token']:<8}{mol_idx:>5} "
                f"{t.get('subst_name', 'UNL'):<8}{a['charge']:>10.4f}\n"
            )

        f.write("@<TRIPOS>BOND\n")
        for k, (i, j, order) in enumerate(bonds, start=1):
            f.write(f"{k:>7}{i:>7}{j:>7} {order}\n")

        f.write("@<TRIPOS>CRYSIN\n")
        f.write(f"{L[0]:.4f} {L[1]:.4f} {L[2]:.4f} 90.0000 90.0000 90.0000 1 1\n")


def _write_pdb(path, meta, atoms, n_mol, L):
    n_at = meta['n_atoms']
    with open(path, 'w') as f:
        f.write(f"CRYST1{L[0]:9.3f}{L[1]:9.3f}{L[2]:9.3f}"
                f"{90.0:7.2f}{90.0:7.2f}{90.0:7.2f} P 1           1\n")
        for k, a in enumerate(atoms):
            t = meta['atom_meta'][k % n_at]
            resseq = (k // n_at + 1) % 10000
            name = t['name']
            namefld = f" {name:<3}" if len(name) < 4 else name[:4]
            f.write(
                f"{t.get('record', 'HETATM'):<6}{(k + 1) % 100000:>5} {namefld}"
                f"{t.get('altloc', ' '):1}{t.get('resname', 'UNL'):>3} "
                f"{t.get('chain', 'A'):1}{resseq:>4}    "
                f"{a['x']:8.3f}{a['y']:8.3f}{a['z']:8.3f}"
                f"{float(t.get('occupancy', 1.0)):6.2f}"
                f"{float(t.get('bfactor', 0.0)):6.2f}"
                f"          {t['element']:>2}\n"
            )
        for i, j, _o in _bonds_expanded(meta, n_mol):
            f.write(f"CONECT{i:>5}{j:>5}\n")
        f.write("END\n")


def _write_xyz(path, meta, atoms, n_mol, L):
    n_at = meta['n_atoms']
    with open(path, 'w') as f:
        f.write(f"{len(atoms)}\n")
        f.write(f'Lattice="{L[0]:.6f} 0.0 0.0 0.0 {L[1]:.6f} 0.0 '
                f'0.0 0.0 {L[2]:.6f}" '
                f'Properties=species:S:1:pos:R:3 '
                f'molecules={n_mol}\n')
        for k, a in enumerate(atoms):
            t = meta['atom_meta'][k % n_at]
            f.write(f"{t['element']:<3}{a['x']:>15.6f}{a['y']:>15.6f}"
                    f"{a['z']:>15.6f}\n")


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print("usage: molio.py <file>   # report what solvent-pack sees", file=sys.stderr)
        sys.exit(2)
    p = sys.argv[1]
    fmt = detect_format(p)
    print(f"format:  {fmt}")
    if fmt == 'lammps':
        print("route:   LAMMPS data — parsed by packer_core, force field carried through")
        sys.exit(0)
    d, m = read_molecule(p)
    mass = sum(dict((t, mm) for t, mm, _ in d['masses'])[a['type']] for a in d['atoms'])
    print(f"atoms:   {len(d['atoms'])}")
    print(f"bonds:   {len(d['bonds'])}")
    print(f"types:   {d['n_atom_types']}")
    print(f"mass:    {mass:.4f} amu")
    print(f"box:     {d['box'] or 'none in file'}")
    print("route:   geometry only — no force field, no LAMMPS")


# ----------------------------------------------------------------------
#  Density arithmetic
# ----------------------------------------------------------------------
#  Lives here, not in packer_core, so the dispatcher can size a box without
#  importing numpy: on a login node that import is the whole compute rule.
#  packer_core re-exports these, so every existing caller is unchanged.

AVOGADRO = 6.02214076e23
A3_TO_CM3 = 1.0e-24


def compute_box_from_density(mol_masses, counts, density):
    total_mass_g = sum(c * M for c, M in zip(counts, mol_masses)) / AVOGADRO
    vol_cm3 = total_mass_g / density
    vol_A3 = vol_cm3 / A3_TO_CM3
    side = vol_A3 ** (1.0 / 3.0)
    return side


def compute_count_from_density(mol_mass, density, Lx, Ly, Lz):
    vol_cm3 = Lx * Ly * Lz * A3_TO_CM3
    total_mass_g = density * vol_cm3
    n = total_mass_g * AVOGADRO / mol_mass
    return max(1, int(round(n)))
