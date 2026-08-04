#!/usr/bin/env python3
"""00b_gaussian_setup.py — generate Gaussian .gjf + SLURM submit scripts for each approved dihedral.

Reads:
  - <MOL_DIR>/molecule.{mol2,data,lmp}                  (geometry source)
  - <MOL_DIR>/gaussian_template.gjf                     (user-provided header: %nproc, %mem, #p line)
  - <MOL_DIR>/results_pipeline/00_topology/dihedrals_proposed.json (approved list)

For each approved dihedral (a, b, c, d):
  - Build starting xyz: pre-rotate the molecule so dihedral angle = 0° (user-stated convention)
  - Build .gjf: header from template + rotated coords + footer "D a b c d S 36 10.000000"
  - Build SLURM submit script

PAUSES after generating: user reviews .gjf files before submitting.

Folder layout created:
  <MOL_DIR>/results_pipeline/00_gaussian/
    <dihedral_label>/                # e.g. 2-5-6-9
      scan.gjf
      submit.slurm
      (after submit: scan.log, scan.chk)

User submits manually with `00c_gaussian_submit.py` OR `cd <dir> && sbatch submit.slurm`.

Usage:
    00b_gaussian_setup.py --mol-dir <MOL_DIR>
"""
import argparse
import json
import os
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "lib"))
from gates import pause_gate  # noqa
from drift import parse_xyz_multi  # noqa
from dihedral_geom import compute_dihedral  # noqa


def load_molecule_xyz(mol_dir):
    """Read xyz coords from molecule.{mol2,data}. Returns list of (symbol, x, y, z)."""
    for ext in ("mol2", "data", "lmp"):
        p = mol_dir / f"molecule.{ext}"
        if p.exists():
            return _parse_geom(p, ext), p
    sys.exit(f"ERROR: no molecule.* in {mol_dir}")


def _parse_geom(path, ext):
    """Minimal parser for mol2 or LAMMPS data atom coords."""
    text = path.read_text()
    if ext == "mol2":
        atoms = []
        in_block = False
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("@<TRIPOS>ATOM"): in_block = True; continue
            if s.startswith("@<TRIPOS>") and in_block: break
            if in_block and s:
                parts = s.split()
                # atom_id name x y z type ...
                atoms.append((parts[5].split(".")[0], float(parts[2]), float(parts[3]), float(parts[4])))
        return atoms
    elif ext in ("data", "lmp"):
        # LAMMPS data Atoms section: id mol type charge x y z ...
        atoms = {}
        in_atoms = False
        type_to_sym = {}  # try to read Masses section for guess
        for line in text.splitlines():
            s = line.strip()
            if s == "Atoms" or s.startswith("Atoms #"):
                in_atoms = True; continue
            if in_atoms and (s.startswith("Velocities") or s.startswith("Bonds")): break
            if in_atoms and s:
                parts = s.split()
                if len(parts) >= 7:
                    aid = int(parts[0])
                    x, y, z = float(parts[4]), float(parts[5]), float(parts[6])
                    sym = type_to_sym.get(int(parts[2]), "C")  # fallback C
                    atoms[aid] = (sym, x, y, z)
        return [atoms[i] for i in sorted(atoms)]


def rodrigues_rotate(coords, axis_atom_a, axis_atom_b, atoms_to_rotate, delta_deg):
    """Rotate `atoms_to_rotate` (1-indexed) around axis from atom a to atom b by delta_deg degrees."""
    ax_p1 = coords[axis_atom_a - 1][1:4]
    ax_p2 = coords[axis_atom_b - 1][1:4]
    axis = [ax_p2[i] - ax_p1[i] for i in range(3)]
    amag = math.sqrt(sum(a*a for a in axis))
    k = [a/amag for a in axis]
    theta = math.radians(delta_deg)
    ct, st = math.cos(theta), math.sin(theta)
    new_coords = list(coords)
    for idx in atoms_to_rotate:
        s, x, y, z = coords[idx - 1]
        rx, ry, rz = x-ax_p1[0], y-ax_p1[1], z-ax_p1[2]
        kx, ky, kz = k
        dot = kx*rx + ky*ry + kz*rz
        cross = (ky*rz - kz*ry, kz*rx - kx*rz, kx*ry - ky*rx)
        nx = rx*ct + cross[0]*st + kx*dot*(1-ct) + ax_p1[0]
        ny = ry*ct + cross[1]*st + ky*dot*(1-ct) + ax_p1[1]
        nz = rz*ct + cross[2]*st + kz*dot*(1-ct) + ax_p1[2]
        new_coords[idx - 1] = (s, nx, ny, nz)
    return new_coords


def find_atoms_to_rotate(mol_path, axis_atom_a, axis_atom_b):
    """Find atoms on the 'a' side of bond (a,b) — i.e., connected to a NOT through b.
    For mol2 we read bonds. For LAMMPS data we read Bonds section. Then BFS from `a` excluding `b`.
    """
    text = mol_path.read_text()
    bonds = []
    if mol_path.suffix == ".mol2" or "@<TRIPOS>" in text:
        in_b = False
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("@<TRIPOS>BOND"): in_b = True; continue
            if s.startswith("@<TRIPOS>") and in_b: break
            if in_b and s:
                p = s.split()
                bonds.append((int(p[1]), int(p[2])))
    else:
        in_b = False
        for line in text.splitlines():
            s = line.strip()
            if s == "Bonds" or s.startswith("Bonds #"):
                in_b = True; continue
            if in_b and (s.startswith("Angles") or s.startswith("Dihedrals")): break
            if in_b and s:
                p = s.split()
                if len(p) >= 4:
                    bonds.append((int(p[2]), int(p[3])))
    # BFS from a, skip going through b
    adj = {}
    for x, y in bonds:
        adj.setdefault(x, set()).add(y); adj.setdefault(y, set()).add(x)
    adj.setdefault(axis_atom_a, set()).discard(axis_atom_b)
    visited = {axis_atom_a}
    queue = [axis_atom_a]
    while queue:
        cur = queue.pop(0)
        for nb in adj.get(cur, set()):
            if nb == axis_atom_b: continue
            if nb in visited: continue
            visited.add(nb); queue.append(nb)
    return sorted(visited - {axis_atom_a})


def write_gjf(out_path, template_lines, coords, dihedral_atoms, chkname):
    """Write a Gaussian .gjf: template header + coords + ModRedundant footer."""
    a, b, c, d = dihedral_atoms
    lines = []
    # Replace %chk if present
    for ln in template_lines:
        if ln.strip().startswith("%chk"):
            lines.append(f"%chk={chkname}\n")
        else:
            lines.append(ln if ln.endswith("\n") else ln + "\n")
    # Write atoms
    for sym, x, y, z in coords:
        lines.append(f" {sym:<2s}              {x:14.8f} {y:14.8f} {z:14.8f}\n")
    lines.append("\n")
    lines.append(f"D {a} {b} {c} {d} S 36 10.000000\n")
    lines.append("\n")
    out_path.write_text("".join(lines))


SLURM_TEMPLATE = """#!/bin/bash
#SBATCH --job-name=g16_{label}
#SBATCH --output=slurm-%j.out
{alloc_block}
#SBATCH --nodes=1
#SBATCH --ntasks=32
#SBATCH --cpus-per-task=1
#SBATCH --mem=58gb
#SBATCH --time={walltime}

{module_block}
export GAUSS_SCRDIR={scratch_dir}
mkdir -p $GAUSS_SCRDIR
cd $SLURM_SUBMIT_DIR
g16 < scan.gjf > scan.log
echo "DONE"
"""


def _molagent_config():
    """Effective molagent config, or {} when unavailable."""
    path = os.environ.get("MOLAGENT_EFFECTIVE_CONFIG")
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _job_env():
    """Allocation directives, module lines, walltime and scratch dir from config.

    A directive is emitted only when its value is non-empty, so a site without
    accounting gets a partition line alone. Walltime keeps the pipeline's 220 h
    request but is capped by runner.slurm.max_walltime_h when that is lower.
    """
    cfg = _molagent_config()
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

    hours = 220
    cap = slurm.get("max_walltime_h")
    if isinstance(cap, (int, float)) and cap > 0:
        hours = min(hours, int(cap))
    req = slurm.get("request_walltime_h")
    if isinstance(req, (int, float)) and req > 0:
        hours = min(hours, int(req))

    return {
        "alloc_block": "\n".join(alloc),
        "module_block": "\n".join(mods),
        "walltime": "%d:00:00" % hours,
        "scratch_dir": cluster.get("scratch_dir") or "/tmp/$SLURM_JOB_ID",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mol-dir", required=True)
    ap.add_argument("--no-interactive", action="store_true")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    mol_dir = Path(args.mol_dir).resolve()
    topology_dir = mol_dir / "results_pipeline" / "00_topology"
    if not topology_dir.exists():
        sys.exit(f"ERROR: {topology_dir}/dihedrals_proposed.json missing. Run 00a first.")
    proposed = json.loads((topology_dir / "dihedrals_proposed.json").read_text())
    approved = proposed.get("approved_dihedrals_for_scan", proposed["proposed_dihedrals"])

    # Gaussian template
    template_path = mol_dir / "gaussian_template.gjf"
    if not template_path.exists():
        sys.exit(f"ERROR: {template_path} missing. Place a .gjf header (%chk, %nproc, %mem, #p, blank, title, blank, charge mult).")
    template_lines = template_path.read_text().splitlines(keepends=True)

    coords, mol_path = load_molecule_xyz(mol_dir)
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
        # Pre-rotate so this dihedral starts at 0°
        cur_phi = compute_dihedral(coords[a-1][1:4], coords[b-1][1:4], coords[c-1][1:4], coords[dx-1][1:4])
        delta = 0.0 - cur_phi
        rot_atoms = find_atoms_to_rotate(mol_path, a, b)
        new_coords = rodrigues_rotate(coords, b, c, rot_atoms, delta)
        # Verify
        new_phi = compute_dihedral(new_coords[a-1][1:4], new_coords[b-1][1:4], new_coords[c-1][1:4], new_coords[dx-1][1:4])
        write_gjf(sub / "scan.gjf", template_lines, new_coords, d, f"{label}.chk")
        (sub / "submit.slurm").write_text(
            SLURM_TEMPLATE.format(label=label, **_job_env()))
        summary_jobs.append({"dihedral": d, "label": label, "dir": str(sub.resolve()),
                             "starting_phi": new_phi, "rotated_by": delta})

    (out_root / "manifest.json").write_text(json.dumps({"jobs": summary_jobs}, indent=2))

    summary = [f"{len(summary_jobs)} Gaussian scan inputs generated under {out_root}/", ""]
    for j in summary_jobs:
        summary.append(f"  {j['label']}: starting D = {j['starting_phi']:+.2f}° (rotated by {j['rotated_by']:+.1f}°), dir={j['dir']}")
    summary.append("")
    summary.append("REVIEW: open each scan.gjf to verify header/geometry/footer.")
    summary.append("NEXT: submit jobs via `00c_gaussian_submit.py --mol-dir <MOL_DIR>` (auto)")
    summary.append(f"  OR manually: for each dir, `cd <dir> && sbatch submit.slurm`")

    if not pause_gate("Stage 00b — Gaussian inputs generated",
                       summary, out_root / "plots", out_root / "manifest.json",
                       interactive=not args.no_interactive):
        sys.exit("Halted by user at Stage 00b gate.")


if __name__ == "__main__":
    main()
