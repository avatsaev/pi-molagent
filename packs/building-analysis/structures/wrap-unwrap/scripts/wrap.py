#!/usr/bin/env python3
"""Wrap atoms into PBC box. Format auto-detected from extension.

Usage:
    python3 wrap.py <input> [--box Lx,Ly,Lz | --box-lo a,b,c --box-hi a,b,c] -o <output>
"""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pbc_core import wrap_atoms, real_coords  # noqa: E402
import pbc_io  # noqa: E402
import pbc_traj  # noqa: E402


def trajectory(args):
    """A trajectory: each frame folded into its box, into args.output (a dump for a dump, else extended xyz)."""
    cli_lo, cli_hi = pbc_io.parse_box(args)
    out = pbc_traj.Writer(args.output, pbc_io.molio.for_read(args.input), unwrapped=False)
    try:
        for s in pbc_traj.frames_with_box(args.input, (cli_lo, cli_hi) if cli_lo is not None else None):
            out.write(s, pbc_traj.wrapped(s))
    except ValueError as e:
        out.close()
        print(f"ERROR: frame {out.frames + 1}: {e}")
        return 1
    out.close()
    print(f"WRAP done: {args.input} -> {args.output} (trajectory, {out.frames} frames)")
    return 0


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("input")
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--box", help="Lx,Ly,Lz (assumes box_lo=0,0,0)")
    ap.add_argument("--box-lo")
    ap.add_argument("--box-hi")
    args = ap.parse_args()
    if pbc_traj.is_trajectory(args.input):
        sys.exit(trajectory(args))

    fmt = pbc_io.detect_format(args.input)
    cli_lo, cli_hi = pbc_io.parse_box(args)
    f = pbc_io.read(args.input)
    if fmt == "lammps":
        # the positions the image flags stand for, then wrapped from scratch
        lo, hi = f.box
        wrapped, flags = wrap_atoms(real_coords(f.coords, lo, hi, f.flags), lo, hi, image_flags=None)
        changes = f.write(args.output, wrapped, flags)
        label = "LAMMPS"
    else:
        box = f.box if fmt != "mol2" else None
        if box is None:
            if cli_lo is None:
                sys.exit({"xyz": "box required for xyz (no Lattice in comment)", "mol2": "box required for mol2",
                          "pdb": "box required for pdb (no CRYST1 record)"}[fmt])
            box = (cli_lo, cli_hi)
        wrapped, _ = wrap_atoms(f.coords, box[0], box[1])
        changes = f.write(args.output, wrapped, box=box if f.box is None else None)
        label = fmt
    for note in f.notes + changes:
        print(f"NOTE: {note}")
    print(f"WRAP done: {args.input} -> {args.output} ({label})")


if __name__ == "__main__":
    main()
