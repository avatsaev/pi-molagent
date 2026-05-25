#!/usr/bin/env python3
"""00_topology.py — set up <run_root>, ingest inputs, detect topology.

Creates the strict folder structure described in SKILL.md. Refuses to write into
a non-empty <run_root> unless --force is given.

Calls structure-analyze/describe_molecule.py to identify key dihedrals:
- Ring-bearing molecule → backbone_bonds (inter-ring linkers).
- Ring-free molecule    → heavy_atom_backbone_dihedrals

User can override with --key-dihedrals "1-2-5-6,2-5-6-9".

Usage:
    00_topology.py --data molecule.data --dft-scans dft_scan_dir --run-root OUT_DIR
                 [--key-dihedrals AUTO|"a1-a2-a3-a4,..."]
                 [--paths-meta meta.json]
                 [--force]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


STAGE_FOLDERS = [
    "00_inputs",
    "01_dft_outlier_audit",
    "02_lammps_initial_scan",
    "Fitting",
    "04_verification",
    "05_Ordering_test",
    "all_plots",
]


def ensure_empty_or_force(run_root, force):
    p = Path(run_root)
    if p.exists() and any(p.iterdir()) and not force:
        sys.exit(f"ERROR: run_root '{p}' is not empty. "
                 f"Pass --force to overwrite, or pick a fresh path.")
    p.mkdir(parents=True, exist_ok=True)


def make_stage_folders(run_root):
    for f in STAGE_FOLDERS:
        (Path(run_root) / f).mkdir(parents=True, exist_ok=True)
        if f.startswith("0") and not f.endswith("plots"):
            (Path(run_root) / f / "plots").mkdir(exist_ok=True)


def call_structure_analyze(data_path):
    """Run describe_molecule.py --json on the data file. Strip non-JSON lines."""
    # Locate sibling structure-analyze skill: skills/dihedral-fit-pipeline/scripts/
    # -> ../../structure-analyze/scripts/describe_molecule.py
    _here = Path(__file__).resolve().parent
    describe = _here.parent.parent / "structure-analyze" / "scripts" / "describe_molecule.py"
    cmd = [
        "python3",
        str(describe),
        str(data_path),
        "--json",
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, check=False)
    text = out.stdout + out.stderr
    # Find JSON object (first '{' to last '}' on its own line)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0:
        sys.exit(f"ERROR: structure-analyze produced no JSON.\n{text}")
    return json.loads(text[start:end+1])


def parse_key_dihedrals(arg, topology):
    """Return list of 4-tuples of atom IDs (key dihedrals to fit)."""
    if arg == "AUTO":
        struct = topology["structure"]
        if struct.get("rings_total", 0) > 0:
            # Ring-bearing: read backbone_bonds, but we need quadruplets, not just bonds.
            # Auto-detection of inter-ring 4-atom dihedrals from bonds requires the user
            # to either run 21_expand_types.py first or provide explicit quadruplets.
            print("INFO: ring-bearing molecule detected. "
                  "Auto-detect of inter-ring dihedral quadruplets not yet implemented; "
                  "please pass --key-dihedrals explicitly with atom-ID quadruplets.",
                  file=sys.stderr)
            return None
        else:
            quads = struct.get("heavy_atom_backbone_dihedrals", [])
            if not quads:
                sys.exit("ERROR: no heavy_atom_backbone_dihedrals detected in topology.")
            return [tuple(q) for q in quads]
    else:
        out = []
        for spec in arg.split(","):
            quad = tuple(int(x) for x in spec.strip().split("-"))
            if len(quad) != 4:
                sys.exit(f"ERROR: --key-dihedrals expects atom-ID quadruplets like '1-2-5-6', got '{spec}'")
            out.append(quad)
        return out


def grid_policy_check(csv_path, expected_step=10.0):
    """Verify DFT scan constraint angles start at 0° and step uniformly.

    User policy "when we do dihedral scans before starting scan,
    the dihedral of interest is put to 0. So when we scan we have exactly 0 10 20 30 40 etc"

    Returns dict with: 'on_grid' (bool), 'first_constraint', 'step_size_inferred',
    'recommendation' (str if violation).
    """
    import csv as _csv
    rows = []
    with open(csv_path) as f:
        for r in _csv.DictReader(f):
            try:
                rows.append(float(r.get("constraint_angle_deg") or r.get("angle_deg")))
            except (KeyError, ValueError, TypeError):
                continue
    rows = sorted(rows)
    if not rows:
        return {"on_grid": False, "first_constraint": None,
                "step_size_inferred": None, "recommendation": "no rows in csv"}
    first = rows[0]
    # If first constraint isn't on the step-grid (allowing tiny float fuzz),
    # recommend re-running.
    on_grid = abs(first % expected_step) < 0.05 or abs((first % expected_step) - expected_step) < 0.05
    rec = None
    if not on_grid:
        rec = (f"first constraint = {first:.4f}° → not on a 0,10,20,... grid. "
               f"Re-run the DFT scan with the scanned dihedral pre-set to 0° before "
               f"launching modredundant. This avoids downstream interpolation error.")
    return {"on_grid": on_grid, "first_constraint": first,
            "step_size_inferred": expected_step, "recommendation": rec}


def ingest_dft_scans(dft_scans_dir, dst_dir):
    """Copy *_pes.csv files into <run_root>/00_inputs/dft_scans/.

    Also runs a grid-policy check on each scan and reports any violations.
    """
    src = Path(dft_scans_dir)
    if not src.is_dir():
        sys.exit(f"ERROR: --dft-scans path '{src}' is not a directory")
    csvs = sorted(src.glob("*_pes.csv"))
    if not csvs:
        sys.exit(f"ERROR: no *_pes.csv files in {src}")
    dst = Path(dst_dir) / "dft_scans"
    dst.mkdir(parents=True, exist_ok=True)
    grid_violations = []
    for c in csvs:
        shutil.copy(c, dst / c.name)
        check = grid_policy_check(c)
        if not check["on_grid"]:
            grid_violations.append((c.name, check))
    if grid_violations:
        print("\n" + "="*70)
        print("  GRID-POLICY VIOLATION (Stage 00 check)")
        print("="*70)
        print("  USER POLICY: DFT dihedral scans should pre-set the scanned dihedral to 0°")
        print("  before launching modredundant, so constraint angles are 0, 10, 20, ...")
        print("  These scans violate that policy:\n")
        for name, ch in grid_violations:
            print(f"  ⚠ {name}: first constraint = {ch['first_constraint']:.4f}° (not 0)")
            print(f"     {ch['recommendation']}")
        print("="*70 + "\n")
    return [c.name for c in csvs], [v[0] for v in grid_violations]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="LAMMPS data file (production FF state)")
    ap.add_argument("--dft-scans", required=True, help="Directory of <name>_pes.csv files")
    ap.add_argument("--run-root", required=True, help="Output run-root (must be empty)")
    ap.add_argument("--key-dihedrals", default="AUTO",
                    help='AUTO (call structure-analyze) or "a1-a2-a3-a4,..."')
    ap.add_argument("--paths-meta", default=None,
                    help="JSON file mapping scan name → conformer state metadata")
    ap.add_argument("--force", action="store_true",
                    help="Overwrite non-empty run_root")
    args = ap.parse_args()

    ensure_empty_or_force(args.run_root, args.force)
    make_stage_folders(args.run_root)

    inputs_dir = Path(args.run_root) / "00_inputs"

    # Copy data file
    shutil.copy(args.data, inputs_dir / "molecule.data")
    data_in_inputs = inputs_dir / "molecule.data"

    # Topology detection
    topo = call_structure_analyze(data_in_inputs)
    with open(inputs_dir / "topology.json", "w") as f:
        json.dump(topo, f, indent=2)

    # Key dihedrals
    key_dihs = parse_key_dihedrals(args.key_dihedrals, topo)
    if key_dihs is None:
        sys.exit(1)

    # DFT scans (with grid-policy check)
    csvs, grid_violations = ingest_dft_scans(args.dft_scans, inputs_dir)

    # Paths meta
    paths_meta = {}
    if args.paths_meta:
        with open(args.paths_meta) as f:
            paths_meta = json.load(f)

    # Manifest
    manifest = {
        "run_root": str(Path(args.run_root).resolve()),
        "data_file": "00_inputs/molecule.data",
        "topology_file": "00_inputs/topology.json",
        "key_dihedrals": [list(q) for q in key_dihs],
        "dft_scans": csvs,
        "grid_policy_violations": grid_violations,
        "paths_meta": paths_meta,
        "n_atoms": topo["structure"]["n_atoms"],
        "n_rings": topo["structure"]["rings_total"],
        "n_heavy_atom_backbone_dihedrals": topo["structure"].get("n_heavy_atom_backbone_dihedrals", 0),
    }
    with open(Path(args.run_root) / "MANIFEST.json", "w") as f:
        json.dump(manifest, f, indent=2)

    print("=" * 60)
    print(f"run_root: {Path(args.run_root).resolve()}")
    print(f"  n_atoms      : {manifest['n_atoms']}")
    print(f"  n_rings      : {manifest['n_rings']}")
    print(f"  key_dihedrals: {len(key_dihs)}")
    for q in key_dihs:
        print(f"     {q}")
    print(f"  DFT scans    : {len(csvs)}")
    for c in csvs:
        print(f"     {c}")
    print("=" * 60)
    print(f"Wrote: {Path(args.run_root).resolve() / 'MANIFEST.json'}")
    print(f"Next: run 01_dft_outlier_audit.py --run-root {args.run_root}")


if __name__ == "__main__":
    main()
