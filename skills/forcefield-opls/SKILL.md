---
name: forcefield-opls
description: OPLS-AA force field for one organic molecule or one polymer chain, delivered as a LAMMPS data file (final.lmp) with CM1A-LBCC charges. Any size, any 3D structure format structure-convert reads; builds the N-mer itself from user-given HEAD/TAIL and chain length. Water is `opls.sh water <outdir>`. Use when the user says OPLS, OPLS-AA, LigParGen, parameterize this molecule or polymer, force field for my molecule, or asks for a LAMMPS data file of a molecule. Not for a polymer structure without a force field (use polymer-builder) or DFT charges (use dft-charges-v2).
---

# forcefield-opls

Turns one molecule, or one polymer chain it builds from a monomer, into an OPLS-AA LAMMPS data file `final.lmp` with CM1A-LBCC charges, through LigParGen jobs.

## Inputs

| input | from | default |
|---|---|---|
| `<input>`: one molecule, or the monomer of a polymer, as a 3D structure with its hydrogens: `.mol2` with SYBYL atom types, or another format structure-convert reads | file | — |
| `<outdir>`: a new folder inside the input's folder, on shared storage | default | `<input_folder>/<input_name>_opls/`: `pentamer/pentamer.mol2` → `pentamer/pentamer_opls/` |
| HEAD and TAIL of a polymer: two 1-based atom ids of the monomer | user | — |
| chain length of a polymer | user | — |
| improper option: `cvff`, or `harmonic-converted` or `harmonic-optimized` when the user names it | default | `cvff` |
| charge model | config | `ligpargen.charge_model`, else CM1A-LBCC |
| scheduler and submission mode | config | `runner.mode`, `runner.slurm.default_partition`, `runner.slurm.account`, `runner.slurm.qos`, `runner.slurm.submitter` |
| LigParGen, BOSS and VMD | config | `ligpargen.*`, `binaries.vmd` |
| package root and effective config | run | `$MOLAGENT_PKG_ROOT`, `$MOLAGENT_EFFECTIVE_CONFIG`, set by pi |

## Steps

1. Water: copy the ready model and its LAMMPS settings, and stop. `references/water.md` describes the two models and the settings they need.

   ```bash
   S=$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh; bash $S water <outdir>
   ```

2. An input that is not `.mol2`: convert it with structure-convert and check that LigParGen reads it as the input molecule, in a short job. It prints `STATE=PREPARING` and `JOB=<job_id>`.

   ```bash
   S=$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh; bash $S prep <input> <outdir>
   ```

   Wait for the job, at most 20 minutes, then check that `status` prints `STATE=PREPARED`.

   ```bash
   S=$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh; for _ in $(seq 40); do squeue -h -j <job_id> | grep -q . || break; sleep 30; done; bash $S status <outdir>
   ```

3. Plan. It runs here in seconds (a long chain longer: 94 s for the 1152-atom PTB7-Th 10-mer on a compute node), decides the route and every value, and submits nothing. Pass the original input, also after `prep`. The impropers are `cvff`; add `--improper-style harmonic-converted` or `--improper-style harmonic-optimized` when the user names that option (Options; `references/impropers.md`). A polymer adds `--head <head> --tail <tail> --n-monomers <n>`; ask for HEAD and TAIL as: "Give HEAD and TAIL as two 1-based atom ids of this monomer: the terminal H at each polymerization site, or the atom it is bonded to.", and for the chain length as: "How many repeat units should the chain have?", and wait for the answers.

   ```bash
   S=$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh; bash $S plan <input> <outdir>
   ```

4. Show the printed plan block to the user verbatim, then submit. It prints `STATE=SUBMITTED` and `JOB=<job_id>`.

   ```bash
   S=$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh; bash $S run <outdir>
   ```

5. Wait for the job, at most 60 minutes, then read the state.

   ```bash
   S=$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh; for _ in $(seq 120); do squeue -h -j <job_id> | grep -q . || break; sleep 30; done; bash $S status <outdir>
   ```

6. `STATE=NEEDS_DECISION`: ask the printed `NEED:` (spread a charge leftover of at most 0.5 e evenly) with ask_user_question, options yes and no. On yes:

   ```bash
   S=$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh; bash $S neutralize <outdir>
   ```

7. `STATE=DONE`: report from `<outdir>/details/REPORT.md` the route, the improper option, the net formal charge (the user confirms it is the intended protonation state), the verification table, its `NOTE:` lines and the path of `final.lmp`.

The plan prints its route and the reason: WHOLE, STANDIN, FRAGMENTED, REUSE, or DEFERRED for a built chain that the job relaxes first. `references/routes.md` describes each route and every check of `final.lmp`.

## Results

| printed | next action |
|---|---|
| `plan`: `STATE=PLANNED` and `NEED: nothing`, exit 0 | step 4 |
| `plan`: `STATE=NEEDS_INPUT` and `NEED:` lines, exit 10 | ask each NEED with ask_user_question, options as listed; run `plan` again with the answers as options |
| exit 2 and an `ERROR:` line or the usage text, from any command | fix the path or the command as it says, or ask the user for a readable input |
| `ERROR: the improper style 'harmonic' names two options` (exit 2; from the job: `STATE=FAILED`) | ask the user "harmonic is now two options: harmonic-converted, LigParGen's impropers converted to improper_style harmonic, or harmonic-optimized, the custom optimized parametrization (unpublished; reference to follow). Which one?" and wait; plan again with it |
| `NOTE: harmonic-optimized puts K = 86.6 or 136.4 on every improper: <n> of <m> have K = 0 in LigParGen's output` | report the NOTE lines: those centres are held flat |
| exit 3 | report the message and the log it names |
| exit 4 | report the missing molagent.json key; the user sets it, then runs `/molagent:doctor` |
| exit 5 | report the missing sibling skill |
| `prep` or `run` exit 6 | the submitter returned no job id: check `squeue -u $USER` before running the command again |
| `run` exit 11 | the input changed or is gone since the plan: run `plan` again |
| exit 12 | no such folder, or no plan in it: run `plan` |
| `run` exit 13 | the plan waits on a NEED: ask it, run `plan` again |
| `neutralize` exit 13 | the run is not waiting on a charge decision: run `status` |
| `STATE=DRY_RUN` | nothing was submitted, `runner.mode` is dry-run: report it |
| `RUN_MODE=local` (`prep`, `run`) | the job ran here, in the foreground, and printed its log: run `status` |
| `prep`: `STATE=PREPARING` | the wait of step 2 |
| `run`: `STATE=SUBMITTED` | step 5 |
| `status` after the wait of step 2 or 5: `STATE=PREPARING`, `STATE=SUBMITTED` or `STATE=RUNNING` | the job is still queued or running: tell the user its job id and that `opls.sh status <outdir>` reads the result once it has ended; submit nothing again |
| `STATE=PREPARED` | step 3 |
| `STATE=NO_PLAN` | step 2 or 3 |
| `STATE=NO_SUCH_DIR` | check the path |
| `STATE=NEEDS_DECISION`, `VERDICT: NEEDS_DECISION` | step 6 |
| `STATE=DONE`, `VERDICT: PASS` (`neutralize` exit 0) | step 7; for water, report the two files |
| `STATE=FAILED`, `VERDICT: FAIL` (`neutralize` exit 1) | report the failed check and the log named in `details/REPORT.md`, or `logs/prep.log` after `prep`; the outputs are quarantined |
| `STATE=VANISHED` | report the log named by `NEXT=`; submit nothing again |

## Options

| option | default | meaning |
|---|---|---|
| `--improper-style cvff`, `harmonic-converted` or `harmonic-optimized` | `cvff` | `cvff`: LigParGen's impropers, its four atoms of each in its order, its K, d, n, `improper_style cvff`; `harmonic-converted`: the same atoms and order converted to `improper_style harmonic`, K = K_cvff n²/2 (2 K_cvff), χ0 = 180° with the centre on the hinge (position 2 or 3), else 0; `harmonic-optimized`: custom optimized parametrization (unpublished; reference to follow), VMD's impropers with the centre exchanged with position 1, K = 136.4 with an O among the four atoms, else 86.6, χ0 = 0, `improper_style harmonic` |
| `--head <id> --tail <id> --n-monomers <n>` | — | polymer mode: build the n-mer and parameterize it in the same run |
| `--regio ht\|alt\|random` `--tacticity iso\|syn\|atac` `--junction-dihedral D` `--seed S` | ht, iso, 180, 42 | polymer geometry, passed to polymer-builder: orientation of the units, tacticity at backbone stereocentres, torsion at each junction, seed of a random regio or tacticity |
| `--name` `--resname` | input basename; its first 3 letters | file names; 3-character residue code |
| `--charge-model CM1A\|CM1A-LBCC` | `ligpargen.charge_model`, else CM1A-LBCC | LigParGen charge model |
| `--opt 0\|1\|2\|3` | 0 | BOSS optimization level; 0 = single point at the input geometry |
| `--confirm-perceived` | off | the user confirmed bond orders perceived from a pdb or xyz |
| `--fresh-bundle` | off | parameterize again instead of reusing a stored polymer force field |
| `--accept-contacts` | off | keep a built chain with overlapping atoms instead of relaxing it |
| `--force-fragment` | off | skip the whole-molecule route; no stand-ins |
| `--max-fragment-atoms <n>` | off | fragment size cap; no stand-ins |
| `--bridge-radius <n>` | off | pin the bridge radius, to reproduce a run; otherwise the largest of 8 to 3 that passes; no stand-ins |
| `--allow-ring-cuts` | off | use the design that cuts the ring bonds the plan's NEED named, after the user's yes |
| `--model tip4p\|tip4p-2005` of `water`, `--water-model` of `plan` | `tip4p` | water model |

## Outputs

| file | content |
|---|---|
| `<outdir>/final.lmp` | the force field, LAMMPS `atom_style full`, with coefficients for `pair_style lj/cut/coul/long`, `bond_style harmonic`, `angle_style harmonic`, `dihedral_style nharmonic` and the `improper_style` of the option (`Improper Coeffs  # <style>`); the comment line after its title names the option |
| `<outdir>/settings.lammps` | the `improper_style` line of the option; lammps-run reads it beside `final.lmp` |
| `<outdir>/details/final.mol2` | the same atoms with chem-env atom names and the charges |
| `<outdir>/details/final.FF.txt` | every coefficient with its chem-env type name |
| `<outdir>/details/REPORT.md` | input, route, net formal charge, verification table, files, logs |
| `<outdir>/details/input/`, `<outdir>/details/logs/` | the structure as parameterized; every log |
| `<outdir>/details/ligpargen/` | WHOLE route: LigParGen's own output in its ten formats |
| `<outdir>/.job/` | `plan.json`, `PLAN.txt`, `STATE`, the job script and its log |
| `<input_folder>/<monomer_name>.oplsff/` | a polymer's basis force field, reused for any chain of 2 or more units of regio ht with the same HEAD, TAIL and styles |
| `<outdir>/tip4p.data` or `<outdir>/tip4p-2005.data`, `<outdir>/settings.lammps` | water, copied from `data/water/` |

## Limits

| cannot do | use instead |
|---|---|
| more than one molecule in one run | one run per molecule; solvent-pack and merge-data combine them |
| DFT (CM5) charges | dft-charges-v2 |
| a polymer structure without a force field | polymer-builder |
| torsion parameters fitted to DFT scans | dihedral-fit-pipeline |
| an `<outdir>` on node-local storage or with a space in its path | a folder on shared storage |
| a molecule of at most 170 atoms whose whole LigParGen run produces nothing: the run ends `STATE=FAILED` | `plan` again with `--force-fragment --max-fragment-atoms <n>`, `<n>` below its atom count |
| a `.mol2` whose atom types are not SYBYL types (such as LigParGen's `CHL2_C11`): `plan` exits 3 | a pdb, xyz or sdf of the molecule, through `prep` (step 2) |
| the same improper order from a pdb or xyz as from the molecule's `.mol2`: harmonic-optimized takes VMD's order, which follows the input file (5 of the 36 of the pm6 examples); cvff and harmonic-converted take LigParGen's, the same for both (36 of 36) | the molecule as `.mol2` |
| harmonic-converted equal to cvff away from the flat geometry: E_harmonic/E_cvff = (δ/sin δ)², 1 % at δ = 9.9° out of plane, 10 % at 30.5°, other potentials beyond 90° | cvff |
| harmonic-optimized as LigParGen's impropers: a custom optimized parametrization (unpublished; reference to follow), 2 to 9 times LigParGen's energy per improper (pm6), and it holds flat the centres LigParGen gives K = 0 (the `NOTE:` lines) | cvff or harmonic-converted |
