---
name: lammps-restart
description: Write the input that continues a stopped LAMMPS run in a new run folder - from the newest restart file it wrote, or the last whole frame of its dump - with only the steps left of the phase it stopped in, a ramped thermostat going on where it was, and optionally an earlier start point or a smaller timestep. Use when the user says continue my LAMMPS run, restart from the last frame, the job hit the time limit, it crashed so go back and rerun with a smaller timestep, or lammps-diagnose names lammps-restart.
---

# lammps-restart

Writes `run<k>/` beside the stopped run: its input changed to start from a restart file or a dump frame and run what is left; the stopped run's files are only read.

## Inputs

| input | from | default |
|---|---|---|
| `<input>`: the LAMMPS input of the stopped run | file | — |
| `<log>`: its `log.lammps` or screen output | file | — |
| `<job>`: its job script | file | none |
| `<temperature>`: the temperature to start the atoms at, when the start point holds no velocities | user | — |

## Steps

1. Run lammps-diagnose on `<log>`; its `NEXT=` names lammps-restart, or the user asks for the continuation.
2. Run:

   ```bash
   python3 $MOLAGENT_SKILLS/lammps-restart/scripts/continue_run.py <input> --log <log> --job <job>
   ```

   A blown-apart run (`CAUSE=blew_apart`): add `--before <steps>` (at least one dump interval) and `--dt <half the timestep>`.
3. `STATE=NEEDS_INPUT`: ask the user the `NEED:` question, then run step 2 again with `--temperature <temperature>`.
4. Report `PHASE`, `START`, `MOVED`, `READS`, `WRITES` and `TIMESTEP`, and the folder; submit the copied job script from that folder with the user's yes.

## Results

| printed | next action |
|---|---|
| `PHASE <p> of <n>: <command>; steps <a> to <b>; stopped at <s>; <m> steps left from <S>` | report |
| `PHASE … the minimisation runs again from step <S>` | report |
| `START restart file <file>, step <S>` or `START dump <file>, step <S> (…)` | report |
| `MOVED after read_restart: <command>` | report |
| `READS <file> -> <path>` | report: the new input reads it from the old folder |
| `WRITES <file> -> <path>` | report: a file the input wrote by its path now goes to the new folder |
| `JOB <file> (…)` | step 4 |
| `NOTE: <job> is lammps-run's: …` | the new input runs with a job of the user's: LAMMPS with `-in <input>` in the new folder |
| `STATE=WRITTEN <new input>` (exit 0) | step 4 |
| `STATE=NEEDS_INPUT` with `NEED: …` (exit 10) | step 3 |
| `STATE=NOT_WRITTEN` with `ERROR: <reason>` (exit 1) | report the reason; `--restart` or `--dump` when it names none at or before the stop |
| `ERROR: no file …` or `ERROR: … exists` (exit 2) | ask the user for the path, or a new `-o` |

## Options

| option | default | meaning |
|---|---|---|
| `-o <folder>` | `run<k>` beside `<input>`, or the next `run<k>` when `<input>` is in one | the new run folder |
| `--restart <file>` | the newest restart file the input wrote at or before the stop | start from this restart file |
| `--dump <file>` | the input's first text dump | start from this dump's last whole frame (no restart file used) |
| `--before <steps>` | 0 | start at least this many steps before the stop |
| `--dt <timestep>` | the input's | the timestep for the rest of the phase; the input's own after it |
| `--temperature <temperature>` | none | velocities created at T when the start point holds none |
| `--seed <n>` | 4928459 | seed of those velocities |
| `--job <file>` | none | the job script, copied into the new folder |

## Outputs

| file | content |
|---|---|
| `run<k>/<input>` | the input: the phases before the start point and their `velocity`, `reset_timestep` and `write_*` commands commented out (`# continue_run: `); `read_restart` in place of `read_data`, or `read_dump … box yes replace yes` after it; the phase run as `run <left> start <first> stop <last>` |
| `run<k>/<job>` | the job script, with the old folder's path replaced by the new; not for lammps-run's job script |
| `run<k>/<subfolders>` | the folders the input writes into |

## Limits

| cannot do | use instead |
|---|---|
| an input with `jump`, `label`, `next`, `include`, `if` or `loop` | continue it by hand |
| a dump frame after `create_atoms`, `delete_atoms`, `change_box` or `replicate`: the frame cannot carry it | `--restart` |
| a binary or multi-file dump (`*`, `%` in its name) | `--restart` |
| regions and groups defined from positions are evaluated at the start point, not at the start of the run | — |
| fix langevin and other random forces do not repeat the stopped run's steps exactly | — |
| why the run stopped | lammps-diagnose |
