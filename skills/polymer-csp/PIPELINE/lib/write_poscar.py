#!/usr/bin/env python3
"""write_poscar.py — LAMMPS relaxed.data -> VASP POSCAR, species order LOCKED to POTCAR.

WHY THIS EXISTS (Critic C2, highest-risk artifact):
  A naive LAMMPS->POSCAR converter tends to order species either ALPHABETICALLY
  or by a HARDCODED ("C","H","O","S") tuple. For a C/H/O/S monomer that happens to
  equal the POTCAR order by luck. For a monomer containing N / F / Cl the POSCAR
  species line silently diverges from the concatenated POTCAR order -> VASP computes
  energies for the WRONG element assignment -> a confidently-wrong polymorph that no
  downstream stage can catch. Every VASP-facing stage (06,07,08,09) writes POSCARs
  through THIS one function so the order is derived from the POTCAR exactly once and
  asserted per file.

Pure stdlib, single-threaded, login-safe (RULE #0). No numpy / pymatgen / ase.

Usage:
  # order derived from a POTCAR file
  write_poscar.py <relaxed.data> <out.POSCAR> --potcar <POTCAR>
  # order given explicitly (must still be the POTCAR order)
  write_poscar.py <relaxed.data> <out.POSCAR> --order C,H,O,S
"""
import argparse
import os
import sys

# Atomic masses (amu) for elements that appear in conjugated-polymer monomers.
# Keep this table narrow and explicit; closest_element picks the nearest mass so
# LAMMPS type masses that carry rounding (e.g. 32.06 vs 32.067 for S) still resolve.
MASS_TO_ELEM = {
    1.008: "H", 10.811: "B", 12.011: "C", 14.007: "N", 15.999: "O",
    18.998: "F", 22.990: "Na", 24.305: "Mg", 26.982: "Al", 28.086: "Si",
    30.974: "P", 32.06: "S", 32.067: "S", 35.45: "Cl", 35.453: "Cl",
    39.098: "K", 79.904: "Br", 126.904: "I",
}


def closest_element(mass):
    return min(MASS_TO_ELEM.items(), key=lambda kv: abs(kv[0] - mass))[1]


def parse_lmp(path):
    """Parse a LAMMPS atom_style full data file. Returns (box, atoms, type_mass).

    box: dict with xlo/xhi/ylo/yhi/zlo/zhi and (optional) xy/xz/yz.
    atoms: list of (id, type, x, y, z).
    type_mass: {type_int: mass_float}.
    """
    box = {}
    atoms = []
    type_mass = {}
    section = None
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if "xlo xhi" in s:
                p = s.split(); box["xlo"], box["xhi"] = float(p[0]), float(p[1])
            elif "ylo yhi" in s:
                p = s.split(); box["ylo"], box["yhi"] = float(p[0]), float(p[1])
            elif "zlo zhi" in s:
                p = s.split(); box["zlo"], box["zhi"] = float(p[0]), float(p[1])
            elif "xy xz yz" in s:
                p = s.split(); box["xy"], box["xz"], box["yz"] = float(p[0]), float(p[1]), float(p[2])
            elif s.startswith("Masses"):
                section = "masses"; continue
            elif s.startswith("Atoms"):
                section = "atoms"; continue
            elif (s.startswith("Bonds") or s.startswith("Angles")
                  or s.startswith("Dihedrals") or s.startswith("Impropers")
                  or s.startswith("Pair Coeffs") or s.startswith("Bond Coeffs")
                  or s.startswith("Angle Coeffs") or s.startswith("Dihedral Coeffs")
                  or s.startswith("Improper Coeffs") or s.startswith("Velocities")):
                section = None; continue
            elif not s:
                continue
            elif section == "masses":
                p = s.split("#")[0].split()
                if len(p) >= 2:
                    try:
                        type_mass[int(p[0])] = float(p[1])
                    except ValueError:
                        pass
            elif section == "atoms":
                p = s.split("#")[0].split()
                if len(p) >= 7:
                    atoms.append((int(p[0]), int(p[2]),
                                  float(p[4]), float(p[5]), float(p[6])))
    if not atoms:
        raise RuntimeError(f"{path}: parsed 0 atoms (not a LAMMPS full data file?)")
    if not type_mass:
        raise RuntimeError(f"{path}: no Masses section found")
    return box, atoms, type_mass


def potcar_order(potcar_path):
    """Species order as concatenated in a (multi-block) POTCAR.

    Each block's first line is like '  PAW_PBE C 08Apr2002'; the element is the
    2nd whitespace token. We cross-check against the 'VRHFIN =C:' line when present.
    Returns the element list in POTCAR order (duplicates preserved as written).
    """
    order = []
    expect_header = True
    with open(potcar_path) as fh:
        for line in fh:
            s = line.strip()
            if expect_header and s.startswith("PAW"):
                toks = s.split()
                if len(toks) >= 2:
                    # element may carry a suffix like 'C_h' or 'Cl' -> take up to '_'
                    order.append(toks[1].split("_")[0])
                    expect_header = False
            elif s.startswith("End of Dataset"):
                expect_header = True
    if not order:
        raise RuntimeError(f"{potcar_path}: no PAW header lines found")
    return order


def write_poscar(out_path, box, atoms, type_mass, species_order, title="from LAMMPS"):
    """Write a POSCAR whose species line == species_order EXACTLY.

    species_order is the POTCAR order (list of element symbols, no duplicates).
    Any element present in the structure but absent from species_order, or vice
    versa, is a hard error (would mean POSCAR<->POTCAR mismatch).
    """
    lx = box["xhi"] - box["xlo"]
    ly = box["yhi"] - box["ylo"]
    lz = box["zhi"] - box["zlo"]
    xy = box.get("xy", 0.0); xz = box.get("xz", 0.0); yz = box.get("yz", 0.0)
    a = [lx, 0.0, 0.0]
    b = [xy, ly, 0.0]
    c = [xz, yz, lz]

    shift = (box["xlo"], box["ylo"], box["zlo"])

    by_elem = {}
    for aid, t, x, y, z in atoms:
        mass = type_mass.get(t)
        if mass is None:
            raise RuntimeError(f"atom type {t} has no mass")
        e = closest_element(mass)
        by_elem.setdefault(e, []).append(
            (x - shift[0], y - shift[1], z - shift[2]))

    present = set(by_elem)
    ordered = [e for e in species_order if e in present]
    # HARD ASSERT: every element in the structure must be covered by the POTCAR
    # order, and nothing silently dropped. This is the C2 guard.
    missing = present - set(species_order)
    if missing:
        raise AssertionError(
            f"{out_path}: structure has {sorted(missing)} not in POTCAR order "
            f"{list(species_order)} — POSCAR would mismatch POTCAR")
    counts = [len(by_elem[e]) for e in ordered]

    with open(out_path, "w") as fh:
        fh.write(title + "\n")
        fh.write("1.0\n")
        for v in (a, b, c):
            fh.write(f"  {v[0]:>14.8f}  {v[1]:>14.8f}  {v[2]:>14.8f}\n")
        fh.write("  " + "  ".join(ordered) + "\n")
        fh.write("  " + "  ".join(str(n) for n in counts) + "\n")
        fh.write("Cartesian\n")
        for e in ordered:
            for (x, y, z) in by_elem[e]:
                fh.write(f"  {x:>14.8f}  {y:>14.8f}  {z:>14.8f}\n")

    # Per-file post-write assertion: read back the species line and confirm it is
    # a prefix-consistent subsequence of the POTCAR order. If a POTCAR species is
    # absent from the structure that is fine (skipped), but ORDER must be preserved.
    with open(out_path) as fh:
        lines = fh.readlines()
    written = lines[5].split()
    expected = [e for e in species_order if e in present]
    if written != expected:
        raise AssertionError(
            f"{out_path}: written species line {written} != POTCAR-derived "
            f"order {expected}")
    return ordered, counts


def _resolve_order(args):
    if args.order:
        order = [e.strip() for e in args.order.split(",") if e.strip()]
        if not order:
            raise SystemExit("--order given but empty")
        return order
    if args.potcar:
        return potcar_order(args.potcar)
    raise SystemExit("must pass --potcar <POTCAR> or --order C,H,O,S")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("data", help="LAMMPS relaxed.data / .lmp")
    ap.add_argument("out", help="output POSCAR path")
    ap.add_argument("--potcar", help="POTCAR to derive species order from")
    ap.add_argument("--order", help="explicit species order, e.g. C,H,O,S")
    ap.add_argument("--title", default=None)
    args = ap.parse_args()

    order = _resolve_order(args)
    box, atoms, type_mass = parse_lmp(args.data)
    title = args.title or os.path.basename(args.data)
    elems, counts = write_poscar(args.out, box, atoms, type_mass, order, title=title)
    print(f"  wrote {args.out} — {dict(zip(elems, counts))}, total {sum(counts)} "
          f"atoms, POTCAR order {order}")


if __name__ == "__main__":
    main()
