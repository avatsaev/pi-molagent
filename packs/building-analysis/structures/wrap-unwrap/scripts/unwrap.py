#!/usr/bin/env python3
"""Unwrap molecules using bond connectivity (PBC unfold).
Output: image flags zeroed; coords may lie outside the box."""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pbc_core import unwrap_atoms, autodetect_bonds, real_coords  # noqa: E402
import pbc_io  # noqa: E402


def outside_conect(f, found):
    """Of the bonds found from the distances, those of a pdb atom in no CONECT bond: to an atom of its own
    residue (chain, residue number and name), or to another atom in no CONECT bond."""
    held = {k for b in f.bonds for k in b}
    return [(i, j) for i, j in found if (i not in held or j not in held)
            and ((i not in held and j not in held) or f.residues[i] == f.residues[j])]


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("input")
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--box"); ap.add_argument("--box-lo"); ap.add_argument("--box-hi")
    ap.add_argument("--bonds", help="text file with 0-based atom pairs i j per line; replaces the bonds of an xyz, a mol2 or a pdb without CONECT")
    ap.add_argument("--bond-cutoff", type=float, default=None, help="accepted and ignored; the bond search uses 1.2 x the covalent radii")
    ap.add_argument("--no-strict", action="store_true",
                    help="disable I2 validation (use for crystalline / infinite polymers where bond > L/2 is intentional)")
    args = ap.parse_args()

    fmt = pbc_io.detect_format(args.input)
    cli_lo, cli_hi = pbc_io.parse_box(args)
    extra_bonds = None
    if args.bonds:
        extra_bonds = []
        with open(args.bonds) as fh:
            for ln in fh:
                p = ln.split()
                if len(p) >= 2:
                    extra_bonds.append((int(p[0]), int(p[1])))

    f = pbc_io.read(args.input)
    strict = not args.no_strict
    if fmt == "lammps":
        lo, hi = f.box
        bonds = f.bonds
        unwrapped = unwrap_atoms(real_coords(f.coords, lo, hi, f.flags), lo, hi, bonds, strict=strict)
        changes = f.write(args.output, unwrapped, [[0, 0, 0]] * len(unwrapped))
        bonded = len(set(b[0] for b in bonds) | set(b[1] for b in bonds))
        tail = f"LAMMPS, {len(bonds)} bonds, {bonded} bonded atoms"
    else:
        box = f.box if fmt != "mol2" else None
        if box is None:
            if cli_lo is None:
                sys.exit({"xyz": "box required for xyz", "mol2": "box required for mol2",
                          "pdb": "box required for pdb (no CRYST1 found)"}[fmt])
            box = (cli_lo, cli_hi)
        if fmt == "xyz":
            bonds = extra_bonds or autodetect_bonds(f.coords, f.elements, box[0], box[1])
        elif fmt == "mol2":
            bonds = extra_bonds if extra_bonds else f.bonds
        elif f.bonds:
            bonds = f.bonds + outside_conect(f, autodetect_bonds(f.coords, f.elements, box[0], box[1]))
        else:
            bonds = extra_bonds or autodetect_bonds(f.coords, f.elements, box[0], box[1])
        unwrapped = unwrap_atoms(f.coords, box[0], box[1], bonds, strict=strict)
        changes = f.write(args.output, unwrapped, box=box if f.box is None else None)
        tail = f"{fmt}, {len(bonds)} bonds"
    for note in f.notes + changes:
        print(f"NOTE: {note}")
    print(f"UNWRAP done: {args.input} -> {args.output} ({tail})")


if __name__ == "__main__":
    main()
