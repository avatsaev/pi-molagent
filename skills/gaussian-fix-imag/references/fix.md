# gaussian-fix-imag — the geometry, the route and the messages

Source: `scripts/fix_imaginary.py`; every row ran in `test_folder/gaussian-fix-imag` (79 cases on the user's 5 logs
with imaginary modes, 3 logs without, and made-up water logs).

## The geometry and the modes

Gaussian prints the normal-mode vectors in the Standard orientation (the Input orientation when the job has no
Standard one, e.g. NoSymm). The geometry is therefore the log's last Standard orientation, else its last Input
orientation, read by gaussian-parse-output (`log_source(path, orientation="standard")`, molio). Checked on the user's
logs: over all modes, the net rotation Σ mᵢ (rᵢ × dᵢ) of the printed vectors is about half as large with the Standard
as with the Input coordinates (`test_folder/gaussian-fix-imag/harness/frame_test_all.py`). The next Opt Freq job sets
its own orientation, so the frame of the written input does not matter to Gaussian.

| item | rule |
|---|---|
| modes | every `Frequencies --` group with its `Atom AN X Y Z` table; imaginary: below 0; significant: at or below `--threshold` (−20 cm⁻¹) |
| chosen mode | the `--imag-index`-th significant mode in log order; with `--fix-small` and none significant, the most negative |
| displacement | new = old + sign × amplitude × vector; with `--max-displacement d` the vector scaled so the largest atom moves d Å |
| several jobs in one log | the atom count of the geometry must equal the rows of every mode table |

## Route and Link 0

- The route: `--route`, else the template's, else the log's first route; `SP`, `Geom=…`, `Guess=Read`, `ChkBas`,
  `ChkBasis` removed; `Opt` and `Freq` added when missing; `#P`; method, basis, SCRF, Pop, Integral and the other
  words kept.
- Without `--template-input`, a route with Gen, GenECP (also as `method/Gen`), Pseudo=Read or ExtraBasis stops: those
  blocks are only in the original input. An `SCRF=(…,Read)` route also needs the template (its Eps lines), which the
  script does not detect.
- Link 0: `%chk=<output stem>.chk` (or `--chk`); the template's other lines except `%OldChk`; `%mem`, `%nprocshared`
  from `--mem`, `--nprocshared`, else the template's, then the log's (`%nproc` counts; a log without the line: its
  `Will use up to N processors`); none: the run stops.
- Charge and multiplicity: `--charge`, `--multiplicity`; else the template's line; else the log's last
  `Charge = … Multiplicity = …`.
- Title: `<template title or "<log stem> imaginary-frequency fix"> imaginary-mode displacement <plus|minus>; Opt Freq`.

## Errors (exit 1, `ERROR: <text>`)

| text | fix |
|---|---|
| `[Errno 2] No such file or directory: '<log>'` | the path |
| `Could not find Standard orientation or Input orientation in Gaussian output.` | the job printed no geometry: a finished frequency log |
| `Could not parse any Gaussian frequency normal modes from the output.` | the log has no frequency job |
| `Atom count mismatch: N coordinates but M mode vectors.` | one job per log |
| `--imag-index K is out of range; found N significant imaginary mode(s).` | an index up to N |
| `direction must be +1/plus, -1/minus, or both` | one of these |
| `--output cannot be used with --direction both. …` | drop `--output` |
| `The route appears to use Gen/GenECP/Read-style external data. …` | `--template-input <com>` |
| `Could not determine the route section from the output. …` | `--route` or `--template-input` |
| `Could not determine charge/multiplicity. …` | `--charge`, `--multiplicity` |
| `%mem/%nprocshared: give …` | `--mem <gb>GB`, `--nprocshared <cores>` |
