# LAMMPS — Reference

Reference material for LAMMPS with OPLS-AA force field. Loaded on demand from main `CLAUDE.md`. If you are reading this, a LAMMPS task is active.

## Available LAMMPS binaries (all interchangeable)

Three valid LAMMPS executables exist on this cluster. **All accept the same input
files** (real units, same dihedral_style nharmonic, etc.). Pick by capability needed:

| Binary | Invocation | Use when |
|---|---|---|
| `lammps/7Feb2024` (system module) | `module load lammps/7Feb2024; mpirun lmp_mpi …` | **Default** — try this first |
| `<binaries.lammps_fallback from molagent.json>` (user build) | `module load gnu13 openmpi5 cuda12; mpirun <binaries.lammps_fallback from molagent.json> …` | **Fallback** when system module is broken; also when GPU wanted |
| `<binaries.lammps from molagent.json>` (user build with PLUMED) | `module load gnu13 openmpi5 fftw/3.3.10 phdf5/1.14.0 netcdf/4.9.2; export LD_LIBRARY_PATH=<plumed-install-dir>/lib:<user-home>/lammps/lib64:$LD_LIBRARY_PATH; mpirun <binaries.lammps from molagent.json> …` | **Required when input has `fix plumed`**. LAMMPS 22Jul2025u4 + PLUMED 2.10.0. No Kokkos. PLUMED binary at `<plumed-install-dir>/bin/plumed`. |

PLUMED-build notes: 67 packages, NO Kokkos (use lammps_kokkos for GPU). Build doc: `<pkg-root>/docs/BUILD_NOTES.md`. Build script: `<build-script-path>`. When using PLUMED, `plumed.dat` must start with `UNITS LENGTH=A ENERGY=kcal/mol TIME=fs` — PLUMED defaults to nm/kJ/ps regardless of LAMMPS units.

The user-build binary is **not** "the GPU version". It's plain LAMMPS that happens to
have Kokkos+CUDA capabilities compiled in. Without GPU flags it runs on CPU like any
other LAMMPS. Don't put it on a GPU partition unless the input asks for GPU.

`module load lammps/22Jul2025` is also available but has the same transitive-dep
fragility.

## Canonical launch pattern

**Default (system module):**
```bash
#SBATCH --partition=high_priority
#SBATCH --account=jlbredas
#SBATCH --qos=user_qos_jlbredas
#SBATCH --ntasks=64

module load lammps/7Feb2024     # ONE line — auto-loads gnu13 + openmpi5

mpirun -np 64 lmp_mpi -in INPUT.in -log results.out
```

`module load lammps/7Feb2024` alone — auto-pulls `gnu13/13.2.0 + openmpi5/<current>`.
Do **not** explicitly `module load gnu13/...` or `openmpi5/...` — cluster ships newer
minor versions periodically (e.g., 5.0.3 → 5.0.5) and explicit pins fail.

**Source-of-truth example** (user's production runs):
`/xdisk/ssaiev/ssaiev1/ONR_2026/processing_clone/claude_work/mixed_systems/equilibration/poly_2e_ampt/1_3_dioxane/submit.slurm`

Before launching: `grep -r "module load lammps" /xdisk/ssaiev*/` and copy the user's
existing pattern. Their working submit.slurm overrides this file.

**Fallback (user build) — same partition, same syntax:**
```bash
#SBATCH --partition=high_priority
#SBATCH --account=jlbredas
#SBATCH --qos=user_qos_jlbredas
#SBATCH --ntasks=64

module load gnu13/13.2.0        # libstdc++ GLIBCXX_3.4.32
module load openmpi5/5.0.5      # libmpi.so.40
module load cuda12/12.5         # libcudart, libcufft (linker only, not called on CPU)

mpirun -np 64 <binaries.lammps_fallback from molagent.json> -in INPUT.in -log results.out
```

If `module load lammps/7Feb2024` fails (e.g., transitive `python/3.8` dep removed),
just switch to the user build above.  Same partition, same input, same speed.
**DO NOT install LAMMPS yourself** (conda, source build, binary download). See RULE #1
in CLAUDE.md.

## When GPU acceleration IS wanted

Use the user build with kokkos flags on a GPU partition:
```bash
#SBATCH --partition=gpu_standard --account=jlbredas --gres=gpu:1

module load gnu13/13.2.0
module load openmpi5/5.0.5
module load cuda12/12.5

mpirun -np 8 <binaries.lammps_fallback from molagent.json> -k on g 1 -sf kk -pk kokkos newton on \
       -in INPUT.in -log results.out
```

The system `lammps/7Feb2024` *also* has a GPU package (`-sf gpu -pk gpu 1`) — see
hpc.md GPU template. Either route works.

## Build notes (user build)

`<pkg-root>/docs/BUILD_NOTES.md` documents the source build.
Originally targeted Puma V100S (sm_70) for GPU; the binary itself runs anywhere
that has the listed dynamic libraries.

## Force field defaults (OPLS-AA)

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
improper_style   harmonic
dihedral_style   nharmonic
special_bonds    lj/coul 0.0 0.0 0.5
```

Styles MUST be defined BEFORE `read_data`. OPLS convention: `mix geometric` + `special_bonds 0.0 0.0 0.5`.

## Standard thermo_style (copy exactly)

```lammps
thermo_style     custom step time temp press vol etotal pe ke epair evdwl ecoul elong ebond eangle edihed eimp density lx ly lz
thermo 500
```

19 columns: step, time, temp, press, vol, etotal, pe, ke, epair, evdwl, ecoul, elong, ebond, eangle, edihed, eimp, density, lx, ly, lz.

## Input ordering (mandatory)

1. `units`, `atom_style`, `dimension`, `newton`, `boundary`
2. Styles (`pair_style`, `bond_style`, etc.) — BEFORE read_data
3. `read_data` / `read_restart` / `read_dump`
4. `neighbor`, `neigh_modify`
5. Variables, computes, thermo_style
6. Fixes (thermostat, barostat, outputs)
7. Dumps, restarts
8. `run` commands

## Input verification checklist (MANDATORY before submit)

- Every compute must be compatible with every fix that references it (especially `chunk/atom` — cannot be shared between fixes with different update frequencies)
- Every group, variable, compute must be defined before use
- Every `unfix`/`uncompute` must match a prior `fix`/`compute`; nothing dangling or double-freed
- Cross-check `read_data` type counts, offsets, `extra/*` against actual data file headers
- Verify `fix evaporate` atom counts match molecules × atoms_per_molecule
- If a reference input exists, diff the logic against it — don't just loosely "adapt"
- Treat each line as a claim validated against LAMMPS docs and the rest of the input

## Standard computes and outputs

```lammps
compute          mol_chunks all chunk/atom molecule
compute          rg all gyration/chunk mol_chunks
compute          msd_all all msd com yes
compute          dih_prop all property/local dtype datom1 datom2 datom3 datom4
compute          dih_phi all dihedral/local phi
```

- Trajectory: every 250 ps
- Density CSV via `fix print` — ALWAYS `append yes` in recovery
- Restart files: alternating
- `dump_modify ... append yes` — mandatory for continuations

## Crash types and solutions

### PPPM out-of-range atoms (density < 0.7 g/cc)
- Use Ewald for initial compression, switch to PPPM once density ≥ 0.7
- PPPM crashes below 0.7 g/cc — Ewald is ONLY for this case

### PPPM crash during annealing (density > 0.7)
- Root cause: dynamics blowup, NOT kspace problem
- Fix: reduce timestep (2 → 1 → 0.5 fs) + minimize + NVT stabilization 25–50 ps
- NEVER use Ewald during annealing — changes energy landscape

### Bond atoms missing
- When: 800K with 2 fs (C–H period ~11 fs, only 5.5 points/oscillation)
- Fix: 1 fs for all phases above 600K, 2 fs below 600K

### Simultaneous kspace + temperature switch
- NEVER switch kspace style and temperature at the same time
- Always stabilize PPPM at 300K first, THEN heat gradually

### GPU/CUDA errors (Ocelote P100)
- Retry (usually transient). If persistent, switch to CPU.

## Syntax gotchas

- `gyration/chunk` NOT `gyration/molecule`
- `dump_modify ... append yes` — MUST add for recovery
- `fix print ... append yes` — same for density CSV
- `reset_timestep` after `read_dump` — preserves time continuity
- `velocity all create T seed dist gaussian` — required after `read_dump`
- Loop variables: `${Tcool1}` safer than `$Tcool1`
- Styles MUST come before `read_data`

## Recovery checklist

1. Read the ORIGINAL .in file for this specific calculation
2. Find last good trajectory frame: `grep -c "ITEM: TIMESTEP" traj.lammpstrj`
3. Copy original .in as starting point — minimal modifications only
4. Change `read_restart` → `read_data` + `read_dump ... x y z box yes replace yes`
5. Add `reset_timestep CORRECT_STEP` (phase-aware for mixed timesteps!)
6. Set appropriate timestep (may reduce)
7. Add `velocity all create T_RECOVERY seed dist gaussian`
8. Keep ALL compute/fix/variable/dump lines IDENTICAL to original
9. Add `append yes` to ALL dump_modify and fix print
10. Calculate remaining phases from crash point
11. Use DISTINCT output filenames — never overwrite existing data

## Polymer-solvent merging

```lammps
# Styles BEFORE read_data
pair_style       lj/cut/coul/long 12.0
# ... all styles ...

read_data polymer.data extra/atom/types N extra/bond/types N ...
group polymers molecule 1 2 3 4
read_data solvent.data add append offset A B C D E group solvent
delete_atoms overlap 3.0 solvent polymers mol yes
reset_atoms mol solvent
# DO NOT add `reset_atoms id` — it's purely cosmetic and silently breaks
# downstream Colvars/PLUMED setups that reference atoms by atomNumbersRange.
# After delete_atoms, polymer atoms still occupy IDs 1..N_poly contiguously
# (only solvent atoms get deleted). Adding `reset_atoms id` scatters polymer
# atom IDs across the entire merged-system ID range and corrupts any
# range-based atom selection. Documented gotcha 2026-05-09 (TPT-TT).
write_data mixed_system.data
```

Offset = polymer type counts. See project STATUS.md files for exact values per system.

**Verification step** before any merge-based production: parse `merged.data` and confirm `mol_id k` corresponds to atom IDs `(k-1)·N_atoms_per_chain + 1` through `k·N_atoms_per_chain`. If yes, simple range-based atom selection (Colvars `atomNumbersRange 1-578` etc.) works. If atoms are scattered (i.e., someone added `reset_atoms id`), regenerate selectors from the merged data file using explicit per-chain atom lists.

## Colvars + LAMMPS — anti-aggregation walls

Built into all `lammps/7Feb2024+` modules (PLUMED is NOT). For multi-chain dilute / mixed systems where chains aggregate during equilibration:

```lammps
fix col all colvars colvars.in
# fix_modify col energy no   # default — bias NOT in thermo PE; comparable across runs
```

`colvars.in` defines per-chain COMs and applies `harmonicWalls` with `lowerWalls` to enforce minimum chain-pair COM separation. By default the bias is one-sided (only repulsive when below threshold) and not included in `thermo pe`/`etotal` — biased and unbiased PE can be compared directly for χ. Verified production setting (TPT-TT): `lowerWalls 40.0` Å, `forceConstant 5.0` kcal/mol/Å² — keeps 10 chains separated at every T without distorting Rg or internal-chain energy. See `tpt_tt_colvars_workflow.md` for full settings and rationale.

## Critical mistakes (do not repeat)

1. **Writing LAMMPS inputs from scratch** — always copy original .in, minimal changes
2. **reset_timestep doubling** — mixed timestep protocols need per-phase timestep tracking
3. **Ewald during annealing** — changes energy landscape, only for initial compression
4. **2 fs above 600K** — causes bond atoms missing. Read original .in for timestep.
5. **Truncated density CSV** — `fix print` redefinition can truncate. Use .out thermo as fallback.
6. **Forgetting `append yes`** — on dumps and fix print in continuations
7. **`reset_atoms id` in merge** — purely cosmetic, scatters polymer atoms across the merged-system ID range, silently breaks Colvars `atomNumbersRange` and any range-based atom selector. Always omit; keep `reset_atoms mol solvent` if you want clean solvent mol_ids (harmless).
8. **Inverted polymer/solvent group definitions** — verify `group polymer type ...` against actual atom-type assignment in the data file. TPT-TT 2026-05-08: 18 productions ran with `polymer = type > 4` while data was polymer-first (polymer = types 1-11), corrupting all interaction*.txt outputs. Audit procedure at `steering/lessons/lammps-gotchas.md` and `steering/lessons/verify-discipline.md`.

## Performance reference

| System size | Platform | Speed | 66 ns in |
|-------------|----------|-------|----------|
| < 50K atoms | Puma 64-CPU high_priority | 14–20 ns/day | 3–5 days |
| 50–80K atoms | Puma 64-CPU | 10–14 ns/day | 5–7 days |
| 80–100K atoms | Puma 92-CPU or Ocelote GPU | 8–12 ns/day | 6–8 days |
| > 100K atoms | Ocelote GPU (P100) | 6–9 ns/day | 7–11 days |

Kokkos on P100: 2–5 ns/day — DO NOT USE (slower than GPU package).

## Kokkos command-line reference

```bash
# Full GPU (recommended for Volta+):
mpirun -np 1 lmp -k on g 1 -sf kk -pk kokkos newton on neigh half gpu/aware off -in input.in

# Save GPU memory:
-pk kokkos newton on neigh half gpu/aware off atom/map no

export OMP_PROC_BIND=spread
export OMP_PLACES=threads
```

## GPU package command-line reference

```bash
# Ocelote (8 CPU + 1 P100):
mpirun -np 8 lmp_mpi -sf gpu -pk gpu 1 binsize 12.0 pair/only off -in input.in
```

Requires `module load lammps/7Feb2024` (auto-loads cuda12).
