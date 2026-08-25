# HPC — Reference

Scheduler and cluster reference for molagent skills. Loaded on demand via
`/hpc`. If you are reading this, an HPC task is active.

---

## 0. Where facts live — read this first

**This file contains no account names, partition names, QOS names or resource
limits.** Every one of those is site-specific and lives in `molagent.json`:

| You need | Read it from |
|---|---|
| account, partition, QOS to submit with | `runner.slurm.{account,default_partition,qos}` |
| what accounts exist, what each may use | `cluster.accounts[]` |
| CPU / GPU / walltime caps per partition | `cluster.partitions.<name>` |
| how to check allocation and limits | `cluster.preflight.{allocation_cmd,limits_cmd,queue_cmd}` |
| scratch directory | `cluster.scratch_dir` |
| module load command, extra modules | `cluster.module_load_cmd`, `cluster.extra_modules` |

```bash
python3 -c 'import json,os;print(json.dumps(json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"]))["cluster"],indent=1))'
```

**Never hardcode an account, partition or QOS into a command.** If the value you
need is absent from config, that is not permission to guess it — stop and ask
the user, then have them set the key and re-run `/molagent:doctor`.

---

## 1. Discovering your site's values

If `cluster.accounts` / `cluster.partitions` are not yet filled in, these are the
commands that reveal them. Names vary by site — the ones below are common on
SLURM clusters, but **verify before trusting**:

```bash
sacctmgr show associations user=$USER format=Account,Partition,QOS   # what you may use
sinfo -o "%P %l %D %c %m"                                            # partitions, walltime, nodes, CPU, RAM
scontrol show partition <name>                                       # per-partition limits
sacctmgr show qos format=Name,MaxTRES,MaxWall                        # QOS caps
```

Sites often add their own wrappers for allocation and limits — UArizona uses
`va` and `job-limits`. Ask your site's documentation or admin what the
equivalent is, then record it in `cluster.preflight`. If your site has no such
command, set the key to `null`: the preflight will report **SKIPPED** rather
than have a substitute invented for it.

---

## 2. Before submitting — the preflight

The allocation check runs automatically before the first submission of a
session. It reads `cluster.preflight.*`, compares usage
against `cluster.partitions.<p>.cpu_limit`, and returns one verdict:

| Verdict | What you do |
|---|---|
| `OK` | proceed |
| `TIGHT` | report headroom and the job's request to the user, **ask** proceed-or-wait |
| `FULL` | do not submit; report; list configured fallbacks; **ask** |
| `SKIPPED` | proceed, and **say in your report that no limit check ran** |
| `NOT-APPLICABLE` | local mode, no scheduler — proceed |
| `UNPARSEABLE` | do not submit; show the raw output; **ask** |

The preflight **never chooses** an account or partition. It reports; the user
decides. Spending a colleague's allocation is not a decision an agent makes.

---

## 3. SLURM job template

Values in `{{...}}` come from config. Do not substitute literals of your own.

```bash
#!/bin/bash
#SBATCH --job-name={{job_name}}
#SBATCH --nodes=1
#SBATCH --ntasks={{ntasks}}
#SBATCH --mem={{mem}}
#SBATCH --time={{request_walltime_h}}:00:00
#SBATCH --partition={{runner.slurm.default_partition}}
#SBATCH --account={{runner.slurm.account}}          # omit the line if unset
#SBATCH --qos={{runner.slurm.qos}}                  # omit the line if unset
#SBATCH --output=%x_%j.log
#SBATCH --error=%x_%j.err

cd $SLURM_SUBMIT_DIR
{{cluster.module_load_cmd}} {{binaries.lammps_module}}
mpirun -np {{ntasks}} {{binaries.lammps}} -in INPUT.in -log results.out
```

Rules:

- `--account` and `--qos` lines are **omitted entirely** when the config value is
  empty. Never emit `--account=` with nothing after it.
- `--time` must not exceed `cluster.partitions.<p>.max_walltime_h`. Request
  `runner.slurm.request_walltime_h`, which is deliberately below the cap so a
  job is not killed at the boundary.
- `--ntasks` must not exceed the node's core count. Requesting more cores than a
  node has is a silent scheduling stall, not an error.

---

## 4. Module discipline

**Load the tool module alone. Do not pin its dependencies.**

```bash
module load lammps/7Feb2024        # correct — pulls its own compiler/MPI
module load gnu13/13.2.0           # wrong — version pins go stale and break the load
```

Sites change compiler and MPI versions underneath a module. An explicit pin that
worked last year fails silently this year.

**Before adapting any template: copy the user's own working submit script.**

```bash
grep -rIn "module load" <the user's work directories>
```

A user with completed runs on the cluster has a submit script that is
authoritative. This file is the fallback, not the source of truth.

### When `module load <tool>` fails

Module trees break. A real incident (2026-04-29): both available LAMMPS modules
transitively required a `python/3.8` module the admins had deleted, which broke
every system LAMMPS load at once.

1. Try the other available version of the module (`module avail <tool>`).
2. Fall back to a user-built binary if config names one —
   `binaries.lammps_fallback`, `binaries.<tool>_fallback`. These are ordinary
   binaries and drop-in replacements. They may need their runtime libraries
   loaded explicitly; `cluster.extra_ld_library_path` exists for exactly that.
3. If the fallback also fails, **report the exact error and ask.**

**Do not install the tool yourself** — not with conda, not from source. See
RULE #1. The cluster has the package; a broken module is an admin problem or a
config problem, never a reason to build your own.

---

## 5. Storage

Read `cluster.scratch_dir` for per-job scratch. For everything else, ask the
user which filesystem to write to — quotas, retention and backup policy vary per
site and per directory, and an agent cannot infer them.

Common discovery commands (site-dependent): `quota -s`, `df -h <path>`,
or a site wrapper such as `uquota`.

**Assume nothing is backed up unless the user says it is.**

---

## Appendix — example site: UArizona (Puma / Ocelote)

*This appendix describes one specific cluster. If you are not on UArizona HPC,
none of it applies to you. It is kept as a worked example of a filled-in
`cluster` block; the authoritative values are in
`examples/site.uarizona-puma.json`.*

### Hardware

| Cluster | CPUs/node | RAM/node | GPU | OS |
|---------|-----------|----------|-----|-----|
| Puma | 94 (AMD EPYC 7642) | 512 GB (5 GB/CPU) | V100S 32GB (4/node), A100 MIG 20GB | Rocky Linux 9 |
| Ocelote | 28 (Intel Xeon E5-2695) | 192 GB (6–8 GB/CPU) | P100 16GB (1–2/node, 95 total) | CentOS 7 |

High-memory nodes: Puma 3 TB (`--constraint=hi_mem`), Ocelote 2 TB (48 cores).
Both clusters share `/xdisk`, `/home`, `/groups`.

### Cluster switching

```bash
. /usr/local/bin/slurm-selector.sh puma
. /usr/local/bin/slurm-selector.sh ocelote
```

### Site-specific hard limits

- Ocelote: **max 28 CPUs/node** — never request 32+.
- Puma: max 94 CPUs/node.
- Max walltime 240 h; request 220 h.

### Measured performance note

Do **not** use Puma V100S for LAMMPS: 5.3 ns/day at 142k atoms, against
8.8 ns/day on Ocelote P100. Route large LAMMPS GPU work to Ocelote.

### GPU invocation (LAMMPS, Ocelote P100)

```bash
{{cluster.module_load_cmd}} {{binaries.lammps_module}}
{{cluster.module_load_cmd}} cuda12/12.5
mpirun -np 8 {{binaries.lammps}} -sf gpu -pk gpu 1 binsize 12.0 pair/only off \
       -in INPUT.in -log results.out
```

Add `#SBATCH --gres=gpu:1` and select a GPU-capable partition from
`cluster.partitions` (one whose `gpu_limit` is above zero).

### Preflight commands at this site

`va` (allocation), `job-limits <account>` (CPU/memory/GPU vs limits),
`squeue -u <user>` (queue), `uquota` (storage). These are recorded in
`cluster.preflight` — read them from there, do not hardcode them.
