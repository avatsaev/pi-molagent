#!/usr/bin/env python3
"""02_setup_jobs.py — build SLURM job dirs per (method, cell, protocol).

For each combination, creates:
  <workdir>/04_lammps/jobs/<protocol>/method_<X>/<cell>/{
    relax.in                         (protocol template, in-place)
    run.sh                           (SLURM script: loops over struct_NNN/)
    struct_001/crystal_out.data      (FF-merged data — symlink from 04_lammps/crystal_data/)
    struct_002/crystal_out.data
    ...
  }

Args:
  workdir
  --protocols F H04 ...           default = all shipped protocols (5)
  --methods A                        default = A (only Method A is supported)
  --cells M_AA ...                   default = all cells in step03
  --max-per-cell N                   cap structs per cell (smoke)
  --cores N                          cores per SLURM job (default 16)
  --time HH:MM:SS                    walltime (default 24:00:00)
"""
import argparse
import json
import os
import sys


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


def _slurm_defaults():
    """runner.slurm.* defaults for the CLI flags below."""
    s = (_molagent_config().get("runner") or {}).get("slurm") or {}
    return (s.get("default_partition") or "", s.get("account") or "", s.get("qos") or "")


def _module_block():
    """`module load` lines from cluster.extra_modules + binaries.lammps_module."""
    cfg = _molagent_config()
    cluster = cfg.get("cluster") or {}
    load = cluster.get("module_load_cmd") or "module load"
    lines = ["%s %s" % (load, m) for m in (cluster.get("extra_modules") or [])]
    mod = (cfg.get("binaries") or {}).get("lammps_module")
    if mod:
        lines.append("%s %s" % (load, mod))
    else:
        lines.append("# No binaries.lammps_module configured; relying on PATH.")
    return "\n".join(lines)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROT_DIR = os.path.join(SCRIPT_DIR, "protocols")
ALL_PROTOCOLS = sorted(p.replace(".in", "") for p in os.listdir(PROT_DIR) if p.endswith(".in"))

ap = argparse.ArgumentParser()
ap.add_argument("workdir")
ap.add_argument("--protocols", nargs="+", default=ALL_PROTOCOLS,
                choices=ALL_PROTOCOLS)
ap.add_argument("--methods", nargs="+", default=["A"])
ap.add_argument("--cells", nargs="+", default=None, help="default = all step03 cells")
ap.add_argument("--max-per-cell", type=int, default=None)
ap.add_argument("--cores", type=int, default=16)
ap.add_argument("--time", default="24:00:00")
_DEF_PARTITION, _DEF_ACCOUNT, _DEF_QOS = _slurm_defaults()
ap.add_argument("--partition", default=_DEF_PARTITION,
                help="default: runner.slurm.default_partition from molagent.json")
ap.add_argument("--account", default=_DEF_ACCOUNT,
                help="default: runner.slurm.account ('' omits the directive)")
ap.add_argument("--qos", default=_DEF_QOS,
                help="default: runner.slurm.qos ('' omits the directive)")
args = ap.parse_args()
WORKDIR = os.path.realpath(args.workdir)

CRYSTAL_BASE = os.path.join(WORKDIR, "04_lammps", "crystal_data")
JOBS_BASE = os.path.join(WORKDIR, "04_lammps", "jobs")


def render_runsh(jobname, n_structs, protocol_name, cell, method):
    return f"""#!/bin/bash
#SBATCH --job-name={jobname}
#SBATCH --partition={args.partition}
#SBATCH --account={args.account}
#SBATCH --qos={args.qos}
#SBATCH --nodes=1
#SBATCH --ntasks={args.cores}
#SBATCH --mem=16gb
#SBATCH --time={args.time}
#SBATCH --output=slurm_%j.log
#SBATCH --error=slurm_%j.err

{_module_block()}
BASEDIR=$SLURM_SUBMIT_DIR
echo "START: $(date) | {protocol_name} method_{method} {cell}"

DONE=0; FAIL=0
for i in $(seq 1 {n_structs}); do
    DIR=$(printf "struct_%03d" $i)
    cd $BASEDIR/$DIR || continue
    SEED=$((i * 13 + 42))
    sed "s/SEED/$SEED/" $BASEDIR/relax.in > relax.in
    mpirun -np {args.cores} lmp_mpi -in relax.in > lammps.log 2>&1
    if grep -q 'CRYSTAL_PREDICT_FINAL_PE' lammps.log 2>/dev/null; then
        DONE=$((DONE+1))
    else
        FAIL=$((FAIL+1))
    fi
    echo "  [$i/{n_structs}] done=$DONE fail=$FAIL"
done
echo "END: $(date) Done=$DONE Failed=$FAIL"
"""


# ---------- main ----------
manifest = []
for protocol in args.protocols:
    prot_in = os.path.join(PROT_DIR, f"{protocol}.in")
    with open(prot_in) as fh:
        template = fh.read()
    for method in args.methods:
        crystal_method = os.path.join(CRYSTAL_BASE, f"method_{method}")
        if not os.path.isdir(crystal_method): continue
        cells = sorted(os.listdir(crystal_method))
        if args.cells: cells = [c for c in cells if c in args.cells]
        for cell in cells:
            in_cell = os.path.join(crystal_method, cell)
            structs = sorted(f for f in os.listdir(in_cell) if f.endswith(".data"))
            if args.max_per_cell:
                structs = structs[: args.max_per_cell]
            if not structs: continue

            job_dir = os.path.join(JOBS_BASE, protocol, f"method_{method}", cell)
            os.makedirs(job_dir, exist_ok=True)

            # relax.in
            with open(os.path.join(job_dir, "relax.in"), "w") as fh:
                fh.write(template)

            # struct_NNN dirs with crystal_out.data
            for sf in structs:
                sid = sf.replace("struct_", "").replace(".data", "")
                sdir = os.path.join(job_dir, f"struct_{sid}")
                os.makedirs(sdir, exist_ok=True)
                # Symlink (cheap) instead of copy
                src = os.path.abspath(os.path.join(in_cell, sf))
                dst = os.path.join(sdir, "crystal_out.data")
                if os.path.lexists(dst): os.remove(dst)
                os.symlink(src, dst)

            # run.sh
            jobname = f"{protocol}_{method}_{cell}"
            with open(os.path.join(job_dir, "run.sh"), "w") as fh:
                fh.write(render_runsh(jobname, len(structs), protocol, cell, method))
            os.chmod(os.path.join(job_dir, "run.sh"), 0o755)

            manifest.append({
                "protocol": protocol, "method": method, "cell": cell,
                "n_structs": len(structs), "job_dir": job_dir,
            })

# Write manifest
os.makedirs(JOBS_BASE, exist_ok=True)
with open(os.path.join(JOBS_BASE, "manifest.json"), "w") as fh:
    json.dump(manifest, fh, indent=2)

print(f"  created {len(manifest)} job dirs under {JOBS_BASE}/")
total = sum(j["n_structs"] for j in manifest)
print(f"  total structures: {total}")
print(f"  cores per job: {args.cores}, walltime: {args.time}")
