#!/usr/bin/env python3
"""Unwrap molecules using bond connectivity (PBC unfold).
Output: image flags zeroed; coords may lie outside the box."""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pbc_core import unwrap_atoms, autodetect_bonds, real_coords as _rc

def detect_format(path):
    e = os.path.splitext(path)[1].lower().lstrip(".")
    if e in ("data","lmp","lammps"): return "lammps"
    if e == "xyz": return "xyz"
    if e == "mol2": return "mol2"
    if e == "pdb": return "pdb"
    raise ValueError(f"unknown extension: {path}")

def parse_box(args):
    if args.box_lo and args.box_hi:
        return [float(x) for x in args.box_lo.split(",")], [float(x) for x in args.box_hi.split(",")]
    if args.box:
        L = [float(x) for x in args.box.split(",")]
        return [0.0]*3, L
    return None, None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("-o","--output", required=True)
    ap.add_argument("--box"); ap.add_argument("--box-lo"); ap.add_argument("--box-hi")
    ap.add_argument("--bonds", help="text file with 0-based atom pairs i j per line; replaces the bonds of an xyz, a mol2 or a pdb without CONECT")
    ap.add_argument("--bond-cutoff", type=float, default=None, help="accepted and ignored; the bond search uses 1.2 x the covalent radii")
    ap.add_argument("--no-strict", action="store_true",
                    help="disable I2 validation (use for crystalline / infinite polymers where bond > L/2 is intentional)")
    args = ap.parse_args()

    fmt = detect_format(args.input)
    cli_lo, cli_hi = parse_box(args)

    extra_bonds = None
    if args.bonds:
        extra_bonds = []
        with open(args.bonds) as f:
            for ln in f:
                p = ln.split()
                if len(p)>=2: extra_bonds.append((int(p[0]), int(p[1])))

    if fmt == "lammps":
        from io_lammps import read_lammps_data, write_lammps_data
        d = read_lammps_data(args.input)
        # Reconstruct real coords from input (coords + image_flags)
        coords = [[a["x"],a["y"],a["z"]] for a in d["atoms"]]
        flags  = [[a["ix"],a["iy"],a["iz"]] for a in d["atoms"]]
        real = _rc(coords, d["box_lo"], d["box_hi"], flags)
        # Build bond list (0-based indices)
        id_to_idx = {a["id"]: i for i, a in enumerate(d["atoms"])}
        bonds = []
        for b in d["bonds"]:
            i = id_to_idx.get(b["i"]); j = id_to_idx.get(b["j"])
            if i is not None and j is not None: bonds.append((i, j))
        unwrapped = unwrap_atoms(real, d["box_lo"], d["box_hi"], bonds, strict=not args.no_strict)
        # Write with image flags ZEROED, coords absorb everything
        coords_override = {d["atoms"][i]["id"]: tuple(unwrapped[i]) for i in range(len(d["atoms"]))}
        flags_override  = {d["atoms"][i]["id"]: (0,0,0) for i in range(len(d["atoms"]))}
        write_lammps_data(d, args.output, image_flags_override=flags_override, coords_override=coords_override)
        print(f"UNWRAP done: {args.input} -> {args.output} (LAMMPS, {len(bonds)} bonds, {len(set(b[0] for b in bonds)|set(b[1] for b in bonds))} bonded atoms)")
    elif fmt == "xyz":
        from io_xyz import read_xyz, write_xyz
        d = read_xyz(args.input)
        lo = d["box_lo"] or cli_lo; hi = d["box_hi"] or cli_hi
        if lo is None: sys.exit("box required for xyz")
        bonds = extra_bonds or autodetect_bonds(d["coords"], d["elements"], lo, hi)
        unwrapped = unwrap_atoms(d["coords"], lo, hi, bonds, strict=not args.no_strict)
        d["box_lo"], d["box_hi"] = lo, hi
        write_xyz(d, args.output, coords_override=unwrapped)
        print(f"UNWRAP done: {args.input} -> {args.output} (xyz, {len(bonds)} bonds)")
    elif fmt == "mol2":
        from io_mol2 import read_mol2, write_mol2
        d = read_mol2(args.input)
        if cli_lo is None: sys.exit("box required for mol2")
        bonds = [(b["i"], b["j"]) for b in d["bonds"]]
        if extra_bonds: bonds = extra_bonds
        unwrapped = unwrap_atoms(d["coords"], cli_lo, cli_hi, bonds, strict=not args.no_strict)
        write_mol2(d, args.output, coords_override=unwrapped)
        print(f"UNWRAP done: {args.input} -> {args.output} (mol2, {len(bonds)} bonds)")
    elif fmt == "pdb":
        from io_pdb import read_pdb, write_pdb
        d = read_pdb(args.input)
        lo = d["box_lo"] or cli_lo; hi = d["box_hi"] or cli_hi
        if lo is None: sys.exit("box required for pdb (no CRYST1 found)")
        bonds = d["bonds"] if d["bonds"] else (extra_bonds or autodetect_bonds(d["coords"], d["elements"], lo, hi))
        unwrapped = unwrap_atoms(d["coords"], lo, hi, bonds, strict=not args.no_strict)
        d["box_lo"], d["box_hi"] = lo, hi
        write_pdb(d, args.output, coords_override=unwrapped)
        print(f"UNWRAP done: {args.input} -> {args.output} (pdb, {len(bonds)} bonds)")

if __name__ == "__main__":
    main()
