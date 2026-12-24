---
name: gaussian-diagnose
description: Judge why one Gaussian job failed, or whether its normal ending gives what it was for, and name the next step - from its log; SCF not converged, coordinate failure (Tors failed, FormBX), step limit, charge and multiplicity, basis, route, memory, disk, killed or cut off; optimization converged, 0 imaginary frequencies for a minimum, 1 for a transition state, spin contamination, bonds changed; the skill of the next step. Use when the user says my Gaussian job failed, error termination, why did it crash, did it converge, is this a minimum, is this a transition state, check my log, or what now.
---

# gaussian-diagnose

Prints the verdict on one Gaussian log (PASS, FAIL or DOUBT), its cause and the next step; it changes no file.

## Inputs

| input | from | default |
|---|---|---|
| `<log>`: a Gaussian `.log` or `.out` | file | — |
| what the job was for: `minimum`, `saddle` (a transition state), `opt`, `sp` | user | from the route (`references/checks.md`) |

## Steps

1. Run:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-diagnose/scripts/diagnose.py <log>
   ```

   The user said what the job was for, and it differs from the printed `EXPECT`: run again with `--expect <kind>`.
2. Report the `CHECK` lines, the `DETAIL` lines, `CAUSE=` and `VERDICT=`, then the step `NEXT=` names. A NEXT that asks the user (charge and multiplicity, a new transition-state guess) asks and waits.
3. The user wants the next step done: run the skill NEXT names, with this log as its input.

## Results

| printed | next action |
|---|---|
| `VERDICT=PASS` (exit 0) | report; the values: gaussian-parse-output |
| `VERDICT=FAIL` (exit 1) | step 2; the causes and their next steps: `references/checks.md` |
| `VERDICT=DOUBT` (exit 3) | step 2: the job ended normally, but a check doubts its result |
| `NOTE the path of a scan or an IRC is not judged` | report that only the ending was judged |
| `JOBS <n> (Link1)` | the log holds n jobs, judged together; `ROUTE` is the last job's |
| `ERROR: no file <log>`, `ERROR: cannot read <log>` (exit 2) | ask the user for the log's path |

## Options

| option | default | meaning |
|---|---|---|
| `--expect <kind>` | `auto` | what the job was for: `auto` (from the route), `minimum`, `saddle`, `opt`, `sp` |

## Outputs

None.

## Limits

| cannot do | use instead |
|---|---|
| write the restart input | gaussian-restart |
| repair imaginary frequencies | gaussian-fix-imag |
| judge the path of a scan or an IRC | gaussian-scan-analysis for a scan |
| read energies, geometries, charges | gaussian-parse-output |
