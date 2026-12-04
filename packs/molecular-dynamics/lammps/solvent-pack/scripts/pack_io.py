#!/usr/bin/env python3
"""solvent-pack's files, read and written with structure-convert's molio, and the density arithmetic.

read_lammps, write_lammps: a LAMMPS atom_style full data file with its force field (molio.lammps_full), as the
dict the packer works on. read_molecule, write_packed: a mol2, pdb or xyz molecule, and the packed system in the
same format (the molio readers and writers). write_single: the one-molecule data file of the conformer run;
read_frames: the frames of its dump (molio read_dump). Standard library, so the login-node path sizes a box and
submits without numpy."""
import os
import sys

import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
sys.path.insert(0, str(skill_dir("structure-convert") / "scripts"))
import molio  # noqa: E402
from molio import elements, fmt_lammps, fmt_mol2, fmt_pdb, fmt_xyz, lammps_full  # noqa: E402
from molio.model import Cell, Structure  # noqa: E402

AVOGADRO = 6.02214076e23
A3_TO_CM3 = 1.0e-24

FORMATS = {molio.MOL2: 'mol2', molio.PDB: 'pdb', molio.XYZ: 'xyz', molio.Data: 'lammps'}
COEFFS = {'Pair Coeffs': 'pair_coeffs', 'Bond Coeffs': 'bond_coeffs', 'Angle Coeffs': 'angle_coeffs',
          'Dihedral Coeffs': 'dihedral_coeffs', 'Improper Coeffs': 'improper_coeffs'}
TOPOLOGY = {'Bonds': 'bonds', 'Angles': 'angles', 'Dihedrals': 'dihedrals', 'Impropers': 'impropers'}
COUNTS = {'atoms': 'atoms', 'bonds': 'bonds', 'angles': 'angles', 'dihedrals': 'dihedrals',
          'impropers': 'impropers'}
TYPES = {'atom types': 'n_atom_types', 'bond types': 'n_bond_types', 'angle types': 'n_angle_types',
         'dihedral types': 'n_dihedral_types', 'improper types': 'n_improper_types'}
KEYS = ('i', 'j', 'k', 'l')
# Velocities are read and left out: a packed box starts without them
CARRIED = ('Atoms', 'Masses', 'Velocities') + tuple(COEFFS) + tuple(TOPOLOGY)


class FormatError(Exception):
    """A file solvent-pack cannot read as one molecule of a format it packs."""


def fixed6(v):
    """v at the 6 decimals a packed position or box bound is written with."""
    return float('%.6f' % v)


# ---------------------------------------------------------------- formats

def format_of(path, write=False):
    """'lammps', 'mol2', 'pdb' or 'xyz', by file name as structure-convert reads (or writes) it; None for another."""
    return FORMATS.get(molio.for_write(path) if write else molio.for_read(path))


def detect_format(path):
    fmt = format_of(path)
    if fmt is None:
        f = molio.for_read(path)
        raise FormatError(f"{path}: unrecognised format{f' ({f.LABEL})' if f else ''}. Supported: .mol2, .pdb, .xyz, "
                          f".data/.lmp (LAMMPS); convert another format with structure-convert first.")
    return fmt


def mass_of(element):
    if element not in elements.MASS or element == elements.DUMMY:
        raise FormatError(
            f"no atomic mass known for element '{element}'. A density cannot be converted to a box without it. "
            f"Give an explicit box instead.")
    return elements.MASS[element]


# ---------------------------------------------------------------- LAMMPS data

def read_lammps(path):
    """The molecule of a LAMMPS atom_style full data file as the packer's dict; positions with their image flags
    applied, so a molecule written across its box wall is whole."""
    try:
        d = lammps_full.read(path)
    except lammps_full.DataError as e:
        raise FormatError(f"{path}: {e}")
    if d.is_triclinic():
        xy, xz, yz = d.tilt()
        raise FormatError(f"{path}: Triclinic input box detected: xy={xy}, xz={xz}, yz={yz}. solvent-pack packs "
                          f"orthorhombic boxes only.")
    other = [n for n in d.order if n not in CARRIED]
    if other:
        raise FormatError(f"{path}: {other[0]} section. solvent-pack carries Masses, Pair Coeffs, the Bond, Angle, "
                          f"Dihedral and Improper Coeffs and their terms only.")

    def num(t, what):
        try:
            return int(t)
        except ValueError:
            raise FormatError(f"{path}: {what} type '{t}' is a label; solvent-pack takes numeric types.")

    box = {}
    for ax in 'xyz':
        if f'{ax}lo {ax}hi' in d.box:
            box[f'{ax}lo'], box[f'{ax}hi'] = d.box[f'{ax}lo {ax}hi'][:2]
    L = [box.get(f'{ax}hi', 0.0) - box.get(f'{ax}lo', 0.0) for ax in 'xyz']
    data = {'filename': os.path.basename(path), 'filepath': os.path.abspath(path), 'box': box,
            'header': {f'n_{k.replace(" ", "_")}': v for k, v in d.header.items()}, 'masses': [], 'atoms': []}
    for t, rest in d.coeffs('Masses'):
        body, mark, cmt = rest.partition('#')
        data['masses'].append((num(t, 'Masses'), float(body.split()[0]), '#' + cmt if mark else ''))
    for name, key in COEFFS.items():
        data[key] = [ln.strip() for ln in d.lines(name) if ln.partition('#')[0].strip()]
    # the style comment after a Coeffs header ("Improper Coeffs  # cvff") goes on to the files written from it
    data['coeff_comments'] = {key: d.sections[name][0] for name, key in COEFFS.items()
                              if name in d.sections and d.sections[name][0]}
    for a in d.atoms:
        ix, iy, iz = a.img or (0, 0, 0)
        data['atoms'].append({'id': a.id, 'mol': a.mol, 'type': num(a.type, 'atom'), 'charge': a.q,
                              'x': a.x + ix * L[0], 'y': a.y + iy * L[1], 'z': a.z + iz * L[2],
                              'comment': '# ' + a.comment if a.comment else ''})
    for name, key in TOPOLOGY.items():
        data[key] = [dict(id=rid, type=num(t, name), **dict(zip(KEYS, ids))) for rid, t, ids, _ in d.rows(name)]
    for k, v in TYPES.items():
        data[v] = d.header.get(k, 0)
    return data


def _clean_coeff_line(line):
    """A coeff line with its non-numeric tokens moved into the comment."""
    if '#' in line:
        body, comment = line.split('#', 1)
        comment = comment.strip()
    else:
        body = line
        comment = ''

    tokens = body.split()
    if not tokens:
        return line

    numeric_parts = [tokens[0]]
    label_parts = []
    for t in tokens[1:]:
        try:
            float(t)
            numeric_parts.append(t)
        except ValueError:
            label_parts.append(t)

    result = ' '.join(numeric_parts)
    extra = ' '.join(label_parts)
    if extra and comment:
        result += f'  # {extra} {comment}'
    elif extra:
        result += f'  # {extra}'
    elif comment:
        result += f'  # {comment}'
    return result


def _datafile(src, title, clean=False):
    """A lammps_full.DataFile of the packer's dict: charges exact, positions and box bounds at 6 decimals."""
    d = lammps_full.DataFile()
    d.title = title
    d.header = {k: len(src[v]) for k, v in COUNTS.items()}
    d.header.update({k: src[v] for k, v in TYPES.items()})
    b = src['box']
    d.box = {f'{ax}lo {ax}hi': [fixed6(b[f'{ax}lo']), fixed6(b[f'{ax}hi'])] for ax in 'xyz' if f'{ax}lo' in b}
    if src['masses']:
        d.set_lines('Masses', [f"{tid} {lammps_full.charge_text(m)} {c}".rstrip() for tid, m, c in src['masses']])
    for name, key in COEFFS.items():
        if src[key]:
            d.set_lines(name, [_clean_coeff_line(ln) if clean else ln for ln in src[key]])
            if src.get('coeff_comments', {}).get(key):
                d.sections[name] = (src['coeff_comments'][key], d.sections[name][1])
    d.atoms = [lammps_full.Atom(a['id'], a['mol'], a['type'], a['charge'], fixed6(a['x']), fixed6(a['y']),
                                fixed6(a['z']), None, a['comment'].lstrip('#').strip()) for a in src['atoms']]
    for name, key in TOPOLOGY.items():
        if src[key]:
            n = lammps_full.TOPOLOGY[name]
            d.set_rows(name, [(t['id'], t['type'], [t[k] for k in KEYS[:n]], '') for t in src[key]])
    return d


def improper_style_of(data):
    """The improper_style of a read_lammps dict: the style named after "Improper Coeffs" ("Improper Coeffs  # cvff",
    data['coeff_comments']), else the number of values of its first improper coefficient line, 3 cvff, 2 harmonic;
    None for neither (no impropers), or for hybrid."""
    w = (data.get('coeff_comments') or {}).get('improper_coeffs', '').split()
    if w and w[0] == 'hybrid':
        return None
    if len(w) == 1:
        return w[0]
    for ln in data.get('improper_coeffs') or []:
        return {3: 'cvff', 2: 'harmonic'}.get(len(ln.partition('#')[0].split()) - 1)
    return None


def with_data_styles(style_cmds, data):
    """style_cmds with the improper_style of the data file (improper_style_of), else cvff."""
    st = improper_style_of(data) or 'cvff'
    return [f'improper_style   {st}' if c.split()[:1] == ['improper_style'] else c for c in style_cmds]


def write_lammps(combined, path, title):
    lammps_full.write(_datafile(combined, title), path)
    print(f"\n  [OK]  Wrote '{path}'")
    for key in COUNTS:
        print(f"     {len(combined[key]):>8,} {key}")


def write_single(data, path):
    """The one molecule of `data`, for the conformer run."""
    lammps_full.write(_datafile(data, "LAMMPS data -- single molecule for conformer generation", clean=True), path)


def read_frames(path, n_atoms):
    """The positions of each frame of a LAMMPS dump, [{atom id: (x, y, z)}], up to the first frame that does not
    hold all n_atoms atoms; [] for a dump without frames."""
    text = molio.read_text(path)
    if 'ITEM: TIMESTEP' not in text:
        return []
    frames = []
    for k in range(1, fmt_lammps.read_dump(text, 1, path).frame[1] + 1):
        try:
            s = fmt_lammps.read_dump(text, k, path)
        except (ValueError, IndexError):
            break
        if len(s.atoms) != n_atoms:
            break
        frames.append({a.id: a.xyz for a in s.atoms})
    return frames


# ---------------------------------------------------------------- mol2, pdb, xyz

def read_molecule(path):
    """A mol2, pdb or xyz molecule as (data, meta): data is the packer's dict, with one atom type per distinct
    (atom type, element) and no force field; meta holds the molecule to write the packed system from."""
    fmt = detect_format(path)
    if fmt == 'lammps':
        raise FormatError("read_molecule() reads mol2, pdb and xyz; a LAMMPS data file goes through read_lammps().")
    text = molio.read_text(path)
    reader = molio.for_read(path)
    try:
        s = reader.read(text, 1, path, dangling='drop') if fmt == 'mol2' else reader.read(text, 1, path)
    except ValueError as e:
        raise FormatError(f"{path}: {e}")
    if s.frame[1] > 1:
        raise FormatError(f"{path}: {s.frame[1]} molecules or frames in one file. solvent-pack packs one molecule; "
                          f"write the one to pack into its own file with structure-convert.")
    if s.cell is not None and not s.cell.is_orthogonal():
        raise FormatError(f"{path}: cell angles are {'/'.join('%g' % v for v in s.cell.params()[3:])}. Only "
                          f"orthorhombic boxes are supported; triclinic is hard-rejected.")
    type_ids, masses, atoms = {}, [], []
    for i, a in enumerate(s.atoms, start=1):
        key = (a.type or a.el, a.el)
        if key not in type_ids:
            type_ids[key] = len(type_ids) + 1
            masses.append((type_ids[key], mass_of(a.el), f"# {key[0]}"))
        atoms.append({'id': i, 'mol': 1, 'type': type_ids[key], 'charge': a.q or 0.0, 'x': a.x, 'y': a.y, 'z': a.z,
                      'comment': f"# {a.name or a.el}"})
    if not atoms:
        raise FormatError(f"{path}: no atoms found.")
    box = {}
    if s.cell is not None:
        for ax, v, o in zip('xyz', (s.cell.vectors[0][0], s.cell.vectors[1][1], s.cell.vectors[2][2]), s.cell.origin):
            box[f'{ax}lo'], box[f'{ax}hi'] = o, o + v
    data = {'filename': os.path.basename(path), 'filepath': os.path.abspath(path), 'header': {}, 'box': box,
            'pair_coeffs': [], 'bond_coeffs': [], 'angle_coeffs': [], 'dihedral_coeffs': [], 'improper_coeffs': [],
            'masses': masses, 'atoms': atoms,
            'bonds': [{'id': k, 'type': 1, 'i': i + 1, 'j': j + 1} for k, (i, j, _o) in enumerate(s.bonds, start=1)],
            'angles': [], 'dihedrals': [], 'impropers': [],
            'n_atom_types': len(type_ids), 'n_bond_types': 1 if s.bonds else 0,
            'n_angle_types': 0, 'n_dihedral_types': 0, 'n_improper_types': 0}
    meta = {'fmt': fmt, 'source': os.path.abspath(path), 'n_atoms': len(atoms), 'structure': s, 'text': text,
            'notes': list(s.notes), 'mol_name': os.path.splitext(os.path.basename(path))[0]}
    return data, meta


def write_packed(combined, meta, out_path, n_mol):
    """The packed system in the format of the molecule: placed atom k is atom k % n_atoms of the molecule, with its
    name, type, element, charge and residue name, in residue k // n_atoms + 1; the molecule's bonds and orders for
    each copy; the box as the cell. Returns the notes of the writer."""
    fmt, s, n_at = meta['fmt'], meta['structure'], meta['n_atoms']
    atoms = combined['atoms']
    if len(atoms) != n_mol * n_at:
        raise FormatError(f"packed atom count {len(atoms)} is not {n_mol} x {n_at}; refusing to guess the mapping "
                          f"back to {fmt}.")
    b = combined['box']
    w = Structure()
    w.title = f"{meta['mol_name']}_packed"
    w.carries = set(s.carries) | {'ids', 'residues', 'cell'}
    for k, p in enumerate(atoms):
        a = s.atoms[k % n_at].copy()
        a.x, a.y, a.z = p['x'], p['y'], p['z']
        a.id, a.resid, a.resname = k + 1, k // n_at + 1, s.atoms[k % n_at].resname or 'UNL'
        w.atoms.append(a)
    w.bonds = [(i + m * n_at, j + m * n_at, o) for m in range(n_mol) for i, j, o in s.bonds]
    w.cell = Cell([[b['xhi'] - b['xlo'], 0.0, 0.0], [0.0, b['yhi'] - b['ylo'], 0.0], [0.0, 0.0, b['zhi'] - b['zlo']]])
    if fmt == 'mol2':
        head = fmt_mol2.molecule_record(meta['text'], 1)
        head = [w.title, f" {len(w.atoms)} {len(w.bonds)} {n_mol} 0 0"] + (
            head[2:] if len(head) > 3 else ['SMALL', 'USER_CHARGES' if 'charges' in w.carries else 'NO_CHARGES', ''])
        text, _, changes = fmt_mol2.write(w, 20.0, decimals=4, molecule=head)
    elif fmt == 'pdb':
        text, _, changes = fmt_pdb.write(w, 20.0)
    else:
        text, _, changes = fmt_xyz.write_extended(w, 20.0, decimals=6)
    molio.write_text(out_path, text)
    return changes


# ---------------------------------------------------------------- density arithmetic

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
