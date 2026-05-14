---
name: solvent-pack
description: Pack copies of a single molecule into an orthorhombic LAMMPS atom_style full data file at a target density / count / box. Modes box-count, count-density, box-density. Best-of-K dispersion placement, type-ID-offset merge of per-species coeffs, cell-list close-contact scan, bond-length sanity check. Optional LAMMPS NVT conformer harvest in vacuum (heavy-atom-aware temperature cap, dt forced to 1 fs above 600 K, hard-error on empty dump). Single species only -- for polymer + solvent, run once per species then chain through the merge-data skill. Triclinic boxes hard-rejected.
---

# solvent-pack -- single-species molecular packer

## ASSISTANT -- MANDATORY Q&A PROTOCOL (DO NOT SKIP)

**Before writing ANY YAML, calling pack.py, or submitting ANYTHING, you
MUST ASK the user every question below.** Defaults are a fallback ONLY
after the user has explicitly said "use defaults" or answered the
question. **Never silently fill these in.** If you find yourself
auto-picking values from prior context, STOP and ask.

The user's exact rejection that triggered this rule:
> *"if skills is really ready and good as it should be, it would force
> you to ask me, which mode, density and all these questions. Otherwise
> wtf are you preparing. To use lammps or not (to prepare different
> conformations) etc"*

### Required questions -- ASK ALL OF THESE, one batch, before any run

1. **Input data file** -- which `.data` file (full path)?
2. **Mode** -- one of:
   - `box-count`     (you fix box + count, density is computed)
   - `count-density` (you fix count + target density, box auto-sized)
   - `box-density`   (you fix box + target density, count auto-computed)
3. **The two driving values for that mode** (ASK SEPARATELY):
   - count? (e.g. 500)
   - density? (g/cm^3, e.g. 0.87)
   - box? (A; cubic edge OR `lx ly lz`)
4. **Output filename**.
5. **num_structures** -- how many independent packed boxes (1 unless
   they're running stats / replicates)?
6. **randomize** -- on or off? Off = deterministic with `seed`. ASK.
7. **dispersion_k** -- best-of-K trial placement (1=fast/sloppy,
   5=denser/slower, 10=very dense). ASK; do not assume 2.
8. **min_dist** -- inter-molecule minimum separation (A). Default 2.0
   for small solvents; ASK if anything unusual (ionic liquid, large
   ring, polymer).
9. **conformers** -- LAMMPS NVT vacuum harvest ON or OFF?
   - ON for small flexible solvents (DME, glymes, alkyl chains).
   - OFF for rigid molecules, single rigid conformers, or LONG POLYMER
     CHAINS (vacuum collapses them to globules -- unphysical; rely on
     post-NPT equilibration instead).
   ASK every time -- this is a real scientific choice.
10. **If conformers=ON**, also ASK:
    - `conformer_count` (how many distinct conformers to harvest;
      default `min(count*num_structures, 100)`).
    - `conformer_temp` (K; default = heavy-atom cap
      `min(500, 200+50*sqrt(n_heavy))`). Confirm the cap is OK.
11. **Submit to SLURM?** ASK on/off. If ON, ASK:
    - `ntasks` (default 8)
    - `mem` (default 8gb)
    - `walltime` (default 20:00:00 -- often too long for solvent-only;
      4-8h is more typical).

### After Q&A, before invocation

12. **Echo the full resolved plan back to the user** as a short table
    (mode, count, density target, box, conformers on/off + T, submit
    target, walltime) and wait for explicit "go" / "yes". **Never pass
    `--yes` until the user has approved this echo.**
13. **Never edit `scripts/pack.py`** to hard-code a run -- all knobs go
    through YAML / CLI by design.
14. **Polymer + solvent** is two runs of THIS skill chained through
    `merge-data`; see "Polymer + solvent" section below. Still ask
    every question for each species' run.

## Invocation

Config-driven (recommended):

```bash
cd <work_dir_with_molecule.data>
python3 ~/.claude/skills/solvent-pack/scripts/pack.py --config run.yaml
```

Flag-driven (one-off):

```bash
python3 ~/.claude/skills/solvent-pack/scripts/pack.py \
    --input molecule.data \
    --mode count-density --count 500 --density 0.87 \
    --output dme_500_087.data --num-structures 1 \
    --no-randomize --seed 42
```

Get help:

```bash
python3 ~/.claude/skills/solvent-pack/scripts/pack.py --help
```

## Worked example: 500 DME at 0.87 g/cm^3 cubic, randomize OFF

```yaml
# run.yaml
input:           molecule.data
output:          dme_500_087.data
mode:            count-density
count:           500
density:         0.87

num_structures:  1
randomize:       false
seed:            42

min_dist:        2.0
dispersion_k:    2

conformers:      true
# conformer_temp defaults to the heavy-atom cap (DME has 10 heavies ->
# T_cap = min(500, 200 + 50*sqrt(10)) ~= 358 K).  Uncomment to override.
# conformer_temp: 500
# conformer_count defaults to min(count*num_structures, 100) = 100.

submit:          true
ntasks:          8
mem:             8gb
walltime:        08:00:00
```

Run with:

```bash
module load lammps/7Feb2024              # only needed for --submit=false
python3 ~/.claude/skills/solvent-pack/scripts/pack.py --config run.yaml
```

## Output files

In the working directory after a successful run:

| Path                            | When     | Content                                  |
|---------------------------------|----------|------------------------------------------|
| `solvent_pack_run.yaml`         | --submit | Auto-dumped resolved config (if no --config) |
| `submit_pack_<label>.slurm`     | --submit | Rendered SLURM script                    |
| `pack_<jobid>.log` / `.err`     | --submit | Job stdout / stderr                      |
| `conformer_<label>/molecule.data` | conformers | Single-mol data the LAMMPS run uses   |
| `conformer_<label>/conformer.in`  | conformers | Generated LAMMPS input                |
| `conformer_<label>/conformers.dump` | conformers | id type xu yu zu, every dump_every_ps |
| `conformer_<label>/conformer.log`   | conformers | LAMMPS log                          |
| `conformer_<label>/lammps_screen.log` | conformers | LAMMPS stdout                     |
| `<output>` (or `<output>_N.data`) | always  | Packed LAMMPS data file                  |

## Polymer + solvent (two-skill chain)

solvent-pack handles ONE species at a time. To build a polymer + solvent
box, run:

```
# 1) Pack the polymer-only box
python3 ~/.claude/skills/solvent-pack/scripts/pack.py \
    --input polymer.data --mode box-count --count 100 --box-cubic 200 \
    --output polymer_100.data

# 2) Pack the solvent-only box (same target density as you want at end)
python3 ~/.claude/skills/solvent-pack/scripts/pack.py \
    --input solvent.data --mode count-density --count 2500 --density 0.87 \
    --output solvent_2500.data

# 3) Merge.  merge-data auto-swaps so polymer (bigger atoms/mol) is A.
python3 ~/.claude/skills/merge-data/scripts/merge.py \
    polymer_100.data solvent_2500.data -o merged.data
```

`merge-data` handles atom/mol/type ID offsets, deletes solvent molecules
overlapping the polymer (default 3.0 A cutoff, PBC min-image), and
replicates the solvent box to cover the polymer box.

## Defaults

| Setting                    | Default                                           |
|----------------------------|---------------------------------------------------|
| `output`                   | `packed_system.data`                              |
| `num_structures`           | 1                                                 |
| `min_dist` (inter-mol A)   | 2.0                                               |
| `dispersion_k`             | 2                                                 |
| `max_attempts`             | 300000                                            |
| `randomize`                | true                                              |
| `conformers`               | true                                              |
| `conformer_temp`           | `min(500, 200 + 50*sqrt(n_heavy))`  (heavy-aware) |
| `conformer_count`          | `min(count*num_structures, 100)`                  |
| equil stages               | `[(500,500,30), (500,500,30), (500,300,40)]` ps   |
| dump_every_ps              | 50                                                |
| timestep (auto-selected)   | 2 fs if T_max < 600 K else 1 fs                   |
| close-contact threshold    | 1.5 A                                             |
| bond-length warn threshold | 2.5 A  (was 4.0; long bonds: C-S, S-S, metal)     |
| SLURM partition            | `high_priority` / `user_qos_jlbredas` / `jlbredas`|
| SLURM ntasks               | 8                                                 |
| SLURM walltime             | `20:00:00`                                        |
| SLURM mem                  | `8gb`                                             |
| LAMMPS module              | `lammps/7Feb2024` (single load)                   |

## Hard rules / failure modes

- **Triclinic boxes** -- hard-rejected at parse time. Use wrap-unwrap or
  merge-data to convert first.
- **Conformer T >= 1000 K** -- hard error unless `--allow-extreme-temp`.
  At 1000+ K, isolated all-atom molecules in vacuum commonly lose H or
  fragment.
- **Conformer dump empty (0 frames)** -- hard error with LAMMPS log
  path. Override with `--allow-conformer-fallback` (silent fallback to
  the input geometry).
- **Conformer T >= 600 K** -- timestep auto-forced to 1 fs (LAMMPS rule:
  dt=2 fs above 600 K -> "bond atoms missing"; see
  `~/.claude/knowledge/lammps.md`).
- **Bond-length sanity** -- warn if any bond > 2.5 A under PBC. C-S,
  S-S, P-O and metal-ligand bonds can legitimately exceed this; inspect
  bond types before assuming a packing artefact.
- **`--lammps-cmd`** -- if omitted, auto-detects `lmp_mpi` then `lmp` on
  PATH and prefixes `mpirun -np <SLURM_NTASKS|fallback>`. Pass
  explicitly to override.

## Layout

```
solvent-pack/
  SKILL.md                          (this file)
  scripts/
    pack.py                         CLI: argparse + flat-YAML + audit + gate
    packer_core.py                  parse + geom + pack + merge + write + scans
    conformer_gen.py                LAMMPS NVT harvest + T/dt safety
    slurm_dispatch.py               render + va/job-limits + sbatch
    pack_submit.slurm.tmpl          single `module load lammps/7Feb2024`
  examples/
    solvent_box_dme.yaml            500 DME @ 0.87 g/cm^3 (the worked example)
    pure_polymer_bulk.yaml          100 chains in 200^3 box
    README.md
```

## Provenance

Placement engine, type-ID-offset merge, coeff-line cleaner, and cell-list
close-contact scan are preserved verbatim from the user's 6-month-refined
source (`packing/pro_alkyl_out_bulk50/packer.py`, v12). The CLI, YAML,
audit/gate, T/dt safety, heavy-atom-aware temperature cap, hard-error on
empty conformer dump, triclinic-box rejection, and SLURM template are
the new scaffolding.
