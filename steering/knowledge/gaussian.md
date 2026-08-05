# Gaussian — Reference

Reference material for running Gaussian through molagent. Loaded on demand via
`/gaussian`. If you are reading this, a Gaussian task is active.

**Site facts are not in this file.** Account, partition, QOS, scratch directory
and the module name live in `molagent.json` — see `/hpc` §0. Never hardcode
them; if a value is missing, stop and ask the user.

---

## Canonical SLURM template

Values in `{{...}}` come from config. Emit no literals of your own.

```bash
#!/bin/bash
#SBATCH --job-name={{job_name}}
#SBATCH --nodes=1
#SBATCH --ntasks={{ntasks}}
#SBATCH --mem={{mem}}
#SBATCH --time={{walltime_h}}:00:00
#SBATCH --partition={{runner.slurm.default_partition}}
#SBATCH --account={{runner.slurm.account}}      # omit line entirely if unset
#SBATCH --qos={{runner.slurm.qos}}              # omit line entirely if unset
#SBATCH --output=%x_%j.log
#SBATCH --error=%x_%j.err

ulimit -l unlimited

# Gaussian scratch — must be node-local and fast.
# Never point it at a home directory or a shared parallel filesystem.
export GAUSS_SCRDIR={{cluster.scratch_dir}}
mkdir -p $GAUSS_SCRDIR
trap "rm -rf $GAUSS_SCRDIR" EXIT

{{cluster.module_load_cmd}} {{binaries.gaussian_module}}

cd $SLURM_SUBMIT_DIR
{{binaries.gaussian}} INPUT.gjf
```

**That is the whole template.** Method, basis, functional and scan setup live in
the `.gjf`, which the user controls. **Never assume a method.** If you do not
know which to use, ASK.

---

## Resource matching (CRITICAL)

`%nprocshared` and `%mem` in the `.gjf` **must** match the SLURM request:

```
%nprocshared=32     <- must equal --ntasks
%mem=50GB           <- must be <= --mem, leaving 10-20% headroom for the OS
```

Failure modes, both silent:

- `%mem` above `--mem` → Gaussian swaps or is killed by the scheduler.
- `%nprocshared` above `--ntasks` → oversubscription; the job runs slower, not
  faster, and reports no error.

Neither produces a clear message. Check the pair before every submission.

---

## Standard input file format

```
%chk=jobname.chk            # checkpoint (saves wavefunction, restartable)
%nprocshared=32             # match SLURM --ntasks
%mem=50GB                   # match SLURM --mem, with headroom
#p <route line — method/basis + options>

Title comment

charge multiplicity
[Cartesian or Z-matrix coordinates]

[ModRedundant block, NBO directives, etc.]

```

**The trailing blank line is required.** Gaussian fails silently without it.

---

## Copy the user's existing pattern first

A user with completed Gaussian runs has an authoritative input. Find it before
writing a new one:

```bash
grep -rIn "%nprocshared\|module load gaussian" <the user's work directories> | head
```

Copy the route line and any `iop` settings verbatim when the calculation is of
the same kind. **The user picks the method; never substitute your own.**

---

## Restart from checkpoint

```
%oldchk=previous.chk
%chk=new.chk
%nprocshared=32
%mem=50GB
#p <route> Geom=Checkpoint Guess=Read

(no coordinates needed — read from the chk)
```

---

## ModRedundant scan syntax

Relaxed scan of dihedral D(2,5,6,9), 36 steps of 10°:

```
D 2 5 6 9 S 36 10.000
```

Goes in the `.gjf` footer, after the coordinates and their blank line.

---

## Output / log conventions

- **Optimized geometries** — each scan step ends with `Optimization completed`.
  The `Standard orientation:` block immediately before it holds the converged
  Cartesian coordinates.
- **Energies** — `SCF Done:` lines. Some Gaussian versions additionally write
  `<jobname>_tot_ener.txt` for scans: three columns, step / scan coordinate /
  energy in Hartree.
- **Scratch** — Gaussian writes very large intermediates to `$GAUSS_SCRDIR`.
  The `trap` line above removes them on exit, including on failure.

---

## When the Gaussian module fails to load

1. Try the site's other Gaussian module (`module avail gaussian`).
2. If none loads, **ASK the user.**

**Gaussian cannot be self-installed** — it is commercially licensed. There is no
conda or source-build fallback. See RULE #1. A failed module load is an admin or
config problem, never a reason to attempt an install.

---

## Per-cluster ceilings

Cores and memory per node vary between clusters at the same site, and a partition
available on one may not exist on the other. Before submitting:

- read `cluster.partitions` for what exists and its caps;
- check the node core count — requesting more cores than a node has stalls the
  job in the queue rather than erroring;
- keep `%mem` within the per-CPU memory the node actually provides.

The UArizona example: Ocelote caps at 28 cores/node and roughly 6 GB/CPU, and
the buy-in `high_priority` partition does not exist there — see the appendix in
`/hpc`.
