---
name: gaussian-scan
description: Write the Gaussian inputs of a potential-energy-surface scan from one geometry (.xyz, Gaussian input or log) - a relaxed ModRedundant scan of a bond, angle or dihedral, a rigid Scan-keyword scan, a rigid or relaxed separation scan of two fragments, or a GIC scan - and a manifest. Use when the user says PES scan, torsion scan, dihedral scan, relaxed scan, rigid scan, scan the bond length or the angle, ModRedundant scan, scan the distance between the two molecules, GIC scan, or energy profile along a coordinate. Not for the profile of finished scans (use gaussian-scan-analysis).
---

# gaussian-scan

Writes one or many Gaussian `.com` scan inputs, `BASE_scan_workflow_summary.txt` and `BASE_scan_manifest.json` in the working directory; it never runs Gaussian.

## Inputs

| input | from | default |
|---|---|---|
| `<input_file>`: one geometry, `.xyz` `.com` `.gjf` `.gau` `.inp` `.log` `.out` | file | — |
| the scan mode | user | — |
| the scan coordinate(s), or the two fragments and the direction, or the GIC lines | user | — |
| `<method>`, `<basis>`, solvent | user | the route of the input; gas phase |
| `<charge>`, `<multiplicity>` | user | the input's; `0 1` for `.xyz` |
| `<mem>`, `<nprocshared>`: `%mem` and `%nprocshared` of every input | user | the template's, then the input's |
| `<template>`: a Gaussian input whose route and blocks after the coordinates are reused | file | — |

## Steps

1. Pick the mode from the user's words: relaxed / torsion / dihedral / ModRedundant scan, scan a bond or angle and optimize the rest → `relaxed`; Gaussian's rigid `Scan` keyword, named by the user → `rigid-gaussian`; distance between two molecules with single points, rigid translation, interaction curve → `external-rigid`; displace a fragment and optimize at each separation → `external-relaxed`; the user's own GIC lines → `gic-relaxed`; centroid or centre-of-mass distance between two fragments → `auto-gic-relaxed`. Unclear: ask "Which scan do you want? (a) relaxed ModRedundant scan of an internal coordinate, (b) Gaussian rigid `Scan` keyword, (c) rigid fragment translation with single points at each separation, (d) fragment displacement with an optimization at each separation, (e) a scan of GIC definitions you supply, (f) an automatic centroid/center-of-mass distance GIC scan between two fragments." and wait.
2. Check that `<input_file>` exists and has one of the suffixes above; another suffix: convert it first with structure-convert, or run gaussian-structure-check.
3. One level of theory for every point. An `.xyz`, or a route without method/basis: ask "Which functional/method and which basis set should be used for every scan point?" and wait; give both `--method` and `--basis`. A route the user keeps: neither. Custom basis, ECP or `SCRF=Read` blocks: `--template-input <template>`. Solvent and dielectric: `references/modes.md`.
4. An `.xyz` of an ion or a radical, or charge and multiplicity unknown: ask "What are the charge and spin multiplicity of this system?" and wait; give `--charge` and `--multiplicity`.
5. Ask "How much memory (%mem, e.g. 32GB) and how many CPU cores (%nprocshared) should each Gaussian job use?" and wait.
6. Build the scan flags of the mode: `--coord` or `--scan-line` (relaxed, rigid-gaussian), the fragments and direction (external modes, auto-gic-relaxed), the GIC lines (gic-relaxed); the syntax in `references/modes.md`. Fragments not given: add `--auto-detect-fragments` to the dry run of step 7 for a proposal.
7. Dry run, nothing written. Check that the summary ends with `Dry run: no files written because --write was not used.`, the `Jobs` block has 1 job (`--steps` jobs in the external modes), the `Scan/GIC lines` show the coordinate, and every `route:` line is the same. Show every line of the `Notes` block to the user.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/gaussian-scan/scripts/scan_workflow.py --input <input_file> --scan-mode <mode> <scan_flags> <level_flags>
   ```
8. External modes and auto-gic-relaxed: show the `Fragments` block and ask "These are the fixed and moving fragment atom ranges I will use: <block>. Confirm they are correct?" and wait; `no` → step 6 with the user's ranges.
9. Write, in the folder the files belong in, with the step-7 flags:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/gaussian-scan/scripts/scan_workflow.py --input <input_file> --scan-mode <mode> <scan_flags> <level_flags> --mem <mem> --nprocshared <nprocshared> --write
   ```

   Fragment modes add `--confirm-fragments`. Check `Wrote summary:`, `Wrote manifest:` and one `Wrote input:` line per job.
10. Check each `.com`: `%chk=`, `%mem=`, `%nprocshared=`, a `#P` route, blank, title, blank, charge and multiplicity; `relaxed` has `Opt=ModRedundant` and the scan lines after the coordinates; `rigid-gaussian` has `Scan` and `Geom=ModRedundant`; the GIC modes have `Opt=ReadAllGIC` and the GIC lines after the coordinates; `geom=connectivity` only with a block of one line per atom; an `Eps=` line after the scan lines. auto-gic-relaxed: show `BASE_auto_gic_definition.txt` and ask "This GIC definition was generated automatically. Approve it before I hand the job off?" and wait; `no` → `gic-relaxed` with the user's lines.
11. Tell the user which `.com` files to run (external modes: every point before the analysis), each a batch job from molagent.json: submitted as `runner.mode` and `runner.slurm.*` say through `lib/molagent_runner.py`, Gaussian from `$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh gaussian` (`binaries.gaussian`), `GAUSS_SCRDIR` from `cluster.scratch_dir`. When every log named by the manifest's `expected_output_file` exists, check each with gaussian-parse-output, then analyse with gaussian-scan-analysis:

    ```bash
    python3 $MOLAGENT_PKG_ROOT/skills/gaussian-parse-output/scripts/parse_output.py <job>.log
    python3 $MOLAGENT_PKG_ROOT/skills/gaussian-scan-analysis/scripts/scan_analysis.py --manifest BASE_scan_manifest.json --plot
    ```

## Results

| printed | next action |
|---|---|
| `Dry run: no files written because --write was not used.` (exit 0) | steps 8 and 9 |
| `Wrote summary:`, `Wrote manifest:`, `Wrote input:` (exit 0) | step 10 |
| a `route:` line that differs from the others | STOP; report it |
| `ERROR: Refusing to write fragment-scan inputs until fragments are confirmed. Use --confirm-fragments or --force.` (exit 1) | step 8, then `--confirm-fragments` |
| `ERROR: Refusing to overwrite existing file <path>. Use --force to overwrite.` (exit 1) | ask "Files from a previous run exist (<name>). Overwrite them?"; `yes` → `--force`, `no` → another `--output-prefix` |
| `ERROR: %mem/%nprocshared: give --mem and --nprocshared …` (exit 1) | step 5 |
| `ERROR: Gaussian simultaneous relaxed scans should use at most 3 active S scan coordinates in one job` (exit 1) | ask the user which 3 or fewer to scan together; the rest as separate jobs |
| `ERROR: Auto-detection found only one fragment …`, `More than two fragments were auto-detected …` (exit 1) | ask the user for `--fragment-fixed` and `--fragment-moving`; `--force` does not help |
| `ERROR: external-rigid with a non-SP job is not allowed by default …` (exit 1) | `--job sp`, or `external-relaxed`; `--force` only when the user asks for it |
| `ERROR: No method/basis found in source route …`, `Both --method and --basis are required …` (exit 1) | step 3 |
| `ERROR: a counterpoise job (…) needs each atom's fragment in its label …`, `ERROR: a Guess=Fragment job (…) needs …` (exit 1) | ask "This is a counterpoise (or Guess=Fragment) job, and its atoms do not say which fragment each belongs to. Do you have its Gaussian input (.com) with labels like C(Fragment=1) and the charge line of the system and each fragment, or should the scan run without Counterpoise?" and wait; the `.com` → `--input`; without → `--template-input` with a route without it |
| `ERROR: <file> has translation vectors (Tv lines, a periodic system) …` (exit 1) | STOP; report it: the scan inputs are of a molecule |
| any other `ERROR: <text>` (exit 1) | `references/modes.md`, Errors: fix the flag or the file it names; a defect of a written `.com` is fixed by running the script again |
| summary note `removed geom=connectivity`, `removed dangling connectivity block`, `replaced existing job keyword option(s)`, `com-vector requested but atomic masses are missing`, `Automatic centroid/COM GIC generation is experimental.`, `left out its own ModRedundant lines`, `left out everything from line`, `Counterpoise kept`, `Guess=Fragment kept` | tell the user (`references/modes.md`, Summary notes) |
| a log that is missing or did not end normally (step 11) | STOP; report the failed points and their error; no point is interpolated |

## Options

| option | default | meaning |
|---|---|---|
| `--scan-mode` | — | `relaxed`, `rigid-gaussian`, `external-rigid`, `external-relaxed`, `gic-relaxed`, `auto-gic-relaxed` |
| `--coord TYPE:atoms:steps:step_size`, `--scan-line`, `--constraint-line` | — | the scan (`references/modes.md`) |
| `--fragment-fixed`, `--fragment-moving`, `--auto-detect-fragments`, `--confirm-fragments` | — | the two fragments |
| `--fragment <LABEL:atoms>` | — | another fragment label, kept in the manifest only |
| `--direction` | `com-vector` | the translation direction |
| `--direction-vector` | `0,0,1` | the vector of `--direction xyz` |
| `--direction-atoms i,j` | — | the two atoms of `--direction atom-pair` |
| `--steps`, `--step-size`, `--start-offset` | `10`, `0.1`, `0.0` | points, step, first displacement (A) |
| `--gic-file`, `--gic-line`, `--gic-route-keyword`, `--gic-coordinate-name`, `--gic-center` | `Opt=ReadAllGIC`, `Rfrag`, `centroid` | GIC modes |
| `--job` | `sp` / `opt` | external-rigid / external-relaxed |
| `--method`, `--basis`, `--solvent`, `--scrf-model`, `--eps`, `--extra-keyword` | the input's route, `IEFPCM` | the level of theory |
| `--charge`, `--multiplicity` | the input's, `0 1` | |
| `--mem`, `--nprocshared` | the template's, then the input's | the user's answer of step 5; required with `--write` when neither file has them |
| `--template-input` | — | route and blocks after the coordinates from this input |
| `--no-nosymm` | NoSymm added | relaxed and GIC scans without NoSymm |
| `--output-prefix`, `--summary`, `--manifest-json` | `<input stem>_<scan-mode>` | file names, in the working directory |
| `--write`, `--force` | dry run, no overwrite | write; overwrite, or a non-SP external-rigid job |

## Outputs

| file | content |
|---|---|
| `BASE_relaxed_scan.com`, `BASE_rigid_gaussian_scan.com`, `BASE_gic_relaxed_scan.com` | one job holding every point |
| `BASE_scan_0000.com` … `BASE_scan_<steps-1>.com` | external modes: one job per point |
| `BASE_auto_gic_relaxed_scan.com`, `BASE_auto_gic_definition.txt` | auto-gic-relaxed and its GIC definition |
| `BASE_scan_workflow_summary.txt`, `BASE_scan_manifest.json` | the plan; the manifest gaussian-scan-analysis reads |

`BASE` is `--output-prefix`, else the sanitized `<input stem>_<scan-mode>`.

## Limits

| cannot do | use instead |
|---|---|
| run or submit Gaussian; read a finished scan | the user's batch job; gaussian-scan-analysis |
| 4 or more simultaneous `S` coordinates; a Z-matrix input | nested jobs; a Cartesian `.xyz` or `.com` |
| a source's or template's block of GIC lines, or of ModRedundant atom numbers and values only (`1 2 1.4714`): it stays, and Gaussian reads it instead of the scan | a `.com` without that block, an `.xyz` or a log |
| a counterpoise or `Guess=Fragment` job from a log, an `.xyz` or a `.com` whose atoms name no fragment (it stops) | the job's `.com` with `(Fragment=k)` labels and the charge line of the system and each fragment as `--input` |
| a periodic input (`Tv` lines; it stops) | a `.com` of the molecule without the `Tv` lines |
| fragments of close-contact or pi-stacked dimers found automatically | `--fragment-fixed` and `--fragment-moving` from the user |
| a single point, an optimization, a frequency job; an interaction energy at fixed geometries | gaussian-sp; gaussian-freq; gaussian-deltae |
| torsion parameters fitted to the scan | dihedral-fit-pipeline |
