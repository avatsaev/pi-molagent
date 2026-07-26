---
name: gaussian-ir-raman
description: Build IR / Raman stick data, a broadened IR spectrum, and a mode-by-mode IR/Raman activity table from a finished Gaussian frequency .log/.out. Use when the user says IR spectrum, infrared spectrum, Raman spectrum, vibrational spectrum, vibrational modes, "which modes are IR active", "which modes are Raman active", stick spectrum, broadened spectrum, peak width, HWHM, FWHM, Lorentzian or Gaussian broadening, frequency scaling factor, scaled frequencies, or "plot the IR from this Gaussian log". Reads an existing log only; it never runs Gaussian and never submits a job.
---

# gaussian-ir-raman

Produces, from one Gaussian `Freq` output: `<prefix>_ir_sticks.dat` (per-mode
frequencies, scaled frequencies, IR intensities, Raman activities),
`<prefix>_ir_spectrum.dat` (broadened spectrum on a wavenumber grid),
`<prefix>_ir_summary.txt`, and on request `<prefix>_ir_raman_activity.txt` and
`<prefix>_ir_spectrum.png`.

## When to use

- The user has a completed Gaussian frequency `.log`/`.out` and asks for an IR
  spectrum, a Raman spectrum, scaled frequencies, a broadened/plotted spectrum,
  or a list of IR-active / Raman-active modes.
- The user asks to apply a vibrational frequency scaling factor to Gaussian
  frequencies.

Do NOT use when:
- No frequency job has been run yet, or a `Freq` input must be written → use
  `gaussian-freq` (and `gaussian-input-builder` before it if no input exists).
- The log contains imaginary frequencies and the user wants the geometry
  repaired → use `gaussian-fix-imag`, then come back here.
- The user wants status, SCF energy, thermochemistry, ZPE, HOMO/LUMO, charges,
  or the final geometry → use `gaussian-parse-output`.
- The log is a TDDFT job and the user wants UV-vis → use
  `gaussian-tddft-analysis`.

## Dependencies

| need | molagent.json key | resolved via |
|---|---|---|
| Python 3 (stdlib only) | `binaries.python` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python` |
| matplotlib (ONLY for `--plot`) | `binaries.python` (the interpreter must provide it) | imported inside the script at plot time; absent → no PNG, no error |
| scaling-factor database | none — bundled at `data/vibrational_scaling.txt` | script default, or `$GAUSSIAN_SCALING_DB`, or `--scaling-db <path>` |

The script reads no config file. Everything except the interpreter is either a
CLI flag or the bundled data file. This skill never runs Gaussian and never
submits a job, so scheduler and Gaussian-binary keys in `molagent.json` are
irrelevant here.

## Inputs / outputs

Input: exactly one Gaussian `.log` / `.out` from a `Freq` (or `Opt Freq`) job
that printed `Frequencies --` and `IR Inten --` lines. Raman columns exist only
if the job used `Freq=Raman` (or `ROA`).

Outputs are written to the **current working directory**, named from
`--output-prefix`; the default prefix is the log's basename without its
extension, so the log's own directory is NOT used. `cd` to the desired output
directory first, or pass a path in `--output-prefix`.

| artifact | written |
|---|---|
| `<prefix>_ir_sticks.dat` | always |
| `<prefix>_ir_spectrum.dat` | always |
| `<prefix>_ir_summary.txt` | always |
| `<prefix>_ir_raman_activity.txt` | only with `--write-activity-table` |
| `<prefix>_ir_spectrum.png` | only with `--plot` AND matplotlib importable |

Column order in `<prefix>_ir_sticks.dat`:
`mode frequency_cm-1 scaled_frequency_cm-1 IR_intensity_km_mol reduced_mass_amu force_constant_mDyne_per_A raman_activity_A4_per_amu`

Column order in `<prefix>_ir_raman_activity.txt`:
`mode frequency_cm-1 scaled_frequency_cm-1 IR_intensity_km_mol Raman_activity_A4_per_amu IR_active Raman_active activity_label`

`activity_label` is exactly one of: `IR + Raman active`, `IR active only`,
`Raman active only`, `inactive by thresholds`, `IR active; Raman not available`,
`IR inactive by threshold; Raman not available`.

## Procedure

Run every command below from any working directory; outputs land in the
current working directory (`cd` there first if a specific output location is
wanted). The script itself is always invoked by its full package path, so cwd
never affects whether the script is found.

### 0. Set the working variables

```bash
LOG="/absolute/path/to/the/gaussian_freq.log"
PREFIX="$(basename "$LOG")"
PREFIX="${PREFIX%.*}"
SCRIPT="$MOLAGENT_PKG_ROOT/skills/gaussian-ir-raman/scripts/ir_spectrum.py"
```

CHECK: `test -f "$LOG"` exits `0`, `test -f "$SCRIPT"` exits `0`, and `$PREFIX`
is non-empty.
ON FAIL: fix the path in `LOG` (it must be absolute) or confirm
`$MOLAGENT_PKG_ROOT` is set in the environment; do not proceed to step 1 until
both files resolve.

If the user requests a different output prefix, overwrite `PREFIX` with that
exact string now — every later step uses `$PREFIX`, and step 5 must pass it
via `--output-prefix "$PREFIX"`.

### 1. Confirm the log really contains frequency data

```bash
grep -c "Frequencies --" "$LOG"
grep -c "IR Inten" "$LOG"
```

CHECK: both counts are `>= 1`.
ON FAIL: STOP. Tell the user the file is not a Gaussian frequency output with IR
intensities and that a `Freq` job must be built with `gaussian-freq` and run
first. Do not run the script.

### 2. Decide whether Raman data are present

```bash
grep -c "Raman Activ --" "$LOG"
```

- count `>= 1` → Raman activities are available; continue.
- count `== 0` AND the user did not ask about Raman → continue; report later that
  Raman is not available.
- count `== 0` AND the user asked which modes are Raman active → tell the user
  verbatim: "This log has no Raman activities. Raman classification needs a
  Gaussian job run with `Freq=Raman`. Build that input now?" Allowed answers:
  `yes` → hand off to `gaussian-freq` with `--raman` (that skill writes the
  input; it does not run Gaussian), then stop here until the new log exists;
  `no` → continue and mark every Raman column `NA`.

### 3. Choose the scale-factor mode (exactly one)

Apply the first matching rule:

1. The user gave a numeric scale factor → `--scale-factor <value>`.
2. The user said "apply the scaling factor" / "scaled frequencies" without a
   number → `--use-scaling-factor`.
3. Neither → pass no scaling flag; scale factor stays `1.0`.

`--scale-factor` always wins if both are passed. Never invent a scale factor.

CHECK: at most one of the two flags is in the command being built.
ON FAIL: drop `--use-scaling-factor` and keep the user's explicit number.

### 4. Convert the user's peak-width wording to a flag

| user wording | flag |
|---|---|
| half width at half height / half maximum, HWHM, "width 4" | `--hwhm <value>` |
| full width at half maximum, FWHM | `--fwhm <value>` (script sets `hwhm = fwhm / 2`) |
| nothing said | omit both → `--hwhm 4.0` |
| "Lorentzian" | `--line-shape lorentzian` |
| "Gaussian line shape" / nothing said | `--line-shape gaussian` |
| "intensities are areas" / "normalized peaks" | `--intensity-mode area` |

CHECK: `--hwhm` and `--fwhm` are not both present, and the numeric value is
`> 0`.
ON FAIL: ask the user: "Is that number HWHM or FWHM, in cm^-1?" Allowed answers:
`HWHM` or `FWHM`.

### 5. Run the extraction

```bash
python3 "$SCRIPT" "$LOG" [scale flag] [width flags] \
  [--x-min 0] [--x-max 4000] [--step 1] --output-prefix "$PREFIX"
```

Add `--write-activity-table` in this same call whenever the user asked which
modes are IR or Raman active. Add `--plot` in this same call whenever the user
asked for a figure. Do not run the script twice for the same log.

CHECK: exit code `0`, stdout contains `Gaussian IR spectrum files written`, and
`${PREFIX}_ir_sticks.dat`, `${PREFIX}_ir_spectrum.dat`, `${PREFIX}_ir_summary.txt`
all exist.
ON FAIL:
- `Input file not found: <path>` → re-check `$LOG`; ask the user for the absolute
  path.
- `No frequency/IR intensity blocks were found. Make sure this is a Gaussian Freq
  output with IR intensities.` → step 1 was skipped or the job did not finish the
  frequency stage. STOP; do not retry with other flags.
- `ValueError: step must be positive` / `x-max must be larger than x-min` /
  `HWHM must be positive` → fix the offending numeric flag and re-run.

### 6. Verify the scale factor that was actually applied

Only if step 3 chose `--use-scaling-factor`.

```bash
grep -E "^(Method|Basis|Scale factor|Scale source)" "${PREFIX}_ir_summary.txt"
```

CHECK: `Scale factor` is not `1.0` and `Scale source` does NOT contain
`no scaling applied`.
ON FAIL, match the `Scale source` text:
- `method/basis not detected from route` → the route in the log has no
  `method/basis` token (e.g. `Gen`/`GenECP`, or a split route). Report it and ask
  the user: "No method/basis could be read from the log route. Give an explicit
  scale factor, or proceed unscaled?" Allowed answers: a number → re-run step 5
  with `--scale-factor <number>`; `unscaled` → re-run step 5 with no scale flag.
- `no exact scaling-factor match for <method>/<basis>` → lookup is exact-match
  only (Gaussian `R`/`U`/`RO` SCF prefixes are stripped from `<method>` before
  matching, and aliases such as `6-31G(d,p)` → `6-31G**` are handled inside the
  database, but there is no fuzzy matching beyond that). Do NOT guess a value.
  Ask the same question as above.
- `scaling database not found (<path>)` → re-run step 5 adding
  `--scaling-db "$MOLAGENT_PKG_ROOT/skills/gaussian-ir-raman/data/vibrational_scaling.txt"`.

### 7. Check for imaginary modes before presenting the spectrum

```bash
grep -E "^(Total modes parsed|Modes used for spectrum|Imaginary modes|Raman activity available)" "${PREFIX}_ir_summary.txt"
```

CHECK: `Imaginary modes` is `0`.
ON FAIL (`Imaginary modes` `> 0`): the geometry is not a minimum. Report the
count to the user and state that the imaginary modes are excluded from the
broadened spectrum (they are still listed in the stick file and activity table).
Recommend `gaussian-fix-imag` to repair the geometry and re-run the frequency
job before the spectrum is used as a result. Include imaginary modes in the
broadened spectrum only if the user explicitly asks — re-run step 5 with
`--include-imaginary`.

### 8. Activity thresholds — only if an activity table was requested

Defaults are `--ir-threshold 1.0` (km/mol) and `--raman-threshold 1.0`
(A^4/amu). A mode is active when its intensity is strictly greater than the
threshold.

- The user asks for weak/all modes → re-run step 5 with
  `--write-activity-table --ir-threshold 0.01 --raman-threshold 0.01`.
- The user asks for only strong modes → re-run step 5 with the user's numbers.

CHECK: `${PREFIX}_ir_raman_activity.txt` exists and its header line
`# IR active threshold = IR_intensity_km_mol > <value>` shows the intended value.
ON FAIL: re-run step 5 with `--write-activity-table` and the threshold flags.

### 9. Confirm the plot — only if `--plot` was used

```bash
ls -l "${PREFIX}_ir_spectrum.png"
```

CHECK: the file exists.
ON FAIL: matplotlib is not importable by this interpreter — the script skips the
figure silently and still exits `0`. Tell the user no PNG was produced and that
`<prefix>_ir_spectrum.dat` (two columns: `wavenumber_cm-1`,
`broadened_IR_intensity`) can be plotted with any tool. Never claim a plot was
made without this check passing.

### 10. Report

State: the input log; `Method`/`Basis` as parsed from the route; the scale factor
and its `Scale source` verbatim; line shape, HWHM, grid range and step; total
modes, modes used for the spectrum, imaginary modes; whether Raman activity was
available; the thresholds used; and the full list of files written.

## Defaults

| item | default | override |
|---|---|---|
| output prefix | log basename without extension, written into the CWD | `--output-prefix` |
| scale factor | `1.0`, source `no scaling requested` | `--use-scaling-factor` or `--scale-factor` |
| scaling database | `data/vibrational_scaling.txt` inside this skill | `$GAUSSIAN_SCALING_DB`, or `--scaling-db` |
| line shape | `gaussian` | `--line-shape lorentzian` |
| HWHM | `4.0` cm^-1 | `--hwhm`, or `--fwhm` (sets `hwhm = fwhm/2`) |
| grid minimum | `0.0` cm^-1 | `--x-min` |
| grid maximum | `4000.0` cm^-1 | `--x-max` |
| grid step | `1.0` cm^-1 | `--step` |
| imaginary modes in broadened spectrum | excluded | `--include-imaginary` |
| intensity treatment | `height` | `--intensity-mode area` |
| activity table | not written | `--write-activity-table` |
| IR active threshold | `1.0` km/mol | `--ir-threshold` |
| Raman active threshold | `1.0` A^4/amu | `--raman-threshold` |
| PNG plot | not written | `--plot` |

## Limits

- The broadened spectrum is a plotting reconstruction from discrete Gaussian
  stick data; Gaussian stores no continuous spectrum. Never present it as raw
  Gaussian output.
- Frequencies are harmonic unless the job itself was anharmonic. Do not describe
  them as experimental or anharmonic.
- Activity classification is threshold-based only. Never state that a mode is
  symmetry-forbidden. Mention the mutual-exclusion rule only for a
  centrosymmetric molecule, and only when the user asks about it.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `Input file not found: <path>` | wrong/relative log path | ask the user for the absolute `.log` path |
| `No frequency/IR intensity blocks were found...` | log is not a `Freq` job, or the job died before the frequency stage | STOP; build/run a frequency job via `gaussian-freq`; do not retry with flags |
| `Scale source` contains `no scaling applied` | method/basis not in the database, or not parsable from the route | step 6: ask for an explicit `--scale-factor` or proceed unscaled |
| `Scale source` contains `scaling database not found` | `$GAUSSIAN_SCALING_DB` points at a missing file | re-run with `--scaling-db "$MOLAGENT_PKG_ROOT/skills/gaussian-ir-raman/data/vibrational_scaling.txt"` |
| `Method : not found` / `Basis : not found` in the summary | route uses `Gen`/`GenECP` or has no `method/basis` token | scaling lookup is impossible; use `--scale-factor` or run unscaled |
| Raman columns are `NA` | job had no `Freq=Raman` | rebuild the input with `gaussian-freq --raman` and re-run Gaussian |
| `Imaginary modes` `> 0` | geometry is a saddle point | `gaussian-fix-imag`, re-run the frequency job, then repeat this skill |
| no PNG after `--plot`, exit code still `0` | matplotlib not importable | report it; give the user `<prefix>_ir_spectrum.dat` to plot elsewhere |
| `ValueError: step must be positive` / `x-max must be larger than x-min` / `HWHM must be positive` | bad numeric flag | correct the flag and re-run step 5 |
| output files appear in an unexpected directory | prefix defaults to the log basename, written into the CWD | `cd` to the target directory, or pass a path in `--output-prefix` |
