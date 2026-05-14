#!/usr/bin/env python3
"""00_make_gaussian_com.py — Generate a Gaussian G16 .com from a mol2.

Default route: M06-2X / 6-31G** / Hirshfeld-CM5 SP at the input geometry, gas
phase, neutral singlet. Connectivity block emitted in the half-list
(forward-edge) format that Gaussian expects with `geom=connectivity`.

Overridable via CLI flags or env vars (CLI takes precedence):
    --functional STR / DFT_FUNCTIONAL  (default M062X)
    --basis STR      / DFT_BASIS       (default 6-31g**)
    --nproc N        / DFT_NPROC       (default 64)
    --mem STR        / DFT_MEM         (default 160GB)
    --charge N       / DFT_CHARGE      (default 0)
    --mult N         / DFT_MULT        (default 1)

Stdlib only.

Usage:
    00_make_gaussian_com.py <input.mol2> <output.com> [chk_basename] \\
        [--basis 6-31g*] [--nproc 32] [--mem 32GB] [--functional B3LYP]
"""

import sys
import os


def parse_mol2(path):
    elements = []
    bonds = []
    section = None
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if s.startswith("@<TRIPOS>ATOM"):
                section = "ATOM"; continue
            if s.startswith("@<TRIPOS>BOND"):
                section = "BOND"; continue
            if s.startswith("@<TRIPOS>"):
                section = None; continue
            if not s:
                continue
            toks = s.split()
            if section == "ATOM" and len(toks) >= 6 and toks[0].isdigit():
                aid = int(toks[0])
                x = float(toks[2]); y = float(toks[3]); z = float(toks[4])
                elem = toks[5].split(".")[0]
                elements.append((aid, elem, x, y, z))
            elif section == "BOND" and len(toks) >= 4 and toks[0].isdigit():
                a1 = int(toks[1]); a2 = int(toks[2])
                bo_map = {"1": 1.0, "2": 2.0, "3": 3.0, "ar": 1.5, "am": 1.0}
                bo = bo_map.get(toks[3], 1.0)
                bonds.append((a1, a2, bo))
    return elements, bonds


def write_com(out_path, chk_name, elements, bonds,
              charge=0, mult=1, mem="160GB", nproc=64,
              functional="M062X", basis="6-31g**"):
    n = len(elements)
    fwd = {a: [] for a in range(1, n + 1)}
    for a1, a2, bo in bonds:
        i, j = (a1, a2) if a1 < a2 else (a2, a1)
        fwd[i].append((j, bo))

    with open(out_path, "w") as fh:
        fh.write(f"%chk={chk_name}.chk\n")
        fh.write(f"%mem={mem}\n")
        fh.write(f"%nprocshared={nproc}\n")
        fh.write(f"# pop=Hirshfeld {functional}/{basis} geom=connectivity\n")
        fh.write("\n")
        fh.write("Title Card Required\n")
        fh.write("\n")
        fh.write(f"{charge} {mult}\n")
        for aid, elem, x, y, z in elements:
            fh.write(f" {elem:<2s}  {x:14.8f}  {y:14.8f}  {z:14.8f}\n")
        fh.write("\n")
        for i in range(1, n + 1):
            parts = [str(i)]
            for j, bo in sorted(fwd[i]):
                parts.append(str(j))
                parts.append(f"{bo:.1f}")
            fh.write(" " + " ".join(parts) + "\n")
        fh.write("\n")


def parse_args(argv):
    pos = []
    opts = {
        "functional": os.environ.get("DFT_FUNCTIONAL", "M062X"),
        "basis":      os.environ.get("DFT_BASIS", "6-31g**"),
        "nproc":      int(os.environ.get("DFT_NPROC", "64")),
        "mem":        os.environ.get("DFT_MEM", "160GB"),
        "charge":     int(os.environ.get("DFT_CHARGE", "0")),
        "mult":       int(os.environ.get("DFT_MULT", "1")),
    }
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--functional": opts["functional"] = argv[i + 1]; i += 2
        elif a == "--basis":    opts["basis"]      = argv[i + 1]; i += 2
        elif a == "--nproc":    opts["nproc"]      = int(argv[i + 1]); i += 2
        elif a == "--mem":      opts["mem"]        = argv[i + 1]; i += 2
        elif a == "--charge":   opts["charge"]     = int(argv[i + 1]); i += 2
        elif a == "--mult":     opts["mult"]       = int(argv[i + 1]); i += 2
        elif a.startswith("--"):
            sys.stderr.write(f"unknown option: {a}\n"); sys.exit(2)
        else:
            pos.append(a); i += 1
    return pos, opts


def main():
    pos, opts = parse_args(sys.argv[1:])
    if len(pos) < 2:
        sys.stderr.write("Usage: 00_make_gaussian_com.py <input.mol2> <output.com> [chk_basename]\n"
                         "       [--functional M062X] [--basis 6-31g**] [--nproc 64] [--mem 160GB]\n"
                         "       [--charge 0] [--mult 1]\n")
        sys.exit(2)
    in_mol2, out_com = pos[0], pos[1]
    chk = pos[2] if len(pos) > 2 else os.path.splitext(os.path.basename(out_com))[0]

    elements, bonds = parse_mol2(in_mol2)
    write_com(out_com, chk, elements, bonds, **opts)
    sys.stderr.write(
        f"# 00_make_gaussian_com: {len(elements)} atoms, {len(bonds)} bonds, "
        f"{opts['functional']}/{opts['basis']}, nproc={opts['nproc']}, mem={opts['mem']} "
        f"-> {out_com}\n"
    )


if __name__ == "__main__":
    main()
