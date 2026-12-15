---
name: dihedral-fit-pipeline
description: Fit OPLS-style LAMMPS nharmonic dihedral coefficients of one molecule to DFT torsion scans, stage by stage with a user review after each, every candidate replayed in LAMMPS and tested on the DFT conformer ordering; optionally writes, submits and reads the Gaussian relaxed scans first. Use when the user says fit the dihedral, fit torsion parameters, dihedral fit pipeline, refit the backbone dihedral, my LAMMPS torsion profile does not match DFT, get nharmonic coefficients from a Gaussian scan, or names a run root of this pipeline. Not for the base force field (use forcefield-opls).
metadata:
  requires: lammps numpy matplotlib
  optional: gaussian
---

# dihedral-fit-pipeline

Writes `nharmonic` coefficients for at most two dihedral families of one molecule, each verified by LAMMPS replays of the DFT scans, with a `REPORT.md` and `plots/` per stage for the user to review.

## Inputs

| input | from | default |
|---|---|---|
| `<mol_dir>`: the molecule's folder | user | — |
| `<mol_dir>/molecule.data`: the LAMMPS data file of the production force field, `nharmonic` dihedrals | file | — |
| `<mol_dir>/molecule.mol2` or `molecule.data`: the geometry of new Gaussian scans, atom ids 1..N | file | — |
| `<mol_dir>/gaussian_template.gjf`: `#p` route, blank, title, blank, charge and multiplicity | file | — |
| `<mem>`, `<nprocshared>`: `%mem` and `%nprocshared` of each Gaussian scan | user | — |
| `<mol_dir>/dft_scans_raw/<scan>_pes.csv`: finished DFT scans (`references/pipeline.md`, DFT scan CSV) | file | — |
| `<mol_dir>/paths_meta.json`: per scan `scanned_atoms`, `xyz_path`, `family`, `conformer` (`references/pipeline.md`) | file | — |
| `<key_dihedrals>`: the quartets `a-b-c-d` to fit, comma-separated | user | `AUTO` (ring-free molecules) |
| `<hold_dihedrals>`: non-scanned quartets every LAMMPS scan holds at the DFT angle | user | — |
| the jobs | config | `runner.mode`, `runner.slurm.submitter`, `runner.slurm.account`, `runner.slurm.default_partition`, `runner.slurm.qos`, `runner.slurm.max_walltime_h`, `runner.slurm.request_walltime_h`, `cluster.preflight`, `cluster.module_load_cmd`, `cluster.extra_modules`, `cluster.scratch_dir`, `binaries.gaussian_module`, `binaries.lammps_module`, `binaries.lammps_fallback`, `binaries.python` |

## Steps

1. `<python>` in every command below: what `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python` prints (`binaries.python`, else `$PI_STUDIO_PYTHON`, else `python3`). Every stage script writes its files, prints `GATE: <stage>` and ends; run it without `--no-interactive`. After each stage show the user its `REPORT.md` and the PNGs of its `plots/` (with the tool `show_figure` when it is among your tools: one call per PNG, `script` the stage script, `look: false` after the first; else their absolute paths) and wait for `next`. Analysis steps (stage 01, stage 03, every `--mode collect`) run as short batch jobs through `on_node.sh`; `prepare` and `submit` run on the login node. Give `--mode` every time. A step that waits for jobs waits until this prints nothing, with that stage's `job_ids.json`:

   ```bash
   squeue -h -j "$(python3 -c "import json,sys; print(','.join(j['job_id'] for j in json.load(open(sys.argv[1]))))" <job_ids_json>)"
   ```
2. `ls <mol_dir> <mol_dir>/dft_scans_raw`. A `*_pes.csv` there → step 6; otherwise step 3. Without `paths_meta.json` at step 6, ask the user for each scan's `scanned_atoms`, `xyz_path`, `family` and `conformer`, and wait.
3. Topology and proposed scans. Show `results_pipeline/00_topology/REPORT.md`; ask "Approve the proposed dihedral list, or edit `approved_dihedrals_for_scan` in dihedrals_proposed.json?" and wait. A molecule with rings gets an empty list: ask the user for the quartets, write them into `approved_dihedrals_for_scan`.

   ```bash
   <python> $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/00a_topology_report.py --mol-dir <mol_dir>
   ```
4. Gaussian inputs: each quartet turned to 0.00 deg about its central bond, then a Gaussian relaxed scan `D a b c d S 36 10.0` (37 points, 10 deg apart, NoSymm). Ask "How much memory (%mem, e.g. 32GB) and how many CPU cores (%nprocshared) should each Gaussian scan use?" and wait. Check `results_pipeline/00_gaussian/manifest.json`: one job per quartet, each `starting_phi` within 0.05 of 0; show the `gaussian-scan note:` lines the setup prints. Ask "Submit these <n> Gaussian jobs?" and wait.

   ```bash
   <python> $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/00b_gaussian_setup.py --mol-dir <mol_dir> --mem <mem> --nprocshared <nprocshared>
   ```
5. Submit, wait for the jobs of `results_pipeline/00_gaussian/job_ids.json`, collect (the collect mode reads each log into `<a-b-c-d>/analysis/`). Every job of `collect_summary.json` is `complete` with `n_steps` 37. Copy each `<a-b-c-d>/scan_pes.csv` to `<mol_dir>/dft_scans_raw/<scan>_pes.csv`, a distinct `<scan>` each; write `paths_meta.json` with each job's `scan_optimized.xyz` as `xyz_path`; ask the user for each scan's `family` and `conformer` and wait.

   ```bash
   <python> $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/00c_gaussian_submit.py --mol-dir <mol_dir> --mode submit
   <python> $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/00c_gaussian_submit.py --mol-dir <mol_dir> --mode collect
   ```
6. Stage 00, the run root. A molecule with rings: ask the user for `<key_dihedrals>` and for the inter-ring `<hold_dihedrals>`, and wait; a ring-free molecule holds its backbone dihedrals already. Check `<mol_dir>/run/MANIFEST.json`: `key_dihedrals` not empty, `dft_scans` lists every CSV.

   ```bash
   <python> $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/00_topology.py --run-root <mol_dir>/run --data <mol_dir>/molecule.data --dft-scans <mol_dir>/dft_scans_raw --key-dihedrals <key_dihedrals> --paths-meta <mol_dir>/paths_meta.json --hold-dihedrals <hold_dihedrals>
   ```
7. Stage 01, DFT outlier audit and repair. Check one `.csv` per scan in `run/00_inputs/dft_scans_repaired/`. A `diagnosis_<scan>.md` with `drift_zone_overlap` `yes`: the DFT geometry rearranged; ask "accept repair, rerun dft, or skip repair?" and wait; `skip repair` → this step with `--no-repair-drift-zone`.

   ```bash
   bash $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/on_node.sh 01_dft_outlier_audit.py --run-root <mol_dir>/run
   ```
8. Stage 02, the LAMMPS sweep of the zeroed baseline, 20 jobs per path: prepare, submit, wait for `run/02_lammps_initial_scan/job_ids.json`, collect. Each `[prepare] <scan>: … other-key-dihedral targets: [...]` list is non-empty; an empty one: ask "Which non-scanned dihedrals should every LAMMPS scan hold (step 6 with --hold-dihedrals), or continue with only the scanned dihedral restrained?" and wait. Check `best_choices.json`: one entry per path.

   ```bash
   <python> $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/02_lammps_initial_scan.py --run-root <mol_dir>/run --mode prepare
   <python> $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/02_lammps_initial_scan.py --run-root <mol_dir>/run --mode submit
   bash $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/on_node.sh 02_lammps_initial_scan.py --run-root <mol_dir>/run --mode collect
   ```
9. Stage 03, the fit: two candidates per scan, half A and half B. Check `run/Fitting/candidates.json`: `2 x` the scans of each family. Show `plots/fit_overlay_<scan>.png` and `plots/rmse_vs_n_<scan>_half{A,B}.png`.

   ```bash
   bash $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/on_node.sh 03_fit.py --run-root <mol_dir>/run
   ```
10. Stage 04, verification, for `<phase>` 1 (terminal family), then 2 (internal family; only with two key dihedrals), then 3 (crosscheck): prepare, submit, wait for `run/04_verification/phase<phase>/job_ids.json`, collect. Copy the printed terminal and internal family lines to the user. Phases 1 and 2: `ranking.json` has a row with `is_winner` true. Phase 3: each row of `summary.json` with `max_diff_vs_phase1` above 0.5: ask "Internal candidate c<NN> shifts the terminal PES by <x> kcal/mol. Drop it from the winner set, or keep it?" and wait.

    ```bash
    <python> $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/04_verification.py --run-root <mol_dir>/run --phase <phase> --mode prepare
    <python> $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/04_verification.py --run-root <mol_dir>/run --phase <phase> --mode submit
    bash $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/on_node.sh 04_verification.py --run-root <mol_dir>/run --phase <phase> --mode collect
    ```
11. Stage 05, the ordering test: prepare, submit, wait for `run/05_Ordering_test/job_ids.json`, collect. If at least one combo has terminal_match == true and internal_match == true -> that combo is the final answer (`ordering.json`); of several, the one whose terminal candidate has the lowest phase-1 `max_rmse`. If no combo matches in both families -> STOP; show `plots/DFT_<family>_ordering.png` next to `plots/LAMMPS_<combo>__<family>.png`, ask "No coefficient combination reproduces the DFT conformer ordering. Re-run with more DFT paths, accept an ordering-violating fit, or stop?" and wait.

    ```bash
    <python> $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/05_ordering_test.py --run-root <mol_dir>/run --mode prepare
    <python> $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/05_ordering_test.py --run-root <mol_dir>/run --mode submit
    bash $MOLAGENT_SKILLS/dihedral-fit-pipeline/scripts/on_node.sh 05_ordering_test.py --run-root <mol_dir>/run --mode collect
    ```
12. Report for each family: its name, quartet, `N`, the coefficients `A_0 … A_{N-1}` of the winning `family`, `scan` and `half` in `Fitting/candidates.json`, and its `Dihedral Coeffs` line. Write them into the production data file only when the user asks.

## Results

| printed | next action |
|---|---|
| `GATE: <stage>`, then `→ the stage ends here` | the stage finished: step 1, review |
| `ERROR: dihedral-fit-pipeline is not ready; nothing was submitted.` and a line per program with its config key (exit 1) | stop; tell the user the program and its key, and ask for its path or module |
| a traceback with no `GATE:` banner before it | the stage failed: report the traceback; a `KeyError` on an atom id: `paths_meta.scanned_atoms` does not match `molecule.data`, ask the user |
| `HARD STOP: --no-interactive was passed but DIHFIT_ALLOW_AUTOPILOT …` (exit 2) | run the stage without `--no-interactive` |
| `ERROR: no molecule.{mol2,data,lmp} found`, `gaussian_template.gjf missing` (exit 1) | ask the user for the file |
| `ERROR: <dir> already populated. Pass --force`, `ERROR: run_root '<p>' is not empty` (exit 1) | ask "Overwrite the existing run?"; `overwrite` → `--force`, else a new path |
| `structure-analyze failed`, `ERROR: structure-analyze produced no JSON` (exit 1), `opls.in render failed validation` | report the stderr, or the listed issues |
| `ERROR: bond <b>-<c> is in a ring`, `ERROR: atoms <b> and <c> are not bonded`, `ERROR: <label> starts at <x> deg after the turn`, `ERROR: the atom ids of <file> do not run 1..<n>` (exit 1) | report it; ask the user for another quartet, or a file numbered 1..n |
| `collect_summary.json`: `missing log`, `no completed steps`, `n_steps` below 37 | read `<job dir>/slurm-*.out` and `scan_relaxed_scan.log`; report the Gaussian error |
| `ERROR: gaussian-scan failed for <label>: …`, `ERROR: gaussian-scan-analysis failed for <label>: …`, `ERROR: --mem <x>: give the memory as <n>GB or <n>MB` (exit 1) | report the message and the end of `<job dir>/scan_relaxed_scan.log` and `slurm-*.out`; the message names the cause |
| `Auto-detect of inter-ring dihedral quadruplets not yet implemented` (exit 1) | step 6 with explicit `<key_dihedrals>` |
| `ERROR: --key-dihedrals`/`--hold-dihedrals expects atom-ID quadruplets`, `ERROR: --hold-dihedrals <q> is not a dihedral` (exit 1) | ask the user for the quartet |
| `ERROR: no *_pes.csv files`, `is not a directory`, `ERROR: no DFT scans in 00_inputs/dft_scans/` (exit 1), `ERROR: on_node.sh needs an existing --run-root` (exit 2) | fix the folder; step 6 |
| a scan missing from `dft_scans_repaired/` with no traceback | its CSV header is not the schema (`references/pipeline.md`): fix it, steps 6 and 7 |
| `[WARN] no xyz for <name>; skipping path-specific structure` | fix `paths_meta.xyz_path`; steps 6 and 8 |
| `[submit ERROR] <dir>: <stderr>` | the job was refused: show the error; the user corrects `runner.slurm` |
| `ERROR: no SLURM partition …`, `MOLAGENT_EFFECTIVE_CONFIG is not set` | ask the user for `runner.slurm.default_partition` in molagent.json, then `/molagent:doctor` |
| `ERROR: largest atom-atom distance <d> A … 30.0 A Coulomb cutoff` | ask the user for the cutoff; it goes into `COUL_CUTOFF_A` of `scripts/lib/lammps_runner.py`; step 8 |
| `sweep_results.csv`: some rows `MISSING new.txt` or `EMPTY new.txt` | report the count; go on while each path has an `ok` row |
| a path with no `ok` row; `bond atoms missing` in its `1.out` | read `<dir>/slurm-*.out` and `1.out`; report; `bond atoms missing`: ask whether to run step 8 with a lower `--t-init` |
| `ERROR: missing …best_choices.json`, `[skip] <key>: no new.txt`; `[skip] <key>: empty DFT csv`; `FileNotFoundError` on `phase2/ranking.json` | step 8 again; step 7 again; step 10, phase 2 |
| `ERROR: no candidates for terminal family <F>` / `internal family <F>` (exit 1) | `paths_meta.family` differs from the keys of `Fitting/candidates.json`: show both, fix it, step 6 |
| a `max_rmse` of `Infinity` | none of its scans gave `new.txt`: read its `slurm-*.out`, report |

## Options

| option | default | meaning |
|---|---|---|
| `00_topology.py --key-dihedrals` | `AUTO` | `AUTO` (no rings) or `"a1-a2-a3-a4,..."` |
| `00_topology.py --hold-dihedrals` | — | `"a1-a2-a3-a4,..."`, each a dihedral of `molecule.data` |
| `--force` (00a, 00b, 00) | — | overwrite the stage's folder |
| `01 --no-repair-drift-zone` | repair and flag | leave points inside a drift zone as they are |
| `02 --t-init "<list>"`, `--k-max "<list>"` | `20,50,100,200`, `500,1000,2000,3000,4000` | the sweep |
| `02 --restraint-mode fit-only`, `--no-other-restraints` | `always-on` | other restraints removed at T=0; none at all |
| `02 --stage-suffix _<tag>` | — | a parallel stage-02 folder |
| `--mode` (00c, 02, 04, 05) | `auto` | `prepare`, `submit`, `collect`; `auto` waits in the foreground |
| `LAMMPS_PIPELINE_PARTITION=<name>` (environment) | `runner.slurm.default_partition` | another partition for the LAMMPS and `on_node.sh` jobs, with no qos |

## Outputs

| file | content |
|---|---|
| `<mol_dir>/results_pipeline/00_topology/` | `REPORT.md`, `dihedrals_proposed.json`, `structure_analyze_raw.json` |
| `<mol_dir>/results_pipeline/00_gaussian/` | per quartet `<a-b-c-d>/start.com`, the Gaussian `scan_relaxed_scan.com` and `scan_scan_manifest.json`, `submit.slurm`, then `scan_relaxed_scan.log`, `analysis/`, `scan_pes.csv`, `scan_optimized.xyz`; `manifest.json`, `job_ids.json`, `collect_summary.json` |
| `<mol_dir>/run/MANIFEST.json`, `00_inputs/` | `molecule.data`, `topology.json`, `dft_scans/`, `dft_scans_repaired/` |
| `run/01_dft_outlier_audit/` | `REPORT.md`, `plots/`, `corrections.json`, `diagnosis_<scan>.md` |
| `run/02_lammps_initial_scan/` | a folder per (path, T, K); `submit_specs.json`, `job_ids.json`, `sweep_results.csv`, `best_choices.json`, `REPORT.md`, `plots/` |
| `run/Fitting/` | `candidates.json`, `REPORT.md`, `plots/` |
| `run/04_verification/phase<n>/` | `submit_specs.json`, `job_ids.json`, `ranking.json` (phase 3 `summary.json`), `plots/`; `winners.json` and `REPORT.md` after the run of the last phase (`references/pipeline.md`) |
| `run/05_Ordering_test/` | `all_specs.json`, `ordering.json`, `REPORT.md`, `plots/` |
| `run/all_plots/` | every PNG |

## Limits

| cannot do | use instead |
|---|---|
| more than 2 families; with 1 key dihedral, stage 04 phases 2 and 3 and stage 05 | — |
| coupling between two torsions (`max_rmse` above about 4 kcal/mol for every candidate) | a 2-D cross term or CMAP (`references/pipeline.md`) |
| a scanned bond inside a ring (stage 00b); DFT scans with multi-basin jumps | the user's own Gaussian scans, step 6; the user cleans them before step 7 |
| the base OPLS-AA force field; ring and backbone topology alone; DFT charges | forcefield-opls; structure-analyze; dft-charges-v2 |
