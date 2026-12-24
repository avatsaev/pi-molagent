---
name: dft-charges-v2
description: Hirshfeld-CM5 atomic charges from a Gaussian optimisation, written into a molecule's mol2 and force field - default M06-2X/6-31G(d), gas phase; the force field is forcefield-opls's final.lmp and final.mol2; for a polymer repeat unit, interior, head and tail charge sets in a sidecar that charges a chain of any length. Use when the user says DFT charges, CM5 charges, Hirshfeld charges, M06-2X charges, charges for my monomer, charges for a polymer, replace the LigParGen charges, put DFT charges into the force field, or mol2 with charges. Not for the force field itself (use forcefield-opls).
metadata:
  optional: gaussian
---

# dft-charges-v2

Writes Hirshfeld-CM5 charges from a Gaussian log into `<mol2>` and each `<target>`, or, for a monomer, into `<monomer>.charges.json` and `<monomer>.mol2`.

## Inputs

| input | from | default |
|---|---|---|
| `<structure>`: one neutral molecule or monomer | file | — |
| the mode: molecule, polymer, or a finished `<log>` to apply | user | molecule |
| `<head>`, `<tail>`: the HEAD and TAIL atom ids of a monomer | user | — |
| `<method>`, `<basis>`: the level of theory | user | `M062X`, `6-31G(d)` |
| `<workdir>`: the folder for the run | user | — |
| `<target>`: forcefield-opls's `final.lmp` and `details/final.mol2` of the same molecule | file | — |
| the jobs | config | `runner.mode`, `runner.slurm.submitter`, `runner.slurm.account`, `runner.slurm.default_partition`, `runner.slurm.qos`, `runner.slurm.request_walltime_h`, `cluster.preflight`, `cluster.module_load_cmd`, `cluster.scratch_dir`, `binaries.gaussian`, `binaries.gaussian_module`, `binaries.python` |

## Steps

1. Pick the mode: the user gave a finished Gaussian log → step 7; the user calls the structure a monomer or repeat unit, or wants charges for several chain lengths → polymer; otherwise molecule. Unclear: ask "Is this one finite molecule, or a polymer repeat unit whose charges must work at any chain length?" and wait.
2. A `<structure>` that is no `.mol2`: convert it, then use `<workdir>/prep/prepared/input.converted.mol2` as `<mol2>` once `bash $MOLAGENT_SKILLS/forcefield-opls/scripts/opls.sh status "<workdir>/prep"` prints `STATE=PREPARED`. A `.mol2` is `<mol2>`.

   ```bash
   bash $MOLAGENT_SKILLS/forcefield-opls/scripts/opls.sh prep "<structure>" "<workdir>/prep"
   ```
3. Polymer only. Ask for HEAD and TAIL as polymer-builder's `RULES.md` says (`$MOLAGENT_SKILLS/polymer-builder/RULES.md`) and wait; then size, build and relax the oligomer; report `N_UNITS`, `OLIGOMER_ATOMS` and `VERDICT`:

   ```bash
   python3 $MOLAGENT_SKILLS/dft-charges-v2/scripts/dft_charges.py pick "<mol2>" --head-id <head> --tail-id <tail>
   python3 $MOLAGENT_SKILLS/polymer-builder/scripts/build_polymer.py "<mol2>" --head <head> --tail <tail> --n-monomers <n_units> --regio ht --tacticity iso --output-prefix "<workdir>/gaussian/oligomer"
   bash $MOLAGENT_SKILLS/lammps-run/scripts/lammps.sh plan "<workdir>/gaussian/oligomer.mol2" "<workdir>/gaussian/relax" --mode relax
   bash $MOLAGENT_SKILLS/lammps-run/scripts/lammps.sh run "<workdir>/gaussian/relax"
   ```

   Wait until `bash $MOLAGENT_SKILLS/lammps-run/scripts/lammps.sh status "<workdir>/gaussian/relax"` prints `STATE=DONE`; `<oligomer>` is `<workdir>/gaussian/relax/results/relaxed.mol2`, the structure of step 4.
4. Report the atom count of the structure to compute and the level `<method>/<basis> Opt pop=Hirshfeld`, gas phase, charge 0, multiplicity 1; ask the user to keep it or name another method or basis, and wait. Then write the Gaussian input: a batch job (`build_com.slurm`, which runs the Gaussian input builder; `build_com.report` and `build_com.job.out` hold its result) that the command waits for:

   ```bash
   python3 $MOLAGENT_SKILLS/dft-charges-v2/scripts/dft_charges.py com "<structure_to_compute>" "<workdir>/gaussian" --title <title> --method <method> --basis <basis>
   ```
5. Submit the Gaussian job; wait until `squeue -h -j <jobid>` prints nothing. A job that runs for days with converged forces: `references/dft-charges.md`, stalled optimisation.

   ```bash
   python3 $MOLAGENT_SKILLS/dft-charges-v2/scripts/dft_charges.py job "<workdir>/gaussian/<title>.com"
   ```
6. Check the log: `LOG=OK`.

   ```bash
   python3 $MOLAGENT_SKILLS/dft-charges-v2/scripts/dft_charges.py check "<workdir>/gaussian/<title>.log"
   ```
7. Apply. Molecule, or a finished `<log>`: the charges go into `<mol2>`, and with `--target` into forcefield-opls's force field, which carries its own charges until then (run step 7 again after forcefield-opls). A log run from another numbering than `<mol2>`: add `--com <com>`, the `.com` it was run from, with `geom=connectivity`.

   ```bash
   python3 $MOLAGENT_SKILLS/dft-charges-v2/scripts/dft_charges.py apply "<log>" "<mol2>" --target "<ff_dir>/final.lmp" --target "<ff_dir>/details/final.mol2"
   ```

   Polymer: the three charge sets, then each chain built from this monomer with `--regio ht`, as a file that numbers its units 1 to N by substructure (polymer-builder's mol2) or molecule id (forcefield-opls's `final.lmp`, and its `details/final.mol2` when that numbers the units too):

   ```bash
   python3 $MOLAGENT_SKILLS/dft-charges-v2/scripts/dft_charges.py split --oligomer "<oligomer>" --log "<workdir>/gaussian/<title>.log" --monomer "<mol2>" --head-id <head> --tail-id <tail> --n-units <n_units> --level "<method>/<basis> Opt pop=Hirshfeld gas" --out "<workdir>/<monomer>.charges.json" --write-monomer-mol2 "<workdir>/<monomer>.mol2"
   python3 $MOLAGENT_SKILLS/dft-charges-v2/scripts/dft_charges.py sidecar --sidecar "<workdir>/<monomer>.charges.json" --target "<chain>" --n-units <chain_units> --out "<charged_chain>"
   ```
8. Report the mode, the structure computed and its atom count, the level, every file written, its total charge, and in polymer mode the three set sizes and `oligomer_n`.

## Results

| printed | next action |
|---|---|
| `VERDICT=ok` (pick) | step 3, build with `N_UNITS` |
| `VERDICT=too_big` (pick) | ask the user whether to cut the side chains of the monomer first |
| `VERDICT=too_small` (pick) | report it; `N_UNITS` is valid |
| `COM=<path>` (com, exit 0) | step 5 |
| `gate=STOP REVIEW_REQUIRED` (com, exit 3) | show the `Messages:` lines; ask the user before going on |
| `gate=STOP no Status parsed` (exit 4) or no `wrote=` (exit 5) (com) | report the `build_com.report` lines printed |
| `JOB=<path>` and `Submitted batch job <jobid>` (job, exit 0) | step 5, wait |
| `ERROR: set binaries.gaussian_module in molagent.json` (job, exit 4) | ask the user for the Gaussian module name, or run `/molagent:doctor` |
| `ERROR: submitter exit <n>` (job) | report it; the user corrects `runner.slurm` |
| `LOG=OK` (check, exit 0) | step 7 |
| `LOG=STOP no CM5 block` (check, exit 1) | the run had no `pop=Hirshfeld`: step 4 again |
| `LOG=STOP no Normal termination` (check, exit 1) | read the end of the log and `<title>.slurm.out`; report the Gaussian error |
| `LOG=STOP no Optimization completed` (check, exit 1) | the geometry is no minimum: report it; `references/dft-charges.md` |
| `LOG=STOP the CM5 block is at another geometry` (check, exit 1) | a single point with `pop=Hirshfeld` at the final geometry: step 4 with `--route` |
| `cm5_geometry_shift=0.0000 A` and `LOG=OK` | the CM5 block came before convergence, at the same geometry: step 7 |
| `wrote <mol2>`, `target <file>: <n> atoms mapped`, each `VERDICT=PASS` (apply, exit 0) | step 8 |
| `ERROR: the atoms of <log> are not those of <mol2> in file order` (exit 1) | step 7 with `--com` and the `.com` the log was run from |
| `ERROR: CM5 header not found`, `atom count mismatch`, `element histogram mismatch`, `no atom map … keeps every bond`, `H-count-per-heavy-atom mismatch` (exit 1) | STOP: the log, the mol2 and the target are not one molecule; report it |
| `VERDICT=FAIL` and `<file>.QUARANTINE written` (exit 3) | the charge check (`lib/check_charges.py`) failed: STOP, `<file>` was not changed; report the FAIL lines |
| `VERDICT=NEED` (exit 10) | the molecule is an ion: STOP (Limits) |
| `interior_atoms=…  head_atoms=…  tail_atoms=…`, `sum_interior` and `sum_head_plus_tail` 0 (split, exit 0) | step 7, sidecar; report the three sizes |
| `ERROR: unit <u> … was not built with --regio ht, or HEAD/TAIL are wrong` (exit 1) | ask the user for HEAD and TAIL again; step 3 |
| `ERROR: element mismatch at position` (split, exit 1) | STOP: the log is not of this oligomer |
| `patched=<n> of <n> atoms` and `VERDICT=PASS` (sidecar, exit 0) | step 8 |
| `ERROR: target has units [1], expected 1..<n>` for a mol2 (sidecar, exit 1) | the mol2 has every atom in substructure 1 (forcefield-opls's `details/final.mol2` of the chains it builds): the mol2 keeps its charges; step 7 with the same chain's `final.lmp` |
| `ERROR: regio mismatch`, `target has units`, `unit <u> has <n> atoms, expected` (sidecar, exit 1) | STOP: the chain was not built from this monomer with `--regio ht`; report it |
| `STATE=PREPARED` (step 2), `STATE=DONE` (step 3) | the next step; another `STATE`: act as forcefield-opls's or lammps-run's Results say |
| `ERROR: <file>: no such file` (exit 1), an `error:` of the option parser (exit 2) | fix the path or the command |

## Options

| option | default | meaning |
|---|---|---|
| `pick --n-units <n>`, `--max-atoms <n>`, `--pref <lo> <hi>` | rule, 250, 150 200 | the oligomer length: the largest odd n with at most `--max-atoms` atoms, preferring a total inside `--pref` |
| `com --method`, `--basis` | `M062X`, `6-31G(d)` | the level, after the user's answer of step 4 |
| `com --nproc <n>`, `--memgb <gb>` | 64, 160 | `%nprocshared` and `%mem` of the input; the job asks for these cores and for `%mem` + 15 % |
| `com --route "<route>"` | — | the route written as given, unchecked; a restart such as `Opt=Loose` (references) |
| `job --walltime <h:mm:ss>` | `runner.slurm.request_walltime_h` | the job's time limit; with neither, the job names no time and the scheduler's default applies |
| `apply --com <com>` | — | the `.com` the log was run from, with `geom=connectivity`, when its atoms are not those of `<mol2>` in order |
| `apply --target <file>` | — | a mol2 or LAMMPS data file of the same molecule to charge; repeat it |
| `apply -o <out.mol2>` | `<mol2>` | write the charged mol2 elsewhere |
| `split --level "<text>"`, `--write-monomer-mol2 <file>` | — | the level recorded in the sidecar; the monomer mol2 to write |
| `split --regio`, `sidecar --regio` | `ht` | only `ht` |

## Outputs

| file | content |
|---|---|
| `<mol2>`, each `<target>` | the same file with the CM5 charges, total 0 at 6 decimals; every other field as it was |
| `<file>.QUARANTINE` | a charged file that failed the charge check; `<file>` unchanged |
| `<workdir>/gaussian/<title>.com`, `build_com.report`, `build_com.job.out` | the Gaussian input, the report of its job |
| `<workdir>/gaussian/run_g16.slurm`, `<title>.log`, `<title>.slurm.out` | the Gaussian job (`GAUSS_SCRDIR` from `cluster.scratch_dir`), its log and output |
| `<workdir>/<monomer>.charges.json` | the interior, head-terminal and tail-terminal sets by monomer atom id, with their provenance (`references/dft-charges.md`) |
| `<workdir>/<monomer>.mol2` | the monomer with the interior set, each cap H with its terminal set's charge |
| `<charged_chain>` | the chain: unit 1 head-terminal, units 2..n-1 interior, unit n tail-terminal |

## Limits

| cannot do | use instead |
|---|---|
| an ion, a radical, solvation, ESP, Merz-Kollman, CHELPG or Mulliken charges | — |
| a force field (bonds, LJ, types) | forcefield-opls, then step 7 with `--target` |
| a polymer of `--regio alt` or `random`, or a chain with its atoms in another order than polymer-builder writes | `--regio ht` |
| a packed box or several molecules in one run | one molecule per run |
| find HEAD and TAIL | the user gives them |
