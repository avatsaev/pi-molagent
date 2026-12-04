# gaussian-sp — the modes, the route rules and the messages

Source: `scripts/sp_workflow.py`; every row ran in `test_folder/gaussian-sp` (206 cases on 23 of the user's
optimization logs and their .com/.chk files, and small test inputs).

## Modes

| mode | flags | geometry | route and settings from |
|---|---|---|---|
| from a log | `--optimized-output <log>` | the log's last geometry as given (gaussian-parse-output: Input, else Z-Matrix, else Standard orientation) | `--template-input <com>`, else the log's first route |
| from a log, checkpoint found | the same; the `.chk` the log's (else the template's) `%chk` names exists next to the log or in the working folder | the checkpoint (`%OldChk`, `Geom=Check`) | as above |
| from a checkpoint | `--oldchk <chk>` | the checkpoint | `--template-input <com>`, else `--method` (basis `ChkBasis`) |
| from an optimized .com | `--optimized-input <com>` | the `.com`'s atoms (molio) | the `.com` |
| a prepared input | `--input-com <com>` | a check only; with `--write`: the related log of the same folder (`<stem>`, `<stem>_opt`, `_optfreq`, `_opt_freq`, `_freq`, `_optimization`, and the stem without `_opt`/`_freq`; `.log` or `.out`; the one with `Optimization completed` first), then as "from a log" with the `.com` as template | the `.com` |

`--input-com --write` without a related log: no file; `--force-oldchk-from-input` takes the `.com`'s `%chk` as
`%OldChk`, `--allow-input-coordinates` its (unoptimized) coordinates.

## Route

- The source route without `SP`, `Opt…`, `Freq…`, `TD…`, `NMR…`, `IRC…`, `Force`; `SP` added (`--no-explicit-sp`: none); `#P`.
- `--method`/`--basis` replace the first `method/basis` word; no such word: `--method` gives `<method>/<basis or ChkBasis>`.
- Checkpoint mode: `Geom=Check` (`--geom-mode allcheck`: `Geom=AllCheck`) and `Guess=Read` (`--no-guess-read`: none); a `Gen`/`GenECP` basis becomes `ChkBasis` unless `--method` or `--basis` is given.
- `--scrf-model`, `--solvent`, `--eps`, `--remove-scrf` replace every SCRF word: `SCRF=(<model>,Solvent=<name>)`, with `--eps` `SCRF=(<model>,Read)`, model IEFPCM by default; `--eps` wins over `--solvent`.
- `--population`, `--pop-keyword` replace every Pop word: cm5, hirshfeld, hirshfeld-cm5 → `Pop=Hirshfeld`; mulliken, full → `Pop=Full`; mk, merz-kollman, esp → `Pop=MK`; none → no word; `--pop-keyword <kw>` as given (`Pop=<kw>` when it lacks `Pop`).
- `--extra-keyword` words are appended; SP, Geom=Check, Geom=AllCheck, Guess=Read are written once.
- Coordinate mode (a log's or a `.com`'s geometry written out): the source's `Geom=Check`, `Geom=AllCheck`,
  `Geom=Step=N`, `Guess=Read`, `Guess=TCheck` are left out, with the note `Left out <words>: the geometry is written as
  coordinates under a new %chk, …` (the new `%chk` holds nothing to read; Gaussian stops on coordinates under
  Geom=Check). Checkpoint mode keeps them.
- `Geom=Connectivity` is left out when no block written is a connectivity table for the atoms (a
  log carries none; a checkpoint input writes none), with the note `Left out <word>: no connectivity table is written
  (<why>).` (Gaussian stops: "End of file reading connectivity.").

## Blocks after the geometry

| mode | blocks written |
|---|---|
| coordinates (a log with a template, an optimized .com) | every block of the template or `.com` (Gen/GenECP basis, SCRF Read lines) |
| a log without a template | none |
| checkpoint | the template's SCRF Read blocks only |
| any, route with `SCRF=(…,Read)` and `--eps` | one block `Eps=<--eps>` and the `--scrf-read-line` lines, in place of the source's SCRF Read blocks (Gaussian reads only the first PCM block) |
| any, route with `SCRF=(…,Read)`, `--scrf-read-line` only | the lines added to the source's SCRF Read block; none: a block of them |

A block of ModRedundant lines only (an `Opt=ModRedundant` source's, e.g. `B 1 2 F`) is left out, with the note `Left
out the ModRedundant lines of <source> (a single point reads none): …`, unless the route has `Geom=ModRedundant`; a
single point reads none, and Gaussian would read them as the next section (the PCM input). A connectivity table as the
first block of a source whose route has no `Geom=Connectivity` is left out, with the note `Left out the connectivity
table of <source>: the route has no Geom=Connectivity, …` (gaussian-scan's and gaussian-deltae's rule; Gaussian would
read it as the next section, e.g. a Gen basis).

## Resources, names, atoms

| item | value |
|---|---|
| `%mem`, `%nprocshared` | `--mem`, `--nprocshared`; else the template's, then the log's (`%nproc` counts; a log without the line: its `Will use up to N processors`); none: `--write` stops, a preview shows `(give --mem)`, `(give --nprocshared)` |
| `%chk` | `--chk`, else `<stem>_sp.chk`; the stem without `_opt`, `_freq`, `_optfreq`, `_opt_freq`, `_sp`, `_singlepoint`, `_single_point` |
| output | `--output`, else `<stem>_sp.com` next to the source (a file of that name is replaced) |
| title | `--title`; else the source title + ` single point`; from a log `<log stem> single point from final optimized geometry`; from a checkpoint without template `<chk stem> single point` |
| charge, multiplicity | `--charge` and `--multiplicity` (both); else the log's last `Charge = … Multiplicity = …`, the template's line |
| a charge line of several pairs (counterpoise, Guess=Fragment: `0 1 0 1 0 1`) | written whole when the route keeps `Counterpoise=` or `Guess=Fragment`; `--charge`/`--multiplicity` stop (only that line knows each fragment's pair); such a route from a log stops (no `Fragment=` labels, no fragment pairs); a counterpoise `.com` of one pair stays one pair |
| atoms of a .com | molio, each label as written (`Bq`, `O1`, `C(Fragment=1)`, `6`); freeze flags (`-1`, `0`) dropped; a Z-matrix stops |

## Check report (`--input-com`)

`Detected job`: sp, sp_from_checkpoint, opt, freq, optfreq, td, nmr, irc, force. `Status`: PASS (exit 0), WARNING
(exit 0), REVIEW_REQUIRED (not a single point, exit 2).

| warning | fix |
|---|---|
| `SP input has no coordinate block and no Geom=Check/AllCheck.` | build from a log or checkpoint |
| `Geom=Check is present, but charge/multiplicity were not found after the title section.` | `--charge --multiplicity` |
| `Checkpoint geometry is requested, but neither %OldChk nor %Chk was found.` | `--oldchk <chk>` |
| `%OldChk is present but %Chk is missing. Add a new %Chk for the SP job.` | `--chk <new>.chk` |
| `Checkpoint-based SP jobs commonly include Guess=Read when continuing at the same level.` | rebuild with this script |
| `Route has SCRF=(...,Read), but no SCRF Read data such as Eps=... was found …` | `--eps <e>`, or `--template-input` |
| `Route uses Gen/GenECP, but no obvious basis block was found after coordinates.` | `--template-input`, or `--oldchk` (ChkBasis) |
| `The user request does not look like a single-point request. …` | ask whether a single point is meant |

## Errors (exit 1, `ERROR: <text>`)

| text | fix |
|---|---|
| `Use one of --input-com, --optimized-input, --optimized-output, or --oldchk.` | one source flag |
| `Do not provide both --input-com and a Gaussian input file to --optimized-output.` | one source flag |
| `Could not find Gaussian route section in <file>` | the file is no Gaussian input; a log goes to `--optimized-output` |
| `[Errno 2] No such file or directory: '<file>'` | the path |
| `Provide both --charge and --multiplicity, or neither.` | both |
| `--basis was given but no method/basis token was found in the template route. Provide --method too.` | `--method` too |
| `Unknown --population value: <x>` | cm5, hirshfeld, mulliken, full, mk, esp, none, or `--pop-keyword` |
| `Optimized input has no coordinates. Use --oldchk mode instead.` | `--oldchk` |
| `%mem/%nprocshared: give …` | `--mem <gb>GB`, `--nprocshared <cores>` |
| `<com>: its charge line '<line>' gives each fragment's charge and multiplicity too, and only it knows them: …` | step 4 without `--charge`/`--multiplicity` |
| `<com>: its charge line '<line>' has several charge and multiplicity pairs, but the route has no Counterpoise= or Guess=Fragment …` | an ONIOM or other several-pair input: the user writes it |
| `The route keeps <word>, which needs each atom's Fragment= number, but the geometry of <log> carries none: …` | `--oldchk <chk> --template-input <com>`, or `--optimized-input <com>` with the labels |
| `The route keeps <word>, which reads each fragment's charge and multiplicity; a log gives only the whole system's: …` | `--template-input <com>` with the whole charge line |
