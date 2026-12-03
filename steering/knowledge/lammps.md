# LAMMPS — Reference

Reference material for LAMMPS with the OPLS-AA force field. Loaded on demand via
`/lammps`. If you are reading this, a LAMMPS task is active.

**Site facts are not in this file.** Account, partition, QOS, module names and
binary paths live in `molagent.json` — see `/hpc` §0. Never hardcode them; if a
value is missing, stop and ask the user.

| You need | Config key |
|---|---|
| LAMMPS module name | `binaries.lammps_module` |
| LAMMPS binary | `binaries.lammps` |
| User-built fallback binary | `binaries.lammps_fallback` |
| account / partition / QOS | `runner.slurm.*` |
| extra modules, extra library path | `cluster.extra_modules`, `cluster.extra_ld_library_path` |

---

## Choosing a binary

A site typically offers more than one valid LAMMPS. **All accept the same input
files** (real units, same `dihedral_style nharmonic`, etc.). Pick by capability:

| Source | When |
|---|---|
| System module (`binaries.lammps_module`) | **Default — try first.** |
| User build (`binaries.lammps_fallback`) | System module broken, or GPU wanted. |
| A PLUMED-enabled build | **Required when the input contains `fix plumed`.** PLUMED is not in stock LAMMPS modules. |

Two traps:

- **A user-built binary is not "the GPU version."** It is plain LAMMPS that
  happens to have GPU capability compiled in. Without GPU flags it runs on CPU
  like any other build. Do not put it on a GPU partition unless the input
  actually asks for GPU.
- **PLUMED units.** `plumed.dat` must begin with
  `UNITS LENGTH=A ENERGY=kcal/mol TIME=fs`. PLUMED defaults to nm/kJ/ps
  regardless of what LAMMPS `units` says, and will silently produce wrong
  biases otherwise.

---

## Canonical launch pattern

`{{...}}` comes from config. Emit no literals of your own.

```bash
#SBATCH --partition={{runner.slurm.default_partition}}
#SBATCH --account={{runner.slurm.account}}     # omit line entirely if unset
#SBATCH --qos={{runner.slurm.qos}}             # omit line entirely if unset
#SBATCH --ntasks={{ntasks}}

{{cluster.module_load_cmd}} {{binaries.lammps_module}}

mpirun -np {{ntasks}} {{binaries.lammps}} -in INPUT.in -log results.out
```

**Load the LAMMPS module alone.** It pulls its own compiler and MPI. Do not add
explicit `module load <compiler>/<version>` lines — sites ship newer minor
versions periodically and explicit pins fail.

**The user's own submit script overrides this file.** Before launching:

```bash
grep -rIn "module load lammps" <the user's work directories>
```

Copy their working pattern verbatim.

### Fallback when the system module fails

Module trees break — a transitive dependency gets removed by admins and every
LAMMPS module stops loading at once. When that happens, switch to the user build
named in `binaries.lammps_fallback`: same partition, same input, same speed.

It may need its runtime libraries loaded explicitly (libstdc++ from the
compiler, libmpi from the MPI stack, CUDA runtime libs for a CUDA-linked build
even on CPU). `cluster.extra_modules` and `cluster.extra_ld_library_path` exist
for exactly this.

**DO NOT install LAMMPS yourself** — not conda, not source, not a binary
download. See RULE #1.

---

## GPU

```bash
#SBATCH --partition={{a partition whose cluster.partitions entry has gpu_limit > 0}}
#SBATCH --gres=gpu:1

{{cluster.module_load_cmd}} {{binaries.lammps_module}}

# GPU package:
mpirun -np 8 {{binaries.lammps}} -sf gpu -pk gpu 1 binsize 12.0 pair/only off \
       -in input.in -log results.out

# Kokkos (a build that has it):
mpirun -np 1 {{binaries.lammps_fallback}} -k on g 1 -sf kk \
       -pk kokkos newton on neigh half gpu/aware off -in input.in
```

Save GPU memory: add `atom/map no` to the `-pk kokkos` list.
For Kokkos threading: `export OMP_PROC_BIND=spread; export OMP_PLACES=threads`.

---

## Force-field defaults (OPLS-AA)

```lammps
units            real
atom_style       full
dimension        3
newton           on
boundary         p p p

pair_style       lj/cut/coul/long 12.0
pair_modify      mix geometric tail yes
kspace_style     pppm 1.0e-4
bond_style       harmonic
angle_style      harmonic
improper_style   cvff
dihedral_style   nharmonic
special_bonds    lj/coul 0.0 0.0 0.5
```

These mirror `lammps_defaults` in config. `improper_style` follows the data file: the style named after
`Improper Coeffs`, else 3 coefficient values cvff, 2 harmonic. **Styles MUST be defined BEFORE
`read_data`.** OPLS convention is `mix geometric` with
`special_bonds 0.0 0.0 0.5`.

## Standard thermo_style (copy exactly)

```lammps
thermo_style     custom step time temp press vol etotal pe ke epair evdwl ecoul elong ebond eangle edihed eimp density lx ly lz
thermo 500
```

19 columns: step, time, temp, press, vol, etotal, pe, ke, epair, evdwl, ecoul,
elong, ebond, eangle, edihed, eimp, density, lx, ly, lz.

## Input ordering (mandatory)

1. `units`, `atom_style`, `dimension`, `newton`, `boundary`
2. Styles (`pair_style`, `bond_style`, …) — **before** `read_data`
3. `read_data` / `read_restart` / `read_dump`
4. `neighbor`, `neigh_modify`
5. Variables, computes, `thermo_style`
6. Fixes (thermostat, barostat, outputs)
7. Dumps, restarts
8. `run` commands

## Input verification checklist (MANDATORY before submit)

- Every compute must be compatible with every fix that references it —
  especially `chunk/atom`, which **cannot** be shared between fixes with
  different update frequencies.
- Every group, variable and compute defined before use.
- Every `unfix` / `uncompute` matches a prior `fix` / `compute`; nothing dangling
  or double-freed.
- Cross-check `read_data` type counts, offsets and `extra/*` against the actual
  data-file headers.
- Verify `fix evaporate` atom counts match molecules × atoms per molecule.
- If a reference input exists, **diff** the logic against it — do not loosely
  "adapt" it.
- Treat every line as a claim to be validated against the LAMMPS docs and the
  rest of the input.

## Standard computes and outputs

```lammps
compute          mol_chunks all chunk/atom molecule
compute          rg all gyration/chunk mol_chunks
compute          msd_all all msd com yes
compute          dih_prop all property/local dtype datom1 datom2 datom3 datom4
compute          dih_phi all dihedral/local phi
```

- Trajectory every 250 ps.
- Density CSV via `fix print` — **always** `append yes` in recovery.
- Restart files: alternating.
- `dump_modify … append yes` — mandatory for continuations.

---

## Crash types and solutions

### PPPM out-of-range atoms (density < 0.7 g/cc)
Use Ewald for initial compression, switch to PPPM once density ≥ 0.7.
PPPM crashes below 0.7 g/cc — this is the **only** case for Ewald.

### PPPM crash during annealing (density > 0.7)
Root cause is a dynamics blowup, **not** kspace. Reduce the timestep
(2 → 1 → 0.5 fs), minimize, then stabilize with NVT for 25–50 ps.
**Never use Ewald during annealing** — it changes the energy landscape.

### Bond atoms missing
Happens at 800 K with 2 fs: the C–H period is ~11 fs, giving only 5.5 points per
oscillation. Use **1 fs above 600 K**, 2 fs below.

### Simultaneous kspace + temperature switch
**Never** switch kspace style and temperature at the same time. Stabilize PPPM
at 300 K first, then heat gradually.

### GPU/CUDA errors
Usually transient — retry. If persistent, switch to CPU.

## Syntax gotchas

- `gyration/chunk`, **not** `gyration/molecule`
- `dump_modify … append yes` — required for recovery
- `fix print … append yes` — same, for the density CSV
- `reset_timestep` after `read_dump` — preserves time continuity
- `velocity all create T seed dist gaussian` — required after `read_dump`
- `${Tcool1}` is safer than `$Tcool1`
- Styles must come before `read_data`

## Recovery checklist

1. Read the **ORIGINAL** `.in` for this specific calculation.
2. Find the last good frame: `grep -c "ITEM: TIMESTEP" traj.lammpstrj`
3. Copy the original `.in` as the starting point — minimal modifications only.
4. Change `read_restart` → `read_data` + `read_dump … x y z box yes replace yes`
5. Add `reset_timestep CORRECT_STEP` — **phase-aware** for mixed timesteps.
6. Set the appropriate timestep (may need reducing).
7. Add `velocity all create T_RECOVERY seed dist gaussian`
8. Keep **all** compute/fix/variable/dump lines identical to the original.
9. Add `append yes` to every `dump_modify` and `fix print`.
10. Calculate remaining phases from the crash point.
11. Use **distinct** output filenames — never overwrite existing data.

---

## Polymer–solvent merging

```lammps
# Styles BEFORE read_data
pair_style       lj/cut/coul/long 12.0
# ... all styles ...

read_data polymer.data extra/atom/types N extra/bond/types N ...
group polymers molecule 1 2 3 4
read_data solvent.data add append offset A B C D E group solvent
delete_atoms overlap 3.0 solvent polymers mol yes
reset_atoms mol solvent
# DO NOT add `reset_atoms id` — see gotcha below.
write_data mixed_system.data
```

Offset = the polymer type counts.

**`reset_atoms id` is purely cosmetic and silently destructive.** After
`delete_atoms`, polymer atoms still occupy IDs 1..N_poly contiguously — only
solvent atoms are deleted. Adding `reset_atoms id` scatters polymer atom IDs
across the whole merged-system range and corrupts any range-based selector,
including Colvars `atomNumbersRange`. Documented 2026-05-09 (TPT-TT).

**Verification before any merge-based production run:** parse `merged.data` and
confirm `mol_id k` corresponds to atom IDs `(k-1)·N_atoms_per_chain + 1` through
`k·N_atoms_per_chain`. If it does, range-based selection works. If atoms are
scattered, regenerate selectors from the merged file using explicit per-chain
atom lists.

## Colvars — anti-aggregation walls

Built into stock LAMMPS modules (PLUMED is not). For multi-chain dilute or mixed
systems where chains aggregate during equilibration:

```lammps
fix col all colvars colvars.in
# fix_modify col energy no   # default — bias NOT in thermo PE; comparable across runs
```

`colvars.in` defines per-chain COMs and applies `harmonicWalls` with
`lowerWalls` to enforce a minimum chain-pair COM separation. The bias is
one-sided by default (repulsive only below the threshold) and excluded from
`thermo pe` / `etotal`, so biased and unbiased PE can be compared directly for χ.

Verified production setting (TPT-TT): `lowerWalls 40.0` Å,
`forceConstant 5.0` kcal/mol/Å² — keeps 10 chains separated at every temperature
without distorting Rg or internal-chain energy.

---

## Critical mistakes (do not repeat)

1. **Writing LAMMPS inputs from scratch** — always copy the original `.in` and
   make minimal changes.
2. **`reset_timestep` doubling** — mixed-timestep protocols need per-phase
   timestep tracking.
3. **Ewald during annealing** — changes the energy landscape; initial
   compression only.
4. **2 fs above 600 K** — causes bond atoms missing. Read the original `.in` for
   the timestep.
5. **Truncated density CSV** — redefining `fix print` can truncate it. Use the
   `.out` thermo as fallback.
6. **Forgetting `append yes`** — on dumps and `fix print` in continuations.
7. **`reset_atoms id` in a merge** — scatters polymer atom IDs and silently
   breaks range-based selectors. Always omit. Keeping `reset_atoms mol solvent`
   is harmless.
8. **Inverted polymer/solvent group definitions** — verify
   `group polymer type …` against the actual atom-type assignment in the data
   file. TPT-TT 2026-05-08: 18 production runs used `polymer = type > 4` while
   the data was polymer-first (`polymer = types 1-11`), corrupting every
   `interaction*.txt` output. Audit procedure in
   `steering/lessons/lammps-gotchas.md` and `steering/lessons/verify-discipline.md`.

---

## Performance reference

Measured on the UArizona example site (Puma CPU / Ocelote P100). Treat as
order-of-magnitude guidance elsewhere — hardware differs.

| System size | Platform | Speed | 66 ns in |
|---|---|---|---|
| < 50K atoms | 64-CPU CPU partition | 14–20 ns/day | 3–5 days |
| 50–80K atoms | 64-CPU CPU partition | 10–14 ns/day | 5–7 days |
| 80–100K atoms | 92-CPU CPU partition, or P100 GPU | 8–12 ns/day | 6–8 days |
| > 100K atoms | P100 GPU | 6–9 ns/day | 7–11 days |

**Kokkos on P100: 2–5 ns/day — do not use.** It is slower than the GPU package
on that hardware. (On Volta and newer, Kokkos is the better route.)
