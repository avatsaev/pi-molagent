---
name: gaussian-restart
description: Write the input that continues a failed, stopped or unconverged Gaussian optimization or SCF from its log - chosen by the cause gaussian-diagnose finds; SCF=XQC then QC after an SCF failure, Opt=Cartesian after a coordinate failure (Tors failed, FormBX, linear angle), the geometry of lowest RMS force after a step limit, Opt=CalcFC when the frequency step finds no stationary point, Opt=Restart from the checkpoint of a killed job. Use when the user says restart my Gaussian job, continue the optimization, rerun from the last geometry, fix the SCF failure, or the job ran out of time.
---

# gaussian-restart

Writes `<new>.com`, the restart of one Gaussian log; it starts no job.

## Inputs

| input | from | default |
|---|---|---|
| `<log>`: the failed or stopped `.log`/`.out` | file | — |
| `<com>`: the job's input | file | `<log stem>.com` or `.gjf` beside the log |
| `<cores>`, `<gb>`: `%nprocshared` and `%mem` | user | the job's |
| `<new>.com` | default | `<log stem>_restart.com` beside the log (`_restart2`, … when it exists) |

## Steps

1. Preview:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-restart/scripts/restart.py <log>
   ```

   The input is not beside the log and the route reads blocks after the coordinates: run again with `--com <com>`.
2. Report `CAUSE=`, `MODE=`, the `GEOMETRY` line, the `ROUTE` line and every `NOTE`; ask "Write this restart input? Reply yes, or give other cores (%nprocshared) and memory for Gaussian (%mem, below what the batch job asks for) as `<cores> <GB>`." and wait.
3. Write, with the cores and memory the user named:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-restart/scripts/restart.py <log> --nprocshared <cores> --mem-gb <gb> --write
   ```

   Check `WROTE <path>` and `STATE=WRITTEN`. `MODE=opt_restart`: Gaussian writes into the job's checkpoint; tell the user to keep a copy of it.
4. Report the path, the route, the geometry and that no job ran. After the job: gaussian-diagnose on its log.

## Results

| printed | next action |
|---|---|
| `STATE=PREVIEW` (exit 0) | step 2 |
| `STATE=WRITTEN` (exit 0) | step 4 |
| `MODE=from_geometry`, `GEOMETRY step <k> of <n>, RMS force <f>` or `GEOMETRY the last geometry of the log …` | the new input starts from that geometry under a new `%chk` |
| `MODE=opt_restart` | `Opt=Restart` reads the optimization from the job's checkpoint (`references/modes.md`) |
| `STATE=NO_RESTART`, `CAUSE=` and `NEXT=` (exit 3) | no restart fixes this cause: tell the user, then the skill NEXT names |
| `STATE=NEEDS_INPUT` and `NEED:` (exit 10) | ask the NEED with its options and wait; `--no-cartesian` or `--mem-gb <gb>` → step 1 with it; stop → stop |
| `ERROR: … give --com <input>` (exit 1) | ask the user for the job's input; step 1 with `--com` |
| `ERROR: %mem/%nprocshared: give …` (exit 1) | step 2, the question |
| `ERROR: no file <log>` (exit 2) | ask for the log's path |
| any other `ERROR: <text>` (exit 1) | tell the user the text |

## Options

| option | default | meaning |
|---|---|---|
| `--com <input>` | `<log stem>.com`/`.gjf` beside the log | route, title, charge and multiplicity, blocks |
| `--nprocshared`, `--mem-gb` | the job's | resources; `--mem-gb` required after a memory failure |
| `--no-cartesian` | Opt=Cartesian after a coordinate failure | new redundant coordinates from the last geometry instead (keeps ModRedundant constraints) |
| `--output <new.com>` | `<log stem>_restart.com` | the file |
| `--write` | a preview | write the file |

## Outputs

| file | content |
|---|---|
| `<new>.com` | `from_geometry`: `%chk=<new>.chk`, the job's route changed for the cause, title, charge and multiplicity, the chosen geometry, the input's blocks (a connectivity table only under Geom=Connectivity); `opt_restart`: `%chk` of the job and `Opt=(<its options>,Restart)` alone |

## Limits

| cannot do | use instead |
|---|---|
| judge the log | gaussian-diagnose |
| an input error (route, basis, charge and multiplicity, the molecule) | gaussian-input-builder |
| a frequency step cut off after the optimization | gaussian-freq |
| imaginary frequencies | gaussian-fix-imag |
| an IRC; a scan | gaussian-irc; gaussian-scan |
