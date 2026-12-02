# gaussian-ir-raman — the values, the scaling lookup, the spectrum and the activity table

Source: `scripts/ir_spectrum.py`; every row ran in `test_folder/gaussian-ir-raman` (199 cases on 21 of the user's IR
logs, their 6 `Freq=Raman` logs of 443-atom trimers, and made-up logs), and the sticks, spectra, tables and counts
were recomputed there without the skill's code (`harness/verify.py`).

## Values from the log

| value | read from |
|---|---|
| modes | every `Frequencies --` block that has its `IR Inten --` line, three modes per block, in log order; HPModes blocks (`Frequencies ---`) are not read |
| frequency, reduced mass, force constant, IR intensity, Raman activity | the `Frequencies --`, `Red. masses --`, `Frc consts  --`, `IR Inten    --`, `Raman Activ --` lines (cm^-1, amu, mDyne/A, km/mol, A^4/amu); `Depolar (P)`, `Depolar (U)` are not read |
| an overflow | a field Gaussian printed as `************` (its F12.4 field holds 9999999.9999 at most; the user's cation and dication trimer logs have 54, 34 and 2 Raman activities so): the value of its own mode, written `************`; as a Raman activity it counts as above every threshold; as a frequency or IR intensity it stops the run |
| imaginary modes | the frequencies below 0, unscaled |
| route | the route that starts at the last line of the log beginning with `#`, read by gaussian-parse-output's `parse_route_cards`: a route Gaussian wrapped at 70 columns joined as it cut it (`… Freq`), an archive line ended at its first backslash, spaces normalised. After `Opt Freq` the Link1 Freq route (`#N Geom=AllCheck Guess=TCheck SCRF=Check GenChk RM062X/6-31G(d,p) Freq`); a Freq-only log whose archive line starts with the route: that route, without the archive's title and coordinates |
| method, basis | the first word of that route with a `/`, not `SCRF=…`: `RM062X/6-31G(d,p)` gives `RM062X` and `6-31G(d,p)`; no such word: `not found` |

Several frequency jobs in one log: their modes follow one another (mode numbers go on) and all enter the spectrum.

## Scale factor

`--scale-factor` wins; else `--use-scaling-factor` looks the method/basis up; else 1.0. The database is the
`--scaling-db` file (only that one), else `$GAUSSIAN_SCALING_DB`, else `data/vibrational_scaling.txt` (the harmonic
factors of the NIST CCCBDB, https://cccbdb.nist.gov/vibscalejustx.asp). Its lines after `[vibrational_scaling_factors]`
read `method | basis | factor | aliases | source`; an alias is a basis or a method/basis, aliases separated by commas
outside parentheses (`M062X/6-31G(d,p), M06-2X/6-31G(d,p)`).

The match is exact after lower case, without spaces, `_`, `-` and `/`, ω written w, and without an R, U or RO prefix
before B3LYP, B3PW91, BLYP, B1B95, PBE1PBE, PBEPBE, M062X, wB97XD, MP2 or HF (`RM062X/6-31G(d,p)` matches
`M06-2X/6-31G**` by its alias). Tested:

| method/basis as printed | factor |
|---|---|
| RM062X/6-31G(d,p), M062X/6-31g** (the user's logs) | 0.950 |
| RB3LYP/6-31+G(d,p); RB3LYP/6-31G(d,p) (the user's logs) | 0.964; 0.961 |
| RB3LYP/6-31G(d), B3LYP/6-31G(d), b3lyp/6-31g(d) | 0.960 |
| UwB97XD/6-31G(d); wB97XD/cc-pVDZ | 0.949; 0.955 |
| PBE1PBE/6-31G(d,p); MP2/6-31G(d) | 0.953; 0.943 |
| RHF/6-31G(d), UHF/6-31G(d), ROHF/6-31G* | 0.899 |
| B3LYP/Gen, CAM-B3LYP/def2TZVP | none: `no exact scaling-factor match` |

| `Scale source` | when |
|---|---|
| `<database file name>: <source column>` | found |
| `user-provided --scale-factor`; `no scaling requested` | `--scale-factor`; no scaling flag |
| `method/basis not detected from route; no scaling applied` | no method/basis word in the route (`#P B3LYP Freq`) |
| `no exact scaling-factor match for <method>/<basis> in <file>; no scaling applied` | the pair is not in the database |
| `scaling database not found (<path>); no scaling applied` | the file does not exist |
| `scaling database has no entries (<path>); no scaling applied` | the file has no `[vibrational_scaling_factors]` lines |

Scaled frequency = factor × frequency, for every mode, the imaginary ones too.

## Spectrum

The grid is x = x-min + j·step, j = 0 … round((x-max − x-min)/step) with Python's round (half to even): when the
range is no multiple of the step the last point lies up to step/2 before or beyond x-max (`--x-max 10 --step 4`: 0, 4,
8; `--step 6`: 0, 6, 12). Each point is the sum over the modes with a scaled frequency above 0 (every mode with
`--include-imaginary`) of, with I the IR intensity, x0 the scaled frequency and h the HWHM (FWHM/2):

| line shape | `--intensity-mode height` | `--intensity-mode area` |
|---|---|---|
| gaussian | I exp(−ln2 ((x − x0)/h)²) | I √(ln2/π)/h exp(−ln2 ((x − x0)/h)²) |
| lorentzian | I h² / ((x − x0)² + h²) | I h / (π ((x − x0)² + h²)) |

Height: a lone peak reaches I (km/mol) at x0; area: its integral is I. The spectrum is IR only.

## Activity table

Active means strictly above the threshold (`--ir-threshold`, `--raman-threshold`). `IR_active` and `Raman_active`
are `yes` or `no`; `Raman_active` is `NA` when the log has no Raman activity. A mode without a Raman value in a log
that has them counts as 0.

| `activity_label` | when |
|---|---|
| `IR + Raman active`, `IR active only`, `Raman active only`, `inactive by thresholds` | the log has Raman activities |
| `IR active; Raman not available`, `IR inactive by threshold; Raman not available` | it has none |

## Files

Sticks: `mode` (6 wide), frequency (16.8f), scaled frequency (20.8f), IR intensity (20.8f), reduced mass (16), force
constant (20), Raman activity (20), each with 8 decimals, empty when the log does not print it. Spectrum: wavenumber
(16.8f), intensity (20.10f). Activity table: the sticks' first four columns, the Raman activity (24, `NA` when none),
`IR_active`, `Raman_active`, the label. The summary's `Peak HWHM`, `Spectrum range` and `Spectrum step` are printed
with 6 significant digits; the spectrum's `# hwhm_cm-1` in full.
