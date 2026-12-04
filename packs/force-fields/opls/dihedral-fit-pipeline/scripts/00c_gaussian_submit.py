#!/usr/bin/env python3
"""00c_gaussian_submit.py — submit Gaussian jobs, wait for completion, parse logs.

Reads:
  - <MOL_DIR>/results_pipeline/00_gaussian/manifest.json (from 00b)

Three modes:
  --mode submit  : sbatch each job, write job_ids.json
  --mode wait    : poll squeue until all done
  --mode collect : gaussian-scan-analysis reads each scan log (energies, geometries of every point)
                   → scan_pes.csv + scan_optimized.xyz
  --mode auto    : submit + wait + collect

Usage:
    00c_gaussian_submit.py --mol-dir <MOL_DIR> --mode auto
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "lib"))
from data_file import parse_xyz_multi, write_xyz_frames  # noqa
from dihedral_geom import compute_dihedral  # noqa
from gates import pause_gate  # noqa
from lammps_runner import submit_dirs, wait_jobs  # noqa
from molagent_paths import skill_dir  # noqa  (data_file puts the package lib/ on the path)

ANALYSIS = skill_dir("gaussian-scan-analysis") / "scripts" / "scan_analysis.py"


HARTREE_TO_KCAL = 627.509474


def submit(mol_dir):
    manifest = json.loads((mol_dir / "results_pipeline" / "00_gaussian" / "manifest.json").read_text())
    out = submit_dirs(manifest["jobs"])
    for job in out:
        print(f"submitted {job['label']} → {job['job_id']}")
    (mol_dir / "results_pipeline" / "00_gaussian" / "job_ids.json").write_text(json.dumps(out, indent=2))
    print(f"\n{len(out)} Gaussian jobs queued.")


def wait_for_jobs(mol_dir, poll=60):
    jid_file = mol_dir / "results_pipeline" / "00_gaussian" / "job_ids.json"
    wait_jobs([j["job_id"] for j in json.loads(jid_file.read_text())], poll, "wait Gaussian")


def scan_points(job_dir, quad, log_name):
    """[(E_Hartree, geometry)] of each completed point of a scan log, read by gaussian-scan-analysis into
    job_dir/analysis (its energy table and one point_NNNN.xyz per point)."""
    out = job_dir / "analysis"
    out.mkdir(exist_ok=True)
    manifest = job_dir / "scan_scan_manifest.json"
    src = ["--manifest", str(manifest)] if manifest.exists() else ["--log", str(job_dir / log_name)]
    cmd = ["python3", str(ANALYSIS), *src, "--coord", "D:" + ",".join(map(str, quad)),
           "--extract-geometry", "all_points", "--output-prefix", "scan", "--force"]
    r = subprocess.run(cmd, cwd=out, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"ERROR: gaussian-scan-analysis failed for {job_dir.name}: {(r.stderr or r.stdout).strip()}")
    points = []
    for ln in (out / "scan_scan_energy_table.dat").read_text().splitlines():
        p = ln.split()
        if not p or p[0].startswith("#") or p[3] == "NA":
            continue
        xyz = out / f"scan_point_{int(p[0]):04d}.xyz"
        if xyz.exists():
            points.append((float(p[3]), parse_xyz_multi(xyz)[0]))
    return points


def collect(mol_dir):
    manifest = json.loads((mol_dir / "results_pipeline" / "00_gaussian" / "manifest.json").read_text())
    summary = []
    for job in manifest["jobs"]:
        d = Path(job["dir"])
        log_path = d / job.get("log", "scan.log")
        if not log_path.exists():
            summary.append({"label": job["label"], "status": "missing log"}); continue
        points = scan_points(d, job["dihedral"], log_path.name)
        energies = [e for e, _ in points]
        geometries = [g for _, g in points]
        if not energies:
            summary.append({"label": job["label"], "status": "no completed steps"}); continue
        e_min = min(energies)
        a, b, c, dx = job["dihedral"]
        # Compute scanned dihedral per frame
        phi_per = []
        for fr in geometries:
            coords = [c[1:] for c in fr]
            phi_per.append(compute_dihedral(coords[a-1], coords[b-1], coords[c-1], coords[dx-1]))
        # Write csv
        csv_path = d / "scan_pes.csv"
        with open(csv_path, "w") as f:
            f.write("step,constraint_angle_deg,actual_phi_deg,E_Hartree,E_kcal_per_mol_rel_global\n")
            for i, (e, phi) in enumerate(zip(energies, phi_per)):
                f.write(f"{i},{(i*10.0) % 360.0},{phi},{e},{(e-e_min)*HARTREE_TO_KCAL}\n")
        # Write xyz
        xyz_path = d / "scan_optimized.xyz"
        write_xyz_frames(xyz_path, geometries,
                         [f"step={i} E_kcal={(e-e_min)*HARTREE_TO_KCAL:.4f} D={phi_per[i]:.2f}"
                          for i, e in enumerate(energies)])
        summary.append({"label": job["label"], "status": "complete",
                         "n_steps": len(energies), "barrier_kcal": (max(energies)-min(energies))*HARTREE_TO_KCAL,
                         "csv": str(csv_path), "xyz": str(xyz_path)})

    (mol_dir / "results_pipeline" / "00_gaussian" / "collect_summary.json").write_text(json.dumps(summary, indent=2))
    print(f"\n=== Gaussian collect summary ===")
    for s in summary:
        if s.get("n_steps"):
            print(f"  {s['label']}: {s['n_steps']} steps, barrier {s['barrier_kcal']:.2f} kcal/mol")
        else:
            print(f"  {s['label']}: {s['status']}")


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--mol-dir", required=True)
    ap.add_argument("--mode", choices=["submit", "wait", "collect", "auto"], default="auto")
    ap.add_argument("--no-interactive", action="store_true")
    args = ap.parse_args()
    mol_dir = Path(args.mol_dir).resolve()
    if args.mode in ("submit", "auto"): submit(mol_dir)
    if args.mode in ("wait", "auto"): wait_for_jobs(mol_dir)
    if args.mode in ("collect", "auto"):
        collect(mol_dir)
        if not pause_gate("Stage 00c — Gaussian scans complete",
                           [f"Outputs at {mol_dir}/results_pipeline/00_gaussian/<label>/scan_pes.csv & scan_optimized.xyz",
                            "REVIEW: PES csvs + xyz frames",
                            "NEXT: 00_topology.py --mol-dir <MOL_DIR>  (canonical entry into existing fitting stages)"],
                           None, mol_dir / "results_pipeline" / "00_gaussian" / "collect_summary.json",
                           interactive=not args.no_interactive):
            sys.exit("Halted by user at Stage 00c gate.")


if __name__ == "__main__":
    main()
