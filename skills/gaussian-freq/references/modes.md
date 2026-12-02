# gaussian-freq — the modes, the route rules and the messages

Source: `scripts/freq_workflow.py`; every row ran in `test_folder/gaussian-freq` (170 cases on 23 of the user's
optimization logs and their .com/.chk files, and small test inputs).

## Modes

| mode | flags | geometry | route and settings from |
|---|---|---|---|
| from a log | `--optimized-output <log>` | the log's last geometry as given (gaussian-parse-output: Input, else Z-Matrix, else Standard orientation) | `--template-input <com>`, else the log's first route; neither: `--method` and `--basis` |
| from a log, checkpoint found | the same; the `.chk` the log's (else the template's) `%chk` names exists next to the log or in the working folder | the checkpoint (`%OldChk`, `Geom=Check`) | as above |
| from a checkpoint | `--oldchk <chk>` | the checkpoint | `--template-input <com>`, else `--method` (basis `ChkBasis`) |
| from an optimized .com | `--optimized-input <com>` | the `.com`'s atoms (molio) | the `.com` |
| a prepared input | `--input-com <com>` | a check only; with `--write`: the related log (`<stem>`, the stem without `_freq`/`_optfreq`/`_sp`, and without `_from_final_geom`; `.log` or `.out`), then the `.com`'s `%chk` when it exists | the `.com` |

`--input-com --write` without a related log or `.chk`: no file (a Freq input is only checked; an Opt input waits for
its optimization); `--force-oldchk-from-input` takes the `.com`'s `%chk` although it is missing here,
`--allow-initial-coordinates` its (unoptimized) coordinates.

## Route

- The template route without `SP`, `Freq` or `Freq=…`, `Opt…`, `TD…`, `NMR…`, `IRC…`; the Freq word added: `Freq`,
  `Freq=<option>`, `Freq=(<option>,<option>)` from the flags and the `--request` words; `#P`. A template's own Freq
  options are not kept.
- Checkpoint mode: `Geom=Check` (`--geom-mode allcheck`: `Geom=AllCheck`) and `Guess=Read`; a `Gen`/`GenECP` basis
  becomes `ChkBasis`.
- `--stable-check`: `Stable=Opt`, unless the route has a Stable word.
- Without a template: `<method>/<basis>` (checkpoint: basis `ChkBasis`), the Freq word, `SCRF=(<model>,Solvent=<name>)`
  or with `--eps` `SCRF=(<model>,Read)` (only with `--scrf-model`), `--extra-keyword` words. With a template these
  flags change nothing.
- `--request` words: no raman → NoRaman; raman, vcd, roa, anharmonic, hindered, projected, readfc / read fc,
  isotope → ReadIsotopes, hpmodes / high precision → HPModes, numerical → Numer.

## Blocks after the geometry

| mode | blocks written |
|---|---|
| coordinates (a log with a template, an optimized .com) | every block of the template or `.com` (Gen/GenECP basis, SCRF Read lines), then the ReadIsotopes block |
| a log without a template | the ReadIsotopes block |
| checkpoint | the template's SCRF Read blocks (when its route has SCRF Read); `Eps=<--eps>` when none; the `--scrf-read-line` lines added to the last block; the ReadIsotopes block |

ReadIsotopes block: `<temperature> <pressure> [<scale>]` (298.15 1.0), then each `--isotope-line`. `--eps` writes its
block also when the route has no `SCRF=(…,Read)`.

## Resources, names, atoms

| item | value |
|---|---|
| `%mem`, `%nprocshared` | `--mem`, `--nprocshared`; else the template's, then the log's (`%nproc` counts; a log without the line: its `Will use up to N processors`); none: `--write` stops, a preview shows `(give --mem)`, `(give --nprocshared)` |
| `%chk` | `--chk`, else `<stem>_freq.chk`; the stem without `_opt`, `_sp`, `_freq`, `_optfreq` |
| output | `--output`, else `<stem>_freq.com` next to the source (a file of that name is replaced) |
| title | `--title`; else the source title + ` frequency`; from a log `<log stem> frequency from final optimized geometry`; from a checkpoint without template `<chk stem> frequency` |
| charge, multiplicity | `--charge` and `--multiplicity` (both); else the log's last `Charge = … Multiplicity = …`, the template's line |
| atoms of a .com | molio, each label as written (`Bq`, `O1`, `C(Fragment=1)`); freeze flags dropped; a Z-matrix stops |

## Check report (`--input-com`)

`Detected job`: optfreq, freq_from_checkpoint, freq, opt, other. `Status`: PASS (exit 0), WARNING (exit 0),
REVIEW_REQUIRED (no Freq, exit 2).

| warning | fix |
|---|---|
| `User request mentions optimization and frequency, but this input is frequency-only. …` | gaussian-input-builder `--job optfreq`, or confirm the geometry is optimized |
| `User request appears to be frequency-only, but this input will run optimization plus frequency in one job.` | build from the finished optimization (step 4) |
| `User request mentions Freq=<option>, but the route does not contain that frequency option.` | step 4 with the option flag |
| `Anharmonic frequency calculations are substantially more expensive than harmonic frequencies.` | confirm with the user |
| `For Freq=ReadFC, do not repeat Raman unless …` | drop `--raman` |
| `Opt+Freq input has no coordinate block. …`, `Freq input has no coordinate block and no Geom=AllCheck.` | build from a log or checkpoint |
| `Frequency-only job assumes the provided coordinates are already optimized at the same method/basis level. …` | report it |
| `Geom=Check is present, but charge/multiplicity were not found after the title section.` | `--charge --multiplicity` |
| `Checkpoint geometry is requested, but neither %OldChk nor %Chk was found.` | `--oldchk <chk>` |
| `%OldChk is present but %Chk is missing. …` | `--chk <new>.chk` |
| `Checkpoint-based frequency job usually should include Guess=Read.` | rebuild with this script |
| `Checkpoint frequency job uses Gen/GenECP in the route. Prefer ChkBasis …` | `--oldchk` with `--template-input` |
| `Route has SCRF=(...,Read), but no SCRF Read data such as Eps=... was found …` | `--template-input`, or `--eps <e>` (checkpoint mode) |
| `Route uses Gen/GenECP, but no obvious basis block was found after coordinates.` | `--template-input` |

## Errors (exit 1, `ERROR: <text>`)

| text | fix |
|---|---|
| `Use one of --input-com, --optimized-input, --optimized-output, or --oldchk.` | one source flag |
| `Do not provide both --input-com and a Gaussian input file to --optimized-output.` | one source flag |
| `Could not find Gaussian route section in <file>` | the file is no Gaussian input; a log goes to `--optimized-output` |
| `[Errno 2] No such file or directory: '<file>'` | the path |
| `Could not find a Standard orientation or Input orientation coordinate table in <log>. …` | `--oldchk` or `--optimized-input` |
| `Provide both --charge and --multiplicity, or neither.` | both |
| `--method and --basis are required with --optimized-output when --template-input is not provided.` | `--template-input <com>` |
| `Optimized input has no coordinates. Use --oldchk mode instead.` | `--oldchk` |
| `%mem/%nprocshared: give …` | `--mem <gb>GB`, `--nprocshared <cores>` |
