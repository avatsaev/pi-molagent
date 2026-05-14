#!/usr/bin/env python3
"""06_verify_neutrality.py — Verify total charge ~ 0 in patched mol2 and lmp,
and that mol2 charges == lmp charges atom-by-atom (within :.6f rounding).

Stdlib only.

Usage:
    06_verify_neutrality.py <patched.mol2> <patched.lmp>

Exit 0 on pass; non-zero with diagnostic on fail.
"""

import sys
import re


def read_mol2_charges(path):
    out = {}
    section = None
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if s.startswith("@<TRIPOS>ATOM"):
                section = "ATOM"; continue
            if s.startswith("@<TRIPOS>"):
                section = None; continue
            if section == "ATOM" and s:
                toks = s.split()
                if len(toks) >= 9 and toks[0].isdigit():
                    out[int(toks[0])] = float(toks[8])
    return out


HDR_RE = re.compile(r"^[A-Z]")


def read_lmp_charges(path):
    out = {}
    in_atoms = False
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if re.match(r"^Atoms(\s+#.*)?$", s):
                in_atoms = True; continue
            if in_atoms and s and not s[0].isdigit() and HDR_RE.match(s):
                in_atoms = False
            if in_atoms and s and s[0].isdigit():
                data = s.split("#", 1)[0]
                toks = data.split()
                if len(toks) >= 7:
                    out[int(toks[0])] = float(toks[3])
    return out


def main():
    if len(sys.argv) != 3:
        sys.stderr.write("Usage: 06_verify_neutrality.py <patched.mol2> <patched.lmp>\n")
        sys.exit(2)
    mol2_path, lmp_path = sys.argv[1:]

    mol2_q = read_mol2_charges(mol2_path)
    lmp_q  = read_lmp_charges(lmp_path)

    errors = []

    tot_mol2 = sum(mol2_q.values())
    if abs(tot_mol2) > 1e-6:
        errors.append(f"mol2 total q = {tot_mol2:.6e} (>1e-6)")
    tot_lmp = sum(lmp_q.values())
    if abs(tot_lmp) > 1e-6:
        errors.append(f"lmp total q = {tot_lmp:.6e} (>1e-6)")

    if set(mol2_q) != set(lmp_q):
        only_mol2 = set(mol2_q) - set(lmp_q)
        only_lmp  = set(lmp_q)  - set(mol2_q)
        errors.append(f"atom-id set mismatch: only in mol2 = {sorted(only_mol2)[:5]}, "
                      f"only in lmp = {sorted(only_lmp)[:5]}")

    diffs = []
    for aid in sorted(set(mol2_q) & set(lmp_q)):
        d = abs(mol2_q[aid] - lmp_q[aid])
        if d > 5e-7:
            diffs.append((aid, mol2_q[aid], lmp_q[aid], d))
    if diffs:
        a, qm, ql, d = diffs[0]
        errors.append(f"mol2 vs lmp per-atom diff > 5e-7 on {len(diffs)} atoms; "
                      f"largest: aid={a} mol2={qm} lmp={ql} diff={d:.6e}")

    if errors:
        sys.stderr.write("FAIL:\n")
        for e in errors:
            sys.stderr.write(f"  {e}\n")
        sys.exit(1)

    sys.stderr.write(
        f"# 06_verify_neutrality: PASS  (mol2 q={tot_mol2:.3e}, lmp q={tot_lmp:.3e}, "
        f"{len(mol2_q)} atoms, max |d_mol2_lmp| < 5e-7)\n"
    )


if __name__ == "__main__":
    main()
