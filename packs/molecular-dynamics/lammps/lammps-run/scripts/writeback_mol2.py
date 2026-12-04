#!/usr/bin/env python3
"""
writeback_mol2.py <original.mol2> <relaxed.data> <out.mol2>

Put relaxed coordinates back into the original mol2.

A LAMMPS data file carries positions but no bond orders, so it cannot be handed
to anything that needs to know an aromatic bond from a single one -- which is
everything downstream. The topology in the original mol2 is correct and was never
what needed fixing; only the coordinates were. So the original file is copied
through with its atom positions replaced, and every other line, including the
whole bond block, left exactly as it was.

Atom order is preserved by LAMMPS, so the two line up by id. That is checked
rather than assumed.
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
from molio import fmt_mol2, lammps_full, read_text, write_text  # noqa: E402
from molio.mol2_rows import rows as mol2_rows  # noqa: E402


def main():
    if len(sys.argv) != 4:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    src, data, out = (Path(a) for a in sys.argv[1:])
    xyz = {a.id: (a.x, a.y, a.z) for a in lammps_full.read(data).atoms}
    ids = [r["id"] for r in mol2_rows(src)[0]]
    for aid in ids:
        if aid not in xyz:
            raise ValueError(f"atom {aid} is missing from {data}")
    if len(ids) != len(xyz):
        raise ValueError(f"{src} has {len(ids)} atoms, {data} has {len(xyz)}")
    # only the three coordinate columns change; name, type, substructure, charge and bonds are as read
    write_text(out, fmt_mol2.replace_coords(read_text(src), [xyz[i] for i in ids]))
    print(f"  wrote {out} ({len(ids)} atoms, topology unchanged)")
    return 0

if __name__ == "__main__":
    sys.exit(main())
