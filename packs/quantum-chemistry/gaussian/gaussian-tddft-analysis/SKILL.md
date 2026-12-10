---
name: gaussian-tddft-analysis
description: Read finished Gaussian TDDFT/TDA logs - excited states (eV, nm, oscillator strengths, orbital transitions), simulated UV-Vis spectra and plots, comparisons of several logs (functional, basis, solvent), transition dipoles and rotatory strengths, optimized excited-state and adiabatic excitation energies. Use when the user says analyze my TDDFT, plot the UV-Vis spectrum, lambda max, S1 energy, oscillator strength, HOMO-LUMO character of S1, compare B3LYP vs wB97XD excited states, gas vs solvent absorption, S1-T1 gap, adiabatic or 0-0 energy, or ECD. Not for writing TD inputs (use gaussian-tddft).
metadata:
  optional: matplotlib
---

# gaussian-tddft-analysis

Writes the excited-state tables, UV-Vis spectra and PNG plots of finished TDDFT/TDA logs, tables comparing several logs, and optimized-state and adiabatic energies, in the working folder; it never changes a log and never runs Gaussian (`references/reading.md`).

## Inputs

| input | from | default |
|---|---|---|
| `<log>`: one finished TDDFT/TDA `.log`/`.out` | file | — |
| `<label>=<log>`, two or more: the logs to compare, `<label>` one word (functional, basis, solvent) | file | — |
| `<state>=<opt_log>`: finished TD/TDA Opt logs, `<state>` exactly S1, S2, T1, … | file | — |
| `<gs_log>`: the ground-state Opt log at the same functional, basis and solvent | file | — |
| the mode: one log, a comparison, optimized and adiabatic energies | user | one log |
| the broadening: line shape, half width, energy window | user | gaussian, 0.333 eV, the bright singlets ± 1.5 eV |
| `<python>`: the Python that runs the script, with matplotlib for `--plot` | config | what `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python` prints: `binaries.python`, else `$PI_STUDIO_PYTHON`, else `python3` |

## Steps

1. The mode from the user's words: states, spectrum, λmax or orbital character of one log → step 2; several logs → step 4; an optimized excited-state energy, S2−S1, T2−T1, an adiabatic or 0-0 energy → step 5. Unclear: ask "Do you want (a) one TDDFT log analyzed, (b) several finished TDDFT logs compared, or (c) optimized excited-state / adiabatic energies from TD-Opt logs?" and wait.
2. One log, in the working folder; `--uvvis --plot` writes the spectrum and its PNGs: the states only → leave out both, a spectrum or λmax without PNGs → leave out `--plot`; broadening flags only with the user's values:

   ```bash
   <python> $MOLAGENT_SKILLS/gaussian-tddft-analysis/scripts/tddft_analysis.py <log> --uvvis --plot
   ```

   Check in `<stem>_tddft_summary.txt` before quoting a number: `Job type` is `vertical_tddft`, `td_opt`, `td_freq` or `td_optfreq`; `TD keyword` is `TD` or `TDA`; one state row or more; each line under `Warnings` handled by Results. `td_opt`, `td_freq`, `td_optfreq`: the table holds vertical excitation energies at the geometry of that job (an Opt: the optimized excited-state geometry), not at the S0 geometry; optimized energies come from step 5.
3. Transition dipoles, rotatory strengths, ECD, only when asked: step 2 with `--write-extra-summary --force`; the columns are in `references/reading.md`, Files.
4. Several logs (`--pairs <label1>:<label2>` to limit the pairs):

   ```bash
   <python> $MOLAGENT_SKILLS/gaussian-tddft-analysis/scripts/tddft_analysis.py --compare <label1>=<log1> --compare <label2>=<log2> --uvvis --plot
   ```

   Check: `grep -n "warning:" tddft_comparison_comparison_summary.txt` prints nothing, else handle each line (the label above it) as in Results. States are compared by order (S1 with S1): read `tddft_comparison_comparison_orbital_character.dat`; a state whose dominant transition differs between labels may be another excitation: say so with every shift quoted for it. `NA` in `tddft_comparison_comparison_aligned_states.dat`: that log has fewer states; report which. Shifts are label2 − label1: `deltaE_eV`, `delta_lambda_nm`, `delta_f`; `red-shift` when `delta_lambda_nm` > 0, `blue-shift` when < 0.
5. Optimized states and adiabatic energies, one `--excited-opt` per state (one TD-Opt log: `<opt_log> --gs-reference <gs_log> --adiabatic --opt-label <state>`):

   ```bash
   <python> $MOLAGENT_SKILLS/gaussian-tddft-analysis/scripts/tddft_analysis.py --excited-opt <state>=<opt_log> --gs-reference <gs_log> --adiabatic
   ```

   Check: the last column of every row of `excited_opt_excited_opt_energy_summary.dat` is `OK`, and `excited_opt_excited_opt_summary.txt` has no `warning:` line left unhandled (Results). Then `grep -m1 "^ #" <opt_log> <gs_log>`: every route has the same functional, basis set and solvent; else stop and tell the user that the reference is at another level.
6. With `--plot`, first show the PNGs it wrote that the user asked about: when the tool `show_figure` is among your tools, call it once per PNG (`path` the PNG, `script` this skill's script, `data` the table it plots, a short `title`, a plain-text `caption`; `look: false` after the first); without it, give each PNG's absolute path. Then report in one message: the state table (label, eV, nm, f, dominant transition), its job type, λmax and the first bright state (`f ≥ 0.01`), every warning, for a comparison the reordering verdict of step 4. Keep three energies apart: the vertical excitation (step 2 of a `vertical_tddft` log, at the S0 geometry); the adiabatic `E_ad = E(excited state at its optimized geometry) − E(S0 at its optimized geometry)` (step 5, in Ha, eV and kcal/mol); the vertical emission (not computed). Call the broadened spectrum a simulation from the oscillator strengths, never a measured one. Next: more states, another manifold or a solvent → gaussian-tddft; termination or ground-state values → gaussian-parse-output; excited states along a scan → gaussian-scan-analysis (its geometries), gaussian-tddft, then this skill.

## Results

| printed | next action |
|---|---|
| `Wrote summary: <stem>_tddft_summary.txt` (exit 0) | step 2 checks |
| `Wrote comparison summary: <prefix>_comparison_summary.txt` (exit 0) | step 4 checks |
| `Wrote excited-opt summary: <prefix>_excited_opt_summary.txt` (exit 0) | step 5 checks |
| `No 'Excited State' blocks were found.` | the job stopped before its TD step or is no TD job: its termination with gaussian-parse-output; stop |
| `No TD/TDA keyword was detected in the route section; …` | report the `Route` line; the states only when the table has rows |
| `Could not find alpha/beta electron count; …` | report orbital numbers (`43->44`), not `H->L` |
| `Open-shell output detected (alpha electrons != beta electrons); …` | the states are `U1`, `U2`, …: report energies and f only; the A/B transitions are not read |
| `Triplet-only output detected; …` or `UV/Vis spectrum was requested, but no singlet states were found. …` | the triplet table only; a spectrum needs singlets or 50-50 (gaussian-tddft) |
| `No positive-oscillator-strength singlet states were available for UV/Vis broadening.` | no allowed absorption among the computed states; no plot |
| `Plot was requested but could not be written: <reason>` | the `.dat` files are complete; report that no PNG was made |
| `Extra summary was requested, but no transition property tables were found.` | the log has no such tables: report that, without values |
| `The optimization did not complete …`, status `optimization_not_completed` | the TD-Opt job is unfinished: report it; no optimized or adiabatic energy from it |
| `The ground-state optimization did not complete …` | the GS reference is unfinished: no adiabatic energy |
| status `missing_TD_total_energy` | the chosen state has no `Total Energy` line, it is not the root of that log: the root's label (`Root=` of its route) |
| status `no_optimized_state_identified` | not a TD/TDA Opt log: tell the user which log |
| `ERROR: Refusing to overwrite existing file <path>. Use --force to overwrite.` (exit 2) | ask "Output files from a previous analysis exist (<path>). Overwrite them?" and wait; yes → the same command with `--force`, no → `--output-prefix <new_prefix>` |
| `ERROR: file not found: <path>` (exit 2) | `ls` the folder; the exact name |
| `ERROR: --adiabatic requires --gs-reference.` (exit 2) | add `--gs-reference <gs_log>` |
| the usage and `tddft_analysis.py: error: …` (exit 2) | the flags of one mode only (step 1) |
| any other `ERROR: <text>` (exit 2) | `references/reading.md`, Errors |

## Options

| option | default | meaning |
|---|---|---|
| `<log>` | — | one log (single mode) |
| `--compare <label>=<log>`, `--pairs <label1>:<label2>`, `--compare-mode all`, `pairwise` or `both` | —, every pair, both | the logs compared (two or more); the pairs; the overlay plots |
| `--excited-opt <state>=<log>`, `--gs-reference <log>`, `--adiabatic`, `--opt-label <state>` | — | TD-Opt logs; the GS reference; require it; the state of a positional TD-Opt log |
| `--uvvis`, `--plot` | off | the spectrum files; also the PNGs |
| `--plot-domain energy`, `wavelength` or `both`; `--plot-scale normalized`, `raw` or `both` | both; normalized | the PNGs drawn |
| `--line-shape gaussian` or `lorentzian`, `--hwhm-ev` | gaussian, 0.333 | the broadening (eV, half width at half height) |
| `--e-min`, `--e-max`, `--step-ev` | the bright singlets − 1.5 (at least 0.01), + 1.5; 0.005 | the energy grid (eV) |
| `--transition-factor`, `--min-contribution-percent`, `--include-all-transitions` | 2.0, 3.0, off | percent = coeff² × factor × 100 (1.0 only when the user asks for the unpaired convention); the smallest shown; show all |
| `--bright-threshold`, `--max-states-plot` | 0.01, 10 | the first bright singlet (compare); the S states in the state-energy plot |
| `--write-extra-summary` | off | the transition-property table |
| `--output-prefix`, `--json-output <file>` | the log stem; `tddft_comparison`; `excited_opt` | the file names; a JSON of everything read and written |
| `--force`, `--debug` | off | overwrite earlier outputs; a traceback with an error |

## Outputs

| file | content |
|---|---|
| `<stem>_tddft_summary.txt`, `<stem>_tddft_states.dat` | the route, job type, manifold, electrons, warnings, the states per family; `state gaussian_state energy_eV wavelength_nm oscillator_strength orbital_involved` |
| `<stem>_uvvis_sticks.dat`, `<stem>_uvvis_spectrum.dat`, `<stem>_uvvis_spectrum_wavelength.dat` | the singlets; the broadened spectrum on the energy grid, raw and normalized; the same sorted by wavelength |
| `<stem>_uvvis_spectrum_<energy or wavelength>_<normalized or raw>.png` | the plots (`--plot`) |
| `<stem>_tddft_extra_summary.txt` | transition dipoles, rotatory strengths, E-M angle (`--write-extra-summary`) |
| `<prefix>_comparison_*.dat`, `_comparison_summary.txt`, `_comparison_*.png` | all states, aligned states, pairwise shifts, peaks, orbital character, spectra, overlays |
| `<prefix>_excited_opt_summary.txt`, `_excited_opt_energy_summary.dat`, `_adiabatic_energy_summary.dat`, `_excited_state_energy_differences.dat` | the optimized states and their status; E_ad in Ha, eV, kcal/mol (with `--gs-reference`); E(label2) − E(label1) for two or more states |

## Limits

| cannot do | use instead |
|---|---|
| write or run TD jobs; more states, another manifold, a solvent | gaussian-tddft; the user's batch job |
| termination, ground-state energies, geometry, charges | gaussian-parse-output |
| a torsion profile; a binding ΔE; imaginary frequencies | gaussian-scan-analysis; gaussian-deltae-analysis; gaussian-fix-imag |
| check that the GS reference is at the same level | the route check of step 5 |
| a vertical emission energy | a vertical TD job at the excited-state geometry (gaussian-tddft) |
| open-shell orbital transitions (`50A -> 51A`) | the log itself |
| several TD jobs in one log: only the last TD step is read | one log per job |
