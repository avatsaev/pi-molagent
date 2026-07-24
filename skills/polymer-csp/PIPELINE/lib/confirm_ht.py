#!/usr/bin/env python3
"""confirm_ht.py — gate 00: the Head/Tail confirmation, the one thing the user supplies.

Everything downstream (backbone enumeration, ~5000 LAMMPS cells, every DFT job) is
built on the H/T assignment. If it is wrong, the whole funnel is wrong and we only
find out hours and thousands of core-hours later. So this gate:

  1. reads the ids the user actually declared (head_atom_id / tail_atom_id),
  2. resolves them against input/polymer.mol2 and PRINTS the real atoms, so a human
     can see "86 = H, 87 = H" and catch a typo,
  3. BLOCKS unless --confirm is passed. Printing is not a gate.

Pure stdlib -> login-safe (RULE #0).
"""
import argparse
import json
import os
import sys


def parse_mol2_atoms(path):
    """-> {atom_id: (name, sybyl_type, subst_name)} from the @<TRIPOS>ATOM block."""
    atoms, in_block = {}, False
    with open(path, errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if s.startswith("@<TRIPOS>"):
                in_block = s.startswith("@<TRIPOS>ATOM")
                continue
            if not in_block or not s:
                continue
            f = s.split()
            if len(f) < 6:
                continue
            try:
                aid = int(f[0])
            except ValueError:
                continue
            atoms[aid] = (f[1], f[5], f[7] if len(f) > 7 else "-")
    return atoms


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--confirm", action="store_true",
                    help="acknowledge the H/T assignment and let the pipeline run")
    args = ap.parse_args()
    wd = os.path.realpath(args.workdir)

    cfg_path = os.path.join(wd, "input", "config.json")
    if not os.path.exists(cfg_path):
        sys.exit(f"ERROR: {cfg_path} missing")
    cfg = json.load(open(cfg_path))

    # accept the documented keys; tolerate the short aliases
    head = cfg.get("head_atom_id", cfg.get("head"))
    tail = cfg.get("tail_atom_id", cfg.get("tail"))
    if head is None or tail is None:
        sys.exit(f"ERROR: config.json must declare head_atom_id and tail_atom_id "
                 f"(found keys: {sorted(cfg)})")

    mol2 = cfg.get("mol2_path", "input/polymer.mol2")
    if not os.path.isabs(mol2):
        mol2 = os.path.join(wd, mol2)
    if not os.path.exists(mol2):
        sys.exit(f"ERROR: mol2 not found: {mol2}")

    atoms = parse_mol2_atoms(mol2)
    if not atoms:
        sys.exit(f"ERROR: no @<TRIPOS>ATOM records parsed from {mol2}")

    print(f"  polymer   : {cfg.get('polymer_name','?')}")
    print(f"  mol2      : {mol2}  ({len(atoms)} atoms)")
    for label, aid in (("HEAD", head), ("TAIL", tail)):
        if aid not in atoms:
            sys.exit(f"ERROR: {label} atom id {aid} is not in {mol2} "
                     f"(valid ids 1..{max(atoms)})")
        name, typ, res = atoms[aid]
        print(f"  {label:<10}: id {aid:<4} name={name:<6} type={typ:<6} residue={res}")
    if head == tail:
        sys.exit("ERROR: head_atom_id == tail_atom_id — the chain cannot propagate")

    if not args.confirm:
        print()
        print("  GATE 00 — the entire funnel (backbone, ~5000 LAMMPS cells, every DFT")
        print("  job) is built on the two atoms above. Check them.")
        print("  Wrong? edit input/config.json.  Right? re-run with --confirm-ht.")
        sys.exit(2)

    print("  H/T CONFIRMED — proceeding.")


if __name__ == "__main__":
    main()
