---
name: gaussian-ir-raman
description: Build IR and Raman spectra from a finished Gaussian frequency log - stick data, a broadened IR spectrum, a mode-by-mode IR/Raman activity table and a PNG plot, with an optional frequency scaling factor. Use when the user says IR spectrum, infrared spectrum, Raman spectrum, Raman activities, vibrational modes, which modes are IR active, which modes are Raman active, stick spectrum, broadened spectrum, peak width, HWHM, FWHM, Lorentzian or Gaussian broadening, frequency scaling factor, scaled frequencies, or plot the IR from this Gaussian log.
metadata:
  optional: matplotlib
---

# gaussian-ir-raman

Writes `<prefix>_ir_sticks.dat`, `<prefix>_ir_spectrum.dat` and `<prefix>_ir_summary.txt`, on request `<prefix>_ir_raman_activity.txt` and `<prefix>_ir_spectrum.png`, into the working folder from one Gaussian frequency log; it never runs Gaussian and never changes the log. The log is read with gaussian-parse-output's reader; the values, the scaling lookup and the line shapes are in `references/spectrum.md`.

## Inputs

| input | from | default |
|---|---|---|
| `<log>`: a Gaussian `.log`/`.out` of a `Freq` or `Opt Freq` job with `Frequencies --` and `IR Inten --` lines; Raman activities only from `Freq=Raman` | file | — |
| the scale factor: a number, the database's for the log's method/basis, or none | user | none (1.0) |
| the peak width (HWHM or FWHM, cm^-1), the line shape, the grid | user | HWHM 4.0, gaussian, 0 to 4000 step 1 |
| the activity table and its thresholds; a PNG | user | none; 1.0 km/mol, 1.0 A^4/amu; none |
| the scaling database | default | `$GAUSSIAN_SCALING_DB`, else `data/vibrational_scaling.txt` of this skill |
| `<python>`: the Python that runs the script, with matplotlib for `--plot` | config | what `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python` prints: `binaries.python`, else `$PI_STUDIO_PYTHON`, else `python3` |

## Steps

1. Check the log: `grep -c "Frequencies --" <log>` and `grep -c "IR Inten" <log>` both print 1 or more; else STOP and tell the user the file is not a Gaussian frequency output with IR intensities: a `Freq` job is built with gaussian-freq and run first.
2. `grep -c "Raman Activ --" <log>`: 1 or more → Raman activities are there. 0 and the user asked which modes are Raman active → ask "This log has no Raman activities. Raman classification needs a Gaussian job run with `Freq=Raman`. Build that input now?" and wait; yes → gaussian-freq with `--raman`, then STOP until the new log exists; no → go on (the Raman columns stay empty, `NA` in the table). 0 and no Raman question → go on.
3. The scale factor, the first rule that fits: the user gave a number → `--scale-factor <s>`; the user said "apply the scaling factor" or "scaled frequencies" without a number → `--use-scaling-factor`; neither → no scaling flag (1.0). A scale factor comes only from the user or the database.
4. The user's wording as flags: HWHM, half width at half height, "width 4" → `--hwhm <w>`; FWHM, full width at half maximum → `--fwhm <w>`; Lorentzian → `--line-shape lorentzian`; "intensities are areas", "normalized peaks" → `--intensity-mode area`; a range or a step → `--x-min`, `--x-max`, `--step`; "which modes are IR or Raman active" → `--write-activity-table` (weak or all modes: `--ir-threshold 0.01 --raman-threshold 0.01`; only strong: the user's numbers); a figure → `--plot`. A width without HWHM or FWHM: ask "Is that number HWHM or FWHM, in cm^-1?" and wait.
5. Run once, in the folder where the files go (or `--output-prefix <path>/<name>`):

   ```bash
   <python> $MOLAGENT_SKILLS/gaussian-ir-raman/scripts/ir_spectrum.py <log> <flags of steps 3-4>
   ```

   Check `Gaussian IR spectrum files written` and the files under `Saved files:`; with `--write-activity-table`, `grep "^# IR active threshold" <prefix>_ir_raman_activity.txt` shows the threshold asked for.
6. With `--use-scaling-factor`, by the `Scale factor :` line: a factor with `(<database file>: <source>)` → step 7. `scaling database not found (<path>)` or `scaling database has no entries (<path>)` → tell the user; step 5 with `--scaling-db <the file the user names>`, else `--scaling-db $MOLAGENT_SKILLS/gaussian-ir-raman/data/vibrational_scaling.txt`. `method/basis not detected from route` → ask "No method/basis could be read from the log route. Give an explicit scale factor, or proceed unscaled?" and wait; `no exact scaling-factor match for <method>/<basis>` (the lookup is exact, `references/spectrum.md`) → ask "The scaling database has no factor for <method>/<basis>. Give an explicit scale factor, or proceed unscaled?" and wait. A number → step 5 with `--scale-factor <number>` in place of `--use-scaling-factor`; unscaled → step 7.
7. `Imaginary    :` above 0: the geometry is not a minimum; the imaginary modes are in the sticks and the table, not in the spectrum; offer gaussian-fix-imag and a new frequency job before the spectrum is used. `--include-imaginary` only when the user asks for it.
8. An `Overflow     :` line: Gaussian printed those Raman activities as `************` (above 9999999.9999 A^4/amu, too wide for its field); tell the user their values are not in the log and the files show `************`.
9. With `--plot`: `- IR plot: <prefix>_ir_spectrum.png` under `Saved files:` → the figure: show it: when the tool `show_figure` is among your tools, call it once per PNG (`path` the PNG, `script` this skill's script, `data` the table it plots, a short `title`, a plain-text `caption`; `look: false` after the first); without it, give each PNG's absolute path. no such line → matplotlib does not import in this Python: tell the user no PNG was made and `<prefix>_ir_spectrum.dat` (`wavenumber_cm-1`, `broadened_IR_intensity`) plots with any tool.
10. Report in one message: the log; `Method/basis`; the scale factor and its source as printed; line shape, HWHM, grid; modes parsed, imaginary modes; Raman available or not; the thresholds; every file under `Saved files:`. Say that the broadened spectrum is a reconstruction from the sticks, the frequencies harmonic (unless the job was anharmonic), and the activities set by thresholds, not by symmetry.

## Results

| printed | next action |
|---|---|
| `Gaussian IR spectrum files written` (exit 0) | step 6 |
| `Scale factor : <s> (vibrational_scaling.txt: <source>)`, `(user-provided --scale-factor)`, `(no scaling requested)` | report it |
| `Scale factor : 1.0 (method/basis not detected from route; no scaling applied)` or `(no exact scaling-factor match for <method>/<basis> in <db>; no scaling applied)` | step 6, the question |
| `Scale factor : 1.0 (scaling database not found (<path>); …)` or `(scaling database has no entries (<path>); …)` | step 6 |
| `Imaginary    : <n>`, n above 0 | step 7 |
| `Overflow     : <n> Raman activities printed as ************ by Gaussian …` | step 8 |
| `ERROR: Input file not found: <path>` (exit 1) | ask the user for the path of the log and wait |
| `ERROR: No frequency/IR intensity blocks were found. …` (exit 1) | STOP: not a frequency log, or the job died before its frequencies; gaussian-freq |
| `ERROR: Gaussian printed ************ for the frequency or IR intensity of mode <n>: …` (exit 1) | STOP: report it; no IR spectrum from this log |
| `ERROR: step must be positive`, `ERROR: x-max must be larger than x-min`, `ERROR: HWHM must be positive`, `ERROR: <name> must be a finite number` (x-min, x-max, step, HWHM, scale factor, IR threshold or Raman threshold; exit 1) | correct that flag, step 5 |
| `ERROR: [Errno …] …` (exit 1) | the log is a folder, or the folder of `--output-prefix` does not exist: correct the path, step 5 |
| exit 2 and `usage: ir_spectrum.py …` | an option or value the script does not take (line shape, intensity mode, a number): correct it |

## Options

| option | default | meaning |
|---|---|---|
| `<log>` | — | the frequency log |
| `--output-prefix <p>` | the log's name without extension, in the working folder | the files `<p>_ir_*`; a path puts them there |
| `--scale-factor <s>` | — | every frequency times `<s>`; wins over `--use-scaling-factor` |
| `--use-scaling-factor` | off | the factor of the route's method/basis in the database |
| `--scaling-db <file>` | `$GAUSSIAN_SCALING_DB`, else `data/vibrational_scaling.txt` | the database; a given file is the only one tried |
| `--line-shape gaussian` or `lorentzian` | `gaussian` | the peak shape |
| `--hwhm <w>`, `--fwhm <w>` | `4.0` cm^-1, — | the half width; `--fwhm` wins: hwhm = fwhm/2 |
| `--x-min`, `--x-max`, `--step` | `0.0`, `4000.0`, `1.0` cm^-1 | the grid |
| `--include-imaginary` | off | imaginary modes in the spectrum too |
| `--intensity-mode height` or `area` | `height` | the IR intensity as peak height or peak area |
| `--write-activity-table` | off | write `<prefix>_ir_raman_activity.txt` |
| `--ir-threshold`, `--raman-threshold` | `1.0` km/mol, `1.0` A^4/amu | active: strictly greater |
| `--plot` | off | write the PNG when matplotlib imports |

## Outputs

| file | content |
|---|---|
| `<prefix>_ir_sticks.dat` | `# source_log`, `route`, `method`, `basis`, `scale_factor`, `scale_source`; one row per mode: `mode frequency_cm-1 scaled_frequency_cm-1 IR_intensity_km_mol reduced_mass_amu force_constant_mDyne_per_A raman_activity_A4_per_amu` (empty: not in the log) |
| `<prefix>_ir_spectrum.dat` | `wavenumber_cm-1 broadened_IR_intensity` on the grid |
| `<prefix>_ir_summary.txt` | route, method, basis, scale factor and source, line shape, width, grid, mode counts, Raman available, thresholds, `Saved files`, notes |
| `<prefix>_ir_raman_activity.txt` | `mode frequency_cm-1 scaled_frequency_cm-1 IR_intensity_km_mol Raman_activity_A4_per_amu IR_active Raman_active activity_label` (`references/spectrum.md`, Activity) |
| `<prefix>_ir_spectrum.png` | the broadened IR spectrum, 1600x1000 pixels |

## Limits

| cannot do | use instead |
|---|---|
| run or submit Gaussian; a `Freq` or `Freq=Raman` input | the user's batch job; gaussian-freq |
| repair imaginary modes | gaussian-fix-imag |
| a broadened Raman spectrum (Raman activities are sticks and table only) | — |
| energies, thermochemistry, ZPE, HOMO/LUMO, charges, the final geometry; UV-vis | gaussian-parse-output; gaussian-tddft-analysis |
| several frequency jobs in one log (their modes are read one after another) | one job per log |
| a mode called symmetry-forbidden; the mutual-exclusion rule (only for a centrosymmetric molecule, when the user asks) | — |
