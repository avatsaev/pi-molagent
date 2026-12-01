#!/usr/bin/env python3
"""00a_topology_report.py — run topology analysis, propose dihedrals, PAUSE for user approval.

User flow:
  1. User puts molecule in <MOL_DIR>/. Provides molecule.mol2 (or molecule.data) + gaussian_template.gjf.
  2. This script runs structure-analyze on it: rings, sidechain arms and, for a ring-free
     molecule, the heavy-atom backbone dihedrals, which become the proposed scans. A molecule
     with rings gets no proposal: its inter-ring quartets come from the user.
  3. Writes report + proposed dihedral list to results_pipeline/00_topology/.
  4. PAUSE — user reviews, approves (or edits dihedrals_proposed.json), then runs 00b.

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


def propose_dihedrals(topology):
    """The heavy-atom backbone dihedrals of a ring-free molecule; [] when it has rings."""
    structure = topology["structure"]
    if structure.get("rings_total", 0):
        return []
    return [list(q) for q in structure.get("heavy_atom_backbone_dihedrals", [])]


def write_report(out_dir, mol_path, topology, proposed_dihedrals):
    structure = topology["structure"]
    sizes = ", ".join(f"{n} x {k}-membered" for k, n in sorted(structure.get("ring_sizes", {}).items(),
                                                              key=lambda kv: int(kv[0])))
    lines = [f"# Topology report — {mol_path.name}\n", "## Molecule",
             f"- Atoms: {structure.get('n_atoms', '?')}, bonds: {structure.get('n_bonds', '?')}",
             f"- Rings: {structure.get('rings_total', 0)}"
             + (f" ({structure.get('rings_aromatic', 0)} aromatic; {sizes})" if sizes else ""),
             f"- Sidechain arms: {structure.get('n_sidechain_arms', 0)}", ""]
    lines.append(f"## Proposed dihedrals to scan ({len(proposed_dihedrals)})")
    if structure.get("rings_total", 0):
        lines.append("The molecule has rings: inter-ring quartets are not detected here. Write the quartets "
                     "to scan into `approved_dihedrals_for_scan` of dihedrals_proposed.json.\n")
    else:
        lines.append("Each entry below identifies one DFT torsion scan to run. The atom indices are 1-based, "
                     "matching the molecule file numbering.\n")
    for i, d in enumerate(proposed_dihedrals):
        lines.append(f"  - dihedral_{i:02d}: atoms `{'-'.join(str(a) for a in d)}`")
    lines += ["", "## What to do next", "1. Review the dihedral list above.",
              f"2. Edit `{out_dir}/dihedrals_proposed.json` if you want to add/remove dihedrals.",
              "3. Confirm by running `00b_gaussian_setup.py --mol-dir <MOL_DIR>`.", ""]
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

    proposed = propose_dihedrals(topology)
    proposed_json = {
        "molecule_file": str(mol_path),
        "n_atoms": topology["structure"].get("n_atoms"),
        "n_rings": topology["structure"].get("rings_total", 0),
        "proposed_dihedrals": proposed,
        "approved_dihedrals_for_scan": proposed,  # user can edit
    }
    (out_dir / "dihedrals_proposed.json").write_text(json.dumps(proposed_json, indent=2))

    write_report(out_dir, mol_path, topology, proposed)

    summary = [
        f"Molecule: {mol_path.name}",
        f"Atoms: {topology['structure'].get('n_atoms', '?')}, Rings: {topology['structure'].get('rings_total', 0)}",
        f"Proposed dihedrals to scan: {len(proposed)}",
    ]
    for d in proposed:
        summary.append(f"  - {'-'.join(str(a) for a in d)}")
    if topology["structure"].get("rings_total", 0):
        summary.append("Rings present: no quartets proposed; write them into approved_dihedrals_for_scan")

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
