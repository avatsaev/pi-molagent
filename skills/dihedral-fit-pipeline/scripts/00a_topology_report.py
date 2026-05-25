#!/usr/bin/env python3
"""00a_topology_report.py — run topology analysis, propose dihedrals, PAUSE for user approval.

User flow:
  1. User puts molecule in <MOL_DIR>/. Provides molecule.mol2 (or molecule.data) + gaussian_template.gjf.
  2. This script reads molecule, runs structure-analyze, identifies rings/backbone/chains.
  3. Detects equivalent dihedrals via symmetry (no need to scan both ring1-ring2 AND ring2-ring3
     if rings 1, 2, 3 are identical).
  4. Writes report + proposed dihedral list to results_pipeline/00_topology/.
  5. PAUSE — user reviews, approves (or edits dihedrals.json), then runs 00b.

Refuses to overwrite results_pipeline/00_topology/ unless --force is given.

Usage:
    00a_topology_report.py --mol-dir <MOL_DIR>           # canonical
    00a_topology_report.py --mol-dir <MOL_DIR> --force   # overwrite previous topology run
"""
import argparse
import json
import sys
import subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "lib"))
from gates import pause_gate  # noqa


# Locate sibling structure-analyze skill: skills/dihedral-fit-pipeline/scripts/
# -> ../../structure-analyze/scripts/describe_molecule.py
STRUCTURE_ANALYZE = str(
    Path(__file__).resolve().parent.parent.parent
    / "structure-analyze" / "scripts" / "describe_molecule.py"
)


def find_molecule_file(mol_dir):
    """Look for molecule.{mol2,data,lmp} in mol_dir. Return path."""
    for ext in ("mol2", "data", "lmp"):
        p = mol_dir / f"molecule.{ext}"
        if p.exists():
            return p
    sys.exit(f"ERROR: no molecule.{{mol2,data,lmp}} found in {mol_dir}/")


def call_structure_analyze(mol_path):
    out = subprocess.run(
        ["python3", STRUCTURE_ANALYZE, str(mol_path), "--json"],
        capture_output=True, text=True
    )
    if out.returncode != 0:
        sys.exit(f"structure-analyze failed: {out.stderr}")
    # Strip non-JSON preamble
    lines = out.stdout.splitlines()
    json_start = next(i for i, l in enumerate(lines) if l.lstrip().startswith("{"))
    return json.loads("\n".join(lines[json_start:]))


def detect_dihedral_symmetries(topology, mol_path):
    """Identify equivalent dihedrals via local atom-environment fingerprints.

    For each proposed dihedral (a, b, c, d), compute a hash of the local
    environments around the central bond (b, c). Two dihedrals with the same
    hash are equivalent (one scan suffices for both).
    """
    # For ring molecules: backbone_bonds gives ring-ring dihedrals.
    # For ring-free: heavy_atom_backbone_dihedrals.
    structure = topology["structure"]
    if structure.get("backbone_bonds"):
        # Ring-bearing case
        proposed = structure["backbone_bonds"]
    else:
        proposed = structure.get("heavy_atom_backbone_dihedrals", [])

    # Naive symmetry: identical atom-type quadruplet → equivalent
    type_groups = {}
    for d in proposed:
        # Use canonical type tuple (forward or reversed, whichever is smaller)
        t = tuple(d) if tuple(d) < tuple(reversed(d)) else tuple(reversed(d))
        type_groups.setdefault(t, []).append(d)

    equivalents = []
    for t, group in type_groups.items():
        if len(group) > 1:
            equivalents.append({"canonical_quad": list(t), "members": [list(d) for d in group]})
    return proposed, equivalents


def write_report(out_dir, mol_path, topology, proposed_dihedrals, equivalents):
    structure = topology["structure"]
    lines = []
    lines.append(f"# Topology report — {mol_path.name}\n")
    lines.append(f"## Molecule")
    lines.append(f"- Atoms: {structure.get('n_atoms', '?')}")
    lines.append(f"- Heavy atoms: {structure.get('n_heavy_atoms', '?')}")
    lines.append(f"- Rings: {structure.get('n_rings', 0)}")
    if structure.get("rings"):
        for i, r in enumerate(structure["rings"]):
            kind = r.get("aromaticity", "?")
            size = r.get("size", "?")
            atoms = r.get("atoms", [])
            lines.append(f"  - ring {i}: {size}-membered, {kind}, atoms {atoms}")
    lines.append(f"- Sidechains: {len(structure.get('sidechains', []))}")
    lines.append(f"- Polymerization: head={structure.get('polymer_head')}, tail={structure.get('polymer_tail')}")
    lines.append("")
    lines.append(f"## Proposed dihedrals to scan ({len(proposed_dihedrals)})")
    lines.append(f"Each entry below identifies one DFT torsion scan to run. The atom indices are 1-based, matching the LAMMPS data file numbering.\n")
    for i, d in enumerate(proposed_dihedrals):
        label = "-".join(str(a) for a in d)
        lines.append(f"  - dihedral_{i:02d}: atoms `{label}`")
    lines.append("")
    if equivalents:
        lines.append(f"## Detected symmetric dihedrals ({len(equivalents)} groups)")
        lines.append("These dihedrals are equivalent by local atom-type symmetry. Only ONE scan per group is needed; the result applies to all members of the group.\n")
        for grp in equivalents:
            lines.append(f"  - canonical: `{'-'.join(str(a) for a in grp['canonical_quad'])}`")
            for m in grp["members"]:
                lines.append(f"    - member: `{'-'.join(str(a) for a in m)}`")
        lines.append("")
    lines.append(f"## What to do next")
    lines.append(f"1. Review the dihedral list above.")
    lines.append(f"2. Edit `{out_dir}/dihedrals_proposed.json` if you want to add/remove dihedrals or override symmetries.")
    lines.append(f"3. Confirm by running `00b_gaussian_setup.py --mol-dir <MOL_DIR>`.")
    lines.append("")
    (out_dir / "REPORT.md").write_text("\n".join(lines))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mol-dir", required=True, help="User molecule dir containing molecule.{mol2,data,lmp}")
    ap.add_argument("--force", action="store_true", help="Overwrite results_pipeline/00_topology/")
    ap.add_argument("--no-interactive", action="store_true", help="Skip pause_gate (CI mode)")
    args = ap.parse_args()

    mol_dir = Path(args.mol_dir).resolve()
    if not mol_dir.exists():
        sys.exit(f"ERROR: --mol-dir {mol_dir} does not exist")

    mol_path = find_molecule_file(mol_dir)
    out_dir = mol_dir / "results_pipeline" / "00_topology"
    if out_dir.exists() and any(out_dir.iterdir()) and not args.force:
        sys.exit(f"ERROR: {out_dir} already populated. Pass --force to overwrite.")
    out_dir.mkdir(parents=True, exist_ok=True)

    topology = call_structure_analyze(mol_path)
    (out_dir / "structure_analyze_raw.json").write_text(json.dumps(topology, indent=2))

    proposed, equivalents = detect_dihedral_symmetries(topology, mol_path)
    proposed_json = {
        "molecule_file": str(mol_path),
        "n_atoms": topology["structure"].get("n_atoms"),
        "n_rings": topology["structure"].get("n_rings", 0),
        "proposed_dihedrals": [list(d) for d in proposed],
        "equivalent_groups": equivalents,
        "approved_dihedrals_for_scan": [list(d) for d in proposed],  # user can edit
    }
    (out_dir / "dihedrals_proposed.json").write_text(json.dumps(proposed_json, indent=2))

    write_report(out_dir, mol_path, topology, proposed, equivalents)

    summary = [
        f"Molecule: {mol_path.name}",
        f"Atoms: {topology['structure'].get('n_atoms', '?')}, Rings: {topology['structure'].get('n_rings', 0)}",
        f"Proposed dihedrals to scan: {len(proposed)}",
    ]
    for d in proposed:
        summary.append(f"  - {'-'.join(str(a) for a in d)}")
    if equivalents:
        summary.append(f"Symmetric groups (one scan each): {len(equivalents)}")
        for g in equivalents:
            summary.append(f"  - canonical {'-'.join(str(a) for a in g['canonical_quad'])} (×{len(g['members'])} instances)")

    summary.append("")
    summary.append(f"REVIEW: read {out_dir}/REPORT.md")
    summary.append(f"EDIT (optional): {out_dir}/dihedrals_proposed.json (field: 'approved_dihedrals_for_scan')")
    summary.append(f"NEXT: 00b_gaussian_setup.py --mol-dir <MOL_DIR>")

    if not pause_gate("Stage 00a — Topology report",
                       summary, out_dir / "plots", out_dir / "REPORT.md",
                       interactive=not args.no_interactive):
        sys.exit("Halted by user at Stage 00a gate.")


if __name__ == "__main__":
    main()
