---
name: gaussian-irc
description: Write a Gaussian IRC (intrinsic reaction coordinate) input from a transition state's frequency log - after checking it has exactly one imaginary frequency; IRC=RCFC with Geom=AllCheck and Guess=Read from its checkpoint, or IRC=CalcFC from its geometry without one; both directions or one, points and step size. Use when the user says IRC, intrinsic reaction coordinate, follow the reaction path, which minima does this transition state connect, or check my TS with an IRC.
---

# gaussian-irc

Writes `<new>.com`, the IRC of one transition state; it starts no job.

## Inputs

| input | from | default |
|---|---|---|
| `<ts_log>`: the transition state's Opt=TS Freq or Freq log | file | — |
| `<ts_chk>`: its checkpoint | file | the log's `%chk`, beside the log |
| `<ts_com>`: its input, for a Gen/GenECP basis or an SCRF Read block | file | — |
| the direction: both, forward, reverse | user | both |
| `<points>` in each direction, `<step>` in 0.01 Bohr | user | Gaussian's: 10 and 10 |
| `<cores>`, `<gb>`: `%nprocshared` and `%mem` | user | the log's |

## Steps

1. Preview:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-irc/scripts/irc.py <ts_log>
   ```

   Add `--chk <ts_chk>` when the checkpoint is not beside the log, `--com <ts_com>` when an `ERROR:` asks for it, and `--direction`, `--maxpoints <points>`, `--stepsize <step>` when the user named them.
2. Report `TS_CHECK`, `MODE=`, the `GEOMETRY` line and the `ROUTE` line; ask "Write this IRC input? Reply yes, or give other cores (%nprocshared) and memory for Gaussian (%mem, below what the batch job asks for) as `<cores> <GB>`." and wait.
3. Write, with the cores and memory the user named:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-irc/scripts/irc.py <ts_log> --nprocshared <cores> --mem-gb <gb> --write
   ```

   Check `WROTE <path>` and `STATE=WRITTEN`.
4. Report the path, the route and that no job ran. `MODE=rcfc`: the checkpoint must sit beside the input where Gaussian runs. After the job: gaussian-diagnose on its log reports how it ended.

## Results

| printed | next action |
|---|---|
| `STATE=PREVIEW` (exit 0) | step 2 |
| `STATE=WRITTEN` (exit 0) | step 4 |
| `MODE=rcfc` | the IRC reads force constants, geometry and guess from `<ts_chk>` |
| `MODE=calcfc` | no checkpoint: the IRC computes force constants at the first point, from the log's last geometry |
| `STATE=NOT_A_TS`, `CAUSE=` and `NEXT=` (exit 3) | the log is no checked transition state: tell the user `TS_CHECK`, then the skill NEXT names |
| `ERROR: … give --com <ts input>` (exit 1) | ask the user for the transition state's input; step 1 with `--com` |
| `ERROR: <path> exists: give --output <new.com>` (exit 1) | ask for a new name; step 3 with `--output` |
| `ERROR: %mem/%nprocshared: give …` (exit 1) | step 2, the question |
| `ERROR: no file <ts_log>` (exit 2) | ask for the log's path |
| any other `ERROR: <text>` (exit 1) | tell the user the text |

## Options

| option | default | meaning |
|---|---|---|
| `--chk <ts_chk>` | the log's `%chk` beside the log | the checkpoint to read |
| `--com <ts_com>` | — | the input's basis and SCRF Read blocks |
| `--direction <d>` | `both` | the path's directions: `both`, `forward`, `reverse` |
| `--maxpoints <n>`, `--stepsize <n>` | Gaussian's (10, 10) | points per direction; step in 0.01 Bohr |
| `--nprocshared`, `--mem-gb` | the log's | resources |
| `--output <new.com>` | `<log stem>_irc.com` | the file |
| `--write` | a preview | write the file |

## Outputs

| file | content |
|---|---|
| `<new>.com` | `rcfc`: `%OldChk=<ts_chk>`, `%chk=<new>.chk`, the log's level of theory (Gen/GenECP as ChkBasis) with `IRC=(RCFC,…) Geom=AllCheck Guess=Read`; `calcfc`: `IRC=(CalcFC,…)`, title, charge and multiplicity, the log's geometry |

## Limits

| cannot do | use instead |
|---|---|
| find a transition state | none: the user's guess, with gaussian-input-builder's `ts` job |
| check that the path's ends are the expected minima | optimize each end with gaussian-input-builder, compare with gaussian-parse-output |
| restart an IRC that stopped | Gaussian's `IRC=Restart`, by hand (the gaussian pack's README, An input by hand) |
