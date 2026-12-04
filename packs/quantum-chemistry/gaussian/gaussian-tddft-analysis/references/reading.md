# gaussian-tddft-analysis — what is read, the files, the errors

Source: `scripts/tddft_analysis.py`; every row ran in `test_folder/gaussian-tddft-analysis` (159 cases on the user's 11
TD logs, 28 made-up G16 logs and 10 of Gaussian's own G16 test outputs) and in the checks
`test/skills/gaussian-tddft-analysis/check.mjs` (gaussian-tddft-analysis-1 to -7).

## What is read

| value | from the log |
|---|---|
| route | the last route with a `TD=`, `TD(`, `TDA=` or `TDA(` option, else the last route with a `/` or a job word; every line that starts with `#` begins a route, read up to the next such line by gaussian-parse-output's `parse_route_cards`: a 70-character echo line goes on in the next line without a space, an archive line that starts with the route ends at its first backslash, spaces normalised; printed `# <body>` |
| job type | `vertical_tddft`; `td_opt`, `td_freq`, `td_optfreq` from `Opt`/`Freq` words of that route; `not_tddft` without the TD option (a bare `TD` word is not one); `unknown` without a route. An Opt Freq log shows its last step: `td_freq` |
| TD keyword, manifold | `TD` or `TDA`; `singlets`, `triplets`, `mixed` (both words), `both/50-50`, else `unknown` |
| electrons | the last `N alpha electrons M beta electrons`: HOMO = N, LUMO = N + 1; none: orbital numbers |
| states | the Excited State lines after the last `Excitation energies and oscillator strengths:` (the last TD step; a log without that line: the last block of each state number); `Singlet` → S1, S2, …, `Triplet` → T1, …, any other label (open shell `2.012-A`) → U1, …, numbered per family in state order |
| transitions | the lines `occ -> virt coeff` and `occ <- virt coeff` of each state; percent = coeff² × `--transition-factor` × 100, those ≥ `--min-contribution-percent` shown (else the largest), sorted by size |
| excited-state total energy | `Total Energy, E(TD-HF/TD-DFT)`, `E(TD-HF/TD-KS)` or `E(CIS/TDA)` (TDA, CIS) under its state: Gaussian prints it for the root of every TD step |
| property tables | of the last TD step: transition electric dipoles (`Dip. S.`, `Osc.`), magnetic dipoles, rotatory strengths `R(velocity)` with `E-M Angle`, `R(length)` |
| GS reference energy | the last `SCF Done` (gaussian-parse-output `parse_scf_energies`) |
| optimization finished | an `Optimization completed` line (gaussian-parse-output `parse_optimization`); a TD-Opt log without it: warning and status `optimization_not_completed`; a GS Opt reference without it: warning |

## The optimized state of a TD-Opt log (`--excited-opt`, a positional log with `--gs-reference`)

1. A label `S<n>` or `T<n>` (any case): that state, when the log has it.
2. Else `Root=<n>` in the TD option: `S<n>` with Singlets, `T<n>` with Triplets, else Gaussian state `<n>`.
3. Else the state with a `Total Energy` line (the last one); else the only state; else `no_optimized_state_identified`.

A positional log without `--opt-label` is labelled `optimized_state`. Status column: `OK`; `missing_TD_total_energy` (the
state has no `Total Energy` line: not the root, or no TD energy printed); `optimization_not_completed`;
`no_optimized_state_identified`. `--adiabatic` only requires `--gs-reference`; `--gs-reference` alone writes the
adiabatic table too.

## Files

| file | columns |
|---|---|
| `<stem>_tddft_states.dat` | `state gaussian_state energy_eV wavelength_nm oscillator_strength orbital_involved` (8 decimals; `(H->L:91.8%;H-1->L+1:5.1%)`) |
| `<stem>_tddft_summary.txt` | input, job type, TD keyword, manifold, route, electrons and HOMO/LUMO, warnings, a table per family, the saved files |
| `<stem>_uvvis_sticks.dat` | `state gaussian_state energy_eV wavelength_nm oscillator_strength`, singlets only |
| `<stem>_uvvis_spectrum.dat`, `_wavelength.dat` | `# line_shape=… hwhm_eV=…`; `energy_eV wavelength_nm broadened_intensity normalized_intensity` (13 significant digits), the second sorted by wavelength |
| `<stem>_tddft_extra_summary.txt` | `state label energy_eV wavelength_nm f DipS Osc_table R_velocity R_length E_M_angle_velocity_deg cos_E_M_angle`; cos from the velocity-gauge E-M angle |
| `<prefix>_comparison_all_states.dat` | `label state gaussian_state energy_eV wavelength_nm oscillator_strength dominant_orbital` |
| `<prefix>_comparison_aligned_states.dat` | `state <label>_E_eV <label>_lambda_nm <label>_f …`, `NA` where a log lacks the state |
| `<prefix>_comparison_pairwise_states.dat` | `pair state deltaE_eV delta_lambda_nm delta_f shift` (label2 − label1; `red-shift`, `blue-shift`, `no-shift`) |
| `<prefix>_comparison_uvvis_peak_summary.dat` | `label first_bright_state first_bright_E_eV first_bright_nm first_bright_f strongest_state strongest_E_eV strongest_nm strongest_f` (first singlet with f ≥ `--bright-threshold`, the largest f) |
| `<prefix>_comparison_orbital_character.dat` | `state label dominant_orbital` |
| `<prefix>_comparison_uvvis_spectra.dat`, `_wavelength.dat` | one common grid; `<label>_raw <label>_normalized` per log with a bright singlet |
| `<prefix>_comparison_uvvis_<domain>_all_<scale>.png`, `<prefix>_comparison_<label1>_vs_<label2>_<domain>_<scale>.png`, `<prefix>_comparison_state_energies.png` | overlays (`--compare-mode all` or `both`), pairs (`pairwise` or `both`), the first `--max-states-plot` S energies per label |
| `<prefix>_excited_opt_energy_summary.dat` | `label file optimized_state gaussian_state E_ES_opt_Ha vertical_E_eV wavelength_nm oscillator_strength orbital_involved route_job warning` |
| `<prefix>_adiabatic_energy_summary.dat` | `label optimized_state E_ES_opt_Ha E_GS_opt_Ha E_ad_Ha E_ad_eV E_ad_kcalmol source_file gs_reference` |
| `<prefix>_excited_state_energy_differences.dat` | `pair label2_minus_label1 E1_Ha E2_Ha deltaE_Ha deltaE_eV deltaE_kcalmol file1 file2`, every pair with a TD energy |
| `--json-output <file>` | the analysis of every log (route, states, transitions, tables, warnings) and the files written |

`<stem>`: `--output-prefix`, else the log name without its extension, `[^A-Za-z0-9_.-]` → `_`; `<prefix>`:
`--output-prefix`, else `tddft_comparison` or `excited_opt`. The prefix is used as written: a folder in it must exist.

## Spectrum and units

Singlets with f > 0 only. Gaussian: f · exp(−(E − Eᵢ)² / 2σ²), σ = HWHM / √(2 ln 2); Lorentzian: f · HWHM² / ((E − Eᵢ)² +
HWHM²). Grid from `--e-min` (default min E − 1.5, at least 0.01) to `--e-max` (max E + 1.5) by `--step-ev`;
normalized = intensity / its maximum; λ = 1239.8419843320026 / E nm. Comparison: one grid for all logs. 1 Ha =
27.211386245988 eV = 627.5094740631 kcal/mol. Energies and wavelengths of the states are Gaussian's own (4 and 2
decimals).

## Errors (exit 2)

| text | fix |
|---|---|
| `ERROR: Refusing to overwrite existing file <path>. Use --force to overwrite.` | the question of Results; files written before it stay |
| `ERROR: file not found: <path>` | the path of the log, `--compare`, `--excited-opt` or `--gs-reference` file |
| `ERROR: Comparison mode needs at least two --compare LABEL=logfile entries.` | a second log, or single mode |
| `ERROR: --compare must be LABEL=logfile. Got: <s>`, `ERROR: --excited-opt must be LABEL=logfile, for example S1=s1_opt.log. Got: <s>` | `<label>=<path>` |
| `ERROR: Empty comparison label in: <s>`, `ERROR: Empty label in --excited-opt item: <s>` | a label before `=` |
| `ERROR: Duplicate comparison label: <L>`, `ERROR: Duplicate excited-opt label: <L>` | one label per log |
| `ERROR: --pairs must look like LABEL1:LABEL2. Got: <s>`, `ERROR: Unknown pair labels in <s>. Known labels: …` | `<label1>:<label2>` (or `,`) of declared labels |
| `ERROR: --adiabatic requires --gs-reference.` | `--gs-reference <gs_log>` |
| `ERROR: Provide --excited-opt LABEL=logfile, or a positional TD-Opt logfile with --adiabatic/--gs-reference.` | the TD-Opt log |
| `ERROR: --json-output cannot be the same as the summary file: <path>` | another JSON name |
| `ERROR: Energy grid maximum must be larger than minimum.`, `ERROR: Energy grid step must be positive.`, `ERROR: Peak half-width --hwhm-ev must be positive.` | `--e-max` above `--e-min`; `--step-ev` and `--hwhm-ev` above 0 |
| `ERROR: No module named 'matplotlib'` | compare mode with `--plot` (the tables are written): the same command without `--plot` |
| `ERROR: [Errno 2] No such file or directory: '<prefix>_…'` | the folder of `--output-prefix` must exist |
| `tddft_analysis.py: error: --compare cannot be combined with --excited-opt/--adiabatic/--gs-reference.`, `… with a positional logfile.`, `--excited-opt cannot be combined with a positional logfile; …`, `Provide a logfile for single-file analysis, …` | the flags of one mode |

## As it is

| behaviour | way round |
|---|---|
| a compare label is one word | it is a column of the `.dat` files |
| a compare log without a bright singlet has no column in the spectra | the tables still list its states |
| `--compare-mode` changes only the plots | every table is always written |
| a log with several Opt steps (GS Opt, then TD Opt) counts as finished when one step finished | one job per log |
| a log cut inside its state list is not detected | its termination with gaussian-parse-output |
| without matplotlib: single mode warns and writes the `.dat` files; compare mode stops after its tables, the state-energy plot is skipped | `--uvvis` without `--plot` |
| `S1=<a triplet Opt log>`: no S1, so `Root=1` of Triplets gives T1 | the label of the optimized state |
