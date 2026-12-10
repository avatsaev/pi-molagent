---
name: gaussian-scan-analysis
description: Turn finished Gaussian scans (gaussian-scan's manifest and logs, or one scan log) into an energy table, a convergence report and a summary with minimum, maximum and barrier; optionally plots, xyz geometries, thermochemistry and counterpoise tables, a comparison of scans, an interaction-energy curve. Use when the user says analyze my scan, plot the PES, torsion or dihedral profile, minimum of the scan, rotation barrier, energy vs distance curve, compare the scan in gas and solvent, interaction-energy curve, or the lowest-energy geometry of a scan. Not for building scans (use gaussian-scan).
metadata:
  optional: matplotlib
---

# gaussian-scan-analysis

Writes `PREFIX_scan_energy_table.dat`, `PREFIX_scan_convergence_report.txt`, `PREFIX_scan_summary.txt` and the files the options ask for, in the working directory; it never runs Gaussian.

## Inputs

| input | from | default |
|---|---|---|
| `<manifest>`: gaussian-scan's `BASE_scan_manifest.json`, the logs next to it | file | — |
| `<log>`: one Gaussian scan log, when there is no manifest | file | — |
| the analysis: one scan, a comparison, an interaction curve | user | one scan |
| `<coord>`: the coordinate measured on each geometry, `B:i,j` `A:i,j,k` `D:i,j,k,l` | user | the manifest's first scan line |
| `<prefix>`: the output name | user | the manifest stem |
| `<python>`: the Python that runs the script, with matplotlib for `--plot` | config | what `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python` prints: `binaries.python`, else `$PI_STUDIO_PYTHON`, else `python3` |

## Steps

1. Go to the folder of `<manifest>` and its logs; list them. No manifest: ask "Where is the scan manifest JSON written by the scan builder (`*_scan_manifest.json`)?" and wait; `none` → `--log <log>`. No log at all: STOP, the jobs have not run.
2. Pick the mode: one scan → step 3; several finished scans overlaid or subtracted → step 7; an interaction curve from a complex scan and its fragment scans → step 8. Unclear: ask "Do you want (a) one scan analyzed, (b) several finished scans compared, or (c) an interaction-energy curve from a complex scan plus its fragment scans?" and wait.
3. External modes: count the logs against the manifest's jobs; fewer: go on, the missing points are `NA` rows; tell the user at step 4.
4. Analyse one scan; add `--extract-geometry min|max|all|all_points` or `--points "3,5"` when the user wants structures, `--fragment-fixed "1-12" --fragment-moving "13-24" [--center-mode com]` for a fragment distance:

   ```bash
   <python> $MOLAGENT_SKILLS/gaussian-scan-analysis/scripts/scan_analysis.py --manifest <manifest> --coord <coord> --plot --output-prefix <prefix>
   ```

   Check `Wrote:` lines for the energy table, the convergence report and the summary. Then read `<prefix>_scan_convergence_report.txt`: every row `output_found=1`, `normal_termination=1`, `energy_found=1`. A failing row: report its `scan_index` and warnings, and ask "Scan point(s) <list> failed or are incomplete. Rerun them before I report the profile, or analyze the remaining points as a partial profile?" and wait; `rerun` → STOP (remedies: smaller step, restart from the nearest converged point, `SCF=XQC`, larger `MaxCycle`; new inputs from gaussian-scan); `partial` → every number is called a partial profile.
5. Read `head -3 <prefix>_scan_energy_table.dat`: `coordinate` holds the scan values (A for `B`, degrees for `A` and `D`), `actual_coordinate` the measured ones; the two differ after a relaxed optimization, so report them apart. Point indices in `coordinate`: the log has no scan line, quote the points by `scan_index`.
6. Read `<prefix>_scan_summary.txt`: `Best/minimum point`, `Highest-energy point`, `Approximate scan energy range/barrier`; an `Energy    : the counterpoise-corrected energy …` line: a counterpoise scan, these and the relative energies are the corrected energy, `E_Ha` the uncorrected one. `n_imag` above 0 at the minimum: no confirmed minimum (a saddle point or a failed optimization; gaussian-fix-imag repairs it). `n_imag` 0 with `lowest_freq_cm1` `NA`: no frequency data, say so. The first and last points count as local extrema. Then step 9.
7. Compare. Check `_comparison_all_points.dat`, `_comparison_aligned_pes.dat`, `_comparison_pairwise_delta_energy.dat`, `_comparison_minimum_barrier_summary.dat`, `_comparison_notes.txt`; an `NA` in `_comparison_aligned_pes.dat` means the grids differ: report which `scan_index` is missing from which label. For one zero for all, run again with `--reference first` and say so. Then step 9.

   ```bash
   <python> $MOLAGENT_SKILLS/gaussian-scan-analysis/scripts/scan_analysis.py --compare <label1>=<manifest_or_log1> --compare <label2>=<manifest_or_log2> --plot --output-prefix <prefix>
   ```
8. Interaction curve, with a fragment manifest for every fragment of the complex. Check `Wrote: <prefix>_interaction_energy_curve.dat` and no `NA` in `E_interaction_Ha`; `NA`: report the indices, no point is interpolated or renumbered.

   ```bash
   <python> $MOLAGENT_SKILLS/gaussian-scan-analysis/scripts/scan_analysis.py --manifest <complex_manifest> --fragment-manifest A=<frag_a_manifest> --fragment-manifest B=<frag_b_manifest> --interaction-energy --plot --output-prefix <prefix>
   ```
9. With `--plot`, first show the PNGs it wrote that the user asked about: when the tool `show_figure` is among your tools, call it once per PNG (`path` the PNG, `script` this skill's script, `data` the table it plots, a short `title`, a plain-text `caption`; `look: false` after the first); without it, give each PNG's absolute path. Then report the minimum (`scan_index`, coordinate, energy), the maximum and the barrier in kcal/mol, the failed points, the reference used, and every note of the summary. Thermochemistry asked for: `<prefix>_thermochemistry_scan.dat`, only for `Opt Freq` points; counterpoise: `<prefix>_counterpoise_scan_summary.dat` (raw interaction, corrected energy, BSSE per point), and say the profile is the corrected energy. Excited states along the scan: the step-4 geometries go to gaussian-tddft with their `scan_index`; dihedral coefficients: dihedral-fit-pipeline; more points: gaussian-scan.

## Results

| printed | next action |
|---|---|
| `Wrote: <file>` lines (exit 0) | the step's checks |
| `ERROR: Refusing to overwrite existing file <path>. Use --force to overwrite.` (exit 2) | ask "Output files from a previous analysis exist (<path>). Overwrite them?"; `yes` → `--force`, `no` → another `--output-prefix`; files written before the error stay |
| `ERROR: Provide exactly one of --manifest or --log for single analysis, or use --compare.` (exit 2) | one of the two |
| `ERROR: --compare cannot be combined with --manifest or --log.` (exit 2) | drop `--manifest` and `--log` |
| `ERROR: --interaction-energy requires --manifest for the complex scan.`, `… requires at least one --fragment-manifest label=manifest.json` (exit 2) | step 8 with both |
| `ERROR: compare item must look like label=path …`, `ERROR: Duplicate compare label: <L>` (exit 2) | `LABEL=path`, a label each |
| another `ERROR: <text>` (exit 2) | run again with `--debug` and report the traceback |
| `No usable energies were found. …` in the summary | the logs are missing or have no `SCF Done`: check the `output_file` column; step 1 |
| `Using all SCF energies as fallback …` in the warnings | the rows are SCF steps: no barrier is quoted |
| `Duplicate scan_index value(s) found: ...` | STOP: the manifest must be fixed before a comparison or an interaction curve |
| any other note or warning | `references/analysis.md`, Notes and warnings; tell the user |
| no `.png` after `--plot` | matplotlib is missing; the tables hold the numbers |

## Options

| option | default | meaning |
|---|---|---|
| `--manifest`, `--log`, `--compare LABEL=path`, `--fragment-manifest LABEL=path`, `--interaction-energy` | — | the mode |
| `--label` | the manifest stem | the dataset label |
| `--coord TYPE:atoms` | the manifest's first scan line | the measured coordinate (overrides the fragment distance) |
| `--fragment-fixed`, `--fragment-moving`, `--center-mode` | `centroid` | the fragment centre distance |
| `--reference`, `--reference-point N` | `minimum` | `minimum`, `first`, `point`, `none` (absolute energies only, no plot) |
| `--output-prefix` | the label, `scan_compare`, `interaction_scan` | file names, in the working directory |
| `--plot` | off | the PES plots |
| `--extract-geometry`, `--points` | `none` | `min`, `max`, `all`, `all_points`; extra indices |
| `--force`, `--debug` | off | overwrite; the traceback of an error |

## Outputs

| file | content |
|---|---|
| `PREFIX_scan_energy_table.dat`, `PREFIX_scan_convergence_report.txt`, `PREFIX_scan_summary.txt` | every point; its checks; minimum, maximum, barrier, notes |
| `PREFIX_thermochemistry_scan.dat`, `PREFIX_counterpoise_scan_summary.dat` | when the logs hold ZPE/H/G, counterpoise |
| `PREFIX_pes_kcalmol.png`, `PREFIX_pes_eV.png` | `--plot` |
| `PREFIX_minimum.xyz`, `PREFIX_maximum.xyz`, `PREFIX_point_NNNN.xyz` | `--extract-geometry`, `--points` |
| `PREFIX_comparison_*.dat`, `PREFIX_comparison_notes.txt`, `PREFIX_comparison_pes_overlay_kcalmol.png` | compare mode |
| `PREFIX_interaction_energy_curve.dat`, `.png` | interaction mode |

`PREFIX` is `--output-prefix`, else the default of Options.

## Limits

| cannot do | use instead |
|---|---|
| build, run or submit Gaussian jobs; rerun failed points | gaussian-scan, then the user's batch job |
| inspect one ordinary log (termination, charges, HOMO/LUMO) | gaussian-parse-output |
| an interaction energy at fixed geometries | gaussian-deltae-analysis |
| thermochemistry of single-point scan points | `Opt Freq` points from gaussian-scan |
| the profile of an MP2, CCSD or other post-SCF scan without counterpoise: `E_Ha` is the SCF (HF) energy | the method's energy of each point's log (`EUMP2 =` …) |
