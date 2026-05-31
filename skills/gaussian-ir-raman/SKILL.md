---
name: gaussian-ir-raman
description: IR / Raman spectrum and vibrational-activity analysis from a Gaussian `Freq` .log (Step 4-1). Applies method/basis-aware scaling factors from `data/vibrational_scaling.txt` (override via `--scale-factor` or env var `GAUSSIAN_SCALING_DB`). Outputs scaled frequencies, IR/Raman intensities, and Lorentzian/Gaussian-broadened spectra.
---

# Skill: Step 4-1 IR/Raman Spectrum and Vibrational Activity Analysis

This skill describes how the Gaussian agent should use:

```bash
4-1_ir_spectrum_from_gaussian_v2.py
```

to extract IR spectrum data, optionally build a broadened IR spectrum, and optionally classify modes as IR-active and/or Raman-active from a Gaussian frequency output.

## Production file for this stage

Use:

```bash
python 4-1_ir_spectrum_from_gaussian_v2.py
```

Use the local vibrational scaling-factor database:

```text
vibrational_scaling_factors.txt
```

The database path may be supplied with:

```bash
--scaling-db /path/to/vibrational_scaling_factors.txt
```

## Purpose

This script reads a Gaussian frequency `.log/.out` file and extracts the discrete vibrational stick data printed by Gaussian:

```text
Frequencies --
IR Inten    --
Raman Activ --     # only if the Gaussian output contains Raman data
Red. masses --
Frc consts  --
```

It then writes files named from the Gaussian output filename.

For example, for:

```text
test1_opt_02.log
```

it writes:

```text
test1_opt_02_ir_sticks.dat
test1_opt_02_ir_spectrum.dat
test1_opt_02_ir_summary.txt
```

If the user asks for IR/Raman activity classification, it also writes:

```text
test1_opt_02_ir_raman_activity.txt
```

If the user requests a plot and matplotlib is available, it may also write:

```text
test1_opt_02_ir_spectrum.png
```

## User-facing behavior

The user should be able to ask natural-language questions such as:

```text
Make the IR spectrum from this Gaussian log.
```

```text
Make the IR spectrum and apply the frequency scaling factor.
```

```text
Tell me which modes are IR active and which are Raman active.
```

```text
Generate the broadened IR spectrum using HWHM = 4 cm-1.
```

The final agent should translate these requests into backend calls. Ordinary users should not need to manually provide all command-line options.

## Important scientific meaning

Gaussian does not store a smooth IR plot in the `.log` file. Gaussian prints discrete normal-mode frequencies and intensities. A plotted IR spectrum is reconstructed by broadening the stick peaks.

For IR:

```text
IR active means the vibration changes the molecular dipole moment.
```

For Raman:

```text
Raman active means the vibration changes the molecular polarizability.
```

The script classifies activity using numerical thresholds:

```text
IR active    if IR intensity > ir_threshold
Raman active if Raman activity > raman_threshold
```

Default thresholds:

```text
IR threshold    = 1.0 km/mol
Raman threshold = 1.0 A^4/amu
```

The user can choose stricter or looser thresholds.

## Raman data requirement

To classify Raman-active modes, the Gaussian output must contain:

```text
Raman Activ --
```

If Raman data are missing, the activity table should still be written if requested, but Raman activity should be marked as not available.

In that case, the agent should tell the user that a Raman frequency calculation is needed. The corresponding input should be prepared using the frequency workflow with Raman enabled:

```bash
python 2-1_freq_workflow_v7.py \
  --input-com molecule.com \
  --request "Raman frequency" \
  --raman \
  --write
```

or from an optimized output/checkpoint:

```bash
python 2-1_freq_workflow_v7.py \
  --optimized-output molecule_opt.log \
  --raman \
  --write
```

This should produce a Gaussian route containing Raman frequency options, for example:

```text
#P method/basis Freq=Raman
```

or, for multiple frequency options:

```text
#P method/basis Freq=(Raman,VCD)
```

Do not ask the user to manually coordinate this between scripts. The agent should know that Raman activity classification requires Raman activity in the output, and that `2-1_freq_workflow_v7.py` is the correct input-generation tool for creating a Raman frequency job.

## Basic backend commands

Basic IR spectrum extraction:

```bash
python 4-1_ir_spectrum_from_gaussian_v2.py test1_opt_02.log
```

Use vibrational scaling factor from the local database:

```bash
python 4-1_ir_spectrum_from_gaussian_v2.py test1_opt_02.log \
  --use-scaling-factor
```

Use an explicit scale factor:

```bash
python 4-1_ir_spectrum_from_gaussian_v2.py test1_opt_02.log \
  --scale-factor 0.961
```

Write IR/Raman activity classification table:

```bash
python 4-1_ir_spectrum_from_gaussian_v2.py test1_opt_02.log \
  --write-activity-table
```

Write activity table with custom thresholds:

```bash
python 4-1_ir_spectrum_from_gaussian_v2.py test1_opt_02.log \
  --write-activity-table \
  --ir-threshold 0.01 \
  --raman-threshold 0.01
```

Make a PNG plot if matplotlib is available:

```bash
python 4-1_ir_spectrum_from_gaussian_v2.py test1_opt_02.log \
  --use-scaling-factor \
  --hwhm 4 \
  --x-min 400 \
  --x-max 4000 \
  --step 1 \
  --plot
```

## Output files

Default output names use the input basename.

For `test1_opt_02.log`:

```text
test1_opt_02_ir_sticks.dat
```

Contains discrete mode data:

```text
mode
frequency_cm-1
scaled_frequency_cm-1
IR_intensity_km_mol
reduced_mass_amu
force_constant_mDyne_per_A
raman_activity_A4_per_amu
```

```text
test1_opt_02_ir_spectrum.dat
```

Contains the broadened IR spectrum:

```text
wavenumber_cm-1
broadened_IR_intensity
```

```text
test1_opt_02_ir_summary.txt
```

Contains route, method, basis, scale factor, HWHM, number of modes, imaginary modes, Raman availability, thresholds, and saved-file list.

```text
test1_opt_02_ir_raman_activity.txt
```

Written only when requested with `--write-activity-table`. Contains:

```text
mode
frequency_cm-1
scaled_frequency_cm-1
IR_intensity_km_mol
Raman_activity_A4_per_amu
IR_active
Raman_active
activity_label
```

Activity labels:

```text
IR + Raman active
IR active only
Raman active only
inactive by thresholds
IR active; Raman not available
IR inactive by threshold; Raman not available
```

## Frequency scaling factors

If the user asks to apply a scaling factor, use:

```bash
--use-scaling-factor
```

The script should look up the method/basis pair in:

```text
vibrational_scaling_factors.txt
```

The database supports aliases. For example, `6-31G(d,p)` may map to a NIST-style `6-31G**` entry if the alias is listed.

If no match is found, do not guess. Report that no scaling factor was applied and ask whether the user wants to provide one explicitly.

The user can manually provide:

```bash
--scale-factor <value>
```

## Broadening policy

The broadened IR spectrum is a plotting reconstruction from discrete Gaussian stick data.

Default:

```text
line shape = gaussian
HWHM = 4 cm-1
x range = 0 to 4000 cm-1
step = 1 cm-1
```

If the user says peak half-width at half-height, use HWHM directly:

```bash
--hwhm <value>
```

If the user gives FWHM, use:

```bash
--fwhm <value>
```

The script internally uses:

```text
HWHM = FWHM / 2
```

## Imaginary frequencies

By default, negative/imaginary frequencies are excluded from the broadened IR spectrum.

If the user explicitly wants them included, use:

```bash
--include-imaginary
```

The stick file and activity table may still list the imaginary modes for completeness.

## Relation to other workflow scripts

Use `2-1_freq_workflow_v7.py` before this script when the user needs to generate a frequency or Raman frequency Gaussian input.

Use `4-0_parse_gaussian_output_v3.py` for general Gaussian output parsing, energies, thermochemistry, HOMO/LUMO, charges, final geometry, and optimization/frequency status.

Use `4-1_ir_spectrum_from_gaussian_v2.py` specifically for IR/Raman spectra and mode activity classification.

## Do not overclaim

The activity classification is threshold-based. Do not claim that a mode is strictly forbidden unless the calculation symmetry and intensities support that statement.

For centrosymmetric molecules, the mutual exclusion rule may apply, but only mention it carefully and only when appropriate.
