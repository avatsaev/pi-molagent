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

import re
import sys
from pathlib import Path


def coords_from_data(path):
    txt = Path(path).read_text(errors="replace")
    m = re.search(r"^\s*Atoms.*$", txt, re.M)
    if not m:
        raise ValueError(f"no Atoms section in {path}")
    out, stop = {}, re.compile(r"^\s*[A-Z][A-Za-z ]*\s*$")
    for line in txt[m.end():].splitlines():
        s = line.split("#")[0].strip()
        if not s:
            continue
        if stop.match(line):
            break
        f = s.split()
        # full atom style: id mol type q x y z
        if len(f) >= 7 and f[0].isdigit():
            out[int(f[0])] = (float(f[4]), float(f[5]), float(f[6]))
    return out


def main():
    if len(sys.argv) != 4:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    src, data, out = (Path(a) for a in sys.argv[1:])
    xyz = coords_from_data(data)

    lines = src.read_text(errors="replace").splitlines(keepends=True)
    res, mode, seen = [], None, 0
    for line in lines:
        t = line.strip()
        if t.startswith("@<TRIPOS>ATOM"):
            mode = "a"; res.append(line); continue
        if t.startswith("@<TRIPOS>"):
            mode = None; res.append(line); continue
        f = t.split()
        if mode == "a" and len(f) >= 6 and f[0].isdigit():
            aid = int(f[0])
            if aid not in xyz:
                raise ValueError(f"atom {aid} is missing from {data}")
            x, y, z = xyz[aid]
            # Replace only the three coordinate columns; name, type, substructure
            # and charge are carried through untouched.
            res.append(re.sub(
                r"^(\s*\S+\s+\S+\s+)(\S+)(\s+)(\S+)(\s+)(\S+)",
                lambda m: f"{m.group(1)}{x:>9.4f}{m.group(3)}{y:>9.4f}"
                          f"{m.group(5)}{z:>9.4f}", line, count=1))
            seen += 1
            continue
        res.append(line)
    if seen != len(xyz):
        raise ValueError(f"{src} has {seen} atoms, {data} has {len(xyz)}")
    out.write_text("".join(res))
    print(f"  wrote {out} ({seen} atoms, topology unchanged)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
