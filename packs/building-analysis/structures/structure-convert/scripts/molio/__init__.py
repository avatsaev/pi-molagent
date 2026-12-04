"""molio -- read and write molecular structure files with the standard library.

Every format reads into one Structure (molio.model) and writes from it. Atoms keep their
order; LAMMPS files are put in atom-id order. Each writer returns the text, the structure
as written (what a reader must get back) and the list of changes it had to make."""

import gzip
import os
import re

from . import fmt_gro, fmt_mol2, fmt_pdb, fmt_poscar, fmt_sdf
from .fmt_cif import Crystal, MMCIF
from .fmt_lammps import Data, Dump
from .fmt_qc import GaussianFchk, GaussianInput, GaussianOutput, OrcaInput, OrcaOutput
from .fmt_xyz import XYZ, ExtXYZ


def _wrap(mod, **kw):
    attrs = {k: getattr(mod, k) for k in ("NAME", "LABEL", "EXTS", "CARRIES", "TOL")}
    attrs.update(read=staticmethod(mod.read), write=staticmethod(mod.write), sniff=None)
    attrs.update(kw)
    return type(attrs["NAME"], (object,), attrs)


MOL2 = _wrap(fmt_mol2)
SDF = _wrap(fmt_sdf, EXTS=("sdf", "sd"))
MOLFILE = _wrap(fmt_sdf, NAME="mol", LABEL="MDL molfile", EXTS=("mol", "mdl"),
                write=staticmethod(lambda s, padding=20.0: fmt_sdf.write(s, padding, record_end=False)))
PDB = _wrap(fmt_pdb)
GRO = _wrap(fmt_gro)
POSCAR = _wrap(fmt_poscar)

FORMATS = [MOL2, SDF, MOLFILE, PDB, MMCIF, Crystal, XYZ, ExtXYZ, GRO, Data, Dump, POSCAR,
           GaussianInput, GaussianOutput, GaussianFchk, OrcaInput, OrcaOutput]
BY_NAME = {f.NAME: f for f in FORMATS}
BY_NAME.update({"lammps-data": Data, "lmp": Data, "lammps-dump": Dump, "lammpstrj": Dump, "vasp": POSCAR,
                "contcar": POSCAR, "sd": SDF, "ent": PDB, "com": GaussianInput, "gjf": GaussianInput,
                "log": GaussianOutput, "fchk": GaussianFchk, "pdbx": MMCIF, "mmcif": MMCIF})


def ext_of(path):
    """(extension in lower case, gzipped): 'x.pdb.gz' -> ('pdb', True)."""
    base = os.path.basename(path)
    gz = base.lower().endswith(".gz")
    if gz:
        base = base[:-3]
    return os.path.splitext(base)[1].lower().lstrip("."), gz


def _by_pattern(path):
    base = os.path.basename(path)
    if base.lower().endswith(".gz"):
        base = base[:-3]
    up = base.upper()
    if up.startswith(("POSCAR", "CONTCAR")) or up.endswith((".VASP", ".POSCAR", ".CONTCAR")):
        return POSCAR
    if re.match(r"^data\.", base) and not ext_of(path)[0] in ("mol2", "pdb", "xyz", "sdf"):
        return Data
    if re.match(r"^dump\.", base) and not ext_of(path)[0] in ("mol2", "pdb", "xyz", "sdf"):
        return Dump
    return None


def read_text(path):
    opener = gzip.open if ext_of(path)[1] else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as f:
        return f.read()


def write_text(path, text):
    opener = gzip.open if ext_of(path)[1] else open
    with opener(path, "wt", encoding="utf-8") as f:
        f.write(text)


def for_read(path, name=None, text=None):
    """The format of a file to read: by `name`, by file name, by extension, and by content
    where an extension is shared (.cif, .out, .log, .inp). None: not a built-in format."""
    if name:
        f = BY_NAME.get(name.lower())
        if f is None:
            raise KeyError(name)
        return f
    f = _by_pattern(path)
    if f:
        return f
    ext = ext_of(path)[0]
    if ext in ("cif", "out", "log", "inp"):
        text = read_text(path) if text is None else text
        if ext == "cif":
            return MMCIF if MMCIF.sniff(text) else Crystal
        if ext in ("out", "log") and GaussianOutput.sniff(text):
            return GaussianOutput
        if ext == "out" and OrcaOutput.sniff(text):
            return OrcaOutput
        if ext == "inp" and OrcaInput.sniff(text):
            return OrcaInput
        return None
    for f in FORMATS:
        if ext in f.EXTS:
            return f
    return None


def for_write(path, name=None):
    """The built-in format that writes `path`, or None."""
    if name:
        f = BY_NAME.get(name.lower())
        if f is None:
            raise KeyError(name)
        return f if f.write else None
    f = _by_pattern(path)
    if f:
        return f
    ext = ext_of(path)[0]
    for f in FORMATS:
        if ext in f.EXTS and f.write:
            return f
    return None


def read(path, fmt, frame=-1, **kw):
    text = read_text(path)
    return fmt.read(text, frame, path, **kw) if kw else fmt.read(text, frame, path)


def write(s, path, fmt, padding=20.0):
    text, written, changes = fmt.write(s, padding)
    write_text(path, text)
    return written, changes
