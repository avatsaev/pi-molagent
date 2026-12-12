---
name: thermo-read
description: Read the time series of a molecular dynamics run as columns - every thermo block of a LAMMPS log or screen output (each run and minimisation, how it ended, its warnings and errors), a GROMACS .xvg, or a CSV or whitespace table - and write one CSV per block. Use when the user says read my log, thermo output, temperature or density or energy over time, what happened in this run, did the run finish, extract columns from log.lammps, or before an equilibration check or a plot. Not for trajectories of positions (use the traj- skills).
---

# thermo-read

Prints one line per block of rows (a LAMMPS run or minimisation, or the series of an .xvg or a table) and writes each block as `<outdir>/run<k>.csv`; it changes no input file.

## Inputs

| input | from | default |
|---|---|---|
| `<file>`: a LAMMPS `log.lammps` or a job's screen output, a GROMACS `.xvg`, a `.csv` or whitespace table, gzipped or not | file | — |
| `<outdir>`: where the CSV files go | user | none: nothing is written |
| which columns and blocks the user wants | user | all |

## Steps

1. Run:

   ```bash
   python3 $MOLAGENT_SKILLS/thermo-read/scripts/thermo.py <file> -o <outdir>
   ```

   A file that is not read as the user expects (a LAMMPS log read as a table): run again with `--format lammps`, `xvg` or `table`.
2. Report each `RUN` line: its kind, how it ended, its rows, its first column's range; then its `WARNING`, `STOP` and `ERROR` lines; then the CSV files of the blocks the user wants.
3. A block that ended `cut_off` or `error`, and the user asks why: lammps-diagnose on `<file>`. The user wants a value judged steady: equilibration-check on the block's CSV. A plot: plot-standards on the CSV.

## Results

| printed | next action |
|---|---|
| `RUN <k> <kind> <status> rows=<n> <first column> <a>..<b> columns=<names>` | step 2; kind is `run`, `minimize` or `series`; status as below |
| status `complete` | the block ended normally (`Loop time of`) |
| status `cut_off` | the file ends inside the block: the job was stopped or is still running; its rows are kept |
| status `error` | an `ERROR` line ended the block; the `ERROR:` line below it is LAMMPS's own |
| `  WARNING before\|during\|after x<n>: <text>` | report it; `before` is the setup before the block's first row, `after` after its last |
| `  STOP: <criterion>` | the stopping criterion of a minimisation, as LAMMPS prints it |
| `  ERROR: thermo_style multi or yaml: not read` | tell the user only the one-line thermo style is read |
| `  ERROR: only the first set of the .xvg is read …` | tell the user; the other sets need an .xvg each |
| `  SKIPPED <n> lines that are not rows (first: line <m>)` | report; one skipped line at the end of a `cut_off` block is a half-written row |
| `STATE=DONE` and `FORMAT <format>, <n> blocks, <c> complete, last block <status>` (exit 0) | step 2 |
| `STATE=EMPTY` and `no <kind> rows in <file>` (exit 3) | tell the user the file holds no rows: a LAMMPS log of a run that never started, or another file; run again with `--format` if the guess was wrong |
| `STATE=EMPTY` and `the numbers of <file> do not form one table …` (exit 3) | tell the user the file is not a time series (a LAMMPS data file, an input) |
| `ERROR: no file <file>` (exit 2) | ask the user for the path |
| `error:` from the option parser (exit 2) | fix the command |

## Options

| option | default | meaning |
|---|---|---|
| `-o <outdir>` | none | write `run<k>.csv` per block, the header row of the block's names, values to 10 significant digits |
| `--format lammps\|xvg\|table` | from the name and the text | how to read the file: `.xvg` is xvg; a file that prints `LAMMPS (` or `Per MPI rank memory` is lammps; else table |

## Outputs

| file | content |
|---|---|
| `<outdir>/run<k>.csv` | the rows of block `k` with its column names; a block without rows writes none |

In Python, for a skill that reads a time series: `sys.path.insert(0, "$MOLAGENT_SKILLS/thermo-read/scripts")`, `import thermo`, `thermo.read(<file>)` gives the blocks, each with `names`, `rows`, `kind`, `status`, `warnings`, `error`, `stop` and `column(<name>)`.

## Limits

| cannot do | use instead |
|---|---|
| judge whether a value has settled | equilibration-check |
| say why a run failed and what to do | lammps-diagnose |
| LAMMPS `thermo_style multi` or `yaml` | `thermo_style one` (the default) in the next run |
| an .xvg of several sets (`&` lines): only the first set is read | one .xvg per set |
| plots | plot-standards |
