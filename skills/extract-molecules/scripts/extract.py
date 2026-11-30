#!/usr/bin/env python3
"""Extract specific molecules from a LAMMPS atom_style full data file.

Usage:
    python3 extract.py <input.data> -m M1,M2,... -o <output.data> [--keep-original-ids] [--drop-velocities]

By default:
    - Selected atoms are renumbered chain-grouped: the first selected mol becomes
      atoms 1..N1, the second N1+1..N1+N2, etc., in the order mols appear in -m;
      inside a mol, in the order of the input atom IDs. Each mol ID once in -m.
    - Mol IDs renumbered 1..K where K = number of selected mols.
    - Bonds/angles/dihedrals/impropers filtered to those entirely within the
      selection; atom refs remapped.
    - Masses, every Coeffs section and the Type Labels sections preserved as-is
      (unused types harmless for LAMMPS).
    - Box dimensions and the xy xz yz tilt line preserved.
    - Image flags preserved verbatim from input (caller must ensure input has
      valid image flags; use wrap-unwrap skill first if not sure).
    - Charges written exactly: 6 decimals when they give the charge exactly, else the shortest exact form;
      the box, the tilt and the coordinates the same way with 10 decimals.

--keep-original-ids: atoms/mols keep their input IDs (only filtering happens).
--net-charge Q: whole-number charge the selection is meant to carry (default 0; only after the user confirmed it).
--drop-velocities: write the output without the input's Velocities section (only after the user agreed). An input
with a Velocities section and no --drop-velocities: NEED lines, exit 10, nothing written.

The output goes through the charge gate (lib/check_charges.py): every molecule and the whole selection must add up
to a whole number, the selection to --net-charge, and H/O/F charges must have their physical sign.
Exit 0 = PASS, 3 = FAIL (output renamed <output>.QUARANTINE), 10 = NEED (the selection carries a whole-number
charge other than --net-charge: ask the user).
"""
import argparse, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "lib"))
from check_charges import gate


def parse(path):
    """Parse atom_style full LAMMPS data into structured dict."""
    out = {"title": "", "n_atoms": 0, "n_bonds": 0, "n_angles": 0,
           "n_dihedrals": 0, "n_impropers": 0,
           "n_atom_types": 0, "n_bond_types": 0, "n_angle_types": 0,
           "n_dihedral_types": 0, "n_improper_types": 0,
           "box": [(0.0, 0.0)] * 3, "tilt": None,
           "sections": {}}
    SECTIONS = {"Atom Type Labels", "Bond Type Labels", "Angle Type Labels",
                "Dihedral Type Labels", "Improper Type Labels", "Masses", "Pair Coeffs", "Bond Coeffs", "Angle Coeffs",
                "Dihedral Coeffs", "Improper Coeffs", "Atoms", "Bonds", "Angles",
                "Dihedrals", "Impropers", "Velocities",
                "PairIJ Coeffs", "BondBond Coeffs", "BondAngle Coeffs",
                "MiddleBondTorsion Coeffs", "EndBondTorsion Coeffs",
                "AngleTorsion Coeffs", "AngleAngleTorsion Coeffs",
                "BondBond13 Coeffs", "AngleAngle Coeffs"}

    def is_section_header(s):
        for sh in SECTIONS:
            if s == sh or s.startswith(sh + " "): return sh
        return None

    with open(path) as f:
        lines = f.readlines()
    if not lines:
        raise ValueError(f"empty file: {path}")
    out["title"] = lines[0].rstrip("\n")

    i = 1
    # Header
    while i < len(lines):
        s = " ".join(lines[i].split("#", 1)[0].split())
        if not s: i += 1; continue
        if is_section_header(s): break
        for kw, key in (("atoms", "n_atoms"), ("bonds", "n_bonds"), ("angles", "n_angles"),
                        ("dihedrals", "n_dihedrals"), ("impropers", "n_impropers")):
            if s.endswith(" " + kw) and s.split()[0].isdigit():
                out[key] = int(s.split()[0])
        for kw, key in (("atom types", "n_atom_types"), ("bond types", "n_bond_types"),
                        ("angle types", "n_angle_types"),
                        ("dihedral types", "n_dihedral_types"),
                        ("improper types", "n_improper_types")):
            if s.endswith(" " + kw) and s.split()[0].isdigit():
                out[key] = int(s.split()[0])
        for tag, di in (("xlo xhi", 0), ("ylo yhi", 1), ("zlo zhi", 2)):
            if tag in s:
                p = s.split()
                out["box"][di] = (float(p[0]), float(p[1]))
        if "xy xz yz" in s:
            p = s.split()
            out["tilt"] = (float(p[0]), float(p[1]), float(p[2]))
        i += 1

    # Sections
    cur = None; buf = []
    while i < len(lines):
        s = " ".join(lines[i].split())
        sh = is_section_header(s)
        if sh is not None:
            if cur is not None: out["sections"][cur] = buf
            cur = sh; buf = []
            i += 1
            while i < len(lines) and not lines[i].strip(): i += 1
            continue
        if cur is not None: buf.append(lines[i].rstrip("\n"))
        i += 1
    if cur is not None: out["sections"][cur] = buf
    return out


def extract(data, select_mols, keep_original_ids=False):
    """Return new data dict with only atoms in select_mols.
    Renumbers atom IDs chain-grouped + mol IDs 1..K unless keep_original_ids."""
    select_set = set(select_mols)

    # Parse atoms — capture (id, mol, type, q, x, y, z, ix, iy, iz, comment)
    atoms_in = []
    for ln in data["sections"].get("Atoms", []):
        # Capture comment first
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
            if mol in select_set:
                atoms_in.append({"id": aid, "mol": mol, "type": typ, "q": q,
                                 "x": x, "y": y, "z": z, "ix": ix, "iy": iy, "iz": iz,
                                 "comment": comment})
        except (ValueError, IndexError) as e:
            raise ValueError(f"failed to parse Atoms line {ln!r}: {e}")

    if not atoms_in:
        raise ValueError(f"no atoms found with mol_id in {select_mols}")

    # Build remap. Order: by select_mols input order; within each mol, by atom id.
    mol_remap = {}  # old mol → new mol
    atom_remap = {}  # old atom_id → new atom_id
    new_atoms = []
    new_aid = 0
    for new_mol_idx, old_mol in enumerate(select_mols, start=1):
        mol_remap[old_mol] = new_mol_idx
        # Get all atoms in this mol, sort by old atom id
        mol_atoms = sorted([a for a in atoms_in if a["mol"] == old_mol], key=lambda a: a["id"])
        if not mol_atoms:
            raise ValueError(f"selected mol_id {old_mol} has no atoms")
        for a in mol_atoms:
            if keep_original_ids:
                atom_remap[a["id"]] = a["id"]
                new_atoms.append({**a})  # unchanged
            else:
                new_aid += 1
                atom_remap[a["id"]] = new_aid
                new_atoms.append({**a, "id": new_aid, "mol": new_mol_idx})

    selected_old_ids = set(a["id"] for a in atoms_in)

    # Topology filter helpers
    def filter_topo(section_name, n_atom_refs):
        """Returns list of (new_id, type, [new_atom_refs])."""
        out = []
        new_id = 0
        for ln in data["sections"].get(section_name, []):
            s = ln.strip()
            if not s or s.startswith("#"): continue
            p = s.split()
            try:
                etype = int(p[1])
                old_refs = [int(x) for x in p[2:2 + n_atom_refs]]
                if len(old_refs) != n_atom_refs: raise IndexError("too few atom ids")
            except (ValueError, IndexError) as e:
                raise ValueError(f"failed to parse {section_name} line {ln!r}: {e}")
            if any(r not in selected_old_ids for r in old_refs): continue
            new_refs = [atom_remap[r] for r in old_refs]
            new_id += 1
            old_id = int(p[0]) if keep_original_ids else new_id
            out.append((old_id, etype, new_refs))
        return out

    # Bonds (special — i,j keys)
    bonds_out = []
    new_bid = 0
    for ln in data["sections"].get("Bonds", []):
        s = ln.strip()
        if not s or s.startswith("#"): continue
        p = s.split()
        try:
            bt = int(p[1]); i = int(p[2]); j = int(p[3])
        except (ValueError, IndexError) as e:
            raise ValueError(f"failed to parse Bonds line {ln!r}: {e}")
        if i not in selected_old_ids or j not in selected_old_ids: continue
        new_bid += 1
        new_i = atom_remap[i]; new_j = atom_remap[j]
        old_id = int(p[0]) if keep_original_ids else new_bid
        bonds_out.append((old_id, bt, new_i, new_j))

    angles_out = filter_topo("Angles", 3)
    dihedrals_out = filter_topo("Dihedrals", 4)
    impropers_out = filter_topo("Impropers", 4)

    return {
        "title": data["title"],
        "n_atoms": len(new_atoms),
        "n_bonds": len(bonds_out),
        "n_angles": len(angles_out),
        "n_dihedrals": len(dihedrals_out),
        "n_impropers": len(impropers_out),
        "n_atom_types": data["n_atom_types"],
        "n_bond_types": data["n_bond_types"],
        "n_angle_types": data["n_angle_types"],
        "n_dihedral_types": data["n_dihedral_types"],
        "n_improper_types": data["n_improper_types"],
        "box": data["box"],
        "tilt": data["tilt"],
        "atoms": new_atoms,
        "bonds": bonds_out,
        "angles": angles_out,
        "dihedrals": dihedrals_out,
        "impropers": impropers_out,
        "src_sections": data["sections"],
    }


def num(v):
    """10 decimals when they give the number exactly, else the shortest exact form"""
    s = f"{v:.10f}"
    return s if float(s) == v else repr(v)


def write(out, path):
    """Write extracted dict to LAMMPS data file."""
    with open(path, "w") as f:
        f.write(f"{out['title']}\n\n" if out["title"] else "extracted\n\n")
        f.write(f"{out['n_atoms']} atoms\n")
        if out['n_bonds']: f.write(f"{out['n_bonds']} bonds\n")
        if out['n_angles']: f.write(f"{out['n_angles']} angles\n")
        if out['n_dihedrals']: f.write(f"{out['n_dihedrals']} dihedrals\n")
        if out['n_impropers']: f.write(f"{out['n_impropers']} impropers\n")
        f.write("\n")
        f.write(f"{out['n_atom_types']} atom types\n")
        if out['n_bond_types']: f.write(f"{out['n_bond_types']} bond types\n")
        if out['n_angle_types']: f.write(f"{out['n_angle_types']} angle types\n")
        if out['n_dihedral_types']: f.write(f"{out['n_dihedral_types']} dihedral types\n")
        if out['n_improper_types']: f.write(f"{out['n_improper_types']} improper types\n")
        f.write("\n")
        for tag, di in (("xlo xhi", 0), ("ylo yhi", 1), ("zlo zhi", 2)):
            lo, hi = out["box"][di]
            f.write(f"{num(lo)} {num(hi)} {tag}\n")
        if out["tilt"] is not None:
            xy, xz, yz = out["tilt"]
            f.write(f"{num(xy)} {num(xz)} {num(yz)} xy xz yz\n")
        f.write("\n")
        for sec in ("Atom Type Labels", "Bond Type Labels", "Angle Type Labels", "Dihedral Type Labels",
                    "Improper Type Labels", "Masses", "Pair Coeffs", "PairIJ Coeffs", "Bond Coeffs",
                    "Angle Coeffs", "Dihedral Coeffs", "Improper Coeffs", "BondBond Coeffs", "BondAngle Coeffs",
                    "MiddleBondTorsion Coeffs", "EndBondTorsion Coeffs", "AngleTorsion Coeffs",
                    "AngleAngleTorsion Coeffs", "BondBond13 Coeffs", "AngleAngle Coeffs"):
            if sec in out["src_sections"]:
                f.write(f"{sec}\n\n")
                for ln in out["src_sections"][sec]:
                    f.write(ln.rstrip() + "\n")
                f.write("\n")
        # Atoms
        f.write("Atoms # full\n\n")
        for a in out["atoms"]:
            # 6 decimals when they give the charge exactly, else the shortest exact form
            q = f"{a['q']:.6f}"
            if float(q) != a["q"]:
                q = repr(a["q"])
            line = (f"{a['id']} {a['mol']} {a['type']} {q} "
                    f"{num(a['x'])} {num(a['y'])} {num(a['z'])} "
                    f"{a['ix']} {a['iy']} {a['iz']}")
            if a.get("comment"):
                line += "  " + a["comment"]
            f.write(line + "\n")
        f.write("\n")
        if out["bonds"]:
            f.write("Bonds\n\n")
            for bid, bt, i, j in out["bonds"]:
                f.write(f"{bid} {bt} {i} {j}\n")
            f.write("\n")
        for sec, entries in (("Angles", out["angles"]),
                             ("Dihedrals", out["dihedrals"]),
                             ("Impropers", out["impropers"])):
            if entries:
                f.write(f"{sec}\n\n")
                for eid, et, refs in entries:
                    f.write(f"{eid} {et} {' '.join(str(r) for r in refs)}\n")
                f.write("\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", help="input LAMMPS data file")
    ap.add_argument("-m", "--mols", required=True,
                    help="comma-separated mol IDs to extract (e.g. 2,3,6,7,10)")
    ap.add_argument("-o", "--output", required=True, help="output LAMMPS data file")
    ap.add_argument("--keep-original-ids", action="store_true",
                    help="preserve original atom/mol IDs (default: renumber chain-grouped 1..N)")
    ap.add_argument("--drop-velocities", action="store_true",
                    help="write the output without the input's Velocities section (only after the user agreed)")
    ap.add_argument("--net-charge", type=int, default=0,
                    help="whole-number charge the selection is meant to carry (default 0; only after the user "
                         "confirmed it)")
    ap.add_argument("--min-h-charge", type=float, default=None,
                    help="the lowest H charge the user confirmed as intended (only after the NEED question that names it)")
    args = ap.parse_args()

    select_mols = [int(x.strip()) for x in args.mols.split(",")]
    if len(set(select_mols)) != len(select_mols):
        ap.error(f"-m lists a molecule id more than once: {args.mols}")
    if os.path.exists(args.output) and os.path.exists(args.input) and os.path.samefile(args.input, args.output):
        ap.error(f"-o names the input file: {args.output}")
    data = parse(args.input)
    out = extract(data, select_mols, keep_original_ids=args.keep_original_ids)
    if "Velocities" in data["sections"] and not args.drop_velocities:
        print("NEED: The input has a Velocities section; the output will have no velocities.")
        print("NEED: Proceed? (yes = re-run with --drop-velocities / no = stop)")
        return 10
    write(out, args.output)

    print(f"EXTRACT done: {args.input} -> {args.output}")
    print(f"  selected mols: {select_mols} ({len(select_mols)} mols)")
    print(f"  atoms: {out['n_atoms']}  bonds: {out['n_bonds']}  "
          f"angles: {out['n_angles']}  dihedrals: {out['n_dihedrals']}  "
          f"impropers: {out['n_impropers']}")
    if args.keep_original_ids:
        ids = sorted(a["id"] for a in out["atoms"])
        mols = sorted(set(a["mol"] for a in out["atoms"]))
        print(f"  atom id range: [{min(ids)}, {max(ids)}]  mol ids: {mols}")
    else:
        print(f"  renumbered: atoms 1..{out['n_atoms']}, mols 1..{len(select_mols)}")
    return gate(args.output, args.net_charge, min_h_charge=args.min_h_charge)


if __name__ == "__main__":
    sys.exit(main())
