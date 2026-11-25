#!/usr/bin/env python3
"""
restore_bond_orders.py <source.mol|source.sdf> <converted.mol2>

Put the source file's explicit Kekule bond orders back into a mol2 that
OpenBabel aromatized.

Why this exists
---------------
`obabel -imol x.mol -omol2 -O x.mol2` runs aromaticity perception and writes
`ar` for every bond it decides is aromatic, even when the source carried a
perfectly good alternating single/double (Kekule) structure. That loses
information the user supplied, and it breaks LigParGen: its RDKit step reads the
fragment, fails with "Can't kekulize mol" on a thiophene-like ring, returns None,
and the run produces no parameters at all. Observed on a 117-atom PTB7-Th
monomer whose .mol had 110 single + 13 double bonds and whose converted mol2 had
89 single + 33 ar + 1 double; all five carved fragments died.

What it does
------------
Rewrites only the order column of @<TRIPOS>BOND, and only when the mapping is
provably 1:1:

  - same atom count, and the element sequence matches position by position
  - same bond count, and the (a, b) atom-index pairs match in the same order
  - the source declares no MDL type-4 (aromatic) bonds, so there is a real
    Kekule structure to restore

If any check fails the mol2 is left exactly as it was. Coordinates, atom names,
SYBYL types, charges and every other section are untouched.

Exit status is 0 whenever the mol2 is usable -- restored or deliberately left
alone -- so a prep step can call this unconditionally. 2 is usage error only.
"""

import sys
from pathlib import Path

MDL_TO_MOL2 = {1: "1", 2: "2", 3: "3"}


def read_mdl(path):
    """Return (elements, bonds) from a V2000 mol/sdf, or None if unparseable.

    bonds is a list of (a, b, order) with 1-based atom indices in file order.
    """
    lines = Path(path).read_text(errors="replace").splitlines()
    if len(lines) < 4:
        return None
    counts = lines[3]
    try:
        na = int(counts[0:3])
        nb = int(counts[3:6])
    except ValueError:
        try:
            parts = counts.split()
            na, nb = int(parts[0]), int(parts[1])
        except (ValueError, IndexError):
            return None
    if na <= 0 or len(lines) < 4 + na + nb:
        return None

    elements = []
    for i in range(na):
        ln = lines[4 + i]
        el = ln[31:34].strip() if len(ln) >= 34 else ""
        if not el:
            parts = ln.split()
            if len(parts) < 4:
                return None
            el = parts[3]
        elements.append(el)

    bonds = []
    for i in range(nb):
        ln = lines[4 + na + i]
        try:
            a = int(ln[0:3]); b = int(ln[3:6]); o = int(ln[6:9])
        except ValueError:
            parts = ln.split()
            if len(parts) < 3:
                return None
            try:
                a, b, o = int(parts[0]), int(parts[1]), int(parts[2])
            except ValueError:
                return None
        bonds.append((a, b, o))
    return elements, bonds


def read_mol2(path):
    """Return (elements, bonds, bond_line_numbers) for a Tripos mol2."""
    lines = Path(path).read_text(errors="replace").splitlines()
    elements, bonds, bond_lines = [], [], []
    mode = None
    for idx, raw in enumerate(lines):
        t = raw.strip()
        if t.startswith("@<TRIPOS>"):
            mode = t
            continue
        if not t or mode is None:
            continue
        if mode.endswith("ATOM"):
            f = t.split()
            if len(f) >= 6:
                elements.append(f[5].split(".")[0])
        elif mode.endswith("BOND"):
            f = t.split()
            if len(f) >= 4:
                bonds.append((int(f[1]), int(f[2]), f[3]))
                bond_lines.append(idx)
    return lines, elements, bonds, bond_lines


def main():
    if len(sys.argv) != 3:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    src, mol2 = Path(sys.argv[1]), Path(sys.argv[2])
    if not src.is_file() or not mol2.is_file():
        print(f"restore_bond_orders: missing input ({src} or {mol2})", file=sys.stderr)
        return 2

    mdl = read_mdl(src)
    if mdl is None:
        print("bond orders: source is not a readable V2000 mol/sdf — mol2 left as written")
        return 0
    src_elements, src_bonds = mdl

    lines, m_elements, m_bonds, bond_lines = read_mol2(mol2)

    if len(src_elements) != len(m_elements) or src_elements != m_elements:
        print("bond orders: atom sequence differs between source and mol2 — "
              "mol2 left as written")
        return 0
    if len(src_bonds) != len(m_bonds):
        print(f"bond orders: bond count differs ({len(src_bonds)} vs {len(m_bonds)}) — "
              "mol2 left as written")
        return 0
    if [(a, b) for a, b, _ in src_bonds] != [(a, b) for a, b, _ in m_bonds]:
        print("bond orders: bond ordering differs between source and mol2 — "
              "mol2 left as written")
        return 0
    if any(o == 4 for _, _, o in src_bonds):
        print("bond orders: source itself declares aromatic (type 4) bonds — "
              "nothing explicit to restore, mol2 left as written")
        return 0
    unknown = sorted({o for _, _, o in src_bonds if o not in MDL_TO_MOL2})
    if unknown:
        print(f"bond orders: source has MDL bond types {unknown} with no mol2 "
              "equivalent — mol2 left as written")
        return 0

    changed = 0
    for k, idx in enumerate(bond_lines):
        want = MDL_TO_MOL2[src_bonds[k][2]]
        have = m_bonds[k][2]
        if want == have:
            continue
        f = lines[idx].split()
        f[3] = want
        # Keep OpenBabel's own column widths (%6d%6d%6d%5s) so the file stays
        # byte-comparable to what it wrote apart from the order field itself.
        lines[idx] = f"{int(f[0]):6d}{int(f[1]):6d}{int(f[2]):6d}{want:>5}"
        changed += 1

    if changed == 0:
        print("bond orders: already match the source — mol2 left as written")
        return 0

    mol2.write_text("\n".join(lines) + "\n")
    print(f"bond orders: restored {changed} bond(s) from {src.name} "
          f"(OpenBabel had relabelled them, e.g. as aromatic)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
