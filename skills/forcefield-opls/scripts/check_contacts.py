#!/usr/bin/env python3
"""
check_contacts.py <structure.mol2> [--json]

Report close contacts in a built structure, using atom positions and elements.

Two distinct problems, reported separately because they have different
consequences:

FUSED    a non-bonded pair close enough that bond perception from coordinates
         would join them. This is what breaks LigParGen: it re-derives
         connectivity from distances when it reorders atoms for the z-matrix, so
         a pair at bonding distance becomes a spurious bond, the atom ends up
         over-valent, sanitisation fails and it returns nothing. The mol2's own
         bond list does not protect against this, because that step does not use
         it.

CLASH    a non-bonded pair well inside van der Waals contact. Not fatal to
         parameterization, but the geometry is not physical and MD will need to
         relax it before anything useful comes out.

Bonded (1-2) and angle (1-3) pairs are excluded: their distances are set by the
bonded terms, not by packing. Everything else is checked.

The threshold the previous check used -- a flat 0.9 A on every pair, ignoring
elements and ignoring whether the pair was bonded -- is both too loose and too
tight. A C-H bond sits at 1.09 A and clears it by 0.19 A, so a slightly
compressed bond reads as a clash; two hydrogens at 1.5 A are a genuine clash and
pass silently.

Exit 0 if clean, 1 if anything is FUSED, 2 on usage error.
"""

import argparse
import json
import math
import re
import sys
from collections import defaultdict, deque
from pathlib import Path

# Cordero et al. 2008, angstrom. Used to decide what perception would call a bond.
COVALENT = {
    "H": 0.31, "B": 0.84, "C": 0.76, "N": 0.71, "O": 0.66, "F": 0.57,
    "SI": 1.11, "P": 1.07, "S": 1.05, "CL": 1.02, "BR": 1.20, "I": 1.39,
}
# Bondi 1964, angstrom.
VDW = {
    "H": 1.20, "B": 1.92, "C": 1.70, "N": 1.55, "O": 1.52, "F": 1.47,
    "SI": 2.10, "P": 1.80, "S": 1.80, "CL": 1.75, "BR": 1.85, "I": 1.98,
}
# A pair inside this multiple of the summed covalent radii is what a
# distance-based perceiver treats as bonded. 1.15 is the usual tolerance.
FUSE_FACTOR = 1.15
# Well inside van der Waals contact. Loose enough that an eclipsed 1-4 pair
# (~2.5 A for carbon, against a 3.40 A vdW sum) is not flagged.
CLASH_FACTOR = 0.70


def parse(path):
    atoms, bonds, mode = [], [], None
    for line in Path(path).read_text(errors="replace").splitlines():
        t = line.strip()
        if t.startswith("@<TRIPOS>ATOM"):
            mode = "a"; continue
        if t.startswith("@<TRIPOS>BOND"):
            mode = "b"; continue
        if t.startswith("@<TRIPOS>"):
            mode = None; continue
        if not t or mode is None:
            continue
        f = t.split()
        if mode == "a" and len(f) >= 6 and f[0].isdigit():
            atoms.append({"id": int(f[0]), "el": f[5].split(".")[0].upper(),
                          "x": float(f[2]), "y": float(f[3]), "z": float(f[4])})
        elif mode == "b" and len(f) >= 4 and f[0].isdigit():
            bonds.append((int(f[1]), int(f[2])))
    return atoms, bonds


def excluded_pairs(bonds):
    """1-2 and 1-3 pairs. Their separation is fixed by the bonded terms."""
    adj = defaultdict(set)
    for a, b in bonds:
        adj[a].add(b); adj[b].add(a)
    out = set()
    for a in adj:
        for b in adj[a]:
            out.add(frozenset((a, b)))
            for c in adj[b]:
                if c != a:
                    out.add(frozenset((a, c)))
    return out, adj


def check(path):
    atoms, bonds = parse(path)
    return check_atoms(atoms, bonds)


def check_atoms(atoms, bonds):
    """Same check, for a caller that already has the atoms and the topology --
    coordinates from a LAMMPS data file, say, with the bonds from the mol2."""
    skip, _ = excluded_pairs(bonds)

    # Cell list: only pairs within the largest threshold can matter, so bucket by
    # a cell of that size and compare neighbouring cells. O(N) for a real
    # structure instead of O(N^2), which matters at 10k atoms.
    cell = max(max(VDW.get(a["el"], 1.7) for a in atoms) * 2 * CLASH_FACTOR,
               max(COVALENT.get(a["el"], 0.76) for a in atoms) * 2 * FUSE_FACTOR) \
        if atoms else 1.0
    grid = defaultdict(list)
    for a in atoms:
        grid[(int(a["x"] // cell), int(a["y"] // cell), int(a["z"] // cell))].append(a)

    fused, clashes = [], []
    for (i, j, k), here in grid.items():
        near = [b for di in (-1, 0, 1) for dj in (-1, 0, 1) for dk in (-1, 0, 1)
                for b in grid.get((i + di, j + dj, k + dk), ())]
        for a in here:
            for b in near:
                if b["id"] <= a["id"]:
                    continue
                if frozenset((a["id"], b["id"])) in skip:
                    continue
                d = math.dist((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"]))
                rc = COVALENT.get(a["el"], 0.76) + COVALENT.get(b["el"], 0.76)
                rv = VDW.get(a["el"], 1.70) + VDW.get(b["el"], 1.70)
                rec = {"a": a["id"], "b": b["id"], "ela": a["el"], "elb": b["el"],
                       "d": round(d, 3), "bond_at": round(rc * FUSE_FACTOR, 2),
                       "vdw": round(rv, 2)}
                if d < rc * FUSE_FACTOR:
                    fused.append(rec)
                elif d < rv * CLASH_FACTOR:
                    clashes.append(rec)
    fused.sort(key=lambda r: r["d"])
    clashes.sort(key=lambda r: r["d"])
    return {"atoms": len(atoms), "fused": fused, "clashes": clashes}


def from_data(data_path, mol2_path):
    """Same check, with coordinates from a LAMMPS data file.

    A .data carries positions but not elements, so the elements and the bond list
    come from the mol2 the run started from and only the coordinates come from
    the result. LAMMPS preserves atom order, so the two line up by id; that is
    checked, not assumed.
    """
    atoms, bonds = parse(mol2_path)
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
    return check_atoms(moved, bonds)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("structure")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if not Path(args.structure).is_file():
        print(f"no such file: {args.structure}", file=sys.stderr)
        return 2
    r = check(args.structure)
    if args.json:
        print(json.dumps(r, indent=2))
    else:
        print(f"# contacts: {r['atoms']} atoms, "
              f"{len(r['fused'])} fused, {len(r['clashes'])} clashing")
        for rec in r["fused"][:10]:
            print(f"  FUSED  {rec['a']}({rec['ela']})-{rec['b']}({rec['elb']}) "
                  f"{rec['d']} A  — perception bonds anything under {rec['bond_at']} A")
        for rec in r["clashes"][:10]:
            print(f"  CLASH  {rec['a']}({rec['ela']})-{rec['b']}({rec['elb']}) "
                  f"{rec['d']} A  — van der Waals contact is {rec['vdw']} A")
    return 1 if r["fused"] else 0


if __name__ == "__main__":
    sys.exit(main())
