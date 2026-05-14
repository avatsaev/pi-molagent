# Gaussian — Reference

Reference material for Gaussian on UArizona Puma. Loaded on demand from main `CLAUDE.md`. If you are reading this, a Gaussian task is active.

---

## Canonical SLURM template (generic — copy verbatim, no method opinions)

```bash
#!/bin/bash
#SBATCH --job-name=JOBNAME
#SBATCH --nodes=1
#SBATCH --ntasks=32
#SBATCH --mem=60gb
#SBATCH --time=24:00:00
#SBATCH --account=jlbredas
#SBATCH --partition=high_priority
#SBATCH --qos=user_qos_jlbredas
#SBATCH --output=%x_%j.log
#SBATCH --error=%x_%j.err

export PGI_FASTMATH_CPU=sandybridge
ulimit -l unlimited

# Gaussian scratch (very fast — never use /home or shared /xdisk)
export GAUSS_SCRDIR=/tmp/$SLURM_JOB_ID
mkdir -p $GAUSS_SCRDIR
trap "rm -rf $GAUSS_SCRDIR" EXIT

module load gaussian/g16

cd $SLURM_SUBMIT_DIR
g16 INPUT.gjf
```

**That's it.** The SLURM is generic. Method, basis, functional, scan setup all live in the `.gjf`, which the user controls — never assume one. If you don't know what method to use, ASK.

Available modules: `gaussian/g16` (default) and `gaussian/g16C.02`. Use the default.

## Resource matching (CRITICAL)

The `%nprocshared` and `%mem` directives at the top of the .gjf MUST match the SLURM `--ntasks` and `--mem` request:

```
%nprocshared=32     <— must equal --ntasks
%mem=50GB           <— must be ≤ --mem (leave 10–20 % headroom for OS)
```

If `%mem=50GB` and SLURM only gave `--mem=20gb`, Gaussian will silently swap or get killed. If `%nprocshared=64` and SLURM gave `--ntasks=32`, Gaussian oversubscribes and slows down.

## Standard input file format

```
%chk=jobname.chk            # checkpoint (saves wavefunction, restartable)
%nprocshared=32             # match SLURM --ntasks
%mem=50GB                   # match SLURM --mem (with headroom)
#p <route line — method/basis + options>

Title comment

charge multiplicity
[Cartesian or Z-matrix coordinates]

[ModRedundant block, NBO directives, etc.]

```

(Trailing blank line required — Gaussian fails silently without it.)

## Source-of-truth examples (user's actual production runs)

User's existing inputs / logs for THIS project:
`/xdisk/ssaiev/ssaiev/ONR/EDOT/MD/solvents_FF/DFT/torsion3_2.gjf` + `torsion*.log`

**Before launching a new Gaussian job: `grep -rIn "%nprocshared\|module load gaussian" /xdisk/ssaiev*/ | head` to find the user's existing pattern, and copy the route line / iop verbatim if they're the same kind of calculation.** The user picks the method; never substitute one of your own.

## Restart from checkpoint

```
%oldchk=previous.chk
%chk=new.chk
%nprocshared=32
%mem=50GB
#p <route> Geom=Checkpoint Guess=Read

(no coordinates needed — read from chk)
```

## ModRedundant scan syntax

For a relaxed scan of dihedral D(2,5,6,9), 36 steps of 10°:

```
D 2 5 6 9 S 36 10.000
```

Place in the .gjf footer (after the coordinates + blank line).

## Output / log conventions

- Optimized geometries: each scan step ends with `Optimization completed`. The preceding `Standard orientation:` block has the converged Cartesian coords.
- Energies: `SCF Done:` lines, OR a separate `<jobname>_tot_ener.txt` file is auto-written by some Gaussian versions for scans (3-column: step, scan_coordinate, energy_Hartree).
- Scratch: writes huge intermediates to `$GAUSS_SCRDIR`. The `trap` line above cleans up automatically.

## When `module load gaussian/g16` fails

Try `module load gaussian/g16C.02` (specific version). If both fail, ASK the user — do NOT install Gaussian (commercial license; cannot be self-installed). See RULE #1.

## Running on Ocelote

Same `gaussian/g16` module. Use `--partition=standard --account=jlbredas` (Ocelote has no high_priority for jlbredas). Max `--ntasks=28`. Memory ≤ 168 GB (6 GB/CPU × 28).
