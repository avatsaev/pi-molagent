# UArizona HPC — Reference

Reference material for Puma and Ocelote clusters. Loaded on demand from the main `CLAUDE.md` via pointer. If you are reading this in a conversation, an HPC task is active.

## Clusters

| Cluster | CPUs/node | RAM/node | GPU | OS |
|---------|-----------|----------|-----|-----|
| **Puma** | 94 (AMD EPYC 7642) | 512 GB (5 GB/CPU) | V100S 32GB (4/node), A100 MIG 20GB | Rocky Linux 9 |
| **Ocelote** | 28 (Intel Xeon E5-2695) | 192 GB (6-8 GB/CPU) | P100 16GB (1-2/node, 60 nodes, 95 total) | CentOS 7 |

High-memory nodes: Puma 3 TB (32 GB/CPU, `--constraint=hi_mem`), Ocelote 2 TB (48 cores).

Both clusters share `/xdisk`, `/home`, `/groups`.

## Cluster switching

```bash
. /usr/local/bin/slurm-selector.sh puma       # switch to Puma
. /usr/local/bin/slurm-selector.sh ocelote    # switch to Ocelote
```

## Accounts

| Account | Partitions | QoS (if needed) | Notes |
|---------|------------|-----------------|-------|
| **jlbredas** | high_priority, standard, gpu_standard | user_qos_jlbredas (for high_priority) | Primary. Buy-in group. |
| **ssaiev** | standard | — | Personal |
| **dlichten** | standard | — | Backup |
| **coropceanu** | standard | — | Backup |
| **hongli2** | standard | — | Backup |

Windfall partition: no account, free, preemptible.

## Resource checking

```bash
va                           # all accounts: used/encumbered/remaining hours
job-limits jlbredas          # CPU/memory/GPU in use vs limits
job-limits ssaiev            # same for ssaiev
squeue -u ssaiev             # running/pending jobs
uquota                       # storage quotas
```

Live queries — numbers change constantly.

## Resource thresholds (per account group)

| Metric | Limit | OK to launch | Ask user first |
|--------|-------|--------------|----------------|
| Memory | 17 TB max/group | < 12 TB | ≥ 12 TB |
| CPUs | varies by partition | < 4,000 | ≥ 4,000 |
| GPUs (standard) | 4/group | < 4 | = 4 |
| GPUs (Ocelote) | 10/group | < 8 | ≥ 8 |

When approaching limits, tell the user exactly what's in use, what we need, and ask whether to proceed or wait. Example: "jlbredas high_priority: 3,800/5,210 CPUs, 10.5T/17T memory. We need 460 more CPUs. Proceed or wait?"

## Partition strategy

**high_priority (jlbredas only):** 5,210 CPU limit, 0 GPU. Fastest queue start — use for CPU jobs. Requires `--partition=high_priority --qos=user_qos_jlbredas --account=jlbredas`.

**standard:** 3,290 CPU limit, 4 GPU limit. GPU jobs (Ocelote P100) or when high_priority is full. Spread load across backup accounts. Requires `--partition=standard --account=<account>` (or `gpu_standard` for GPU).

**windfall:** free, no allocation consumed, preemptible. Non-urgent or test jobs. Omit `--account`.

## Modules

```bash
module load lammps/7Feb2024     # auto-loads gnu13, openmpi5
module load gnu13/13.2.0        # explicit (for safety)
module load openmpi5/5.0.3
module load cuda12/12.5         # GPU only
```

## SLURM templates

**🛑 BEFORE adapting these — `grep -r "module load" /xdisk/ssaiev/` and copy the user's
own working submit.slurm verbatim. The user has dozens of completed simulations on this
cluster; their submit.slurm files are the source of truth, this template is the fallback.**

**Canonical working launch pattern (verified from user's production runs):**
- `module load lammps/7Feb2024` ALONE — auto-pulls correct gnu/openmpi/python deps.
- Do **not** explicitly `module load gnu13/...` or `openmpi5/...`. Cluster has changed
  versions over time (currently `gnu13/13.2.0` + `openmpi5/5.0.5`); explicit version
  pins go stale and break the load.
- Reference: `/xdisk/ssaiev/ssaiev1/ONR_2026/processing_clone/claude_work/mixed_systems/
  equilibration/poly_2e_ampt/1_3_dioxane/submit.slurm`

### Puma CPU 64-core (high_priority) — systems < 95k atoms

```bash
#!/bin/bash
#SBATCH --job-name=JOBNAME
#SBATCH --nodes=1
#SBATCH --ntasks=64
#SBATCH --mem=100gb
#SBATCH --time=220:00:00
#SBATCH --account=jlbredas
#SBATCH --partition=high_priority
#SBATCH --qos=user_qos_jlbredas
#SBATCH --output=%x_%j.log
#SBATCH --error=%x_%j.err

export PGI_FASTMATH_CPU=sandybridge
ulimit -l unlimited
cd $SLURM_SUBMIT_DIR

module load lammps/7Feb2024     # <-- ONE line.  Auto-loads gnu13 + openmpi5.

mpirun -np 64 lmp_mpi -in INPUT.in -log results.out
```

### Puma CPU 92-core — systems ~100k atoms

Same as above with `--ntasks=92`, `--mem=200gb`, `mpirun -np 92`.

### Ocelote GPU (P100) — systems > 95k atoms

```bash
#!/bin/bash
#SBATCH --job-name=JOBNAME
#SBATCH --nodes=1
#SBATCH --ntasks=8
#SBATCH --mem=50gb
#SBATCH --time=220:00:00
#SBATCH --partition=gpu_standard
#SBATCH --account=jlbredas
#SBATCH --gres=gpu:1
#SBATCH --output=%x_%j.log
#SBATCH --error=%x_%j.err

export PGI_FASTMATH_CPU=sandybridge
ulimit -l unlimited
cd $SLURM_SUBMIT_DIR

module load lammps/7Feb2024     # ONE line — auto-loads gnu13 + openmpi5
module load cuda12/12.5

mpirun -np 8 lmp_mpi -sf gpu -pk gpu 1 binsize 12.0 pair/only off -in INPUT.in -log results.out
```

### If `module load lammps/...` fails

Some lammps module versions transitively pull deps that may have been removed by cluster
admins (e.g., 2026-04-29: both `lammps/7Feb2024` and `lammps/22Jul2025` transitively
required `python/3.8` which had been deleted, breaking ALL system lammps loads).
**DO NOT install LAMMPS yourself (conda, source build, etc.)** — see RULE #1 in CLAUDE.md.

If a load fails:
1. Try the OTHER lammps version (`lammps/22Jul2025` ↔ `lammps/7Feb2024`).
2. **Switch to the user-build LAMMPS** at `<binaries.lammps_fallback from molagent.json>`. It is
   a regular LAMMPS binary, drop-in replacement, runs on the same CPU partition. Loads:
   ```
   module load gnu13/13.2.0
   module load openmpi5/5.0.5
   module load cuda12/12.5     # for libcudart / libcufft (dynamic libs only)
   mpirun -np N <binaries.lammps_fallback from molagent.json> -in INPUT.in -log results.out
   ```
   See `steering/knowledge/lammps.md` for the full canonical pattern.
3. If the user build also fails (unlikely), report the exact failing message and ASK
   the user before doing anything else.

### Key limits

- Ocelote: max 28 CPUs/node (NEVER request 32+)
- Puma: max 94 CPUs/node
- Max walltime: 240 h (10 days) — request 220 h
- DO NOT use Puma V100S for LAMMPS — only 5.3 ns/day at 142k atoms (Ocelote P100 gets 8.8)

## Storage

- `<user-home>` — 50 GB personal
- `/xdisk/ssaiev` — temporary group (up to 20 TB, 300 days)
- `/groups/jlbredas` — 500 GB group shared
- NOT backed up
