#!/usr/bin/env python3
"""Wrap atoms into PBC box. Format auto-detected from extension.

Usage:
    python3 wrap.py <input> [--box Lx,Ly,Lz | --box-lo a,b,c --box-hi a,b,c] -o <output>
"""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pbc_core import wrap_atoms

def detect_format(path):
    e = os.path.splitext(path)[1].lower().lstrip(".")
    if e in ("data","lmp","lammps"): return "lammps"
    if e in ("xyz",): return "xyz"
    if e in ("mol2",): return "mol2"
    if e in ("pdb",): return "pdb"
    raise ValueError(f"unknown extension: {path}")

def parse_box(args):
    if args.box_lo and args.box_hi:
        lo = [float(x) for x in args.box_lo.split(",")]
        hi = [float(x) for x in args.box_hi.split(",")]
        return lo, hi
    if args.box:
        L = [float(x) for x in args.box.split(",")]
        return [0.0]*3, L
    return None, None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--box", help="Lx,Ly,Lz (assumes box_lo=0,0,0)")
    ap.add_argument("--box-lo")
    ap.add_argument("--box-hi")
    args = ap.parse_args()

    fmt = detect_format(args.input)
    cli_lo, cli_hi = parse_box(args)

    if fmt == "lammps":
        from io_lammps import read_lammps_data, write_lammps_data
        d = read_lammps_data(args.input)
        # If wrapped data file has image flags, integrate them: real_coords first
        coords = [[a["x"], a["y"], a["z"]] for a in d["atoms"]]
        flags  = [[a["ix"], a["iy"], a["iz"]] for a in d["atoms"]]
        # Reconstruct real coords (using existing flags), THEN wrap from scratch
        from pbc_core import real_coords as _rc
        real = _rc(coords, d["box_lo"], d["box_hi"], flags)
        wrapped, new_flags = wrap_atoms(real, d["box_lo"], d["box_hi"], image_flags=None)
        # Write
        coords_override = {d["atoms"][i]["id"]: tuple(wrapped[i]) for i in range(len(d["atoms"]))}
        flags_override  = {d["atoms"][i]["id"]: tuple(new_flags[i]) for i in range(len(d["atoms"]))}
        write_lammps_data(d, args.output, image_flags_override=flags_override, coords_override=coords_override)
        print(f"WRAP done: {args.input} -> {args.output} (LAMMPS)")
    elif fmt == "xyz":
        from io_xyz import read_xyz, write_xyz
        d = read_xyz(args.input)
        lo = d["box_lo"] or cli_lo; hi = d["box_hi"] or cli_hi
        if lo is None: sys.exit("box required for xyz (no Lattice in comment)")
        wrapped, _ = wrap_atoms(d["coords"], lo, hi)
        d["box_lo"], d["box_hi"] = lo, hi
        write_xyz(d, args.output, coords_override=wrapped)
        print(f"WRAP done: {args.input} -> {args.output} (xyz)")
    elif fmt == "mol2":
        from io_mol2 import read_mol2, write_mol2
        d = read_mol2(args.input)
        if cli_lo is None: sys.exit("box required for mol2")
        wrapped, _ = wrap_atoms(d["coords"], cli_lo, cli_hi)
        write_mol2(d, args.output, coords_override=wrapped)
        print(f"WRAP done: {args.input} -> {args.output} (mol2)")
    elif fmt == "pdb":
        from io_pdb import read_pdb, write_pdb
        d = read_pdb(args.input)
        lo = d["box_lo"] or cli_lo; hi = d["box_hi"] or cli_hi
        if lo is None: sys.exit("box required for pdb (no CRYST1 record)")
        wrapped, _ = wrap_atoms(d["coords"], lo, hi)
        d["box_lo"], d["box_hi"] = lo, hi
        write_pdb(d, args.output, coords_override=wrapped)
        print(f"WRAP done: {args.input} -> {args.output} (pdb)")

if __name__ == "__main__":
    main()
