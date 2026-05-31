---
name: gaussian-tddft-analysis
description: TDDFT / TDA output analysis (Step 4-2). UV-vis spectrum with user broadening, MO contributions per excited state, oscillator strengths, multi-calculation comparison, and optimised-state energies. Consumes .log files produced by `gaussian-tddft`.
---

# Step 4-2 Skill: TDDFT/TDA Output Analysis, UV-Vis Spectra, Multi-Calculation Comparison, and Optimized-State Energies

This skill describes how the Gaussian agent should use:

```bash
python 4-2_tddft_analysis_v5.py
```

to analyze Gaussian TDDFT/TDA output files and compare multiple TDDFT/TDA calculations.

## Accepted production file for this stage

Use:

```text
4-2_tddft_analysis_v5.py
```

This script is for **analysis of completed Gaussian TDDFT/TDA `.log` or `.out` files**. It does not prepare Gaussian input files and does not submit jobs.

## v5 safety and robustness updates

The v5 script includes these required behavior rules:

```text
1. Prefer the last TD/TDA route in multi-job Gaussian logs.
   Do not report an earlier GS Opt route as the TDDFT route.

2. Parse TDDFT coefficients and excitation values with permissive float handling.
   Accept values such as 1, -1, 5D-01, 1.0E+00.

3. Duplicate --excited-opt labels are forbidden.
   Example: --excited-opt S1=a.log --excited-opt S1=b.log must stop.

4. --adiabatic requires --gs-reference.
   Do not write an adiabatic table full of NA values.

5. Mutually exclusive modes must stop cleanly.
   Do not combine --compare with --excited-opt, --adiabatic, --gs-reference, or a positional logfile.

6. JSON output must list all written files, including itself and the summary.

7. --json-output cannot point to the same path as the summary text file.

8. Existing outputs are protected by default; use --force to overwrite.

9. If an optimized-state TD total energy is missing, print NA, not Python None.

10. Use --debug to show traceback for debugging, including plot-related failures where possible.
```


Upstream script:

```text
2-4_excited_state_calculation_v4.py
```

prepares TDDFT/TDA Gaussian input files.

## Main purposes

The script can:

```text
1. Analyze one TDDFT/TDA output.
2. Extract S1, S2, ... and T1, T2, ... state tables.
3. Calculate dominant orbital-transition percentages from TDDFT coefficients.
4. Write UV-Vis stick and broadened spectra from singlet states.
5. Plot energy-axis and wavelength-axis UV-Vis spectra.
6. Compare multiple TDDFT/TDA outputs, such as B3LYP vs wB97XD vs M06-2X.
7. Compare solvent calculations, such as gas vs methanol vs acetone.
8. Write all-together and pairwise comparison tables/plots.
9. Extract final optimized TDDFT/TDA excited-state energies from TD/TDA Opt outputs.
10. Compute adiabatic excitation energies using a same-level GS optimized reference output.
11. Compute excited-state energy differences such as S2-S1 or T2-T1 from optimized-state outputs.
```

## Single-file analysis

Basic extraction:

```bash
python 4-2_tddft_analysis_v5.py molecule_tddft.log
```

This writes:

```text
molecule_tddft_tddft_summary.txt
molecule_tddft_tddft_states.dat
```

UV-Vis data and normalized energy/wavelength plots:

```bash
python 4-2_tddft_analysis_v5.py molecule_tddft.log --uvvis --plot
```

This writes files such as:

```text
molecule_tddft_uvvis_sticks.dat
molecule_tddft_uvvis_spectrum.dat
molecule_tddft_uvvis_spectrum_wavelength.dat
molecule_tddft_uvvis_spectrum_energy_normalized.png
molecule_tddft_uvvis_spectrum_wavelength_normalized.png
```

Extra transition-property summary:

```bash
python 4-2_tddft_analysis_v5.py molecule_tddft.log --write-extra-summary
```

This writes:

```text
molecule_tddft_tddft_extra_summary.txt
```

## State summary format

Do not include a redundant `family` column. The state label already identifies the family:

```text
S1, S2, S3 = singlet states
T1, T2, T3 = triplet states
```

Use this compact format:

```text
# state gaussian_state energy_eV wavelength_nm oscillator_strength Orbital_involved
S1 1 4.560600 271.860000 0.406500 (H->L: 96.3%)
S2 2 5.629200 220.250000 0.009500 (H-2->L+1: 4.1%; H-1->L: 84.5%; H->L+2: 5.3%)
```

## Orbital contribution rule

Gaussian prints TDDFT transition amplitudes such as:

```text
43 -> 44        0.69374
41 -> 45        0.14326
42 -> 44        0.65005
43 -> 46       -0.16230
```

The contribution percentage is:

```text
coefficient^2 × 2 × 100
```

The factor of 2 accounts for paired alpha/beta excitations in closed-shell TDDFT-style analysis.

Use the alpha/beta electron count to map HOMO/LUMO:

```text
43 alpha electrons       43 beta electrons
HOMO = 43
LUMO = 44
```

Then:

```text
43 -> 44 = H -> L
42 -> 44 = H-1 -> L
41 -> 45 = H-2 -> L+1
43 -> 46 = H -> L+2
```

## UV-Vis spectrum policy

UV-Vis spectra should be generated from **singlet states only** for ordinary electric-dipole absorption from a singlet ground state.

Triplet states should still be extracted and summarized, but do not use triplet-only calculations for ordinary UV-Vis spectra by default.

Default UV-Vis plot behavior:

```text
plot-domain = both energy and wavelength
plot-scale = normalized
line-shape = gaussian
hwhm-ev = 0.333
```

Raw plots can be requested with:

```bash
--plot-scale raw
```

Both raw and normalized plots:

```bash
--plot-scale both
```

Only wavelength plot:

```bash
--plot-domain wavelength
```

Only energy plot:

```bash
--plot-domain energy
```

## Multi-calculation comparison mode

Use repeated `--compare LABEL=logfile` arguments.

The label is general. It can be:

```text
functional: B3LYP, wB97XD, M062X
basis set: 6-31Gdp, def2SVP, def2TZVP
solvent: gas, methanol, acetone
any user-defined condition
```

### Functional comparison

```bash
python 4-2_tddft_analysis_v5.py \
  --compare B3LYP=b3lyp_tddft.log \
  --compare wB97XD=wb97xd_tddft.log \
  --compare M062X=m062x_tddft.log \
  --compare-mode both \
  --uvvis \
  --plot \
  --output-prefix functional_compare
```

### Solvent comparison

```bash
python 4-2_tddft_analysis_v5.py \
  --compare gas=tddft_gas.log \
  --compare methanol=tddft_methanol.log \
  --compare acetone=tddft_acetone.log \
  --compare-mode both \
  --uvvis \
  --plot \
  --output-prefix solvent_compare
```

### Specific pair comparison

```bash
python 4-2_tddft_analysis_v5.py \
  --compare B3LYP=b3lyp_tddft.log \
  --compare wB97XD=wb97xd_tddft.log \
  --compare M062X=m062x_tddft.log \
  --pairs B3LYP:wB97XD \
  --uvvis \
  --plot \
  --output-prefix b3lyp_wb97xd_compare
```

If `--pairs` is omitted, all pair combinations are used.

## Comparison modes

Use:

```bash
--compare-mode all
```

for all-calculation overlay plots.

Use:

```bash
--compare-mode pairwise
```

for pairwise plots only.

Use:

```bash
--compare-mode both
```

for both all-calculation and pairwise plots.

Default is:

```text
both
```

## Comparison tables

The script should write these comparison tables.

### 1. All-states long table

```text
comparison_all_states.dat
```

Format:

```text
label state gaussian_state energy_eV wavelength_nm oscillator_strength dominant_orbital
B3LYP S1 1 2.1200 584.83 0.0120 H->L:92.1%
wB97XD S1 1 2.5600 484.31 0.0040 H->L:88.3%
```

### 2. Aligned-state wide table

```text
comparison_aligned_states.dat
```

Format:

```text
state B3LYP_E_eV B3LYP_lambda_nm B3LYP_f wB97XD_E_eV wB97XD_lambda_nm wB97XD_f
S1    2.1200      584.83          0.0120 2.5600       484.31           0.0040
S2    2.7800      446.00          0.2100 3.1100       398.66           0.3300
```

### 3. Pairwise difference table

```text
comparison_pairwise_states.dat
```

Format:

```text
pair state deltaE_eV delta_lambda_nm delta_f shift
B3LYP-vs-wB97XD S1 +0.4400 -100.52 -0.0080 blue-shift
```

Use the convention:

```text
deltaE_eV = E(label2) - E(label1)
delta_lambda_nm = lambda(label2) - lambda(label1)
delta_f = f(label2) - f(label1)
```

### 4. UV-Vis peak summary table

```text
comparison_uvvis_peak_summary.dat
```

Include:

```text
first bright state
first bright energy
first bright wavelength
first bright oscillator strength
strongest state
strongest energy
strongest wavelength
strongest oscillator strength
```

Default bright threshold:

```text
f >= 0.01
```

Override with:

```bash
--bright-threshold 0.02
```

### 5. Orbital-character comparison table

```text
comparison_orbital_character.dat
```

Use this to detect possible state reordering.

Example:

```text
state label dominant_orbital
S1 B3LYP H->L:92.1%
S1 wB97XD H->L:88.3%
S2 B3LYP H-1->L:65.0%;H->L+1:20.0%
S2 wB97XD H->L+1:70.4%
```

## Comparison plots

For all-calculation UV-Vis overlays:

```text
comparison_uvvis_energy_all_normalized.png
comparison_uvvis_wavelength_all_normalized.png
```

For pairwise overlays:

```text
comparison_B3LYP_vs_wB97XD_energy_normalized.png
comparison_B3LYP_vs_wB97XD_wavelength_normalized.png
```

For state-energy comparison:

```text
comparison_state_energies.png
```

By default, comparison plots are normalized. Raw plots are requested with:

```bash
--plot-scale raw
```

or both raw and normalized:

```bash
--plot-scale both
```

## Scientific caution for comparisons

State labels are compared by order:

```text
S1 with S1
S2 with S2
T1 with T1
```

This is useful but not always physically perfect. TDDFT states can reorder when functional, basis set, or solvent changes.

Therefore, comparison outputs must include orbital-character tables and warn:

```text
State labels are compared by order. If dominant orbital character changes strongly, state reordering may have occurred.
```

If the user asks for a more rigorous comparison of state identity, a later version should compare orbital character / NTO character / transition-density similarity, not only state number.


## TDDFT/TDA optimization and adiabatic energy analysis

This version can also analyze TDDFT/TDA optimized excited-state outputs generated by Step 2-4, for example:

```text
TD=(Singlets,NStates=4,Root=1) Opt
TD=(Singlets,NStates=5,Root=2) Opt
TD=(Triplets,NStates=4,Root=1) Opt
TDA=(Singlets,NStates=4,Root=1) Opt
```

For TD/TDA optimization outputs, Gaussian can print repeated excited-state blocks during the optimization. The script must use the **last TD/TDA block at the final optimized geometry**, not the first block.

For the optimized target state, collect:

```text
This state for optimization and/or second-order correction.
Total Energy, E(TD-HF/TD-DFT) =  -1564.52632875
```

This total TD energy is the optimized excited-state energy for the optimized root, for example:

```text
E(S1 optimized)
E(S2 optimized)
E(T1 optimized)
```

depending on the route/root.

### Adiabatic excitation energy

For adiabatic excitation energy, a separate same-level GS optimized output is required:

```text
E_ad(Sn) = E(Sn optimized geometry) - E(S0 optimized geometry)
```

The S0 energy must come from the **last SCF Done energy** in the same-level GS optimization output.

Command for one optimized excited-state output:

```bash
python 4-2_tddft_analysis_v5.py s1_opt.log \
  --gs-reference gs_opt.log \
  --adiabatic \
  --opt-label S1 \
  --output-prefix s1_ad
```

Command for multiple optimized excited-state outputs:

```bash
python 4-2_tddft_analysis_v5.py \
  --excited-opt S1=s1_opt.log \
  --excited-opt S2=s2_opt.log \
  --excited-opt T1=t1_opt.log \
  --gs-reference gs_opt.log \
  --output-prefix adiabatic_compare
```

Expected output files:

```text
adiabatic_compare_excited_opt_summary.txt
adiabatic_compare_excited_opt_energy_summary.dat
adiabatic_compare_adiabatic_energy_summary.dat
adiabatic_compare_excited_state_energy_differences.dat
```

### Excited-state energy differences

If multiple optimized excited-state outputs are supplied, compute pairwise differences using total optimized TD energies:

```text
S2-S1 = E(S2 optimized) - E(S1 optimized)
S3-S1 = E(S3 optimized) - E(S1 optimized)
T2-T1 = E(T2 optimized) - E(T1 optimized)
```

These are differences between optimized excited-state total energies, not vertical excitation energies.

### Keep these concepts separate

Do not confuse:

```text
Vertical excitation energy:
E(Sn at S0 geometry) - E(S0 at S0 geometry)

Adiabatic excitation energy:
E(Sn at Sn optimized geometry) - E(S0 at S0 optimized geometry)

Vertical emission-like energy:
E(Sn at Sn optimized geometry) - E(S0 at Sn optimized geometry)
```

The TD/TDA Opt output can provide the optimized excited-state TD total energy and the final vertical excitation energy at the excited-state geometry. It cannot by itself give the adiabatic excitation energy unless a same-level GS optimized reference output is also supplied.

## Multi-job Gaussian log route parsing

This version must handle Gaussian logs containing multiple route sections, such as:

```text
# B3LYP/6-31G(d,p) Opt
...
# B3LYP/6-31G(d,p) TD=(Singlets,NStates=6) NoSymm
```

The parser must prefer the **last route containing TD or TDA**. It must not mistakenly use the earlier GS Opt route, because that would make the summary incorrectly report `not_tddft` even though excited-state blocks are present.

## Robust Gaussian number parsing

Excited-state energies, wavelengths, oscillator strengths, and transition coefficients should accept normal decimal and scientific notation:

```text
0.69374
1
-1
5D-01
1.9000E+00
```

Do not require a decimal point in transition coefficients.

## Extra summary and E-M angle

If the user asks for transition electric/magnetic dipoles, rotatory strengths, CD, or ECD-related values, run:

```bash
python 4-2_tddft_analysis_v5.py molecule_tddft.log --write-extra-summary
```

The extra summary should include:

```text
DipS
Osc_table
R_velocity
R_length
E_M_angle_velocity_deg
cos_E_M_angle
```

The `E-M Angle` is read from Gaussian’s velocity-gauge rotatory-strength table. `cos_E_M_angle` is calculated as:

```text
cos(E_M_angle in degrees)
```

## Output overwrite and JSON policy

By default, the script should not silently overwrite existing output files. If the user intentionally wants to regenerate files, use:

```bash
--force
```

If JSON output is requested, it must not use the same filename as a summary text output. For example, this should stop:

```bash
--output-prefix mycalc --json-output mycalc_tddft_summary.txt
```

The JSON manifest should include the summary file and the JSON file itself in `written_files`.

## What not to do

Do not use the first TDDFT block in a TD/TDA optimization output when later/final blocks are present.

Do not compute adiabatic excitation energy from the excited-state optimization log alone; require the same-level GS optimized reference output.

Do not confuse optimized excited-state total-energy differences with vertical excitation-energy differences.

Do not use triplet states to make ordinary UV-Vis spectra by default.

Do not include a redundant `family` column in state summaries.

Do not treat B3LYP S2 and wB97XD S2 as guaranteed identical physical excitations if orbital character changes strongly.

Do not claim the broadened UV-Vis spectrum is experimental; it is a simulated spectrum based on oscillator strengths and chosen broadening.

Do not prepare TDDFT input here. If TDDFT has not been run yet, use `2-4_excited_state_calculation_v4.py` first.

## Current accepted file

```text
4-2_tddft_analysis_v5.py
```
