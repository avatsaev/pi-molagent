#!/usr/bin/env python3
"""Validate that a structure file has an orthorhombic box (or no box info, which is also OK
if user supplies --box CLI flag downstream). The box is read with structure-convert's molio.

Exits 0 with "OK" on stdout if good. Exits 1 with reason on stderr if triclinic.

Usage:
    python3 validate_box.py <file>
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pbc_io  # noqa: E402
from pbc_io import molio, fmt_pdb, fmt_xyz  # noqa: E402
from molio import fmt_lammps  # noqa: E402


def main():
    if len(sys.argv) != 2:
        print("usage: python3 validate_box.py <file>", file=sys.stderr)
        sys.exit(2)
    path = sys.argv[1]
    try:
        fmt = pbc_io.detect_format(path)
    except ValueError:
        print(f"ERROR: unknown file extension: {path}", file=sys.stderr)
        sys.exit(1)
    text = molio.read_text(path)

    if fmt == "lammps":
        tilt = next((ln for ln in text.split("\n") if "xy xz yz" in ln.split("#")[0]), None)
        if tilt is not None:
            try:
                xy, xz, yz = fmt_lammps.parse(text)[2]["xy xz yz"][:3]
            except (ValueError, IndexError, KeyError):
                print(f"WARN: could not parse tilt factors: {tilt.strip()!r}", file=sys.stderr)
                sys.exit(1)
            if abs(xy) > 1e-9 or abs(xz) > 1e-9 or abs(yz) > 1e-9:
                print(f"TRICLINIC: xy={xy} xz={xz} yz={yz} (any nonzero -> triclinic)", file=sys.stderr)
                sys.exit(1)
        print("OK orthorhombic LAMMPS data")
    elif fmt == "pdb":
        cell = fmt_pdb.read(text, -1, path).cell
        if cell is None:
            print("OK PDB (no CRYST1 record — caller must supply --box at wrap/unwrap step)")
            sys.exit(0)
        a, b, c, al, be, ga = cell.params()
        if abs(al - 90) > 1e-3 or abs(be - 90) > 1e-3 or abs(ga - 90) > 1e-3:
            print(f"TRICLINIC: alpha={round(al, 2)} beta={round(be, 2)} gamma={round(ga, 2)} (must be 90° each)",
                  file=sys.stderr)
            sys.exit(1)
        print(f"OK orthorhombic PDB (a={a:.3f} b={b:.3f} c={c:.3f})")
    elif fmt == "xyz":
        if len(text.splitlines()) < 2:
            print("ERROR: empty xyz", file=sys.stderr)
            sys.exit(1)
        cell = fmt_xyz.read(text, -1, path).cell
        if cell is None:
            print("OK xyz (no Lattice in comment — caller must supply --box at wrap/unwrap step)")
            sys.exit(0)
        v = cell.vectors
        offs = [abs(v[i][j]) for i in range(3) for j in range(3) if i != j]
        if max(offs) > 1e-9:
            print(f"TRICLINIC: Lattice off-diagonals = {offs} (must be all zero)", file=sys.stderr)
            sys.exit(1)
        print(f"OK orthorhombic xyz (Lx={v[0][0]} Ly={v[1][1]} Lz={v[2][2]})")
    else:
        print("OK mol2 (no box info in mol2 format — caller must supply --box at wrap/unwrap step)")
    sys.exit(0)


if __name__ == "__main__":
    main()
