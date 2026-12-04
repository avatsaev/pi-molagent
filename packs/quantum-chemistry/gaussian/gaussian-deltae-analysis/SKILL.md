---
name: gaussian-deltae-analysis
description: Compute ΔE = E(complex) − Σ factor × E(fragment) of the Gaussian jobs gaussian-deltae prepared, from its manifest and the finished .log/.out files - electronic (SCF, MP2, MP3, CCSD, CCSD(T)), ZPE, H or G - or the counterpoise (BSSE) corrected interaction energy of a Counterpoise=N log. Use when the user asks for a binding, interaction, stabilization, complexation or fragmentation energy, a dissociation or association ΔE, a counterpoise or BSSE-corrected interaction energy, or ΔZPE, ΔH or ΔG of complex formation from finished Gaussian outputs. Not for building the inputs (use gaussian-deltae).
---

# gaussian-deltae-analysis

Writes the ΔE tables of a gaussian-deltae manifest from the finished logs; ΔE = E(complex) − Σ factor × E(fragment), negative when the complex lies below the separated fragments. The route card, SCF energy, termination, thermochemistry and frequencies of each log, and the counterpoise corrected energy and BSSE, are read by gaussian-parse-output (`references/logs.md`).

## Inputs

| input | from | default |
|---|---|---|
| `<manifest>`: the `*_deltaE_manifest.json` of gaussian-deltae (`deltae_workflow.py`) | file | — |
| the finished `.log` or `.out` of every job in it | file | the job's input name with `.log`, then `.out` |
| the quantity: electronic, ZPE, enthalpy, Gibbs, all | user | the manifest's `thermo` |
| `<prefix>`: the name of the tables | default | the manifest file's stem |

## Steps

1. Read the manifest, in the folder that holds it and the logs:

   ```bash
   python3 -c "import json,sys;d=json.load(open(sys.argv[1]));print('mode=',d.get('mode'),'counterpoise=',d.get('counterpoise'),'thermo=',d.get('thermo'),'njobs=',len(d.get('jobs',[])))" <manifest>
   ```

   Check `njobs=` 1 or more and `mode=` `same-geometry`, `optimized-fragments`, `complex-opt-fragment-sp` or `counterpoise`. No manifest: STOP; gaussian-deltae first (a manifest is never written by hand). `counterpoise= True` or `mode= counterpoise`: the counterpoise branch; else the normal branch.
2. The quantity from the user's words:

   | the user asks for | flag |
   |---|---|
   | binding, interaction, stabilization, complexation, fragmentation energy | none (electronic) |
   | zero-point corrected, ZPE; enthalpy, ΔH; Gibbs, free energy, ΔG; all of them | `--thermo zpe`; `enthalpy`; `gibbs`; `all` |
   | one quantity only | `--quantity electronic`, `zpe`, `thermal`, `enthalpy` or `gibbs` (repeatable, in place of `--thermo`) |
   | the MP2, MP3, CCSD or CCSD(T) energy | `--prefer-correlated` |

   Electronic or corrected unclear: ask "Do you want the electronic ΔE only, or the thermochemically corrected value? Allowed answers: electronic / zpe / enthalpy / gibbs / all." and wait. The counterpoise branch takes none of these.
3. Run:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/gaussian-deltae-analysis/scripts/deltae_analysis.py --manifest <manifest> --output-prefix <prefix> <flags>
   ```

   Check `Wrote summary: <prefix>_deltaE_summary.txt` (exit 0).
4. Check every component (`.dat` files are tab-separated, the header starts with `#`; split on tabs):

   ```bash
   cat <prefix>_deltaE_components.dat
   ```

   Normal branch, every `complex` and `fragment` row: `status` `ok`, `normal_termination` `True`, `electronic_Ha` not `NA`; with `--prefer-correlated` one `energy_label` on all of them. Counterpoise branch: the `counterpoise_complex` row has `status` `counterpoise` and an `output_file` (its other columns are `NA`: that log is read only into `<prefix>_counterpoise_summary.dat`). `missing_output`: step 3 with `--output-dir <dir>`, or one `--output "<role>:<label>=<log>"` per row, such as `--output "fragment:A=fragA.log"` (each key once). `parse_error`, `no_energy` or `normal_termination` `False` (the last job or step did not end normally: an `Opt Freq` whose Freq step failed or was cut, a crashed or unfinished job): STOP; name the job, which must run again. `fragment_duplicate` rows are carried by the `factor` of their fragment. Two `energy_label` values: step 3 without `--prefer-correlated`, or those jobs again at the correlated level.
5. Thermochemistry asked (`zpe`, `thermal`, `enthalpy`, `gibbs`), on every `complex` and `fragment` row: `n_imaginary` `0`; the column `zpe_sum_Ha`, `enthalpy_Ha` or `gibbs_Ha` not `NA` (`thermal`: the `thermal` row of `<prefix>_deltaE_results.dat`); the mode is `optimized-fragments`.
   - An imaginary frequency: ask "Structure <role>:<label> has <n> imaginary frequencies (lowest <f> cm^-1). Fix it and rerun, or report the thermochemistry as provisional? Allowed answers: fix / provisional." and wait; fix → gaussian-fix-imag, the Gaussian job again, step 3.
   - `n_imaginary` or the column `NA`: no frequencies for that species (also an `Opt` job whose `--Link1--` Freq job did not finish); report only the electronic ΔE.
   - `same-geometry` or `complex-opt-fragment-sp`: ask "The fragments in this manifest are same-geometry single points, not optimized minima, so ΔG/ΔH/ΔZPE are not physically meaningful. Report the electronic ΔE instead, or proceed anyway? Allowed answers: electronic / proceed-anyway." and wait.
6. The result:

   ```bash
   cat <prefix>_deltaE_results.dat <prefix>_counterpoise_summary.dat <prefix>_deltaE_summary.txt 2>/dev/null
   ```

   Normal branch: the `electronic` row and one row per asked quantity with `delta_Ha`, `delta_eV`, `delta_kcalmol`, `delta_kJmol`; an `NA`: report "ΔE could not be computed" and the warnings of step 7. Counterpoise branch: `cp_corrected_interaction_kcalmol` or `cp_corrected_total_Ha` not `NA`, else report exactly "Counterpoise output was parsed, but a CP-corrected interaction energy was not confidently identified; inspect the Gaussian output manually."; its `<prefix>_deltaE_results.dat` holds only the header, reported as "Counterpoise mode active: normal ΔE table was skipped; see CP-corrected interaction energy."
7. The warnings:

   ```bash
   cat <prefix>_deltaE_warnings.txt
   ```

   A line `- Method/basis tokens differ …`: report it as printed, `UNPARSED` included, and that a ΔE across levels is invalid. In every report: the check compares route words only; the user confirms one functional, basis, solvent model, dielectric, custom basis/ECP and tuned-omega IOps for all jobs.
8. Report: the branch; the primary ΔE in kcal/mol and its sign; the other units; each `factor` above 1 and its label; every warning of steps 4–7; the written files.

## Results

| printed | next action |
|---|---|
| `Wrote summary: <prefix>_deltaE_summary.txt` and `Wrote: <file>` lines (exit 0) | step 4 |
| `ERROR: Refusing to overwrite existing file <path>. Use --force to overwrite.` (exit 2) | ask "Output files with prefix `<prefix>` already exist. Overwrite them? Allowed answers: yes / choose-new-prefix." and wait; yes → step 3 with `--force`, else with another `--output-prefix` |
| `ERROR: Output paths collide. Use a different --output-prefix or --json-output.` (exit 2) | step 3 with another `--output-prefix` or `--json-output` |
| `ERROR: Manifest does not contain a jobs list.`, `ERROR: Manifest is not a JSON object: <path>` (exit 2) | not a gaussian-deltae manifest: step 1 |
| `ERROR: Output override must look like key=path. …`, `ERROR: Duplicate output override key: <key>`, `ERROR: Empty output override key in …` (exit 2) | the `--output` arguments of step 4 |
| any other `ERROR: <text>` (exit 2) | step 3 again with `--debug`; report the traceback; STOP |
| a usage line (exit 2) | the command |
| `status` `missing_output`, `parse_error`, `no_energy`; `normal_termination` `False` | step 4 |
| `Imaginary frequencies found: <n>; lowest = <f> cm^-1.` | step 5 |
| `No recognizable counterpoise/BSSE summary lines were found.`, `No CP-corrected interaction energy was directly parsed; inspect the Gaussian output.` | the log is no finished `Counterpoise=N` job: report no counterpoise number |

## Options

| option | default | meaning |
|---|---|---|
| `--manifest <manifest>` | — | the gaussian-deltae manifest (required) |
| `--output-dir <dir>` | the folder of each job's file beside the manifest, the manifest's folder, the working folder | where the logs are |
| `--output <key>=<log>` | — | the log of one job; `<key>` is `role:label`, `role_label`, `role` or `label`, first match in that order (repeatable, each key once) |
| `--thermo` (`none`, `zpe`, `enthalpy`, `gibbs`, `all`) | the manifest's `thermo` | electronic plus the named sums |
| `--quantity` (`electronic`, `zpe`, `thermal`, `enthalpy`, `gibbs`) | — | only these (repeatable; `--thermo` is then ignored) |
| `--prefer-correlated` | the last `SCF Done` | the last energy of the highest level among MP2, MP3, CCSD, CCSD(T) that each log prints |
| `--output-prefix`, `--json-output` | the manifest's stem; `<prefix>_deltaE_analysis.json` | the names |
| `--force` | no overwriting | overwrite the tables |
| `--debug` | — | a traceback with an `ERROR` |

## Outputs

All in the working folder.

| file | content |
|---|---|
| `<prefix>_deltaE_summary.txt` | ΔE per quantity in Ha, eV, kcal/mol, kJ/mol; the counterpoise numbers; each component; recommendations; notes |
| `<prefix>_deltaE_components.dat` | per job: role, label, factor, status, output_file, job, energy_label, electronic_Ha, zpe_sum_Ha, enthalpy_Ha, gibbs_Ha, normal_termination, n_imaginary, lowest_freq_cm-1 |
| `<prefix>_deltaE_results.dat` | per quantity: complex_Ha, fragment_sum_Ha, delta_Ha, delta_eV, delta_kcalmol, delta_kJmol (header only in the counterpoise branch) |
| `<prefix>_counterpoise_summary.dat` | the counterpoise branch with its log: CP-corrected total, BSSE, raw and corrected interaction energies |
| `<prefix>_deltaE_warnings.txt` | the notes, when there are any |
| `<prefix>_deltaE_analysis.json` | all of it, with each log's values |

## Limits

| cannot do | use instead |
|---|---|
| build inputs or a manifest; run or submit Gaussian | gaussian-deltae; the user's batch job |
| the energy, frequencies or thermochemistry of one log | gaussian-parse-output |
| interaction curves of a scan | gaussian-scan-analysis |
| repair an imaginary frequency | gaussian-fix-imag |
| an MP4 or QCISD energy (`--prefer-correlated` reads MP2, MP3, CCSD, CCSD(T)) | the log itself |
| the correlated energy (`--prefer-correlated`) of a `Counterpoise=N` log given as a component: its last MP2 or CCSD line is a fragment calculation's | the counterpoise branch (a `counterpoise` manifest) |
