#!/usr/bin/env python3
"""00c_gaussian_submit.py — submit Gaussian jobs, wait for completion, parse logs.

Reads:
  - <MOL_DIR>/results_pipeline/00_gaussian/manifest.json (from 00b)

Three modes:
  --mode submit  : sbatch each job, write job_ids.json
  --mode wait    : poll squeue until all done
  --mode collect : parse each scan.log → scan_pes.csv + scan_optimized.xyz
  --mode auto    : submit + wait + collect

Usage:
    00c_gaussian_submit.py --mol-dir <MOL_DIR> --mode auto
"""
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "lib"))
from dihedral_geom import compute_dihedral  # noqa
from gates import pause_gate  # noqa


HARTREE_TO_KCAL = 627.509474
Z_TO_SYM = {1: "H", 6: "C", 8: "O", 7: "N", 9: "F", 16: "S"}


def submit(mol_dir):
    manifest = json.loads((mol_dir / "results_pipeline" / "00_gaussian" / "manifest.json").read_text())
    out = []
    for job in manifest["jobs"]:
        d = Path(job["dir"])
        r = subprocess.run(["sbatch", str(d / "submit.slurm")], cwd=d, capture_output=True, text=True)
        if r.returncode != 0:
            print(f"ERROR submitting {job['label']}: {r.stderr}"); continue
        jid = r.stdout.strip().split()[-1]
        out.append({**job, "job_id": jid})
        print(f"submitted {job['label']} → {jid}")
    (mol_dir / "results_pipeline" / "00_gaussian" / "job_ids.json").write_text(json.dumps(out, indent=2))
    print(f"\n{len(out)} Gaussian jobs queued.")


def wait_for_jobs(mol_dir, poll=60):
    jid_file = mol_dir / "results_pipeline" / "00_gaussian" / "job_ids.json"
    pending = {j["job_id"] for j in json.loads(jid_file.read_text())}
    while pending:
        out = subprocess.run(["squeue", "-h", "-o", "%i", "-u", subprocess.getoutput("whoami")],
                              capture_output=True, text=True)
        running = set(out.stdout.strip().split())
        pending = pending & running
        print(f"[wait] {len(pending)} Gaussian jobs still queued/running...")
        if pending: time.sleep(poll)


def parse_log(log_path, n_atoms):
    """Parse a Gaussian opt=modredundant scan log.
    Returns list of (energy_Hartree, geometry) for each completed scan step.
    """
    geometries = []; energies = []
    recent_geom = None; recent_scf = None
    state = "outside"; rows = []; header_left = 0
    with open(log_path) as f:
        for line in f:
            if "Standard orientation" in line:
                state = "in_std_header"; header_left = 4; rows = []; continue
            if state == "in_std_header":
                header_left -= 1
                if header_left == 0: state = "in_std_atoms"
                continue
            if state == "in_std_atoms":
                s = line.split()
                if "---" in line:
                    state = "outside"; rows = []
                elif len(s) >= 6 and s[0].isdigit() and s[1].isdigit():
                    z = int(s[1])
                    rows.append((Z_TO_SYM.get(z, "X"), float(s[3]), float(s[4]), float(s[5])))
                    if len(rows) == n_atoms:
                        recent_geom = list(rows); state = "outside"; rows = []
                continue
            m = re.match(r"\s*SCF Done:\s+E\(\S+\)\s*=\s*(-?\d+\.\d+)", line)
            if m: recent_scf = float(m.group(1))
            if "Optimization completed" in line:
                if recent_geom and recent_scf is not None:
                    geometries.append(recent_geom); energies.append(recent_scf)
                    recent_geom = None
    return geometries, energies


def collect(mol_dir):
    manifest = json.loads((mol_dir / "results_pipeline" / "00_gaussian" / "manifest.json").read_text())
    summary = []
    for job in manifest["jobs"]:
        d = Path(job["dir"])
        log_path = d / "scan.log"
        if not log_path.exists():
            summary.append({"label": job["label"], "status": "missing log"}); continue
        # Read n_atoms from .gjf
        gjf = (d / "scan.gjf").read_text().splitlines()
        coord_start = next(i for i, ln in enumerate(gjf)
                            if len(ln.strip().split()) == 2 and ln.strip().split()[0].lstrip("-").isdigit()
                            and ln.strip().split()[1].isdigit()) + 1
        # count atom lines until blank or modredundant
        n_atoms = 0
        for ln in gjf[coord_start:]:
            s = ln.strip()
            if not s or s.startswith("D ") or s.split()[0].startswith("@"): break
            n_atoms += 1

        geometries, energies = parse_log(log_path, n_atoms)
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
        with open(xyz_path, "w") as f:
            for i, (fr, e) in enumerate(zip(geometries, energies)):
                f.write(f"{n_atoms}\n")
                f.write(f"step={i} E_kcal={(e-e_min)*HARTREE_TO_KCAL:.4f} D={phi_per[i]:.2f}\n")
                for sym, x, y, z in fr:
                    f.write(f" {sym:<2s}  {x:14.8f}  {y:14.8f}  {z:14.8f}\n")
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
    ap = argparse.ArgumentParser()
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
