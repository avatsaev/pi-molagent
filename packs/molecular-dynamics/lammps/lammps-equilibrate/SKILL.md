---
name: lammps-equilibrate
description: Bring a packed LAMMPS box (polymer melt, amorphous solid, liquid) to its density in one job - minimise, then the 21-step compression and decompression (7 cycles, up to 50000 atm) or annealing from a high temperature, then an NPT hold - with a restart file after each stage, a table of the stages, and equilibration-check on the hold. Use when the user says equilibrate my polymer box, 21-step, compress and decompress, anneal the box, get the right density, or the box is at low packing density.
metadata:
  requires: lammps
---

# lammps-equilibrate

Plans and runs a multi-stage equilibration of one packed box through lammps-run, and reports whether its final NPT hold settled.

## Inputs

| input | from | default |
|---|---|---|
| `<data>`: a LAMMPS data file of atom_style full with its force field, a packed box | user | — |
| `<outdir>`: a new folder on storage the compute nodes see | default | `<folder of the data file>/equilibrate` |
| `<protocol>`: `21step` or `anneal` | user | `21step` |
| `<temperature>`, `<pressure>`: the target temperature (K) and pressure (atm) | user | 300, 1 |

## Steps

1. Show the stages to the user:

   ```bash
   python3 $MOLAGENT_SKILLS/lammps-equilibrate/scripts/protocol.py <protocol> --temperature <temperature> --pressure <pressure>
   ```

2. Plan it through lammps-run, and go on with lammps-run's steps 2 to 4 (show the plan, submit, read the status):

   ```bash
   bash $MOLAGENT_SKILLS/lammps-run/scripts/lammps.sh plan <data> <outdir> --mode equilibrate --protocol <protocol> --temperature <temperature> --pressure <pressure>
   ```

3. `STATE=DONE`: report `FINAL`, `EQUILIBRATION` and the Runs and Equilibration sections of `<outdir>/results/REPORT.md`.
4. `EQUILIBRATION=FAIL` or `DOUBT`: the hold has not settled; with the user's yes, run the `lammps.sh plan` line that `NEXT` gives, with `--steps` the hold's steps or more.
5. `STATE=FAILED` or the job stopped: lammps-diagnose on `<outdir>/results/log.lammps`; lammps-restart continues it from the newest of `results/stage_a.restart` and `results/stage_b.restart`.

## Results

| printed | next action |
|---|---|
| `STAGE <k> <name> <NVT\|NPT> <T0> -> <T1> K <pressure> <steps> steps dt <fs>` and `TOTAL <n> stages, <steps> steps, <ns> ns` (exit 0) | step 2 |
| `protocol <name>: <n> stages, …` in lammps-run's plan | step 2 |
| `EQUILIBRATION=PASS` with `STATE=DONE` | step 3 |
| `EQUILIBRATION=FAIL` or `EQUILIBRATION=DOUBT` with `STATE=DONE` | step 3, then step 4 |
| lammps-run's other lines | lammps-run's Results |

## Options

| option | default | meaning |
|---|---|---|
| `--protocol 21step\|anneal` | `21step` | the stages |
| `--tmax <K>` | 600 (21step), 700 (anneal) | the hot temperature |
| `--pmax <atm>` | 50000 | 21step: the highest pressure; the NPT stages run at 0.02, 0.60, 1.00, 0.50, 0.10, 0.01 of it, then at `<pressure>` |
| `--hold <steps>` | 800000 | the final NPT hold |
| `--anneal-steps <steps>` | 5000000 | anneal: the cooling from `--tmax` to `<temperature>`, in 100000-step NPT segments |
| `--timestep <fs>` | 1.0 | every stage; anneal's first stage uses a fifth of it |
| lammps-run's options | — | `--cpus`, `--settings`, `--dump`, `--dump-every`, `--seed`, `--net-charge`, `--uncharged` |

## Outputs

| file | content |
|---|---|
| `<outdir>/results/equilibrate.data`, `equilibrate.restart` | the box after the hold |
| `<outdir>/results/stage_a.restart`, `stage_b.restart` | by turns after each stage: the newest two stages |
| `<outdir>/results/equilibration.txt` | equilibration-check on the hold |
| `<outdir>/results/REPORT.md` | lammps-run's report, with a row per stage: steps, temperature and density at its start and end |
| lammps-run's other files | lammps-run's Outputs |

## Limits

| cannot do | use instead |
|---|---|
| pack the box | solvent-pack, polymer-builder |
| judge a stage other than the hold: the hot and compressed stages do not settle by design | the stage rows of REPORT.md |
| other stage tables, SHAKE as RadonPy runs it | lammps-run's `--settings` for constraints; the user's own input |
