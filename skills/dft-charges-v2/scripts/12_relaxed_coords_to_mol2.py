#!/usr/bin/env python3
"""12_relaxed_coords_to_mol2.py — copy MM-relaxed coordinates from a LAMMPS data
file back into the mol2 they came from.

Why this exists: build_polymer.py writes a raw tiled geometry that can carry
non-bonded contacts near 1.3 A, which makes the Gaussian SCF diverge. lammps-run
--mode relax fixes the geometry but returns a .data file, and a .data carries no
`resid`, which 20_split_units.py needs to group atoms per monomer unit. So the
coordinates are moved back into the mol2, which keeps atom order, resid, SYBYL
types and connectivity.

Only the x/y/z columns of the mol2 are touched. Every atom is element-checked
against the data file's mass before anything is written; a single mismatch aborts.

Stdlib only.

Usage:
  12_relaxed_coords_to_mol2.py <relaxed.data> <original.mol2> <out.mol2>
"""

import sys

SECS = ("Masses", "Atoms", "Bonds", "Angles", "Dihedrals", "Impropers",
        "Velocities")

MASS2EL = [("H", 1.008), ("C", 12.011), ("N", 14.007), ("O", 15.999),
           ("F", 18.998), ("S", 32.06), ("Cl", 35.45), ("Br", 79.904),
           ("Si", 28.085), ("P", 30.974), ("I", 126.904)]


def die(msg):
    sys.stderr.write("ERROR: %s\n" % msg)
    sys.exit(1)


def el_of(m):
    best, bd = None, 1e9
    for e, mm in MASS2EL:
        d = abs(m - mm)
        if d < bd:
            best, bd = e, d
    if bd > 0.6:
        die("cannot identify element for mass %.4f" % m)
    return best


def read_data(path):
    """Return {atom_id: (element, x, y, z)} from an atom_style full data file."""
    sec, masses, rows = None, {}, {}
    for ln in open(path, errors="replace"):
        s = ln.split('#')[0].strip()
        if not s:
            continue
        w = s.split()
        if w[0] in SECS or "Coeffs" in s:
            sec = w[0] if "Coeffs" not in s else "Coeffs"
            continue
        if sec == "Masses":
            masses[int(w[0])] = float(w[1])
        elif sec == "Atoms":
            # id mol type q x y z [ix iy iz]
            if len(w) < 7:
                die("Atoms line has %d columns, need at least 7 "
                    "(atom_style full): %s" % (len(w), s))
            rows[int(w[0])] = (int(w[2]), float(w[4]), float(w[5]), float(w[6]))
    if not rows:
        die("no Atoms section parsed from %s" % path)
    return {i: (el_of(masses[t]), x, y, z) for i, (t, x, y, z) in rows.items()}


def main():
    if len(sys.argv) != 4:
        sys.stderr.write(__doc__)
        return 2
    data_path, mol2_in, mol2_out = sys.argv[1:]

    coords = read_data(data_path)

    out_lines = []
    sec = None
    n_mol2 = 0
    patched = 0
    max_shift = 0.0
    for ln in open(mol2_in, errors="replace"):
        if ln.startswith("@<TRIPOS>"):
            sec = ln.strip()
            out_lines.append(ln)
            continue
        if sec == "@<TRIPOS>ATOM" and ln.strip():
            w = ln.split()
            if len(w) < 6:
                out_lines.append(ln)
                continue
            n_mol2 += 1
            aid = int(w[0])
            if aid not in coords:
                die("mol2 atom id %d is absent from %s" % (aid, data_path))
            el_data, x, y, z = coords[aid]
            el_mol2 = w[5].split(".")[0]
            if el_mol2 != el_data:
                die("atom %d element mismatch: mol2 says %s, data says %s "
                    "(the data file is not this structure)"
                    % (aid, el_mol2, el_data))
            shift = max(abs(float(w[2]) - x), abs(float(w[3]) - y),
                        abs(float(w[4]) - z))
            max_shift = max(max_shift, shift)
            w[2], w[3], w[4] = "%.4f" % x, "%.4f" % y, "%.4f" % z
            tail = w[9:] if len(w) > 9 else []
            fixed = ("%7s %-8s %9s %9s %9s %-6s %4s %-8s %10s"
                     % tuple(w[:9])) if len(w) >= 9 else " ".join(w)
            out_lines.append(fixed + ((" " + " ".join(tail)) if tail else "") + "\n")
            patched += 1
            continue
        out_lines.append(ln)

    if n_mol2 != len(coords):
        die("mol2 has %d atoms but %s has %d" % (n_mol2, data_path, len(coords)))

    with open(mol2_out, "w") as fh:
        fh.writelines(out_lines)

    print("atoms=%d  patched=%d  max_coord_shift=%.3f A" %
          (n_mol2, patched, max_shift))
    print("out=%s" % mol2_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
