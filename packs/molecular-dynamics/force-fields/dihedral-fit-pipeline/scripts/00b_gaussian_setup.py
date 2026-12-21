#!/usr/bin/env python3
"""00b_gaussian_setup.py — the Gaussian relaxed-scan input and SLURM job of each approved dihedral.

Reads:
  - <MOL_DIR>/molecule.{mol2,data,lmp}                  (geometry, through molio)
  - <MOL_DIR>/gaussian_template.gjf                     (route, title, charge and multiplicity lines)
  - <MOL_DIR>/results_pipeline/00_topology/dihedrals_proposed.json (approved list)

For each approved dihedral (a, b, c, d):
  - turn the b side of bond b-c until the dihedral is 0 deg (structure-analyze finds the side, refuses a ring bond)
  - start.com: the template's lines and the turned coordinates
  - gaussian-scan writes the relaxed scan input from it: D a b c d S 36 10.0, NoSymm, %mem and %nprocshared
    as given (--mem, --nprocshared: the user's answer)
  - submit.slurm: --ntasks = %nprocshared, --mem = %mem + 15 %

PAUSES after generating: user reviews the inputs before submitting.

Folder layout created:
  <MOL_DIR>/results_pipeline/00_gaussian/
    <dihedral_label>/                # e.g. 2-5-6-9
      start.com, scan_relaxed_scan.com, scan_scan_manifest.json, scan_scan_workflow_summary.txt, submit.slurm
      (after submit: scan_relaxed_scan.log)

Usage:
    00b_gaussian_setup.py --mol-dir <MOL_DIR> --mem 32GB --nprocshared 16
"""
import argparse
import json
import math
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "lib"))
from data_file import read_molecule  # noqa  (also puts the package lib/ on the path)
from dihedral_geom import compute_dihedral, rotate_around_axis  # noqa
from gates import pause_gate  # noqa
from structure import side_of_bond  # noqa
import molagent_config  # noqa
from molagent_paths import skill_dir  # noqa


def load_molecule_xyz(mol_dir):
    """Elements and positions [(symbol, x, y, z)], bonds and path of molecule.{mol2,data,lmp}."""
    for ext in ("mol2", "data", "lmp"):
        p = mol_dir / f"molecule.{ext}"
        if p.exists():
            atoms, bonds = read_molecule(p)
            return atoms, bonds, p
    sys.exit(f"ERROR: no molecule.* in {mol_dir}")


def set_dihedral(coords, bonds, quad, target=0.0):
    """coords with the b side of bond b-c turned about the b->c axis so that dihedral a-b-c-d is
    `target`; returns (new coords, the change of the dihedral in degrees). Turning the b side by
    +t (right hand, b->c) changes the dihedral by -t."""
    a, b, c, d = quad
    xyz = lambda cs, k: cs[k - 1][1:4]  # noqa: E731
    delta = target - compute_dihedral(xyz(coords, a), xyz(coords, b), xyz(coords, c), xyz(coords, d))
    new = list(coords)
    for k in side_of_bond(bonds, b, c):
        new[k - 1] = (coords[k - 1][0], *rotate_around_axis(xyz(coords, k), xyz(coords, b), xyz(coords, c), -delta))
    return new, delta


SCAN = skill_dir("gaussian-scan") / "scripts" / "scan_workflow.py"
INPUT = "scan_relaxed_scan.com"   # gaussian-scan's name for --output-prefix scan
LOG = "scan_relaxed_scan.log"


def write_start(out_path, template_lines, coords):
    """The template's lines (link 0, route, title, charge and multiplicity), then the coordinates."""
    lines = [ln.rstrip("\n") for ln in template_lines]
    while lines and not lines[-1].strip():
        lines.pop()
    lines += [f" {sym:<2s}              {x:14.8f} {y:14.8f} {z:14.8f}" for sym, x, y, z in coords]
    out_path.write_text("\n".join(lines) + "\n\n")


def mem_gb(text):
    """GB of a %mem value: 32GB, 32000MB, 32gb."""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([GM])B?\s*", text, re.I)
    if not m:
        sys.exit(f"ERROR: --mem {text}: give the memory as <n>GB or <n>MB")
    return float(m.group(1)) / (1024.0 if m.group(2).upper() == "M" else 1.0)


def gaussian_scan(job_dir, quad, mem, nproc, force):
    """gaussian-scan's relaxed scan of quad from job_dir/start.com, written in job_dir."""
    cmd = ["python3", str(SCAN), "--input", "start.com", "--scan-mode", "relaxed",
           "--coord", "D:%s:36:10.0" % ",".join(map(str, quad)), "--mem", mem, "--nprocshared", str(nproc),
           "--output-prefix", "scan", "--write"] + (["--force"] if force else [])
    r = subprocess.run(cmd, cwd=job_dir, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"ERROR: gaussian-scan failed for {job_dir.name}: {(r.stderr or r.stdout).strip()}")
    notes = r.stdout.split("Notes")[1].split("Next steps")[0] if "Notes" in r.stdout else ""
    return [ln[2:] for ln in notes.splitlines() if ln.startswith("- ") and ln[2:] != "None"]


SLURM_TEMPLATE = """#!/bin/bash
#SBATCH --job-name=g16_{label}
#SBATCH --output=slurm-%j.out
{alloc_block}
#SBATCH --nodes=1
#SBATCH --ntasks={ntasks}
#SBATCH --cpus-per-task=1
#SBATCH --mem={mem_job}
{time_line}
{module_block}
export GAUSS_SCRDIR={scratch_dir}
mkdir -p $GAUSS_SCRDIR
cd $SLURM_SUBMIT_DIR
g16 < {input} > {log}
echo "DONE"
"""


def _job_env():
    """Allocation directives, module lines, walltime and scratch dir from config.

    A directive is emitted only when its value is non-empty, so a site without
    accounting gets a partition line alone. Walltime: runner.slurm.request_walltime_h
    (when above 0), at most runner.slurm.max_walltime_h (when above 0), to the minute
    (molagent_config.slurm_time); with no request the script names no time, and the
    scheduler's default applies.
    """
    cfg = molagent_config.config()
    slurm = (cfg.get("runner") or {}).get("slurm") or {}
    cluster = cfg.get("cluster") or {}
    binaries = cfg.get("binaries") or {}

    partition = slurm.get("default_partition") or ""
    if not partition:
        raise SystemExit(
            "ERROR: no SLURM partition for the Gaussian scans. Set "
            "runner.slurm.default_partition in molagent.json, then run "
            "/molagent:doctor.")
    alloc = ["#SBATCH --partition=%s" % partition]
    if slurm.get("account"):
        alloc.append("#SBATCH --account=%s" % slurm["account"])
    if slurm.get("qos"):
        alloc.append("#SBATCH --qos=%s" % slurm["qos"])

    load = cluster.get("module_load_cmd") or "module load"
    mods = ["%s %s" % (load, m) for m in (cluster.get("extra_modules") or [])]
    gmod = binaries.get("gaussian_module")
    if gmod:
        mods.append("%s %s" % (load, gmod))
    else:
        mods.append("# No binaries.gaussian_module configured; relying on g16 "
                    "being on PATH. Run `module avail gaussian` and set it.")

    hours = None
    req = slurm.get("request_walltime_h")
    if isinstance(req, (int, float)) and req > 0:
        hours = req
        cap = slurm.get("max_walltime_h")
        if isinstance(cap, (int, float)) and cap > 0:
            hours = min(hours, cap)

    return {
        "alloc_block": "\n".join(alloc),
        "module_block": "\n".join(mods),
        "time_line": "#SBATCH --time=%s\n" % molagent_config.slurm_time(hours) if hours is not None else "",
        "scratch_dir": cluster.get("scratch_dir") or "/tmp/$SLURM_JOB_ID",
    }


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--mol-dir", required=True)
    ap.add_argument("--no-interactive", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--mem", required=True, help="%%mem of each scan, e.g. 32GB (ask the user)")
    ap.add_argument("--nprocshared", type=int, required=True, help="%%nprocshared of each scan (ask the user)")
    args = ap.parse_args()
    job_mem = "%dgb" % math.ceil(mem_gb(args.mem) * 1.15)
    mol_dir = Path(args.mol_dir).resolve()
    topology_dir = mol_dir / "results_pipeline" / "00_topology"
    if not topology_dir.exists():
        sys.exit(f"ERROR: {topology_dir}/dihedrals_proposed.json missing. Run 00a first.")
    proposed = json.loads((topology_dir / "dihedrals_proposed.json").read_text())
    approved = proposed.get("approved_dihedrals_for_scan", proposed["proposed_dihedrals"])

    # Gaussian template
    template_path = mol_dir / "gaussian_template.gjf"
    if not template_path.exists():
        sys.exit(f"ERROR: {template_path} missing. Place a .gjf header (#p line, blank, title, blank, charge mult).")
    template_lines = template_path.read_text().splitlines(keepends=True)

    coords, bonds, mol_path = load_molecule_xyz(mol_dir)
    out_root = mol_dir / "results_pipeline" / "00_gaussian"
    if out_root.exists() and any(out_root.iterdir()) and not args.force:
        sys.exit(f"ERROR: {out_root} already populated. Pass --force to overwrite.")
    out_root.mkdir(parents=True, exist_ok=True)

    summary_jobs = []
    for d in approved:
        a, b, c, dx = d
        label = f"{a}-{b}-{c}-{dx}"
        sub = out_root / label
        sub.mkdir(exist_ok=True)
        # Turn the molecule about bond b-c so this dihedral starts at 0 deg
        new_coords, delta = set_dihedral(coords, bonds, d)
        new_phi = compute_dihedral(*(new_coords[k - 1][1:4] for k in d))
        if abs(new_phi) > 0.05:
            sys.exit(f"ERROR: {label} starts at {new_phi:.3f} deg after the turn, not 0")
        write_start(sub / "start.com", template_lines, new_coords)
        notes = gaussian_scan(sub, d, args.mem, args.nprocshared, args.force)
        (sub / "submit.slurm").write_text(SLURM_TEMPLATE.format(
            label=label, ntasks=args.nprocshared, mem_job=job_mem, input=INPUT, log=LOG, **_job_env()))
        summary_jobs.append({"dihedral": d, "label": label, "dir": str(sub.resolve()),
                             "starting_phi": new_phi, "rotated_by": delta, "input": INPUT, "log": LOG,
                             "scan_manifest": str((sub / "scan_scan_manifest.json").resolve()), "notes": notes})

    (out_root / "manifest.json").write_text(json.dumps({"jobs": summary_jobs}, indent=2))

    summary = [f"{len(summary_jobs)} Gaussian scan inputs generated under {out_root}/", ""]
    for j in summary_jobs:
        summary.append(f"  {j['label']}: starting D = {j['starting_phi']:+.2f}° (rotated by {j['rotated_by']:+.1f}°), dir={j['dir']}")
        summary += [f"    gaussian-scan note: {n}" for n in j["notes"]]
    summary.append(f"  each job: %mem={args.mem} %nprocshared={args.nprocshared}; SLURM --ntasks={args.nprocshared} --mem={job_mem}")
    summary.append("")
    summary.append(f"REVIEW: open each {INPUT} to verify route/geometry/scan line.")
    summary.append("NEXT: submit jobs via `00c_gaussian_submit.py --mol-dir <MOL_DIR>` (auto)")
    summary.append(f"  OR manually: for each dir, `cd <dir> && sbatch submit.slurm`")

    if not pause_gate("Stage 00b — Gaussian inputs generated",
                       summary, out_root / "plots", out_root / "manifest.json",
                       interactive=not args.no_interactive):
        sys.exit("Halted by user at Stage 00b gate.")


if __name__ == "__main__":
    main()
