---
name: lammps-thermo
description: Read the thermo output of a LAMMPS log (log.lammps or a job's screen output) - every run and minimisation, how each ended, its warnings - into CSV tables with the time of every row in ps, as LAMMPS counts it. Use when the user says read my log, thermo table, energy or density or temperature vs time, extract columns from log.lammps, what happened in this run, or before an equilibration check or a plot of a LAMMPS run. Not for judging whether a run has settled (use equilibration-check on the CSV) or for trajectories.
---

# lammps-thermo

Writes the thermo rows of a LAMMPS log as tables: `thermo.csv` (every block) and `block<k>.csv` (one block), each row with its time.

## Inputs

| input | from | default |
|---|---|---|
| `<log>`: a LAMMPS log or a job's screen output, gzipped or not, with `thermo_style custom` or `one` output | file | — |
| `<outdir>` | default | `<log folder>/thermo/` |
| `<units>`, only when the log holds no units line and does not show its input, or reads a restart file | user | the log's `units` line |
| `<dt>`, only when the log holds no timestep line and does not show its input, or reads a restart file | user | the log's `timestep` line, else LAMMPS's default of the units |

## Steps

1. Run:

   ```bash
   python3 $MOLAGENT_SKILLS/lammps-thermo/scripts/lammps_thermo.py <log>
   ```

   Add `--outdir <outdir>`, `--units <units>` or `--timestep <dt>` only when the user gave them or a `NEED` line asks for them.
2. Act on the printed lines as Results says.
3. Report the `BLOCK` lines as printed, every `WARNING`, `ERROR` and `NOTE` line, and `CSV=`.
4. The user asks whether a run has settled, or for its average: equilibration-check on the `block<k>.csv` of that run (`LAST_RUN=` by default). A plot: plot-standards on `thermo.csv`. A block that ended `cut_off` or `error`, and the user asks why: lammps-diagnose on `<log>`.

## Results

| printed | next action |
|---|---|
| `BLOCK <k> <run\|minimize> <complete\|cut_off\|error> rows <n> Step <a>..<b> time_ps <t0>..<t1> (<source>) CSV=<file>`, `CSV=`, `LAST_RUN=`, `STATE=DONE` (exit 0) | step 3 |
| `BLOCK <k> run error: thermo_style multi or yaml: not read` | say that this block's output form is not read; `thermo_style one` or `custom` in the deck |
| `NOTE: no timestep line before block <k>: LAMMPS's default …` | report the default it names with the table |
| `NOTE: no units line: LAMMPS's default, lj (time in tau)` | report it: the time column is `time_tau` |
| `NOTE: the log reads a restart file: the time counts from its first row after it …` | report it with the table: the time column starts at 0 at the restart |
| `STATE=NEEDS_INPUT`, `NEED: …` (exit 10) | ask the user what the line asks, then step 1 with the option it names |
| `STATE=NO_THERMO` (exit 3) | the log holds no thermo rows: report it with the reasons of the `BLOCK` lines above it; with none, check the path |
| `ERROR: no file …` or `ERROR: … is not a LAMMPS log` (exit 2) | fix the path |

## Options

| option | default | meaning |
|---|---|---|
| `--outdir <outdir>` | `<log folder>/thermo` | where the tables go |
| `--units <units>` | the log's | `real`, `metal`, `lj`, `si`, `cgs`, `electron`, `micro` or `nano` |
| `--timestep <dt>` | the log's | the timestep in the log's units |

## Outputs

| file | content |
|---|---|
| `<outdir>/thermo.csv` | `block`, `kind` (`run` or `minimize`), `time_ps` (`time_tau` for units lj), then every thermo column as LAMMPS names it |
| `<outdir>/block<k>.csv` | one block: `time_ps`, then its thermo columns; numbers only, for equilibration-check |

The time is the log's `Time` column when it prints one; else step × timestep from the log's `units` and `timestep` lines, summed over timestep changes, set to N × timestep by `reset_timestep N`, not advanced by a minimisation, as LAMMPS does; after a restart file it counts from 0 at the restart.

In Python, for a skill that reads a log's blocks: `sys.path.insert(0, "$MOLAGENT_SKILLS/lammps-thermo/scripts")`, `import lammps_thermo`, `lammps_thermo.blocks(path)`: every block with no question (`index`, `names`, `rows`, `kind`, `status`, `error`, `column(name)`); `lammps_thermo.read(path)` gives `(units, blocks, notes)` with each row's time in `times` and raises `lammps_thermo.Need` for what the log cannot give.

## Limits

| cannot do | use instead |
|---|---|
| judge whether a run has settled, means and their errors | equilibration-check on `block<k>.csv` |
| `thermo_style multi`, `yaml` or a thermo line split over lines | `thermo_style one` or `custom` in the deck |
| the time of a run with `fix dt/reset` without `time` in its thermo output | `time` in `thermo_style` |
| plots | plot-standards, on `thermo.csv` |
