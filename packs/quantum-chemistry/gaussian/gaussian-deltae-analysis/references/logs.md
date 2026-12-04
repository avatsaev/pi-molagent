# gaussian-deltae-analysis — what is read from a log, and the messages

Source: `scripts/deltae_analysis.py`; every row ran in `test_folder/gaussian-deltae-analysis` (122 cases on made-up
Gaussian 16 logs of every kind below, 14 of the user's logs and 5 logs of Gaussian 16 itself: 3 counterpoise, 2 Opt
Freq with IOp words), and its readers were compared on the user's 400 logs and Gaussian's 1155 test logs.

## The values of a log

| value | read from | by |
|---|---|---|
| route, method/basis word | the first route card (the route as the input gave it); the first word with a slash that is no `IOp(` or `SCRF`, else `Gen`, `GenECP`, `ChkBasis`, `ExtraBasis`; none: `UNPARSED` | gaussian-parse-output `parse_route_cards`; the words by gaussian-input-builder `split_route_tokens` |
| electronic energy (`SCF`) | the last `SCF Done:  E(…) = …` of the whole system (also the `a.u. after` form of a quadratically convergent SCF); in a `Counterpoise=N` log the fragment calculations are left out | gaussian-parse-output `system_scf_energies` |
| correlated energy (`--prefer-correlated`) | `EUMP2 =` (MP2), `EUMP3=` (MP3), `E(CORR)=` after `DE(Corr)=` (CCSD), `CCSD(T)=`: the last line of the highest of these that the log has | this script |
| ZPE, E, H, G sums and corrections | the last `Zero-point correction=`, `Thermal correction to …`, `Sum of electronic and … =` | gaussian-parse-output `parse_thermochemistry` |
| frequencies, `n_imaginary`, lowest | the log's last complete `Frequencies --` table (the `Frequencies ---` lines of HPModes left out) | gaussian-parse-output `parse_frequencies` |
| `normal_termination` | the last job's or step's text (after the last `Initial command:` or `Proceeding to internal job step` line): `True` when it ends with `Normal termination of Gaussian`; an `Error termination` (an `Opt Freq` whose Freq step failed), none (cut, crashed, still running): `False` | gaussian-parse-output `parse_termination` |
| counterpoise corrected energy, BSSE | the last `Counterpoise corrected energy =` with the `BSSE energy =` line after it (Hartree) | gaussian-parse-output `parse_counterpoise` |
| counterpoise interaction energies | `complexation energy = … kcal/mole` with `(raw)` or `(corrected)`, and `… interaction energy = … kcal` lines | this script |

The CP-corrected interaction energy in Ha is its kcal/mol line (two decimals) divided by 627.5094740631; the
CP-corrected total is printed to 12 decimals. Units: 1 Ha = 27.211386245988 eV = 627.5094740631 kcal/mol =
2625.4996394799 kJ/mol.

A two-step log (an `Opt` job, then a `--Link1--` `Freq … Geom=AllCheck Guess=Read` job, as gaussian-deltae writes an
`Opt Freq` job whose route has IOp words) is read as one: the route card is the Opt job's, the electronic energy the
Freq job's `SCF Done` (at the optimized geometry), the frequencies and thermochemistry the Freq job's, and
`normal_termination` the Freq job's. A Freq job cut without a termination line is `False`, with `NA` thermochemistry
and frequencies. An older `Opt Freq` run in one route with
IOp words ran its Freq step without them (Gaussian's own run: the Freq job's SCF energy −75.3152911703 against the
Opt's −75.3143544734; the two-step form gives −75.3143544734 in both), so its energy, frequencies and thermochemistry
are those of the default IOps.

## Finding the logs

Per job, the first that exists: `--output` by `role:label`, `role_label`, `role`, `label`; then
`<stem>.log`, `<stem>.out` (the stem of the job's `file`, then the file name itself) in `--output-dir`, in the
manifest's folder joined with the job file's folder, in the manifest's folder, in the working folder. A
`counterpoise_complex` job is read only by the counterpoise reader.

## The sums

ΔE(q) = complex(q) − Σ factor × fragment(q) over the `fragment` rows; `fragment_duplicate` rows are left out (their
fragment's `factor` carries them). A missing value of any component gives `NA` and a note. `--thermo`: `none` →
electronic; `zpe`, `enthalpy`, `gibbs` → electronic and that sum; `all` → electronic, zpe, enthalpy, gibbs;
`thermal` only through `--quantity`.

## Notes and warnings

| note | meaning |
|---|---|
| `<role> <label>: No electronic energy was found.` | no `SCF Done` line: `status` `no_energy` |
| `<role> <label>: Gaussian normal termination was not found.` | the last job or step did not end normally: crashed, cut, still running, a failed last step |
| `<role> <label>: Imaginary frequencies found: <n>; lowest = <f> cm^-1.` | not a minimum |
| `Missing output for <role> <label>; expected from input <file>.` | no log found: `status` `missing_output` |
| `Could not parse output for <role> <label>: <error>` | `status` `parse_error` (e.g. the path is a folder) |
| `Method/basis tokens differ or could not be parsed among outputs: <token> -> <role:label>,…; …` | two method/basis words among the logs |
| `One or more representative fragment energies use factor > 1 …` | a fragment stands for several |
| `Could not compute <q>: missing value for fragment(s) <labels>.`, `Could not compute <q>: missing complex value.` | an `NA` in the results |
| `Counterpoise manifest detected, but no counterpoise output file was found.` | the counterpoise log is missing |

## Errors (exit 2, `ERROR: <text>`)

| text | fix |
|---|---|
| `[Errno 2] No such file or directory: '<manifest>'`, `Expecting value: line … (char …)` | the manifest path; a broken JSON file |
| `Manifest is not a JSON object: <path>`, `Manifest does not contain a jobs list.` | not a gaussian-deltae manifest |
| `Output override must look like key=path. Got: …`, `Empty output override key in …`, `Duplicate output override key: <key>` | the `--output` form |
| `Output paths collide. Use a different --output-prefix or --json-output.` | other names |
| `Refusing to overwrite existing file <path>. Use --force to overwrite.` | `--force` or another prefix |
| `invalid literal for int() with base 10: '<x>'` | a manifest job's `factor` is no integer |
