---
name: Installs and login-node — past incidents
description: War stories behind AGENTS.md RULE #0 and RULE #1. The rules themselves stay in AGENTS.md.
type: lesson
refers_to: AGENTS.md RULE #0 (login node), RULE #1 (installs)
---

Incidents below are dated historical records and name the paths they actually
happened in. The reusable templates are site-neutral — account, partition and
QOS come from `molagent.json`.

## RULE #1 incidents (no unauthorized installs)

- **2026-04-29** — `module load lammps/22Jul2025` failed because a transitive
  `python/3.8` dependency had been removed by admins. I worked around it with
  `conda create -n lmpcf -c conda-forge lammps`. The user already had a working
  `module load lammps/7Feb2024` in their own `submit.slurm`. I should have
  grepped their work directories first. Cost ~30 min.
  → **After one failed module load, ASK. Do not work around it.**

## RULE #0 incidents (no heavy login-node Python)

- **2026-04-09** — 55 Python analysis processes launched in a forked loop on a
  login node. The node hung for hours, for dozens of other users.
- **2026-04-21** — `python -c "import DECIMER; print(dir(DECIMER))"` run through
  Bash with `run_in_background=true`. The user had to order it cancelled.
  → **`run_in_background` does NOT make a forbidden command allowed.**

## SLURM template for quick Python introspection

Replaces the "just one quick one-liner on login" reflex. `{{...}}` from config:

```bash
cat > /tmp/inspect.slurm <<EOF
#!/bin/bash
#SBATCH --ntasks=1 --mem=4gb --time=0:05:00
#SBATCH --partition={{runner.slurm.default_partition}}
#SBATCH --account={{runner.slurm.account}}    # omit line if unset
#SBATCH --qos={{runner.slurm.qos}}            # omit line if unset
#SBATCH --output=/tmp/inspect_%j.log
source <conda profile>/conda.sh               # ligpargen.conda_profile, or the user's
conda activate <env>
export LD_LIBRARY_PATH="\$CONDA_PREFIX/lib:\${LD_LIBRARY_PATH:-}"
python -c "import <module>; print(dir(<module>))"
EOF
sbatch /tmp/inspect.slurm
```

## Narrow matplotlib exception (authorized 2026-04-22)

A single plotting script on the login node is acceptable **only if all four**
hold:

1. Library scope: matplotlib plus small pandas only. No torch, rdkit,
   openbabel, scipy, DECIMER, ML or OCR.
2. Under 60 s wall, single-threaded, serial.
3. Gate before running: `pgrep -u $USER python` returns ≤ 1.
4. Never two concurrently; re-run the gate between plots.

## If you realize mid-stride you launched something forbidden

```bash
pkill -u "$USER" -f <matching-cmd>
ps -u "$USER" -o pid,etime,cmd | grep -i <term>     # verify nothing is alive
```

Then **tell the user** what ran and for how long. Do not quietly clean up.
