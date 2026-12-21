"""The structure files wrap.py and unwrap.py read and write, through structure-convert's molio:
LAMMPS data (atom_style full) with molio.lammps_full; xyz, mol2 and pdb with molio's readers and
writers. read() gives a Frame: positions, elements, the bonds the file holds (0-based pairs), the
file's box, for LAMMPS image flags, and for pdb each atom's residue (chain, number, name).
Frame.write() writes the same file with new positions (and image flags) in its own format, every
other field as read: LAMMPS positions and box with 10 decimals, xyz positions with 10 decimals and
the box as an extended-xyz Lattice, mol2 positions with 4 decimals and its MOLECULE header as read,
pdb positions with 3 decimals and CRYST1 for the box."""
import os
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
from molio import fmt_mol2, fmt_pdb, fmt_xyz, lammps_full, model  # noqa: E402

AXES = ("xlo xhi", "ylo yhi", "zlo zhi")


def detect_format(path):
    e = os.path.splitext(path)[1].lower().lstrip(".")
    if e in ("data", "lmp", "lammps"):
        return "lammps"
    if e in ("xyz", "mol2", "pdb"):
        return e
    raise ValueError(f"unknown extension: {path}")


def parse_box(args):
    """(lo, hi) from --box-lo/--box-hi, or --box with the corner at 0; (None, None) when neither."""
    if args.box_lo and args.box_hi:
        return [float(x) for x in args.box_lo.split(",")], [float(x) for x in args.box_hi.split(",")]
    if args.box:
        return [0.0] * 3, [float(x) for x in args.box.split(",")]
    return None, None


def fixed10(v):
    """v as "%.10f" writes it."""
    return float("%.10f" % v)


class Frame:
    def __init__(self, fmt, coords, elements, bonds, box, flags=None, data=None, text=None):
        self.fmt, self.coords, self.elements, self.bonds = fmt, coords, elements, bonds
        self.box, self.flags, self._data, self._text = box, flags, data, text
        self.notes = list(getattr(data, "notes", []) or [])
        self.residues = None

    def write(self, path, coords, flags=None, box=None):
        """The file with `coords` (and LAMMPS image `flags`); `box` (lo, hi) for a format whose box
        came from the command line."""
        d = self._data
        if self.fmt == "lammps":
            for a, c, f in zip(d.atoms, coords, flags):
                a.x, a.y, a.z = (fixed10(v) for v in c)
                a.img = tuple(f)
            d.box = {k: [fixed10(v) for v in d.box[k][:2]] for k in AXES}   # orthorhombic: no tilt line
            lammps_full.write(d, path)
            return []
        s = d.copy()
        for a, c in zip(s.atoms, coords):
            a.x, a.y, a.z = c
        if box is not None and self.fmt in ("xyz", "pdb"):
            lo, hi = box
            s.cell = model.Cell([[hi[0] - lo[0], 0, 0], [0, hi[1] - lo[1], 0], [0, 0, hi[2] - lo[2]]], origin=lo)
        if self.fmt == "xyz":
            text, _, changes = fmt_xyz.write_extended(s, decimals=10)
        elif self.fmt == "mol2":
            text, _, changes = fmt_mol2.write(s, molecule=fmt_mol2.molecule_record(self._text))
        else:
            text, _, changes = fmt_pdb.write(s)
        molio.write_text(path, text)
        return changes


def read(path):
    fmt = detect_format(path)
    if fmt == "lammps":
        d = lammps_full.read(path)
        if d.is_triclinic():
            raise NotImplementedError("triclinic box not supported")
        idx = {a.id: k for k, a in enumerate(d.atoms)}
        box = ([d.box[k][0] for k in AXES], [d.box[k][1] for k in AXES])
        return Frame(fmt, [[a.x, a.y, a.z] for a in d.atoms], None,
                     [(idx[ids[0]], idx[ids[1]]) for _, _, ids, _ in d.rows("Bonds")], box,
                     [list(a.img) if a.img else [0, 0, 0] for a in d.atoms], d)
    text = molio.read_text(path)
    if fmt == "mol2":
        s = fmt_mol2.read(text, -1, path, dangling="drop")
    elif fmt == "pdb":
        s = fmt_pdb.read(text, -1, path)
    else:
        s = fmt_xyz.read(text, -1, path)
    box = None
    if s.cell is not None and fmt != "mol2":
        if not s.cell.is_orthogonal():
            raise NotImplementedError("triclinic box not supported")
        lo = list(s.cell.origin)
        box = (lo, [lo[k] + s.cell.vectors[k][k] for k in range(3)])
    bonds = [(i, j) for i, j, _ in s.bonds] if fmt != "xyz" else []
    f = Frame(fmt, [[a.x, a.y, a.z] for a in s.atoms], [a.el for a in s.atoms], bonds, box, data=s, text=text)
    if fmt == "pdb":
        f.residues = [(a.chain, a.resid, a.resname) for a in s.atoms]
    return f
