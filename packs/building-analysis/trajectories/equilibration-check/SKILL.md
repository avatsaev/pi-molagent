---
name: equilibration-check
description: Judge whether the time series of a molecular dynamics run has settled - per column (temperature, pressure, energies, density, volume) a drift test with a p-value corrected for autocorrelation, block averages, the rolling mean of the density and the count of independent samples - and name the rows to average over, from a LAMMPS log or a CSV table of one run. Use when the user asks is it equilibrated, has the density converged, can I start production, how long to run, is this run long enough, or what is the average and its error.
---

# equilibration-check

Prints PASS, DOUBT or FAIL per column and for the block, the mean and its standard error over the judged rows, and the rows from which every column has settled; it changes no file.

## Inputs

| input | from | default |
|---|---|---|
| `<file>`: a LAMMPS log or screen output, or a CSV or whitespace table of one run (lammps-thermo's `block<k>.csv`) | file | — |
| `<k>`: the block, from lammps-thermo's `BLOCK` lines | user | the last run block of two rows or more (else the last block) |
| `<columns>`: the columns to judge | user | `Temp`, `Press`, `PotEng`, `TotEng`, `Density`, `Volume` that the block has; none of them: every column but step and time |
| `<window>`: the fraction of the block's last rows judged | user | `0.5` |

## Steps

1. Run:

   ```bash
   python3 $MOLAGENT_SKILLS/equilibration-check/scripts/eqcheck.py <file> --run <k> --columns <columns> --window <window>
   ```

   Leave out the options the user did not set. The blocks of a LAMMPS log and their columns: lammps-thermo.
2. Report `BLOCK`, each `COLUMN` line with its verdict and the tests that did not pass, `WINDOW`, then `VERDICT=`. Give each mean with its `sem` and the rows it is from.
3. Act on the verdict as Results say.

## Results

| printed | next action |
|---|---|
| `BLOCK <k> <kind> <status> rows <a>..<b> of <n> (<column> <x>..<y>), window <f>` | the rows judged |
| `NOTE: the block ended cut_off\|error` | tell the user the run did not finish; its rows are judged as they are |
| `COLUMN <name> PASS constant <value>` | the column does not change (a fixed volume) |
| `COLUMN <name> FAIL: <n> of <m> rows are empty, nan or inf` | a LAMMPS run with nan rows blew up: lammps-diagnose on its log; a table with empty cells: judge the columns that are filled (`--columns`) |
| `COLUMN <name> <verdict> mean <m> sem <e> std <s> drift <d>%\|sd (limit <l>) p <p> n_eff <n> s <i> …` | `drift`: the fitted change over the rows, in % of the mean, or in standard deviations for pressure and energies (their zero is set by the force field) and for a column whose mean is near zero; `p`: its p-value; `n_eff`: the independent samples, the rows over `s`; `blocks`: the standard error of 10 block means in % of the mean; `rolling`: the spread of the density's rolling mean |
| `  FAILED TESTS: drift` | the column still changes: FAIL |
| `  FAILED TESTS: blocks`, `rolling` or `samples` | the mean is not yet that precise, or fewer than 20 independent samples: DOUBT |
| `WINDOW rows <a>..<b> (<column> <x>..<y>) …` | the rows to average over: every column is free of drift and has 20 independent samples from row `a` |
| `WINDOW none: …` | no start up to the block's middle settles every column |
| `VERDICT=PASS` (exit 0) | report the means and their errors over the WINDOW rows |
| `VERDICT=DOUBT` (exit 3) | tell the user which columns and tests; offer to extend the run (lammps-run) |
| `VERDICT=FAIL` (exit 1) | tell the user the run has not settled; offer to extend it, or to rerun with `--window` set to the rows after the WINDOW start |
| `VERDICT=DOUBT` and `too few rows: …` (exit 3) | the window holds fewer than 40 rows: extend the run or print thermo more often |
| `STATE=EMPTY` (exit 2) | the file holds no rows: for a LAMMPS log, lammps-thermo on it says why |
| `ERROR: no file …`, `ERROR: no block <k> …`, `ERROR: no column …`, `ERROR: --window …` (exit 2) | fix the input from the message: it names the blocks or columns there are |

## Options

| option | default | meaning |
|---|---|---|
| `--run <k>` | the last run block of two rows or more (else the last block) | the block to judge |
| `--columns <a,b>` | as Inputs | the columns, by name, case ignored |
| `--window <f>` | `0.5` | the fraction of the block's last rows judged, above 0 and at most 1 |
| `--format lammps\|table` | from the file | `lammps`: a LAMMPS log; `table`: a CSV or whitespace table |
| `--json <path>` | none | write every number and verdict to `<path>` |

## Outputs

| file | content |
|---|---|
| `<path>` of `--json` | per column the mean, std, sem, drift, p, n_eff, s, the tests and the verdict; the block, the rows judged, the row to average from |

## Limits

| cannot do | use instead |
|---|---|
| judge a structure (chain size, order) rather than a time series | traj-rg on the trajectory, then this skill on its CSV |
| read the time series of a LAMMPS run | lammps-thermo |
| find why a run crashed | lammps-diagnose |
| a trend that is not a line (a ramp that levels off) is not fitted: it shows as few independent samples, a DOUBT | the WINDOW start |
