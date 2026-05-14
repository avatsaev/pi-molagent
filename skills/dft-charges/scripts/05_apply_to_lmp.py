#!/usr/bin/env python3
"""05_apply_to_lmp.py — Patch the charge column (col 4) of the Atoms section
of a LAMMPS .lmp file with mapped CM5 charges.

Atomic stage: writes <output.lmp>; the driver promotes only after verification.

Stdlib only.

LAMMPS Atoms format (atom_style full):
    <atom_id> <mol_id> <type> <charge> <x> <y> <z> [# <comment>]

Usage:
    05_apply_to_lmp.py <input.lmp> <charges> <map> <output.lmp>
"""

import sys
import re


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


HDR_RE = re.compile(r"^[A-Z]")


def patch_lmp(in_path, out_path, our_id_to_charge):
    with open(in_path) as fh:
        lines = fh.readlines()

    out = []
    in_atoms = False
    n_patched = 0
    for line in lines:
        s = line.rstrip("\n")
        st = s.strip()
        if re.match(r"^Atoms(\s+#.*)?$", st):
            in_atoms = True
            out.append(line); continue
        if in_atoms and st and not st[0].isdigit() and HDR_RE.match(st):
            in_atoms = False
        if in_atoms and st and st[0].isdigit():
            parts = s.split("#", 1)
            data_part = parts[0].rstrip()
            comment_part = ("#" + parts[1]) if len(parts) > 1 else ""
            toks = data_part.split()
            if len(toks) >= 7:
                try:
                    aid = int(toks[0])
                    if aid in our_id_to_charge:
                        q = our_id_to_charge[aid]
                        toks[3] = f"{q:.6f}"
                        new_data = " ".join(toks)
                        new_line = new_data + ((" " + comment_part) if comment_part else "") + "\n"
                        out.append(new_line)
                        n_patched += 1
                        continue
                except ValueError:
                    pass
        out.append(line)

    with open(out_path, "w") as fh:
        fh.writelines(out)
    return n_patched


def main():
    if len(sys.argv) != 5:
        sys.stderr.write("Usage: 05_apply_to_lmp.py <input.lmp> <charges> <map> <output.lmp>\n")
        sys.exit(2)
    in_lmp, charges_path, map_path, out_lmp = sys.argv[1:]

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

    n_patched = patch_lmp(in_lmp, out_lmp, our_id_to_q)
    total = sum(our_id_to_q.values())
    sys.stderr.write(
        f"# 05_apply_to_lmp: {n_patched} atoms patched, total q = {total:.3e}, "
        f"-> {out_lmp}\n"
    )


if __name__ == "__main__":
    main()
