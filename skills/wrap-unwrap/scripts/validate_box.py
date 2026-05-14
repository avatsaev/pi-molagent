#!/usr/bin/env python3
"""Validate that a structure file has an orthorhombic box (or no box info, which is also OK
if user supplies --box CLI flag downstream).

Exits 0 with "OK" on stdout if good. Exits 1 with reason on stderr if triclinic.

Usage:
    python3 validate_box.py <file>
"""
import sys, os, re

def detect_format(path):
    e = os.path.splitext(path)[1].lower().lstrip(".")
    if e in ("data","lmp","lammps"): return "lammps"
    if e == "xyz": return "xyz"
    if e == "mol2": return "mol2"
    if e == "pdb": return "pdb"
    return None

def main():
    if len(sys.argv) != 2:
        print("usage: python3 validate_box.py <file>", file=sys.stderr)
        sys.exit(2)
    path = sys.argv[1]
    fmt = detect_format(path)
    if fmt is None:
        print(f"ERROR: unknown file extension: {path}", file=sys.stderr)
        sys.exit(1)

    if fmt == "lammps":
        # Scan header for xy xz yz tilt
        with open(path) as f:
            for ln in f:
                s = ln.strip()
                if any(s.startswith(x) for x in ("Atoms","Masses","Pair","Bond","Angle",
                                                  "Dihedral","Improper","Velocities")):
                    break
                if "xy xz yz" in s:
                    p = s.split()
                    try:
                        xy = float(p[0]); xz = float(p[1]); yz = float(p[2])
                        if abs(xy) > 1e-9 or abs(xz) > 1e-9 or abs(yz) > 1e-9:
                            print(f"TRICLINIC: xy={xy} xz={xz} yz={yz} (any nonzero -> triclinic)",
                                  file=sys.stderr)
                            sys.exit(1)
                    except (ValueError, IndexError):
                        print(f"WARN: could not parse tilt factors: {s!r}", file=sys.stderr)
                        sys.exit(1)
        print("OK orthorhombic LAMMPS data")
        sys.exit(0)
    elif fmt == "pdb":
        # CRYST1 line cols 34-40, 41-47, 48-54 are alpha beta gamma
        with open(path) as f:
            for ln in f:
                if ln.startswith("CRYST1"):
                    al = float(ln[33:40]); be = float(ln[40:47]); ga = float(ln[47:54])
                    if abs(al-90) > 1e-3 or abs(be-90) > 1e-3 or abs(ga-90) > 1e-3:
                        print(f"TRICLINIC: alpha={al} beta={be} gamma={ga} (must be 90° each)",
                              file=sys.stderr)
                        sys.exit(1)
                    print(f"OK orthorhombic PDB (a={ln[6:15].strip()} b={ln[15:24].strip()} c={ln[24:33].strip()})")
                    sys.exit(0)
        print("OK PDB (no CRYST1 record — caller must supply --box at wrap/unwrap step)")
        sys.exit(0)
    elif fmt == "xyz":
        # Extended-xyz Lattice="..." — 9 floats, off-diagonals must be 0
        with open(path) as f:
            lines = f.read().splitlines()
        if len(lines) < 2: print("ERROR: empty xyz", file=sys.stderr); sys.exit(1)
        comment = lines[1]
        m = re.search(r'Lattice="([^"]+)"', comment)
        if m:
            v = [float(x) for x in m.group(1).split()]
            if len(v) == 9:
                offs = [abs(v[1]), abs(v[2]), abs(v[3]), abs(v[5]), abs(v[6]), abs(v[7])]
                if max(offs) > 1e-9:
                    print(f"TRICLINIC: Lattice off-diagonals = {offs} (must be all zero)",
                          file=sys.stderr)
                    sys.exit(1)
                print(f"OK orthorhombic xyz (Lx={v[0]} Ly={v[4]} Lz={v[8]})")
                sys.exit(0)
        print("OK xyz (no Lattice in comment — caller must supply --box at wrap/unwrap step)")
        sys.exit(0)
    elif fmt == "mol2":
        print("OK mol2 (no box info in mol2 format — caller must supply --box at wrap/unwrap step)")
        sys.exit(0)

if __name__ == "__main__":
    main()
