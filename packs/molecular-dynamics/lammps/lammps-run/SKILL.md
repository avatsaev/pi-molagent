---
name: lammps-run
description: Run LAMMPS on one structure — minimise its geometry (relax), or equilibrate it at fixed volume (NVT) or pressure (NPT) — from a .mol2 (relax only, with a generic field) or a LAMMPS data file with its own force field; writes the deck and job script, submits it and checks the result. Use when the user says relax this, minimise, clean up the geometry, atoms are overlapping, run NVT, run NPT, equilibrate, run MD, or when a built polymer has atoms too close to parameterize. Not for a force field (use forcefield-opls), building a polymer (use polymer-builder) or packing a box (use solvent-pack).
metadata:
  requires: lammps
---

# lammps-run

Writes the LAMMPS deck `in.lammps` and the job script `job.sh` of one relax, NVT or NPT run of one structure, runs the job, and checks its result in `<outdir>/results/`.

## Inputs

| input | from | default |
|---|---|---|
| `<structure>`: a `.mol2` (relax only), or a LAMMPS data file `.data`, `.lmp` or `.lmps` of atom_style full, whose coefficients fit the styles below | user | — |
| `<mode>`: `relax` minimises the geometry; `nvt` equilibrates at fixed volume and temperature; `npt` at fixed pressure, for a packed box; `equilibrate` runs a multi-stage equilibration of a packed box (lammps-equilibrate) | user | — |
| `<outdir>`: a new folder on storage the compute nodes see, its path without spaces; when the default path holds a space, ask the user for an output folder without one and give it as `<outdir>` | default | `<folder of the structure>/<mode>` |
| styles of a data file | config | `lammps_defaults`: `pair_style`, `bond_style`, `angle_style`, `dihedral_style`, `improper_style`, `pair_modify`, `kspace_style`, `special_bonds`; a key left out is `lj/cut/coul/long 12.0`, `harmonic`, `harmonic`, `nharmonic`, the improper style the data file gives (below), `mix geometric tail yes`, `pppm 1.0e-4`, `lj/coul 0.0 0.0 0.5` |
| a system's own styles and fix lines | file | the settings file of `--settings` (Options) |
| the improper_style of a data file: named after `Improper Coeffs` (`Improper Coeffs  # cvff`, as forcefield-opls, merge-data and LAMMPS `write_data` write it), else by its improper coefficient lines, 3 values cvff, 2 harmonic; after the settings file, before `lammps_defaults`; a hybrid improper style comes from the settings file | file | — |
| scheduler | config | `runner.mode` (`slurm` when unset; `local` runs the job here, in the foreground; `dry-run` submits nothing), `runner.slurm.default_partition`, `runner.slurm.account`, `runner.slurm.qos`, `runner.slurm.submitter` (`sbatch` when unset), `cluster.scheduler` |
| LAMMPS, found in the job | config | `binaries.lammps` after `binaries.lammps_module` is loaded, else `binaries.lammps_fallback`; `mpirun -np <tasks>` with more than one task |
| package root and config | run | `$MOLAGENT_PKG_ROOT`, `$MOLAGENT_EFFECTIVE_CONFIG`, set by pi |

## Steps

1. Plan the one mode the user named. The scripts choose every value and write every file: run them as written, and add an option of Options only when the user asked for it. A settings file is used as it is (`references/settings.md`). A data file first goes through the charge check (`lib/check_charges.py`): every molecule and the whole system add up to a whole number, the system to `--net-charge`, H is positive, O and F are negative. A `.mol2` gets the generic field (`references/generic_field.md`): harmonic bonds at the summed covalent radii of their bond order, harmonic angles from the hybridisation, element Lennard-Jones, no charges, no dihedrals; the deck ramps a soft potential first, then minimises with that field.

   ```bash
   bash $MOLAGENT_SKILLS/lammps-run/scripts/lammps.sh plan <structure> <outdir> --mode <mode>
   ```

2. Show the printed plan, from `PLAN` to `lammps.sh run`, to the user word for word, with its `ALERT` lines; then go to step 3 at once.
3. Submit the plan. Give the user the job id and end the turn; the session reports when the job has ended.

   ```bash
   bash $MOLAGENT_SKILLS/lammps-run/scripts/lammps.sh run <outdir>
   ```

4. Read the state of the run, and act on its `NEXT=` line.

   ```bash
   bash $MOLAGENT_SKILLS/lammps-run/scripts/lammps.sh status <outdir>
   ```

5. Report only what lammps-run printed: the `STATE`, the `FINAL` file and the verification lines of `results/REPORT.md`, word for word; then stop. A second mode runs only when the user asks for it, as a new run from step 1 on the `FINAL` file.

## Results

| printed | next action |
|---|---|
| `ERROR: lammps-run is not ready; nothing was submitted.` and a line per program with its config key (exit 4) | stop; tell the user the program and its key, and ask for its path or module |
| `CHARGE CHECK …`, `ok`/`warn` lines and `VERDICT=PASS` (step 1) | the charges are usable; the plan follows |
| `STATE=PLANNED`, `PLAN_JSON=…` and the plan (exit 0) | step 2 |
| `ALERT` lines in the plan | show them with the plan; go on |
| `ALERT timestep <t> fs without SHAKE` | show it; SHAKE is never added by default, the user adds a `fix shake` line to the settings file or plans again with `--timestep 1` |
| `STATE=NEEDS_INPUT` and the `NEED:` lines after it (exit 10), also after `VERDICT=NEED` | ask the user those lines with exactly the choices they list and wait; run step 1 again with the flag the answer names (`--mode`, `--net-charge`, `--min-h-charge`, `--uncharged`), or stop. For `--uncharged`, first ask the user for a settings file with `kspace_style none` and a pair style without long-range coulomb, such as `pair_style lj/cut 12.0` |
| `VERDICT=FAIL` and `STOP: the input's charges failed the check above` (exit 3) | report the `FAIL` lines word for word and stop; the user fixes the charges |
| exit 2 (step 1): `ERROR: no such file`, `no such settings file`, `unsupported input`, `the data file cannot be read`, `cannot read --dump-every`, or a usage line | correct the path, the file or the option; step 1 |
| exit 2 (step 1): `the output directory has a space in its path`, or `exists and is another file` | ask the user for an `<outdir>` without a space, or for another one; step 1 |
| exit 4: `MOLAGENT_PKG_ROOT` or `MOLAGENT_EFFECTIVE_CONFIG is not set`, the config does not exist, cannot be read or is not valid JSON, `runner.slurm.default_partition is not set`, `cluster.scheduler = "none"` with `runner.mode` `slurm`, `could not stage the config` | run it inside pi; the user corrects molagent.json and runs `/molagent:doctor` |
| `STATE=SUBMITTED` and `JOB=<id>` (exit 0, step 3) | give the user the job id and end the turn; step 4 once the job has ended |
| `STATE=DRY_RUN`, `SUBMIT_CMD would be: …` and the job script | show the script; nothing was submitted |
| `RUN_MODE=local`, then the job's output to `=== lammps-run end: … STATE=<state> ===` (exit 0) | step 4 |
| exit 12: `ERROR: no such directory`, `no plan.json`, `… is not valid JSON` | step 1 |
| exit 13: `ERROR: this plan is incomplete` | ask the `NEED` question of `.job/STATE.detail`; step 1 |
| exit 11: `the planned input file is gone`, `the input file changed after this plan was made`, `records no input hash`, `could not hash the input file` | step 1 on the current file |
| exit 2 (step 3): `the output directory has a space in its path`, `is on node-local storage`, `cannot create` | ask the user for an `<outdir>` on shared storage without a space; step 1 |
| exit 6: `ERROR: could not read a job id from the submitter's reply.` | show the reply to the user; run `squeue -u $USER` before step 3 again |
| exit 5: `ERROR: cannot resolve this script's own directory.` | report it to the user |
| `STATE=SUBMITTED` or `STATE=RUNNING` (step 4) | the job is queued or running; step 4 again after it ends |
| `STATE=DONE`, `FINAL=<file>`, `NEXT=report …REPORT.md` | step 5 |
| `EQUILIBRATION=PASS`, `FAIL` or `DOUBT` (nvt, npt, equilibrate) | report it with step 5: equilibration-check on the last run, `results/equilibration.txt`; a FAIL or DOUBT `NEXT` names the `plan` line that extends the run, run only with the user's yes |
| `STATE=FAILED` and `NEXT=read …` | read the file it names: `VERDICT: FAIL`, its `FAIL` lines and the result renamed `*.QUARANTINE`; or the `FAILED:` line of `results/job.log`, with the `ERROR` of `results/lammps.log`; report them and stop |
| `ERROR: Must use kspace_modify gewald for uncharged system` in `results/lammps.log` | the `--uncharged` run lacks the settings file of the `NEEDS_INPUT` row: ask the user for it |
| `STATE=VANISHED` | the job left the queue without a final state (walltime, memory, node, cancelled): read what `NEXT` names, the job log and `sacct -j <id>`, or `sacct` alone when the job wrote no log; tell the user; step 3 again only when the user says so |
| `STATE=PLANNED`, `STATE=NEEDS_INPUT`, `STATE=DRY_RUN` (step 4) | step 2, step 1, or nothing was submitted |
| `STATE=NO_PLAN` or `STATE=NO_SUCH_DIR` | step 1, or check the path |
| `VERDICT: PASS` in `results/verify.log` | every check passed: result written, atom count, no LAMMPS errors, energy finite (the last `PotEng`, or `E_pair` of a minimisation; every number of the last thermo line finite and below 1e12), coordinates finite, atoms inside the box (the tilted cell of a triclinic box), and for a `.mol2` the overlaps cleared |

## Options

Options of `plan`:

| option | default | meaning |
|---|---|---|
| `--mode relax\|nvt\|npt` | — | the run; without it `plan` asks |
| `--cpus <n>` | atoms / 200, at least 1, at most 16 | MPI tasks the job asks for; the job uses the tasks the scheduler gives |
| `--steps <n>` | 20000 (relax), 100000 (nvt, npt) | relax: the minimiser's iterations (force evaluations 10 times as many); nvt, npt: MD steps |
| `--temperature <k>` | 300.0 | K; nvt, npt, and the soft push-off of a `.mol2` relax |
| `--pressure <atm>` | 1.0 | npt |
| `--timestep <fs>` | 1.0 | nvt, npt |
| `--seed <n>` | 48291 | velocities and the push-off thermostat |
| `--settings <file>` | `settings.lammps` beside `<structure>` | the system's own styles and fix lines (`references/settings.md`) |
| `--protocol 21step\|anneal` | 21step | equilibrate: the stages (lammps-equilibrate) |
| `--tmax <K>` | 600 (21step), 700 (anneal) | equilibrate: the hot temperature |
| `--pmax <atm>` | 50000 | equilibrate, 21step: the highest pressure |
| `--hold <steps>` | 800000 | equilibrate: the final NPT hold |
| `--anneal-steps <steps>` | 5000000 | equilibrate, anneal: the cooling, in 100000-step NPT segments |
| `--dump` | off | nvt, npt: write `results/traj.lammpstrj`, 100 frames over the run |
| `--dump-every <interval>` | — | `5ps`, `500fs` or a step count; sets `--dump` |
| `--net-charge <q>` | 0 | the whole-number charge of the system, after the user confirmed it |
| `--min-h-charge <x>` | — | the lowest H charge the user confirmed as intended, as the NEED question names it |
| `--uncharged` | off | a model without charges, after the user confirmed it: skips the charge check (`references/settings.md`) |

## Outputs

| file | content |
|---|---|
| `<outdir>/in.lammps` | the deck |
| `<outdir>/<file>`: the data file under its own name and extension, each space as `_`; for a `.mol2`, `generic.data` and `generic.json` | the structure the deck reads |
| `<outdir>/job.sh` | the job script: 1 node, `--cpus` tasks, 8 GB, 1 h (relax), 24 h (nvt, npt) or 48 h (equilibrate) |
| `<outdir>/results/relaxed.data`, `nvt.data`, `npt.data` or `equilibrate.data` | the result; with the coefficients of a data file, without those of the generic field |
| `<outdir>/results/nvt.restart`, `npt.restart` or `equilibrate.restart` | the restart file of the result, for lammps-restart |
| `<outdir>/results/equilibration.txt` | nvt, npt, equilibrate: equilibration-check on the last run |
| `<outdir>/results/relaxed.mol2` | a `.mol2` relax: the input `.mol2` with the relaxed coordinates |
| `<outdir>/results/traj.lammpstrj` | with `--dump` or `--dump-every`: id, type, x, y, z and image flags |
| `<outdir>/results/initial_<file>` | the structure the run started from |
| `<outdir>/results/log.lammps`, `lammps.log`, `job.log`, `verify.log`, `REPORT.md` | LAMMPS log and screen output, the job's output, the checks, the report: its runs read by lammps-thermo, and the equilibration verdict |
| `<outdir>/.job/` | `plan.json`, `PLAN.txt`, `STATE`, `STATE.detail`, `jobid`, the staged `config.json`, `job_<id>.log` and `.err` |

## Limits

| cannot do | use instead |
|---|---|
| a force field, or nvt and npt of a `.mol2` | relax the `.mol2`, then forcefield-opls, then nvt or npt on its data file |
| the cutoff `ALERT` of a triclinic box from the distance between opposite faces: it compares the cutoff with half of xhi−xlo, yhi−ylo and zhi−zlo | the user checks those distances |
| several structures in one run, replicas | one run per structure |
| production runs | the user's project scripts |
| coefficients of other styles than those in force | a settings file with their styles |
| other job resources | none; ask the user |
