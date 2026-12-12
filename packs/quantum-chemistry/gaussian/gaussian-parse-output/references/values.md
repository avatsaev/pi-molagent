# gaussian-parse-output — what each value is, and the reader for other skills

Source: `scripts/parse_output.py`; checks in `test/skills/gaussian-parse-output/check.mjs`.

## Values

| summary row / JSON key | taken from |
|---|---|
| `Termination` | the last job's (its text after the log's last `Initial command:` or `Link1:  Proceeding to internal job step number` line): `normal_termination`: it prints `Normal termination` and no `Error termination` after it; `error_termination`: it prints `Error termination`; `incomplete_or_still_running`: neither (a job still running, an Opt Freq killed in its Freq step) |
| `Route`, `Calculation Type` | the first route card, the first job's route as its echo between dashed lines prints it, joined whole (an IOp setting that starts a line, a backslash); `all_route_cards`: every job's, without the output lines that begin with `##` (anharmonic, SAC-CI tables) or `# OF POINTS ALONG THE PATH` and `# OF STEPS` (IRC steps); `Calculation Type` from it: `optfreq`, `tddft`, `nmr`, `irc`, `scan`, `ts_opt`, `freq`, `opt`, `sp`, `unknown` |
| `Calculation Method`, `Basis Set` | `Calculation Method`: the last SCF label (`RM062X`), else `method`. `method` and `basis` (`Basis Set`): the first route's method/basis word (`M062X/6-31G(d,p)`); an ONIOM route: its `ONIOM(...)` (or `ONIOM=(...)`) word and `Mixed` (Gaussian's archive name); separate method and basis words (`6-31g(d,p) m062x`) or a `/` between other words (`td=(...)/6-31+g*`): the last SCF label and the last `Standard basis` line of the first job, the route's (a multi-step method such as G1: its first step's) |
| `Charge`, `Spin` | the last charge line of the whole system: a counterpoise log's `in supermolecule` line, an ONIOM log's real system's, not a fragment's or the model or middle system's |
| `E(electronic)` | the last `SCF Done:` line of the whole system, full precision (a counterpoise log: of the last full-system calculation, not of a fragment calculation); `N/A` when there is none; what that line is by job, below |
| `Counterpoise corrected energy`, `BSSE energy` | a counterpoise log's last `Counterpoise corrected energy =` and the `BSSE energy =` after it, Hartree (`counterpoise_corrected_energy_hartree`, `bsse_hartree`); no row without them |
| `Final Geometry` | the last geometry as molio reads it (as given: `last_input_orientation`, else `last_z_matrix_orientation`, else `last_standard_orientation`), the last job's (of the first kind its text prints; the whole log's only when it prints none); rows of atomic number -2 are the translation vectors of a periodic job, no atoms (`final_geometry_block_counts.translation_vectors` counts them) |
| `Optimization Completed`, `RMS Gradient Norm` | `Optimization completed` / `Stationary point found`; the last convergence table (`optimization.final_convergence`: values, thresholds, YES/NO) |
| `Frequency Summary` | the `Frequencies --` values of the log's last complete frequency table (a `Harmonic frequencies` table that a `- Thermochemistry -` block follows; none complete: the last table), times `--frequency-scale`; the count of negative ones and the most negative. A log of several frequency jobs or steps (Opt=CalcAll, IRC, an anharmonic job that prints its table again) gives its last table once |
| `Thermochemistry` | Gaussian's printed values, raw (not rescaled by `--frequency-scale`); Hartree, `E(Thermal)` kcal/mol, `Cv` and `S` cal/mol-K |
| `HOMO`, `LUMO`, gap | the last complete occupied + virtual eigenvalue block; 1 Hartree = 27.211386245988 eV; unrestricted logs give alpha and beta in `Frontier Orbital Details` (shown with `--orbital-window` 1 or more, or 2 or more offsets) |
| dipole, polarizability | the last `Dipole moment` block; the `Polar` block (`N/A` without Polar) |
| Mulliken | the last `Mulliken charges:` block |
| Hirshfeld, CM5 | the last full Hirshfeld block (all atoms; not the `hydrogens summed into heavy atoms` block): Q-H, and Q-CM5 when the header has a CM5 column |

`E(electronic)` by job (the last `SCF Done:` line is an SCF energy):

| job | `E(electronic)` is | the job's own energy |
|---|---|---|
| a numerical-derivative job (Freq=Numer, Polar=Numer, anharmonic, cubic, ROA), a restart | the SCF energy of the last displaced point | the archive's `HF=` |
| ONIOM | the SCF energy of the last sub-calculation | `ONIOM: extrapolated energy =` |
| CASSCF | the SCF energy of its initial HF guess, when the log prints one (`N/A` when not) | the archive's `CASSCF=` |
| post-HF (MP2, CCSD, QCISD, ...), a compound method (G4, CBS-QB3) | the reference SCF energy | `EUMP2 =`, `E(Corr)=`, ...; the thermochemistry sums (`Sum of electronic and ...`) are built on it |
| TD, CIS | the ground state's SCF energy | the excited states' `Total Energy, E(TD-HF/TD-DFT)` |

G: `EE + Thermal Free Energy` (Gaussian's `Sum of electronic and thermal Free Energies`); only when it is `N/A`,
`E(electronic) + Thermal correction to Free Energy`, said to be computed. H: `EE + Thermal Enthalpy`; ZPE-corrected:
`EE + ZPE`. The values are Gaussian's: harmonic, rigid-rotor, ideal gas at the log's temperature and pressure
(1 atm unless the job set another); low-frequency modes move S and G strongly; no quasi-harmonic (QRRHO, Shermo)
correction and no 1 M standard-state correction (RT ln 24.46 = 1.89 kcal/mol per species at 298.15 K) is applied.

## Files

| file | default name (in the log's folder) | content |
|---|---|---|
| summary | `<stem>_summary.txt` | the text summary; `Saved Files` lists the files written |
| JSON | `--json-output <file>` | every value above (`final_geometry`, `charges.hirshfeld_cm5_rows_guess`, `charges.hirshfeld_cm5_raw_block`, …) |
| final geometry | `<stem>_final_geometry.com` / `.xyz` | the `.com` by gaussian-input-builder's `gaussian_input.com_text`: `%chk=<new stem>.chk`, the log's `%mem` and `%nprocshared`, its route as written (an `Opt Freq` log gives an `Opt Freq` input) without what a log cannot give: the ModRedundant option of Opt or Geom (no ModRedundant lines; an Opt without them is a plain optimization), Geom=Connectivity (no connectivity table; Gaussian stops without one), Geom=Check, AllCheck or Step (the .com carries the coordinates; Gaussian stops: `Atom specifications unexpectedly found in input stream`) and Guess=Read or TCheck (the .com's `%chk` is new; Guess=Read stops: `No data on chk file.`), each said under `Final Geometry .com` in the summary (`geometry_com_notes` in the JSON); the title, charge and multiplicity, the geometry; none for a periodic log (translation vectors); the `.xyz` by molio |
| SCF energies | `<stem>_optimizationEnergy.txt` | every SCF energy in order |
| charges | `<stem>_Charges.txt` | `[Hirshfeld charges]`, `[CM5 charges]`, `[Mulliken charges]`, each `# Not found in this Gaussian output.` when absent |

An explicit `--*-output` path is taken from the working directory.

## For other skills

`import parse_output` (`sys.path.insert(0, "$MOLAGENT_SKILLS/gaussian-parse-output/scripts")`):

| function | gives |
|---|---|
| `parse_gaussian_output(path, frequency_scale, orbital_window, homo_offsets, lumo_offsets)` | the dict of the JSON |
| `parse_termination(text)` (the last job's), `parse_scf_energies(text)`, `parse_optimization(text)`, `parse_frequencies(text, scale)` (the last complete table), `frequency_tables(text)` (each table: its values, complete or not), `parse_thermochemistry(text)`, `parse_orbital_energies(text, ...)`, `parse_dipole(text)`, `parse_polarizability(text)`, `parse_charges(text)`, `detect_common_errors(text)` | one value group of a log's text |
| `parse_route_cards(lines)`, `parse_method_basis(route, text)`, `parse_charge_multiplicity(text)` | the routes, the method and basis, the whole system's charge and multiplicity (the rows above) |
| `system_scf_energies(text)`, `parse_counterpoise(text)` | the SCF energies of the whole system (a counterpoise log's fragment calculations left out, up to the next full-system calculation, the counterpoise summary or the next job), each with `offset`, where its `SCF Done:` line starts in the text; each counterpoise corrected energy with its BSSE |
| `cm5_rows(text)` | `[(index, symbol, CM5)]` of the last Hirshfeld/CM5 block and its CM5 total (dft-charges-v2) |
| `choose_final_geometry(text, orientation)` | the last geometry (molio; the last job's), its source, the block counts |
| `log_source(path)` → `LogSource`, `log_template(src)` | a finished job as the start of the next one: the last geometry as given, charge and multiplicity, first route, `%chk`/`%mem`/`%nprocshared`, whether it optimized and whether its last job ended normally; a ValueError for a log without a geometry or a periodic one (translation vectors); the log as a template input (gaussian-sp, gaussian-freq) |
| `com_route(data)` | the route of the written `.com` and the notes of what it leaves out |

A log of several jobs (Opt Freq, `--Link1--`): the route (and a method/basis word in it) is the first job's; the
termination and the geometry the last job's; the frequencies the last complete table's; every other value is the
last one the file prints, of whichever job.
