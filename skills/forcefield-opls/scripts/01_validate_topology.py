#!/usr/bin/env python3
"""
01_validate_topology.py — verify that LigParGen's .lmp bond topology
matches a reference mol2's bond topology.

LigParGen sometimes adds spurious bonds or drops real ones during 3D
embedding + distance-based bond perception (notably for 1,2,5-thiadiazoles:
spurious N-N chord within the N-S-N ring). We detect this so the driver
can retry LigParGen with a different random seed.

Output: exit 0 if match; exit 1 if mismatch (with diff printed).

Usage:
  01_validate_topology.py <reference.mol2> <ligpargen.lmp>
    [--allow-spurious-diff N]  (tolerate at most N extra/missing bonds; default 0)
"""
import sys
import argparse
from collections import Counter


def parse_mol2_bonds_and_elements(path):
    atoms = {}
    bonds = []
    section = None
    for l in open(path):
        s = l.strip()
        if s.startswith('@<TRIPOS>'):
            section = s[len('@<TRIPOS>'):].strip()
            continue
        if section == 'ATOM' and s:
            p = s.split()
            if len(p) < 6:
                continue
            aid = int(p[0])
            # Element: try col 6 (SYBYL) first, fall back to col 2
            e = p[5].split('.')[0]
            if len(e) == 2 and e[1].islower():
                el = e[0].upper() + e[1].lower()
            elif e and e[0].isupper() and (len(e) == 1 or not e[1].islower()):
                el = e[0]
            else:
                # chem-env name → parse element letter
                import re
                m = re.search(r'([A-Z][a-z]?)(\d+)$', p[1])
                el = m.group(1) if m else p[1][0]
            atoms[aid] = el
        elif section == 'BOND' and s:
            p = s.split()
            if len(p) >= 3:
                bonds.append((int(p[1]), int(p[2])))
    return atoms, bonds


def parse_lmp_bonds_and_elements(path):
    atoms = {}
    bonds = []
    type2elem = {}
    lines = open(path).readlines()

    # Masses
    i = 0
    while i < len(lines):
        if lines[i].strip() == 'Masses':
            j = i + 1
            while j < len(lines) and lines[j].strip() == '':
                j += 1
            while j < len(lines):
                t = lines[j].strip()
                if not t or t[0].isalpha():
                    break
                pp = t.split()
                try:
                    tid = int(pp[0])
                    m = float(pp[1])
                except Exception:
                    break
                for thresh, sym in [(1.5, 'H'), (14.0, 'C'), (15.0, 'N'),
                                    (17.0, 'O'), (20.0, 'F'), (33.0, 'S'),
                                    (37.0, 'Cl'), (82.0, 'Br'), (128.0, 'I'),
                                    (32.0, 'P')]:
                    if m < thresh:
                        type2elem[tid] = sym
                        break
                else:
                    type2elem[tid] = 'X'
                j += 1
            break
        i += 1

    # Atoms
    i = 0
    while i < len(lines):
        if lines[i].strip().startswith('Atoms'):
            j = i + 1
            while j < len(lines) and lines[j].strip() == '':
                j += 1
            while j < len(lines):
                t = lines[j].strip()
                if not t:
                    break
                pp = t.split()
                try:
                    aid = int(pp[0])
                    tid = int(pp[2])
                    atoms[aid] = type2elem.get(tid, 'X')
                except Exception:
                    break
                j += 1
            break
        i += 1

    # Bonds
    i = 0
    while i < len(lines):
        if lines[i].strip().startswith('Bonds'):
            j = i + 1
            while j < len(lines) and lines[j].strip() == '':
                j += 1
            while j < len(lines):
                t = lines[j].strip()
                if not t:
                    break
                pp = t.split()
                try:
                    a = int(pp[2]); b = int(pp[3])
                    bonds.append((a, b))
                except Exception:
                    break
                j += 1
            break
        i += 1
    return atoms, bonds


def bond_element_histogram(atoms, bonds):
    return Counter(tuple(sorted([atoms[a], atoms[b]])) for (a, b) in bonds)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('reference_mol2')
    ap.add_argument('ligpargen_lmp')
    ap.add_argument('--allow-diff', type=int, default=0)
    args = ap.parse_args()

    ra, rb = parse_mol2_bonds_and_elements(args.reference_mol2)
    la, lb = parse_lmp_bonds_and_elements(args.ligpargen_lmp)

    rh = bond_element_histogram(ra, rb)
    lh = bond_element_histogram(la, lb)
    print(f"REF_BONDS={len(rb)}  elements={dict(rh)}")
    print(f"LMP_BONDS={len(lb)}  elements={dict(lh)}")

    diff_add = lh - rh  # extra bonds in lmp
    diff_miss = rh - lh  # bonds missing in lmp
    n_add = sum(diff_add.values())
    n_miss = sum(diff_miss.values())
    print(f"EXTRA_IN_LMP={dict(diff_add)}")
    print(f"MISSING_IN_LMP={dict(diff_miss)}")
    total_diff = n_add + n_miss
    print(f"TOTAL_DIFF={total_diff}")

    if total_diff <= args.allow_diff:
        print("TOPOLOGY_VALID=yes")
        sys.exit(0)
    print("TOPOLOGY_VALID=no")
    sys.exit(1)


if __name__ == '__main__':
    main()
