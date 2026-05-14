#!/usr/bin/env python3
"""run_all.py — dispatcher for the full pipeline.

Stages in order. Each stage pauses for user approval (interactive gate) — do NOT
add --no-interactive without explicit user authorization.

Usage:
  python3 run_all.py --run-root <path> --data <data> --dft-scans <dir>
                      [--key-dihedrals AUTO|"a1-a2-a3-a4,..."] [--paths-meta meta.json]
"""
import argparse
import subprocess
import sys
from pathlib import Path


SCRIPT_DIR = Path(__file__).parent
STAGES = [
    ("00_topology.py",            ["--data", "%data%", "--dft-scans", "%dft%",
                                    "--key-dihedrals", "%keydih%"]),
    ("01_dft_outlier_audit.py",   []),
    ("02_lammps_initial_scan.py", ["--mode", "auto"]),
    ("03_fit.py",                 ["--mode", "auto"]),
    ("04_verification.py",        ["--mode", "auto"]),
    ("05_ordering_test.py",       ["--mode", "auto"]),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-root", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--dft-scans", required=True)
    ap.add_argument("--key-dihedrals", default="AUTO")
    ap.add_argument("--paths-meta", default=None)
    ap.add_argument("--start-stage", default="00",
                    help="Skip stages numbered below this (00..05)")
    args = ap.parse_args()

    for script, base_args in STAGES:
        stage_num = script[:2]
        if stage_num < args.start_stage:
            continue
        cmd = ["python3", str(SCRIPT_DIR / script), "--run-root", args.run_root]
        for a in base_args:
            cmd.append(
                a.replace("%data%", args.data)
                 .replace("%dft%", args.dft_scans)
                 .replace("%keydih%", args.key_dihedrals)
            )
        if script == "00_topology.py" and args.paths_meta:
            cmd += ["--paths-meta", args.paths_meta]

        print(f"\n{'='*60}\n=== Running {script} ===\n{'='*60}")
        out = subprocess.run(cmd)
        if out.returncode != 0:
            sys.exit(f"\nERROR: {script} exited with code {out.returncode}")

    print("\n" + "=" * 60)
    print("All stages complete. See:")
    print(f"  {Path(args.run_root) / 'Fitting' / 'coefficients.json'}")
    print(f"  {Path(args.run_root) / 'all_plots/'}  (batch view)")


if __name__ == "__main__":
    main()
