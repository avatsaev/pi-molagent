# gaussian-parse-output — what each value is, and the reader for other skills

Source: `scripts/parse_output.py`; every row ran on 57 of the user's logs in `test_folder/gaussian-parse-output`
(optimizations, frequencies, TD, single points, scans, pop=Hirshfeld runs, SCRF, Gen basis, crashed jobs).

## Values

| summary row / JSON key | taken from |
|---|---|
| `Termination` | `normal_termination`: the last termination line is normal; `error_termination`: an `Error termination` after it; `incomplete_or_still_running`: none |
| `Calculation Type` | the first route card: `optfreq`, `tddft`, `nmr`, `irc`, `scan`, `ts_opt`, `freq`, `opt`, `sp`, `unknown` |
| `E(electronic)` | the last `SCF Done:` line of the whole system, full precision (a counterpoise log: of the last full-system calculation, not of a fragment calculation); `N/A` when there is none |
| `Counterpoise corrected energy`, `BSSE energy` | a counterpoise log's last `Counterpoise corrected energy =` and the `BSSE energy =` after it, Hartree (`counterpoise_corrected_energy_hartree`, `bsse_hartree`); no row without them |
| `Final Geometry` | the last geometry as molio reads it (as given: `last_input_orientation`, else `last_z_matrix_orientation`, else `last_standard_orientation`) |
| `Optimization Completed`, `RMS Gradient Norm` | `Optimization completed` / `Stationary point found`; the last convergence table (`optimization.final_convergence`: values, thresholds, YES/NO) |
| `Frequency Summary` | every `Frequencies --` value, times `--frequency-scale`; the count of negative ones and the most negative |
| `Thermochemistry` | Gaussian's printed values, raw (not rescaled by `--frequency-scale`); Hartree, `E(Thermal)` kcal/mol, `Cv` and `S` cal/mol-K |
| `HOMO`, `LUMO`, gap | the last complete occupied + virtual eigenvalue block; 1 Hartree = 27.211386245988 eV; unrestricted logs give alpha and beta in `Frontier Orbital Details` (shown with `--orbital-window` 1 or more, or 2 or more offsets) |
| dipole, polarizability | the last `Dipole moment` block; the `Polar` block (`N/A` without Polar) |
| Mulliken | the last `Mulliken charges:` block |
| Hirshfeld, CM5 | the last full Hirshfeld block (all atoms; not the `hydrogens summed into heavy atoms` block): Q-H, and Q-CM5 when the header has a CM5 column |

G: `EE + Thermal Free Energy` (Gaussian's `Sum of electronic and thermal Free Energies`); only when it is `N/A`,
`E(electronic) + Thermal correction to Free Energy`, said to be computed. H: `EE + Thermal Enthalpy`; ZPE-corrected:
`EE + ZPE`. The values are harmonic and rigid-rotor; low-frequency modes move S and G strongly; no QRRHO/Shermo
correction is applied.

## Files

| file | default name (in the log's folder) | content |
|---|---|---|
| summary | `<stem>_summary.txt` | the text summary; `Saved Files` lists the files written |
| JSON | `--json-output <file>` | every value above (`final_geometry`, `charges.hirshfeld_cm5_rows_guess`, `charges.hirshfeld_cm5_raw_block`, …) |
| final geometry | `<stem>_final_geometry.com` / `.xyz` | the `.com` by gaussian-input-builder's `gaussian_input.com_text`: `%chk=<new stem>.chk`, the log's `%mem` and `%nprocshared`, its route as written (an `Opt Freq` log gives an `Opt Freq` input), the title, charge and multiplicity, the geometry; the `.xyz` by molio |
| SCF energies | `<stem>_optimizationEnergy.txt` | every SCF energy in order |
| charges | `<stem>_Charges.txt` | `[Hirshfeld charges]`, `[CM5 charges]`, `[Mulliken charges]`, each `# Not found in this Gaussian output.` when absent |

An explicit `--*-output` path is taken from the working directory.

## For other skills

`import parse_output` (`sys.path.insert(0, "$MOLAGENT_PKG_ROOT/skills/gaussian-parse-output/scripts")`):

| function | gives |
|---|---|
| `parse_gaussian_output(path, frequency_scale, orbital_window, homo_offsets, lumo_offsets)` | the dict of the JSON |
| `parse_termination(text)`, `parse_scf_energies(text)`, `parse_optimization(text)`, `parse_frequencies(text, scale)`, `parse_thermochemistry(text)`, `parse_orbital_energies(text, ...)`, `parse_dipole(text)`, `parse_polarizability(text)`, `parse_charges(text)`, `detect_common_errors(text)` | one value group of a log's text |
| `cm5_rows(text)` | `[(index, symbol, CM5)]` of the last Hirshfeld/CM5 block and its CM5 total (dft-charges-v2) |
| `choose_final_geometry(text)` | the last geometry (molio), its source, the block counts |
| `log_source(path)` → `LogSource`, `log_template(src)` | a finished job as the start of the next one: the last geometry as given, charge and multiplicity, first route, `%chk`/`%mem`/`%nprocshared`, whether it optimized and ended normally; the log as a template input (gaussian-sp, gaussian-freq) |

One Gaussian job per file: route, termination and orbitals are taken from the last occurrence, so concatenated
jobs mix.
