---
name: gaussian-deltae-analysis
description: Assemble final DeltaE / binding / interaction energies from the multiple Gaussian outputs produced by `gaussian-deltae` (Step 4-3). Handles counterpoise (BSSE), explicit fragment definitions, and multi-component complexes.
---

# Step 4-3 Skill: ΔE / Binding Energy / Interaction Energy Analysis

This skill describes how the Gaussian agent should use:

```bash
python 4-3_deltaE_analysis_v2.py
```

to analyze completed Gaussian outputs from the complex/fragment ΔE workflow.

## Accepted production file for this stage

Use:

```text
4-3_deltaE_analysis_v2.py
```

This script reads the JSON manifest written by:

```text
2-5_deltaE_workflow_v6.py
```

and computes final energy differences after Gaussian jobs have finished.

This script does **not** prepare Gaussian inputs and does **not** submit jobs.

## Where Step 4-3 fits in the full workflow

The normal ΔE workflow is:

```text
1_check_structure_connectivity_checked_v10.py
→ 2_prepare_gaussian_input_v13.py
→ 2-5_deltaE_workflow_v6.py
→ Gaussian jobs run externally
→ 4-3_deltaE_analysis_v2.py
```

Step 2-5 prepares the Gaussian input files for complex and fragments.

Step 4-3 reads the completed Gaussian `.log` / `.out` files and computes:

```text
ΔE = E(complex) - Σ factor_i × E(fragment_i)
```

## Main use cases

Use this script for:

```text
binding energy
interaction energy
stabilization energy
complexation energy
fragmentation energy
counterpoise / BSSE-corrected interaction energy
thermochemical ΔH / ΔG / ΔZPE when frequency outputs exist
```

## Basic command

```bash
python 4-3_deltaE_analysis_v2.py \
  --manifest complex_deltaE_manifest.json \
  --output-prefix complex_deltaE
```

Typical outputs:

```text
complex_deltaE_deltaE_summary.txt
complex_deltaE_deltaE_components.dat
complex_deltaE_deltaE_results.dat
complex_deltaE_deltaE_warnings.txt
complex_deltaE_deltaE_analysis.json
```

The `.dat` files are tab-delimited.

## Input manifest

The preferred input is the manifest from:

```text
2-5_deltaE_workflow_v6.py
```

Example:

```bash
--manifest dibenzene_deltaE_manifest.json
```

The manifest tells Step 4-3:

```text
workflow type
complex input file
fragment input files
counterpoise mode or normal mode
fragment labels
fragment factors
job type
expected Gaussian input/output names
```

If an output file cannot be found automatically, provide it manually:

```bash
--output complex=complex_opt.log
--output A=fragA_opt.log
--output B=fragB_opt.log
```

or:

```bash
--output fragment:A=fragA_opt.log
```

## Energy definition

The default electronic energy difference is:

```text
ΔE = E_complex - Σ factor_i × E_fragment_i
```

A negative value means:

```text
the complex is lower in energy than the separated fragments
```

with this sign convention.

The script reports ΔE in:

```text
Hartree
eV
kcal/mol
kJ/mol
```

## Fragment factors and identical fragments

Step 2-5 may deduplicate identical optimized fragments.

Example:

```text
complex = A-A-A-A
```

If only one isolated `A` fragment was optimized and the manifest has:

```text
factor = 4
```

then Step 4-3 computes:

```text
ΔE = E(complex) - 4 × E(A)
```

`fragment_duplicate` entries are skipped by design. Their contribution should already be included through the representative fragment factor.

The summary should explicitly state when factor > 1 is used.

## Normal electronic ΔE

Use this when the user wants electronic binding / interaction / stabilization energy only.

Command:

```bash
python 4-3_deltaE_analysis_v2.py \
  --manifest complex_deltaE_manifest.json \
  --output-prefix complex_deltaE
```

The result table should contain:

```text
quantity
complex_Ha
fragment_sum_Ha
delta_Ha
delta_eV
delta_kcalmol
delta_kJmol
```

For ordinary electronic ΔE, `quantity` is:

```text
electronic
```

## Thermochemistry: ΔZPE, ΔH, ΔG

If the user asks for:

```text
ZPE correction
zero-point corrected energy
enthalpy
ΔH
Gibbs free energy
ΔG
thermal correction
```

then frequency outputs must exist for all chemically relevant stationary structures.

Run:

```bash
python 4-3_deltaE_analysis_v2.py \
  --manifest complex_deltaE_manifest.json \
  --thermo gibbs \
  --output-prefix complex_deltaG
```

or:

```bash
python 4-3_deltaE_analysis_v2.py \
  --manifest complex_deltaE_manifest.json \
  --thermo all \
  --output-prefix complex_thermo
```

Supported thermochemistry options:

```text
--thermo zpe
--thermo enthalpy
--thermo gibbs
--thermo all
```

You can also request quantities explicitly:

```bash
--quantity electronic
--quantity zpe
--quantity enthalpy
--quantity gibbs
```

Thermochemical definitions:

```text
ΔZPE = (E+ZPE)_complex - Σ factor_i × (E+ZPE)_fragment_i
ΔH   = H_complex       - Σ factor_i × H_fragment_i
ΔG   = G_complex       - Σ factor_i × G_fragment_i
```

## Frequency and imaginary-frequency policy

For electronic ΔE only:

```text
frequency is not required
```

For ΔG / ΔH / ΔZPE:

```text
frequency is required consistently for the complex and all fragments used in the thermochemical cycle
```

If any optimized structure has imaginary frequencies:

```text
report the imaginary frequency count and lowest frequency
do not treat the thermochemistry as final minimum thermochemistry
```

If the user wants to fix the imaginary frequency:

```text
route the affected Gaussian output through the imaginary-frequency-fixing workflow,
currently 2-2_fix_imaginary_frequency_v4.py
```

Then rerun optimization/frequency and analyze again with Step 4-3.

Important:

```text
Same-geometry fragment SP jobs are normally not stationary points.
Do not interpret thermochemistry for non-stationary extracted fragments unless the user explicitly knows what they are doing.
```

## Counterpoise / BSSE analysis

If the Step 2-5 manifest was generated in counterpoise mode:

```text
--mode counterpoise
--bsse
--counterpoise
```

then Step 4-3 parses the counterpoise Gaussian output instead of computing the normal fragment-sum ΔE.

Command:

```bash
python 4-3_deltaE_analysis_v2.py \
  --manifest dibenzene_cp_deltaE_manifest.json \
  --output-prefix dibenzene_cp
```

The script should report, when available:

```text
counterpoise-corrected total energy
BSSE
raw interaction energy
counterpoise-corrected interaction energy
```

The summary should not say that normal ΔE is missing in counterpoise mode. It should say:

```text
Counterpoise mode active: normal ΔE table was skipped; see CP-corrected interaction energy.
```

If the CP-corrected interaction energy is not confidently parsed, tell the user to inspect the Gaussian output manually.

## Output file detection

By default, Step 4-3 searches for Gaussian outputs based on the input filenames in the manifest.

For input:

```text
complex_opt.com
```

it searches for:

```text
complex_opt.log
complex_opt.out
```

in:

```text
manifest directory
input-file directory
current directory
optional --output-dir
```

Use manual override when needed:

```bash
--output complex=/path/to/complex.log
--output A=/path/to/fragA.log
--output B=/path/to/fragB.log
```

## Normal termination and missing outputs

The script must report:

```text
missing output files
parse errors
missing electronic energy
missing thermochemistry values
absence of Gaussian normal termination
imaginary frequencies
method/basis inconsistency warnings
```

If any required output is missing, do not invent values.

The summary should say that the final ΔE could not be computed if essential energies are missing.

## Method/basis consistency check

Step 4-3 should compare parsed method/basis route tokens across outputs when possible.

If method/basis tokens differ:

```text
warn the user
```

If one or more outputs has an unparsed method/basis token:

```text
report it as UNPARSED
```

Do not silently ignore unparsed method/basis information.

Important: this is a best-effort check only. The user should still ensure all jobs used the same:

```text
functional/method
basis set
solvent/SCRF model
dielectric
custom basis/ECP
tuned-omega IOPs
```

## Correlated energy option

By default, use the final SCF energy.

If the calculation is MP2 / CCSD / related and the user wants correlated energies when parsed, use:

```bash
--prefer-correlated
```

This tells the script to use parsed correlated energies instead of SCF energies when available.

Use this carefully, because all components must use the same comparable energy type.

## Table format

The `.dat` files are tab-delimited.

This is intentional because file paths may contain spaces.

Downstream scripts should parse these files as TSV or split on tabs, not simple spaces.

## JSON output

The script writes JSON by default:

```text
PREFIX_deltaE_analysis.json
```

or a user-specified file:

```bash
--json-output my_deltaE_analysis.json
```

The JSON should include:

```text
manifest path
mode
thermo setting
quantities
component results
delta results
counterpoise results
notes/warnings
written files
```

## Overwrite policy

Existing files are protected.

To overwrite, use:

```bash
--force
```

## Debug mode

Use:

```bash
--debug
```

to print tracebacks for debugging.

## Typical commands

### Electronic binding/interaction energy

```bash
python 4-3_deltaE_analysis_v2.py \
  --manifest complex_deltaE_manifest.json \
  --output-prefix complex_deltaE
```

### Gibbs free energy

```bash
python 4-3_deltaE_analysis_v2.py \
  --manifest complex_deltaE_manifest.json \
  --thermo gibbs \
  --output-prefix complex_deltaG
```

### All thermochemical quantities

```bash
python 4-3_deltaE_analysis_v2.py \
  --manifest complex_deltaE_manifest.json \
  --thermo all \
  --output-prefix complex_thermo
```

### Manual output mapping

```bash
python 4-3_deltaE_analysis_v2.py \
  --manifest complex_deltaE_manifest.json \
  --output complex=complex_opt.log \
  --output A=fragA_opt.log \
  --output B=fragB_opt.log \
  --output-prefix complex_deltaE
```

### Counterpoise / BSSE analysis

```bash
python 4-3_deltaE_analysis_v2.py \
  --manifest dibenzene_cp_deltaE_manifest.json \
  --output-prefix dibenzene_cp
```

### Prefer correlated energy

```bash
python 4-3_deltaE_analysis_v2.py \
  --manifest complex_deltaE_manifest.json \
  --prefer-correlated \
  --output-prefix complex_deltaE_mp2
```

## Connection to Step 2-5

Step 2-5 prepares the inputs and manifest:

```text
2-5_deltaE_workflow_v6.py
```

Step 4-3 requires the completed Gaussian outputs from those inputs.

Do not use Step 4-3 without first generating or providing a valid manifest.

If the manifest says `factor > 1`, Step 4-3 must apply that factor.

If the manifest says `counterpoise = true`, Step 4-3 should parse the counterpoise output and not perform the normal fragment-sum ΔE calculation.

## Connection to Step 4-0

`4-0_parse_gaussian_output_v3.py` is the general Gaussian parser.

Step 4-3 performs ΔE-specific analysis using similar energy and thermochemistry concepts.

If the user asks only:

```text
What is the final energy?
What is the thermal correction?
Does this output have imaginary frequency?
```

then Step 4-0 may be enough.

If the user asks:

```text
What is the binding energy?
What is the interaction energy?
What is ΔG for complex formation?
```

then Step 4-3 is the correct tool.

## Connection to Step 2-2

If imaginary frequencies are found in optimized structures and the user wants to fix them:

```text
use the imaginary-frequency-fixing workflow, currently 2-2_fix_imaginary_frequency_v4.py
```

Then rerun Gaussian and reanalyze with Step 4-3.

## Connection to scan workflows

For scan-based interaction energies, use:

```text
2-6_scan_workflow_v3.py
→ Gaussian scan jobs
→ 4-4_scan_analysis_v4.py
```

Step 4-3 is for one complex/fragment ΔE workflow, not scan-point-by-scan-point PES analysis.

However, Step 4-3 concepts are used in scan interaction-energy analysis:

```text
ΔE_int(R) = E_complex(R) - Σ E_fragment_i(R)
```

For scan interaction-energy curves, Step 4-4 is the better tool.

## What not to do

Do not compute ΔG or ΔH unless frequency data are available for all required stationary species.

Do not treat imaginary-frequency structures as confirmed minima.

Do not compare energies from different method/basis/solvent settings without warning.

Do not count `fragment_duplicate` entries separately if their contribution is already included through representative fragment factors.

Do not claim counterpoise results if no CP-corrected value was confidently parsed.

Do not submit Gaussian jobs from this script.

Do not overwrite outputs unless `--force` is used.

Do not use this script for scan PES analysis; use Step 4-4.

## Current accepted file

```text
4-3_deltaE_analysis_v2.py
```
