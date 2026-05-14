"""data_file.py — minimal LAMMPS data file parser/writer.

Just enough to:
- Read atoms (id, type, charge, x, y, z) and bonds.
- Read Dihedral Coeffs section (preserving comment lines).
- Replace the Dihedral Coeffs block with a new one (in-place keys).
- Update atom xyz for selected atom IDs.

Pure stdlib.
"""
from pathlib import Path


SECTION_KEYWORDS = (
    "Masses", "Pair Coeffs", "Bond Coeffs", "Angle Coeffs",
    "Dihedral Coeffs", "Improper Coeffs",
    "Atoms", "Bonds", "Angles", "Dihedrals", "Impropers",
    "Velocities",
)


def parse_atoms(path):
    """Return {atom_id: (atom_type, charge, x, y, z)} dict."""
    out = {}
    in_atoms = False
    with open(path) as f:
        for line in f:
            s = line.strip()
            if s.startswith("Atoms"):
                in_atoms = True; continue
            if in_atoms and any(s.startswith(k) for k in SECTION_KEYWORDS if k != "Atoms"):
                break
            if in_atoms and s and not s.startswith("#"):
                parts = s.split()
                try:
                    aid = int(parts[0])
                    at = int(parts[2])
                    q = float(parts[3])
                    x = float(parts[4]); y = float(parts[5]); z = float(parts[6])
                    out[aid] = (at, q, x, y, z)
                except (ValueError, IndexError):
                    pass
    return out


def parse_dihedrals(path):
    """Return list of (id, type, a1, a2, a3, a4)."""
    out = []
    in_d = False
    with open(path) as f:
        for line in f:
            s = line.strip()
            if s.startswith("Dihedrals"):
                in_d = True; continue
            if in_d and any(s.startswith(k) for k in SECTION_KEYWORDS if k != "Dihedrals"):
                break
            if in_d and s and not s.startswith("#"):
                parts = s.split()
                try:
                    out.append((int(parts[0]), int(parts[1]),
                                int(parts[2]), int(parts[3]),
                                int(parts[4]), int(parts[5])))
                except (ValueError, IndexError):
                    pass
    return out


def parse_dihedral_coeffs(path):
    """Return {type: [coef list]}. Preserves coefficient count per line."""
    coeffs = {}
    in_dc = False
    with open(path) as f:
        for line in f:
            s = line.strip()
            if s.startswith("Dihedral Coeffs"):
                in_dc = True; continue
            if in_dc and any(s.startswith(k) for k in SECTION_KEYWORDS if k != "Dihedral Coeffs"):
                break
            if in_dc and s and not s.startswith("#"):
                parts = s.split("#")[0].split()
                try:
                    dtype = int(parts[0])
                    n_terms = int(parts[1])
                    cv = [float(parts[2+i]) for i in range(n_terms)]
                    coeffs[dtype] = cv
                except (ValueError, IndexError):
                    pass
    return coeffs


def write_with_replacements(src_path, dst_path,
                             new_dihedral_coeffs=None,
                             new_atom_xyz=None):
    """Write a copy of src_path to dst_path with optional in-place replacements.

    Parameters
    ----------
    new_dihedral_coeffs : dict {type: [coef list]} or None
        If provided, replaces the entire Dihedral Coeffs block. Comment lines
        from the original block are dropped — supply comments via dict key
        ordering (writer adds `# type N` only).
    new_atom_xyz : dict {atom_id: (x, y, z)} or None
        If provided, atom rows for these IDs get updated coords. Other atom
        rows are preserved verbatim.
    """
    with open(src_path) as f:
        lines = f.readlines()

    out = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        s = line.strip()

        if new_dihedral_coeffs is not None and s.startswith("Dihedral Coeffs"):
            out.append("Dihedral Coeffs\n\n")
            for dtype in sorted(new_dihedral_coeffs.keys()):
                cv = new_dihedral_coeffs[dtype]
                cv_str = " ".join(f"{c:.6f}" for c in cv)
                out.append(f"  {dtype}  {len(cv)}  {cv_str}\n")
            out.append("\n")
            i += 1
            while i < n:
                t = lines[i].strip()
                if any(t.startswith(k) for k in SECTION_KEYWORDS if k != "Dihedral Coeffs"):
                    break
                i += 1
            continue

        if new_atom_xyz is not None and s.startswith("Atoms"):
            out.append(line); i += 1
            if i < n and not lines[i].strip():
                out.append(lines[i]); i += 1
            while i < n:
                t = lines[i].rstrip("\n")
                ts = t.strip()
                if not ts:
                    out.append(lines[i]); i += 1; continue
                if any(ts.startswith(k) for k in SECTION_KEYWORDS if k != "Atoms"):
                    break
                parts = ts.split()
                try:
                    aid = int(parts[0])
                except ValueError:
                    out.append(lines[i]); i += 1; continue
                if aid in new_atom_xyz:
                    nx, ny, nz = new_atom_xyz[aid]
                    parts[4] = f"{nx:.9f}"
                    parts[5] = f"{ny:.9f}"
                    parts[6] = f"{nz:.9f}"
                    out.append("  " + "  ".join(parts) + "\n")
                else:
                    out.append(lines[i])
                i += 1
            continue

        out.append(line)
        i += 1

    Path(dst_path).parent.mkdir(parents=True, exist_ok=True)
    with open(dst_path, "w") as f:
        f.writelines(out)


def find_dihedral_type_for_atoms(path, atom_quad):
    """Return the dihedral type (int) of the first matching dihedral instance."""
    a1, a2, a3, a4 = atom_quad
    for did, dtype, x1, x2, x3, x4 in parse_dihedrals(path):
        if (x1, x2, x3, x4) == (a1, a2, a3, a4) or (x1, x2, x3, x4) == (a4, a3, a2, a1):
            return dtype
    return None


def find_all_dihedral_types_through_bond(data_path, atom_b, atom_c):
    """Return a sorted list of unique dihedral TYPE ids for every dihedral
    in <data_path> whose central bond is (atom_b, atom_c) (or its reverse).

    For a single rotatable bond, *all* dihedrals through that bond rotate
    together when the bond's torsion is driven. For ring-ring bonds there
    are typically 4 such dihedrals at potentially different atom types.
    For a CH2-CH2 bond (DME) there are ~9 (1 OCCO heavy + 8 H-containing).

    Used by the canonical zero_key_dihedral_coeffs() so that ALL rotating
    nharmonic contributions are switched off during a residual-fit scan.
    """
    types = set()
    in_dihedrals = False
    with open(data_path) as f:
        for line in f:
            s = line.strip()
            if s == "Dihedrals" or s.startswith("Dihedrals #"):
                in_dihedrals = True; continue
            if in_dihedrals and any(s.startswith(k) for k in
                                     ("Impropers", "Velocities", "Bonds", "Angles", "Atoms")):
                break
            if in_dihedrals and s:
                parts = s.split()
                if len(parts) >= 6:
                    try:
                        dtype = int(parts[1])
                        b, c = int(parts[3]), int(parts[4])
                        if (b, c) == (atom_b, atom_c) or (b, c) == (atom_c, atom_b):
                            types.add(dtype)
                    except (ValueError, IndexError):
                        continue
    return sorted(types)


def zero_dihedral_types_through_bonds(src_data, dst_data, key_quads):
    """Canonical OCCO/COCC zero for residual-fit scans (handles ring case correctly).

    For each key dihedral (a, b, c, d), enumerate ALL dihedrals through the
    central bond (b, c), collect the union of their types, and zero those
    types' nharmonic coefficients. Other dihedrals (not on a scanned bond)
    keep their original FF values.

    Returns the set of types that were zeroed.
    """
    coeffs = parse_dihedral_coeffs(src_data)
    types_to_zero = set()
    for q in key_quads:
        a, b, c, d = q
        for t in find_all_dihedral_types_through_bond(src_data, b, c):
            types_to_zero.add(t)
    new_coeffs = {}
    for t, cv in coeffs.items():
        new_coeffs[t] = ([0.0] * len(cv)) if t in types_to_zero else list(cv)
    write_with_replacements(src_data, dst_data, new_dihedral_coeffs=new_coeffs)
    return types_to_zero
