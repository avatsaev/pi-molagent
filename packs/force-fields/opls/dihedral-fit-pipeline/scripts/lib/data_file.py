"""data_file.py — every structure file the pipeline reads or writes, through structure-convert's molio.

LAMMPS data files (atom_style full) through molio.lammps_full; the molecule of stage 00b (mol2 or
LAMMPS data) and multi-frame xyz files through molio's readers and writers. Importing this module
also puts the package lib/ (molagent_config, molagent_runner) on the path. Stdlib.
"""
import sys
from pathlib import Path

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
from molio import fmt_xyz, lammps_full  # noqa: E402
from molio.model import Atom, Structure  # noqa: E402


def parse_atoms(path):
    """{atom_id: (atom_type, charge, x, y, z)}."""
    return {a.id: (int(a.type), a.q, a.x, a.y, a.z) for a in lammps_full.read(path).atoms}


def parse_dihedrals(path):
    """[(id, type, a1, a2, a3, a4)] in file order."""
    return [(rid, int(t), *ids) for rid, t, ids, _ in lammps_full.read(path).rows("Dihedrals")]


def parse_dihedral_coeffs(path):
    """{type: [coefficients]} of an nharmonic Dihedral Coeffs section (`type n A1 .. An`)."""
    out = {}
    for t, rest in lammps_full.read(path).coeffs("Dihedral Coeffs"):
        p = rest.split("#")[0].split()
        try:
            n = int(p[0])
            if len(p) >= 1 + n:
                out[int(t)] = [float(v) for v in p[1:1 + n]]
        except (ValueError, IndexError):
            pass
    return out


def improper_style_of(path):
    """The improper_style of a data file: the style named after "Improper Coeffs" ("Improper Coeffs  # cvff", as
    forcefield-opls, merge-data and LAMMPS write_data write it), else the number of values of its first improper
    coefficient line, 3 cvff, 2 harmonic; None for neither (no impropers), or for hybrid."""
    d = lammps_full.read(path)
    w = d.sections.get("Improper Coeffs", ("", []))[0].split()
    if w and w[0] == "hybrid":
        return None
    if len(w) == 1:
        return w[0]
    for _, rest in d.coeffs("Improper Coeffs"):
        return {3: "cvff", 2: "harmonic"}.get(len(rest.partition("#")[0].split()))
    return None


def write_with_replacements(src_path, dst_path, new_dihedral_coeffs=None, new_atom_xyz=None):
    """Copy src_path to dst_path, replacing the Dihedral Coeffs lines with new_dihedral_coeffs
    ({type: [coefficients]}, written `type n A1 .. An` at 6 decimals, in type order) and the
    positions of the atoms in new_atom_xyz ({atom_id: (x, y, z)}, rounded to 9 decimals)."""
    d = lammps_full.read(src_path)
    if new_dihedral_coeffs is not None and "Dihedral Coeffs" in d.sections:
        d.set_lines("Dihedral Coeffs", ["%d %d %s" % (t, len(cv), " ".join("%.6f" % c for c in cv))
                                        for t, cv in sorted(new_dihedral_coeffs.items())])
    if new_atom_xyz is not None:
        for a in d.atoms:
            if a.id in new_atom_xyz:
                a.x, a.y, a.z = (float("%.9f" % v) for v in new_atom_xyz[a.id])
    Path(dst_path).parent.mkdir(parents=True, exist_ok=True)
    lammps_full.write(d, str(dst_path))


def enclose_box(path, margin=10.0):
    """When an atom of the data file lies outside its box, set each box edge to the atoms' extent plus
    `margin`: a non-periodic run (boundary s s s) reads only the atoms inside the box. True when changed."""
    d = lammps_full.read(path)
    if d.is_triclinic():
        raise SystemExit(f"ERROR: {path} has a tilted box; give the molecule an orthogonal box")
    changed = False
    for k, key in enumerate(("xlo xhi", "ylo yhi", "zlo zhi")):
        v = [(a.x, a.y, a.z)[k] for a in d.atoms]
        lo, hi = d.box[key][:2]
        if min(v) < lo or max(v) >= hi:
            d.box[key] = [round(min(v) - margin, 6), round(max(v) + margin, 6)]
            changed = True
    if changed:
        lammps_full.write(d, str(path))
    return changed


def find_dihedral_type_for_atoms(path, atom_quad):
    """Type of the first dihedral a1-a2-a3-a4 (either direction), else None."""
    q = tuple(atom_quad)
    for _, dtype, *ids in parse_dihedrals(path):
        if tuple(ids) in (q, q[::-1]):
            return dtype
    return None


def find_all_dihedral_types_through_bond(data_path, atom_b, atom_c):
    """Sorted dihedral types of every dihedral whose central bond is atom_b-atom_c: all of them
    turn together when that bond's torsion is driven (4 for a ring-ring bond, 9 for DME's CH2-CH2)."""
    return sorted({dtype for _, dtype, _, b, c, _ in parse_dihedrals(data_path)
                   if (b, c) in ((atom_b, atom_c), (atom_c, atom_b))})


def zero_dihedral_types_through_bonds(src_data, dst_data, key_quads):
    """Write dst_data with zero coefficients for every dihedral type through the central bond of a
    key dihedral; every other type keeps its value. Returns the zeroed types."""
    coeffs = parse_dihedral_coeffs(src_data)
    zero = {t for _, b, c, _ in key_quads for t in find_all_dihedral_types_through_bond(src_data, b, c)}
    write_with_replacements(src_data, dst_data,
                            new_dihedral_coeffs={t: [0.0] * len(cv) if t in zero else list(cv)
                                                 for t, cv in coeffs.items()})
    return zero


def parse_xyz_multi(path):
    """Frames of a multi-frame xyz: [[(element, x, y, z), ...], ...]; [] for an empty file."""
    text = molio.read_text(str(path))
    if not text.strip():
        return []
    n = fmt_xyz.read(text, 1, str(path)).frame[1]
    return [[(a.el, a.x, a.y, a.z) for a in fmt_xyz.read(text, k, str(path)).atoms] for k in range(1, n + 1)]


def write_xyz_frames(path, frames, comments):
    """Write frames [[(element, x, y, z), ...], ...] as one xyz file, a comment line each."""
    text = []
    for fr, comment in zip(frames, comments):
        s = Structure()
        s.title = comment
        s.atoms = [Atom(el, x, y, z) for el, x, y, z in fr]
        text.append(fmt_xyz.write(s)[0])
    molio.write_text(str(path), "".join(text))


def read_molecule(path):
    """Elements and positions [(element, x, y, z)] in atom-id order and bonds [(id, id)] of a
    mol2 or LAMMPS data file; atom ids must run 1..N."""
    path = str(path)
    fmt = molio.for_read(path)
    if fmt is None:
        raise SystemExit(f"ERROR: {path} is not a structure file molio reads")
    s = molio.read(path, fmt)
    order = sorted(range(len(s.atoms)), key=lambda k: s.atoms[k].id if s.atoms[k].id is not None else k + 1)
    ids = [s.atoms[k].id for k in order]
    if None not in ids and ids != list(range(1, len(ids) + 1)):
        raise SystemExit(f"ERROR: the atom ids of {path} do not run 1..{len(ids)}")
    rank = {k: i + 1 for i, k in enumerate(order)}
    atoms = [(s.atoms[k].el, s.atoms[k].x, s.atoms[k].y, s.atoms[k].z) for k in order]
    return atoms, [(rank[i], rank[j]) for i, j, _ in s.bonds]
