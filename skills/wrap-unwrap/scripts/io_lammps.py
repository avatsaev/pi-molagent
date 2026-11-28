"""LAMMPS data file I/O. atom_style full + optional image flags."""
from __future__ import annotations
import re


def read_lammps_data(path):
    """Parse atom_style full LAMMPS data file. Triclinic → raises.

    Returns dict with keys:
        title, n_atoms, n_bonds, n_angles, n_dihedrals, n_impropers,
        n_atom_types, n_bond_types, n_angle_types, n_dihedral_types, n_improper_types,
        box_lo (3,), box_hi (3,),
        atoms: list of dicts {id, mol, type, q, x, y, z, ix, iy, iz}
        bonds: list of dicts {id, type, i, j}  (atom IDs, NOT 0-based indices)
        sections_raw: dict of section_name -> list of raw lines (preserved verbatim
                       for sections we don't need to mutate: Masses, Pair Coeffs, etc.)
    """
    with open(path) as f:
        lines = f.readlines()

    if not lines:
        raise ValueError(f"empty file: {path}")
    out = {
        "title": lines[0].rstrip("\n"),
        "n_atoms": 0, "n_bonds": 0, "n_angles": 0, "n_dihedrals": 0, "n_impropers": 0,
        "n_atom_types": 0, "n_bond_types": 0, "n_angle_types": 0,
        "n_dihedral_types": 0, "n_improper_types": 0,
        "box_lo": [0.0, 0.0, 0.0], "box_hi": [0.0, 0.0, 0.0],
        "atoms": [], "bonds": [], "sections_raw": {},
    }

    SECTIONS = ("Masses","Pair Coeffs","Bond Coeffs","Angle Coeffs",
                "Dihedral Coeffs","Improper Coeffs","Atoms","Bonds","Angles",
                "Dihedrals","Impropers","Velocities","PairIJ Coeffs",
                "BondBond Coeffs","BondAngle Coeffs","MiddleBondTorsion Coeffs",
                "EndBondTorsion Coeffs","AngleTorsion Coeffs",
                "AngleAngleTorsion Coeffs","BondBond13 Coeffs",
                "AngleAngle Coeffs")

    # ---- Header ----
    i = 1
    while i < len(lines):
        ln = lines[i].strip()
        if not ln:
            i += 1; continue
        # Hit a section header
        if any(ln.startswith(s) for s in SECTIONS):
            break
        # parse header counts
        for kw, key in (("atoms","n_atoms"),("bonds","n_bonds"),("angles","n_angles"),
                        ("dihedrals","n_dihedrals"),("impropers","n_impropers")):
            m = re.match(rf"^(\d+)\s+{kw}\s*$", ln)
            if m: out[key] = int(m.group(1))
        for kw, key in (("atom types","n_atom_types"),("bond types","n_bond_types"),
                        ("angle types","n_angle_types"),("dihedral types","n_dihedral_types"),
                        ("improper types","n_improper_types")):
            m = re.match(rf"^(\d+)\s+{kw}\s*$", ln)
            if m: out[key] = int(m.group(1))
        # Box bounds
        for tag, di in (("xlo xhi", 0), ("ylo yhi", 1), ("zlo zhi", 2)):
            if tag in ln:
                p = ln.split()
                out["box_lo"][di] = float(p[0]); out["box_hi"][di] = float(p[1])
        # Triclinic check
        if "xy xz yz" in ln:
            vals = ln.split()
            if any(abs(float(v)) > 1e-9 for v in vals[:3]):
                raise NotImplementedError("triclinic box not supported")
        i += 1

    # ---- Sections ----
    cur = None; buf = []
    while i < len(lines):
        ln = lines[i].rstrip("\n")
        s = ln.strip()
        new_sec = None
        for sec in SECTIONS:
            if s == sec or s.startswith(sec + " "):  # support "Atoms # full"
                new_sec = sec; break
        if new_sec is not None:
            if cur is not None: out["sections_raw"][cur] = buf
            cur = new_sec; buf = []
            i += 1
            while i < len(lines) and not lines[i].strip(): i += 1
            continue
        if cur is not None: buf.append(ln)
        i += 1
    if cur is not None: out["sections_raw"][cur] = buf

    # ---- Atoms section parse (atom_style full only) ----
    # Validate atom_style via column count: full = 7 mandatory cols (id mol type q x y z)
    # atom_style atomic has 5 cols (id type x y z) → reject hard.
    if "Atoms" in out["sections_raw"]:
        # Find first non-empty non-comment line to infer column count
        # (strip inline comments first — they would otherwise add bogus columns)
        sample_p = None
        for ln in out["sections_raw"]["Atoms"]:
            s = ln.split("#", 1)[0].strip()
            if s:
                sample_p = s.split(); break
        if sample_p is not None:
            ncol_no_img = len(sample_p) if len(sample_p) <= 7 else 7
            ncol = len(sample_p)
            # Heuristic: atom_style full requires charge column → float-parsable col[3]
            try:
                float(sample_p[3])
                # could be full (id mol type q x y z) or molecular (no q)
                # full: col 1 = int (mol_id), col 2 = int (type), col 3 = float (charge)
                # molecular: col 1 = int (mol_id), col 2 = int (type), col 3-5 = float (x,y,z)
                int(sample_p[1]); int(sample_p[2])
                if ncol in (7, 10):
                    style = "full"
                elif ncol in (6, 9):
                    style = "molecular"
                else:
                    style = "unknown"
            except (ValueError, IndexError):
                style = "atomic_or_unknown"
            if style not in ("full",):
                raise NotImplementedError(
                    f"Only atom_style full is supported (id mol type q x y z [ix iy iz]). "
                    f"Detected style '{style}' (column count {ncol} in Atoms line: {sample_p}). "
                    "If this is intentional, convert the data file to atom_style full first."
                )
        for ln in out["sections_raw"]["Atoms"]:
            # Capture inline comment (preserve through merge)
            comment = ""
            if "#" in ln:
                parts = ln.split("#", 1)
                ln_clean = parts[0].strip()
                comment = "#" + parts[1].rstrip()
            else:
                ln_clean = ln.strip()
            if not ln_clean: continue
            p = ln_clean.split()
            try:
                aid = int(p[0]); mol = int(p[1]); typ = int(p[2])
                q = float(p[3]); x = float(p[4]); y = float(p[5]); z = float(p[6])
                ix = int(p[7]) if len(p) >= 10 else 0
                iy = int(p[8]) if len(p) >= 10 else 0
                iz = int(p[9]) if len(p) >= 10 else 0
                out["atoms"].append({
                    "id": aid, "mol": mol, "type": typ, "q": q,
                    "x": x, "y": y, "z": z, "ix": ix, "iy": iy, "iz": iz,
                    "comment": comment,
                })
            except (ValueError, IndexError) as e:
                raise ValueError(f"failed to parse Atoms line: {ln!r}: {e}")

    # ---- Bonds section parse (validate atom IDs) ----
    atom_id_set = {a["id"] for a in out["atoms"]}
    if "Bonds" in out["sections_raw"]:
        for ln in out["sections_raw"]["Bonds"]:
            ln = ln.split("#", 1)[0].strip()
            if not ln or ln.startswith("#"): continue
            p = ln.split()
            try:
                bid = int(p[0]); btype = int(p[1])
                i = int(p[2]); j = int(p[3])
                if i not in atom_id_set or j not in atom_id_set:
                    raise ValueError(
                        f"Bond references atom ID not in Atoms section: "
                        f"bond id={bid} type={btype} i={i} j={j}. "
                        f"Likely consequence of `reset_atoms id` mismatch between data and bonds. "
                        "Re-merge without reset_atoms id."
                    )
                out["bonds"].append({"id": bid, "type": btype, "i": i, "j": j})
            except (ValueError, IndexError) as e:
                if "Bond references atom ID" in str(e): raise
                # other parse errors → skip silently is fine for blank/garbage lines
                pass

    return out


def write_lammps_data(data, path, image_flags_override=None, coords_override=None):
    """Write LAMMPS data preserving most sections; rewriting Atoms with new coords/flags.

    Args:
        data: dict from read_lammps_data
        path: output file
        image_flags_override: dict {atom_id: (ix,iy,iz)} — replaces input flags
        coords_override: dict {atom_id: (x,y,z)} — replaces input coords
    """
    with open(path, "w") as f:
        f.write(data["title"].rstrip() + "\n\n")
        # Counts
        f.write(f"{data['n_atoms']} atoms\n")
        if data['n_bonds']: f.write(f"{data['n_bonds']} bonds\n")
        if data['n_angles']: f.write(f"{data['n_angles']} angles\n")
        if data['n_dihedrals']: f.write(f"{data['n_dihedrals']} dihedrals\n")
        if data['n_impropers']: f.write(f"{data['n_impropers']} impropers\n")
        f.write("\n")
        f.write(f"{data['n_atom_types']} atom types\n")
        if data['n_bond_types']: f.write(f"{data['n_bond_types']} bond types\n")
        if data['n_angle_types']: f.write(f"{data['n_angle_types']} angle types\n")
        if data['n_dihedral_types']: f.write(f"{data['n_dihedral_types']} dihedral types\n")
        if data['n_improper_types']: f.write(f"{data['n_improper_types']} improper types\n")
        f.write("\n")
        # Box
        f.write(f"{data['box_lo'][0]:.10f} {data['box_hi'][0]:.10f} xlo xhi\n")
        f.write(f"{data['box_lo'][1]:.10f} {data['box_hi'][1]:.10f} ylo yhi\n")
        f.write(f"{data['box_lo'][2]:.10f} {data['box_hi'][2]:.10f} zlo zhi\n")
        f.write("\n")
        # Preserved sections (Masses, Pair Coeffs, etc.) — write verbatim
        for sec in ("Masses","Pair Coeffs","PairIJ Coeffs","Bond Coeffs","Angle Coeffs",
                    "Dihedral Coeffs","Improper Coeffs","BondBond Coeffs","BondAngle Coeffs",
                    "MiddleBondTorsion Coeffs","EndBondTorsion Coeffs","AngleTorsion Coeffs",
                    "AngleAngleTorsion Coeffs","BondBond13 Coeffs","AngleAngle Coeffs"):
            if sec in data["sections_raw"]:
                f.write(f"{sec}\n\n")
                for ln in data["sections_raw"][sec]:
                    f.write(ln.rstrip() + "\n")
                f.write("\n")
        # Atoms (rewrite with optional overrides; preserve inline comments)
        f.write("Atoms # full\n\n")
        for a in data["atoms"]:
            aid = a["id"]
            x, y, z = a["x"], a["y"], a["z"]
            ix, iy, iz = a["ix"], a["iy"], a["iz"]
            if coords_override and aid in coords_override:
                x, y, z = coords_override[aid]
            if image_flags_override and aid in image_flags_override:
                ix, iy, iz = image_flags_override[aid]
            cmt = a.get("comment", "")
            # 6 decimals when they give the charge exactly, else the shortest exact form
            q = f"{a['q']:.6f}"
            if float(q) != a["q"]:
                q = repr(a["q"])
            line = (f"{aid} {a['mol']} {a['type']} {q} "
                    f"{x:.10f} {y:.10f} {z:.10f} {ix} {iy} {iz}")
            if cmt:
                line += f"  {cmt}"
            f.write(line + "\n")
        f.write("\n")
        # Bonds, Angles, Dihedrals, Impropers, Velocities — verbatim
        for sec in ("Velocities","Bonds","Angles","Dihedrals","Impropers"):
            if sec in data["sections_raw"]:
                f.write(f"{sec}\n\n")
                for ln in data["sections_raw"][sec]:
                    f.write(ln.rstrip() + "\n")
                f.write("\n")
