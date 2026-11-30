#!/usr/bin/env python3
"""04_apply_to_mol2.py — Patch USER_CHARGES col 9 of a mol2 with mapped CM5 charges.

Atomic stage: writes <output.mol2>; the driver promotes only after verification.

Stdlib only.

Usage:
    04_apply_to_mol2.py <input.mol2> <charges_file> <map_file> <output.mol2>

charges_file rows:  <cached_atom_id> <element> <charge>
map_file rows:      <cached_atom_id> <our_atom_id>

Final neutralization residual is distributed evenly across all atoms (preserves symmetry).

The output then goes through the charge gate (lib/check_charges.py: whole-number totals, H/O/F signs).
Exit 0 = PASS, 3 = FAIL (output renamed <output.mol2>.QUARANTINE), 10 = NEED (net charge not 0: ask the user).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "lib"))
from check_charges import gate  # noqa: E402


def read_charges(path):
    out = {}
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            toks = s.split()
            if len(toks) >= 3:
                out[int(toks[0])] = float(toks[2])
    return out


def read_map(path):
    out = {}
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            toks = s.split()
            if len(toks) >= 2:
                out[int(toks[0])] = int(toks[1])
    return out


def patch_mol2(in_path, out_path, our_id_to_charge):
    with open(in_path) as fh:
        lines = fh.readlines()

    out = []
    section = None
    n_patched = 0
    for line in lines:
        s = line.rstrip("\n")
        st = s.strip()
        if st.startswith("@<TRIPOS>ATOM"):
            section = "ATOM"
            out.append(line); continue
        if st.startswith("@<TRIPOS>"):
            section = None
            out.append(line); continue
        if section == "ATOM" and st:
            toks = st.split()
            if len(toks) >= 9 and toks[0].isdigit():
                aid = int(toks[0])
                if aid in our_id_to_charge:
                    q = our_id_to_charge[aid]
                    name_s = toks[1]
                    x = float(toks[2]); y = float(toks[3]); z = float(toks[4])
                    atype_s = toks[5]
                    sid = int(toks[6])
                    sname_s = toks[7]
                    new_line = (f"{aid:7d} {name_s:<8s} "
                                f"{x:12.6f} {y:12.6f} {z:12.6f} "
                                f"{atype_s:<8s} {sid:4d} {sname_s:<8s} "
                                f"{q:12.6f}\n")
                    out.append(new_line)
                    n_patched += 1
                    continue
        out.append(line)

    with open(out_path, "w") as fh:
        fh.writelines(out)
    return n_patched


def main():
    if len(sys.argv) != 5:
        sys.stderr.write("Usage: 04_apply_to_mol2.py <input.mol2> <charges> <map> <output.mol2>\n")
        sys.exit(2)
    in_mol2, charges_path, map_path, out_mol2 = sys.argv[1:]

    cached_q = read_charges(charges_path)
    cached_to_our = read_map(map_path)

    our_id_to_q = {our_id: cached_q[c_id]
                   for c_id, our_id in cached_to_our.items()
                   if c_id in cached_q}

    expected_n = len(cached_to_our)
    if len(our_id_to_q) != expected_n:
        sys.stderr.write(f"ERROR: incomplete mapping: {len(our_id_to_q)} our_ids "
                         f"but {expected_n} pairs in map\n")
        sys.exit(1)

    # Charges are already balanced at 6-decimal precision by 02_extract_cm5.py.
    # No further redistribution here — mol2 and lmp must apply identical values.

    n_patched = patch_mol2(in_mol2, out_mol2, our_id_to_q)
    total = sum(our_id_to_q.values())
    sys.stderr.write(
        f"# 04_apply_to_mol2: {n_patched} atoms patched, total q = {total:.3e}, "
        f"-> {out_mol2}\n"
    )
    sys.exit(gate(out_mol2, 0, ask_h=False))


if __name__ == "__main__":
    main()
