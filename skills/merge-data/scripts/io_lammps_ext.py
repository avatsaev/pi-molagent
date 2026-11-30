"""Extended LAMMPS data I/O — structured parse of Angles/Dihedrals/Impropers + Masses/Coeffs.
Builds on the wrap-unwrap io_lammps.py but adds full structured access for merge."""
from __future__ import annotations
import re
import sys, os
from pathlib import Path
# Locate sibling wrap-unwrap skill: skills/merge-data/scripts/ -> ../../wrap-unwrap/scripts
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent.parent / "wrap-unwrap" / "scripts"))
from io_lammps import read_lammps_data as _base_read

def read(path):
    """Parse LAMMPS data; return dict with structured access to all sections.
    Backward-compatible with wrap-unwrap parser (atoms[], bonds[]).
    Adds: angles[], dihedrals[], impropers[], masses{}, coeffs_lines{section:[(type_id, "rest")]}
    """
    d = _base_read(path)
    raw = d["sections_raw"]
    # Sections the merged file cannot carry: PairIJ needs the A-B cross terms, class2 is not joined
    for sec in ("PairIJ Coeffs", "BondBond Coeffs", "BondAngle Coeffs", "MiddleBondTorsion Coeffs",
                "EndBondTorsion Coeffs", "AngleTorsion Coeffs", "AngleAngleTorsion Coeffs",
                "BondBond13 Coeffs", "AngleAngle Coeffs"):
        if any(ln.split("#", 1)[0].strip() for ln in raw.get(sec, [])):
            raise NotImplementedError(
                f"{sec} section in {path}: the merged file would lack it. Only Masses, Pair, Bond, Angle, "
                f"Dihedral and Improper Coeffs are joined"
                + ("; write the input with Pair Coeffs (one line per atom type)" if sec == "PairIJ Coeffs" else ""))

    # Angles
    d["angles"] = _parse_topo(raw.get("Angles", []), 3)
    d["dihedrals"] = _parse_topo(raw.get("Dihedrals", []), 4)
    d["impropers"] = _parse_topo(raw.get("Impropers", []), 4)

    # Validate angle/dihedral/improper atom IDs against atom set
    atom_id_set = {a["id"] for a in d["atoms"]}
    for sec_name, entries in (("Angles", d["angles"]),
                              ("Dihedrals", d["dihedrals"]),
                              ("Impropers", d["impropers"])):
        for e in entries:
            for a in e["atoms"]:
                if a not in atom_id_set:
                    raise ValueError(f"{sec_name} entry id={e['id']} type={e['type']} "
                                     f"references atom {a} not in Atoms section")

    # Masses: type_id -> mass
    d["masses"] = {}
    for ln in raw.get("Masses", []):
        s = ln.strip()
        if not s or s.startswith("#"): continue
        p = s.split()
        try: d["masses"][int(p[0])] = float(p[1])
        except (ValueError, IndexError): pass

    # Coeff sections — keep as list of (type_id, "rest_of_line") so we can rewrite the leading id
    for sec in ("Pair Coeffs","Bond Coeffs","Angle Coeffs","Dihedral Coeffs","Improper Coeffs"):
        key = sec.lower().replace(" ", "_")  # e.g. "pair_coeffs"
        d[key] = _parse_coeff_lines(raw.get(sec, []))

    # Velocities (preserve verbatim text; drop in merge by default)
    d["velocities_raw"] = raw.get("Velocities", [])
    return d


def _parse_topo(lines, n_atoms_per_entry):
    out = []
    for ln in lines:
        s = ln.strip()
        if not s or s.startswith("#"): continue
        p = s.split()
        try:
            tid = int(p[0]); ttype = int(p[1])
            atoms = tuple(int(x) for x in p[2:2+n_atoms_per_entry])
            out.append({"id": tid, "type": ttype, "atoms": atoms})
        except (ValueError, IndexError): pass
    return out


def _parse_coeff_lines(lines):
    """Return list of (type_id, rest_of_line_str) preserving order."""
    out = []
    for ln in lines:
        s = ln.rstrip()
        s_stripped = s.strip()
        if not s_stripped or s_stripped.startswith("#"): continue
        # First token = type id; rest is opaque
        idx = s.find(s_stripped.split()[0])
        tok = s_stripped.split()[0]
        try:
            tid = int(tok)
        except ValueError: continue
        # Find position after the leading int
        rest_start = s.index(tok) + len(tok)
        rest = s[rest_start:].rstrip()
        out.append((tid, rest))
    return out


def write(d, path, drop_velocities=True):
    """Write structured dict to LAMMPS data file."""
    with open(path, "w") as f:
        f.write((d.get("title") or "merged structure").rstrip() + "\n\n")
        # Counts
        f.write(f"{d['n_atoms']} atoms\n")
        if d['n_bonds']: f.write(f"{d['n_bonds']} bonds\n")
        if d['n_angles']: f.write(f"{d['n_angles']} angles\n")
        if d['n_dihedrals']: f.write(f"{d['n_dihedrals']} dihedrals\n")
        if d['n_impropers']: f.write(f"{d['n_impropers']} impropers\n")
        f.write("\n")
        f.write(f"{d['n_atom_types']} atom types\n")
        if d['n_bond_types']: f.write(f"{d['n_bond_types']} bond types\n")
        if d['n_angle_types']: f.write(f"{d['n_angle_types']} angle types\n")
        if d['n_dihedral_types']: f.write(f"{d['n_dihedral_types']} dihedral types\n")
        if d['n_improper_types']: f.write(f"{d['n_improper_types']} improper types\n")
        f.write("\n")
        f.write(f"{d['box_lo'][0]:.10f} {d['box_hi'][0]:.10f} xlo xhi\n")
        f.write(f"{d['box_lo'][1]:.10f} {d['box_hi'][1]:.10f} ylo yhi\n")
        f.write(f"{d['box_lo'][2]:.10f} {d['box_hi'][2]:.10f} zlo zhi\n\n")

        # Masses
        if d.get("masses"):
            f.write("Masses\n\n")
            for tid in sorted(d["masses"]):
                f.write(f"{tid} {d['masses'][tid]}\n")
            f.write("\n")

        # Coeffs sections — rewrite leading type-id
        for sec, key in (("Pair Coeffs", "pair_coeffs"),
                         ("Bond Coeffs", "bond_coeffs"),
                         ("Angle Coeffs", "angle_coeffs"),
                         ("Dihedral Coeffs", "dihedral_coeffs"),
                         ("Improper Coeffs", "improper_coeffs")):
            entries = d.get(key, [])
            if entries:
                f.write(f"{sec}\n\n")
                for tid, rest in entries:
                    f.write(f"{tid}{rest}\n")
                f.write("\n")

        # Atoms (preserve inline comments through merge)
        f.write("Atoms # full\n\n")
        for a in d["atoms"]:
            cmt = a.get("comment", "")
            # 6 decimals when they give the charge exactly, else the shortest exact form
            q = f"{a['q']:.6f}"
            if float(q) != a["q"]:
                q = repr(a["q"])
            line = (f"{a['id']} {a['mol']} {a['type']} {q} "
                    f"{a['x']:.10f} {a['y']:.10f} {a['z']:.10f} "
                    f"{a['ix']} {a['iy']} {a['iz']}")
            if cmt:
                line += f"  {cmt}"
            f.write(line + "\n")
        f.write("\n")

        # Velocities (drop by default)
        if not drop_velocities and d.get("velocities_raw"):
            f.write("Velocities\n\n")
            for ln in d["velocities_raw"]: f.write(ln.rstrip() + "\n")
            f.write("\n")

        # Bonds, Angles, Dihedrals, Impropers
        if d.get("bonds"):
            f.write("Bonds\n\n")
            for b in d["bonds"]:
                f.write(f"{b['id']} {b['type']} {b['i']} {b['j']}\n")
            f.write("\n")
        for sec, key in (("Angles", "angles"), ("Dihedrals", "dihedrals"), ("Impropers", "impropers")):
            if d.get(key):
                f.write(f"{sec}\n\n")
                for e in d[key]:
                    atoms_str = " ".join(str(x) for x in e["atoms"])
                    f.write(f"{e['id']} {e['type']} {atoms_str}\n")
                f.write("\n")
