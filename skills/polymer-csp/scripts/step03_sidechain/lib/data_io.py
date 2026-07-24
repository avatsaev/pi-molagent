#!/usr/bin/env python3
# LAMMPS .data file I/O (atom_style full, minimal sections used by backbone cells).
# Parses what backbone_gen.py writes; writes back in compatible format via backbone_gen.write_lmp.
#
# Pure stdlib. Used by sidechain generators to read backbone-only cells and produce
# sidechain-populated cells (atoms + bonds + box + masses, no FF coeffs).

import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKBONE = os.path.join(_HERE, "..", "backbone_get_test")
if _BACKBONE not in sys.path:
    sys.path.insert(0, _BACKBONE)
import backbone_gen as bg


def parse_data(path):
    """Parse a LAMMPS .data file (atom_style full).

    Returns a dict (see _stdlib_helpers.py for schema):
        {"atoms": {aid: {name, type_id, charge, x, y, z}},
         "bonds": [(a, b), ...],
         "masses": {type_id: mass_amu},
         "box": {xlo, xhi, ylo, yhi, zlo, zhi},
         "header": str,
         "type_names": {type_id: name}}
    """
    with open(path) as f:
        lines = f.readlines()

    header = lines[0].rstrip()
    box = {}
    masses = {}
    type_names = {}      # from `# E_C4` comments on mass lines and atom lines
    atoms = {}
    bonds = []

    # Header lines until the first section name
    section = None
    i = 0
    while i < len(lines):
        s = lines[i].rstrip()
        stripped = s.strip()
        # Box lines
        m = re.match(r"\s*(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(xlo|ylo|zlo)\s+(xhi|yhi|zhi)", s)
        if m:
            lo, hi = float(m.group(1)), float(m.group(2))
            ax = m.group(3)[0]  # x, y, or z
            box[f"{ax}lo"] = lo
            box[f"{ax}hi"] = hi
            i += 1
            continue

        # Section names
        if stripped.startswith("Masses"):
            section = "masses"; i += 1; continue
        if stripped.startswith("Atoms"):
            section = "atoms"; i += 1; continue
        if stripped.startswith("Bonds"):
            section = "bonds"; i += 1; continue
        if stripped.startswith("Angles") or stripped.startswith("Dihedrals") \
                or stripped.startswith("Impropers") or stripped.startswith("Pair Coeffs") \
                or stripped.startswith("Bond Coeffs") or stripped.startswith("Angle Coeffs") \
                or stripped.startswith("Dihedral Coeffs") or stripped.startswith("Improper Coeffs"):
            section = "skip"; i += 1; continue

        # Section content
        if section == "masses" and stripped:
            # "1 12.0110 # E_C4"
            parts = stripped.split()
            if parts[0].isdigit():
                tid = int(parts[0])
                masses[tid] = float(parts[1])
                if "#" in stripped:
                    tail = stripped.split("#", 1)[1].strip()
                    if tail:
                        type_names[tid] = tail
        elif section == "atoms" and stripped:
            parts = stripped.split()
            if parts[0].isdigit():
                # full: aid mol type charge x y z [# name]
                aid = int(parts[0])
                # parts[1] = mol_id (ignored, always 1 in our pipeline)
                tid = int(parts[2])
                chg = float(parts[3])
                x, y, z = float(parts[4]), float(parts[5]), float(parts[6])
                name = type_names.get(tid, f"type{tid}")
                if "#" in stripped:
                    tail = stripped.split("#", 1)[1].strip()
                    if tail:
                        name = tail
                atoms[aid] = {"name": name, "type_id": tid, "charge": chg,
                              "x": x, "y": y, "z": z}
        elif section == "bonds" and stripped:
            parts = stripped.split()
            if parts[0].isdigit():
                # bond_id type a b
                a, b = int(parts[2]), int(parts[3])
                bonds.append((a, b))
        i += 1

    return {
        "atoms": atoms,
        "bonds": bonds,
        "masses": masses,
        "box": box,
        "header": header,
        "type_names": type_names,
    }


def write_data(mol, path, comment=""):
    """Write a mol dict back as a LAMMPS .data file.

    Reuses backbone_gen.write_lmp (which expects an atom LIST). Converts back."""
    # Convert atoms dict → list (ordered by aid)
    atom_list = []
    for aid in sorted(mol["atoms"].keys()):
        a = dict(mol["atoms"][aid])
        a["id"] = aid
        atom_list.append(a)
    lx = mol["box"]["xhi"] - mol["box"]["xlo"]
    ly = mol["box"]["yhi"] - mol["box"]["ylo"]
    lz = mol["box"]["zhi"] - mol["box"]["zlo"]
    # backbone_gen.write_lmp centers Y/Z at 0 by writing -ly/2..+ly/2; this matches
    # backbone_get_test convention. Acceptable for round-trip if box is symmetric.
    bg.write_lmp(path, atom_list, mol["bonds"], lx, ly, lz, comment=comment)


def round_trip_test(in_path, scratch_dir):
    """Read .data → write to scratch → re-read → compare. Returns (ok, diffs)."""
    a = parse_data(in_path)
    out_path = os.path.join(scratch_dir, os.path.basename(in_path) + ".roundtrip")
    write_data(a, out_path, comment="roundtrip-test")
    b = parse_data(out_path)
    diffs = []
    # Counts
    if len(a["atoms"]) != len(b["atoms"]):
        diffs.append(f"atom count: {len(a['atoms'])} vs {len(b['atoms'])}")
    if len(a["bonds"]) != len(b["bonds"]):
        diffs.append(f"bond count: {len(a['bonds'])} vs {len(b['bonds'])}")
    # Per-atom positions (within tolerance)
    for aid in a["atoms"]:
        if aid not in b["atoms"]:
            diffs.append(f"atom {aid} missing in round-trip")
            continue
        for coord in ("x", "y", "z"):
            if abs(a["atoms"][aid][coord] - b["atoms"][aid][coord]) > 1e-4:
                diffs.append(f"atom {aid} {coord}: {a['atoms'][aid][coord]} vs {b['atoms'][aid][coord]}")
    # Per-bond — note that bond ordering may not be preserved; compare as set of unordered pairs
    set_a = set(frozenset(b_) for b_ in a["bonds"])
    set_b = set(frozenset(b_) for b_ in b["bonds"])
    if set_a != set_b:
        diffs.append(f"bond sets differ: {len(set_a ^ set_b)} bonds different")
    # Box
    for k in ("xlo", "xhi", "ylo", "yhi", "zlo", "zhi"):
        if abs(a["box"][k] - b["box"][k]) > 1e-4:
            diffs.append(f"box {k}: {a['box'][k]} vs {b['box'][k]}")
    return len(diffs) == 0, diffs


# ----------------------------------------------------------------------
# Self-test
# ----------------------------------------------------------------------
def _self_test():
    print("[data_io] self-test")
    src = "M_AA.data"  # standalone self-test only
    scratch = "/tmp"
    a = parse_data(src)
    print(f"  Parsed: {len(a['atoms'])} atoms, {len(a['bonds'])} bonds, "
          f"{len(a['masses'])} mass types, "
          f"box Lx={a['box']['xhi']-a['box']['xlo']:.3f} "
          f"Ly={a['box']['yhi']-a['box']['ylo']:.3f} "
          f"Lz={a['box']['zhi']-a['box']['zlo']:.3f}")
    assert len(a["atoms"]) == 29, f"expected 29 atoms in M_AA, got {len(a['atoms'])}"
    assert len(a["bonds"]) == 33, f"expected 33 bonds in M_AA, got {len(a['bonds'])}"
    # Spot-check atom 1 (E_C4)
    assert a["atoms"][1]["name"] == "E_C4", f"atom 1 name {a['atoms'][1]['name']}"
    print(f"  Atom 1: name={a['atoms'][1]['name']}, charge={a['atoms'][1]['charge']:.4f}, "
          f"pos=({a['atoms'][1]['x']:.3f}, {a['atoms'][1]['y']:.3f}, {a['atoms'][1]['z']:.3f})")
    # Round trip
    ok, diffs = round_trip_test(src, scratch)
    if ok:
        print("  Round-trip M_AA.data: OK (counts, positions, bonds, box all match)")
    else:
        print(f"  Round-trip FAILED: {len(diffs)} diffs:")
        for d in diffs[:5]:
            print(f"    - {d}")
        sys.exit(1)
    # Also test a dimer
    src2 = "D_AA_AAF_off0.data"  # standalone self-test only
    b = parse_data(src2)
    assert len(b["atoms"]) == 58, f"expected 58 atoms in dimer, got {len(b['atoms'])}"
    ok, diffs = round_trip_test(src2, scratch)
    assert ok, f"dimer round-trip failed: {diffs[:3]}"
    print(f"  Round-trip D_AA_AAF_off0.data: OK ({len(b['atoms'])} atoms, {len(b['bonds'])} bonds)")
    print("\nAll self-tests passed.")


if __name__ == "__main__":
    _self_test()
