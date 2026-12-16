---
name: lammps-diagnose
description: Judge one LAMMPS log or job output - why the run stopped (blew apart, bond atoms missing, out of range, lost atoms, unknown style, input error, missing file, read_dump snapshot, memory, time limit, cancelled, cut off) or whether a run that ended is sound (finite thermo, no runaway temperature, no geometry warnings) - and name the next step and its skill. Use when the user says my LAMMPS run crashed, LAMMPS error, why did it stop, did the run finish, check my log, bond atoms missing, or what now.
---

# lammps-diagnose

Prints the verdict on one LAMMPS log (PASS, FAIL or DOUBT), its cause and the next step; it changes no file.

## Inputs

| input | from | default |
|---|---|---|
| `<log>`: `log.lammps`, or the job's screen output (the scheduler's `.out` file), gzipped or not | file | — |
| `<job_out>`: the scheduler's output of the job, when `<log>` is `log.lammps` | file | none |

## Steps

1. Run:

   ```bash
   python3 $MOLAGENT_SKILLS/lammps-diagnose/scripts/check_log.py <log> --job-out <job_out>
   ```

   Leave out `--job-out` when there is no separate scheduler output.
2. Report `RUNS`, the `CHECK` lines, `DETAIL`, `CAUSE=` and `VERDICT=`, then the step `NEXT=` names (`references/causes.md`).
3. The user wants the next step done: run the skill NEXT names with this log's run folder.

## Results

| printed | next action |
|---|---|
| `RUNS <n> blocks (<r> run, <m> minimize), <c> complete, last <status> at Step <s>` | report |
| `CHECK …` | report; `warning` lines of `extent > half of periodic box length` and `Inconsistent image flags` judge nothing |
| `DETAIL the error is at step <s>` | the step a restart must start before |
| `VERDICT=PASS` (exit 0) | report; the values: lammps-thermo; settled: equilibration-check |
| `VERDICT=FAIL` (exit 1) | step 2; the causes and their next steps: `references/causes.md` |
| `VERDICT=DOUBT` (exit 3) | step 2: `cut_off` may be a job still running (`squeue`); `heating` and `geometry_warnings` doubt a run that ended |
| `ERROR: no file <path>` or `ERROR: … is not a LAMMPS log or screen output` (exit 2) | ask the user for the log's path |

## Options

| option | default | meaning |
|---|---|---|
| `--job-out <file>` | none | the scheduler's output, read for time-limit, cancel and memory lines |

## Outputs

None.

## Limits

| cannot do | use instead |
|---|---|
| write the restart input | lammps-restart |
| judge whether the values have settled | equilibration-check |
| read the time series | lammps-thermo |
| thermo written as `thermo_style multi` or `yaml`: its rows are not read | — |
