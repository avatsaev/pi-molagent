#!/usr/bin/env python3
"""
check_contacts_data.py — contact check on a relaxed LAMMPS data file.

A .data file carries coordinates but not elements, so the elements and the bond
list come from the mol2 the run started from and only the coordinates come from
the result. Atom order is preserved by LAMMPS, so the two line up by id.

The thresholds are not redefined here: it calls forcefield-opls's checker, so
"cleared" means exactly what it meant when the problem was reported.
"""

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "forcefield-opls" / "scripts"))
import check_contacts as cc  # noqa: E402


def from_mol2(path):
    return cc.check(path)


def from_data(data_path, mol2_path):
    atoms, bonds = cc.parse(mol2_path)
    txt = Path(data_path).read_text(errors="replace")
    m = re.search(r"^\s*Atoms.*$", txt, re.M)
    if not m:
        raise ValueError(f"no Atoms section in {data_path}")
    coords, stop = {}, re.compile(r"^\s*[A-Z][A-Za-z ]*\s*$")
    for line in txt[m.end():].splitlines():
        s = line.split("#")[0].strip()
        if not s:
            continue
        if stop.match(line):
            break
        f = s.split()
        if len(f) >= 7 and f[0].isdigit():
            coords[int(f[0])] = (float(f[4]), float(f[5]), float(f[6]))
    moved = []
    for a in atoms:
        if a["id"] not in coords:
            raise ValueError(f"atom {a['id']} is missing from {data_path}")
        x, y, z = coords[a["id"]]
        moved.append({**a, "x": x, "y": y, "z": z})
    return cc.check_atoms(moved, bonds)
