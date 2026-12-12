#!/usr/bin/env python3
"""Unwrap molecules using bond connectivity (PBC unfold).
Output: image flags zeroed; coords may lie outside the box."""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pbc_core import unwrap_atoms, autodetect_bonds, real_coords  # noqa: E402
import pbc_io  # noqa: E402
import pbc_traj  # noqa: E402


def outside_conect(f, found):
    """Of the bonds found from the distances, those of a pdb atom in no CONECT bond: to an atom of its own
    residue (chain, residue number and name), or to another atom in no CONECT bond."""
    held = {k for b in f.bonds for k in b}
    return [(i, j) for i, j in found if (i not in held or j not in held)
            and ((i not in held and j not in held) or f.residues[i] == f.residues[j])]


def trajectory(args):
    """A trajectory: unwrapped frame by frame into args.output (a dump for a dump, else extended xyz)."""
    cli_lo, cli_hi = pbc_io.parse_box(args)
    frames = pbc_traj.frames_with_box(args.input, (cli_lo, cli_hi) if cli_lo is not None else None)
    try:
        first = next(frames)
        bonds, mols, src = pbc_traj.topology(first, args.topology)
    except ValueError as e:
        if str(e).startswith("NEED_TOPOLOGY"):
            print("STATE=NEEDS_INPUT")
            print("NEED: the trajectory names no elements, so its bonds cannot be found: the LAMMPS data, mol2 or pdb "
                  "file with its bonds (--topology) | stop")
            return 10
        print(f"ERROR: {e}")
        return 1
    if args.bonds:
        with open(args.bonds) as fh:
            bonds = [(int(p[0]), int(p[1])) for p in (ln.split() for ln in fh) if len(p) >= 2]
        src = f"bonds of {os.path.basename(args.bonds)}"
    strict = not args.no_strict
    follow = None if args.per_frame else pbc_traj.Continuous(bonds, strict=strict)
    fmt = pbc_io.molio.for_read(args.input)
    out = pbc_traj.Writer(args.output, fmt, unwrapped=True)
    try:
        for s in _chain(first, frames):
            out.write(s, pbc_traj.per_frame(s, bonds, strict) if follow is None else follow(s))
    except ValueError as e:
        out.close()
        print(f"ERROR: frame {out.frames + 1}: {e}")
        return 1
    out.close()
    if follow is not None and follow.largest_step > 0.25:
        print(f"WARNING: an atom moved {follow.largest_step:.2f} of the box between two frames: the frames are too far "
              f"apart to follow the atoms across the box walls")
    mode = "each frame on its own" if follow is None else "followed across frames"
    print(f"UNWRAP done: {args.input} -> {args.output} (trajectory, {out.frames} frames, {len(first.atoms)} atoms, "
          f"{len(mols)} molecules, {src}, {mode})")
    return 0


def _chain(first, rest):
    yield first
    yield from rest


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("input")
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--box"); ap.add_argument("--box-lo"); ap.add_argument("--box-hi")
    ap.add_argument("--bonds", help="text file with 0-based atom pairs i j per line; replaces the bonds of an xyz, a mol2 or a pdb without CONECT")
    ap.add_argument("--bond-cutoff", type=float, default=None, help="accepted and ignored; the bond search uses 1.2 x the covalent radii")
    ap.add_argument("--no-strict", action="store_true",
                    help="disable I2 validation (use for crystalline / infinite polymers where bond > L/2 is intentional)")
    ap.add_argument("--topology", help="a trajectory: the LAMMPS data, mol2 or pdb file whose bonds hold its molecules together")
    ap.add_argument("--per-frame", action="store_true",
                    help="a trajectory: each frame's molecules whole on their own, not followed across frames")
    args = ap.parse_args()
    if pbc_traj.is_trajectory(args.input):
        sys.exit(trajectory(args))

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
