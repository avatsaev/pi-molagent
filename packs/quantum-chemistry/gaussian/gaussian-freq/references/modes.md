# gaussian-freq — the modes, the route rules and the messages

Source: `scripts/freq_workflow.py`; every row ran in `test_folder/gaussian-freq` (227 cases on 23 of the user's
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
- Coordinate mode (a log's or a `.com`'s geometry written out): the template's `Geom=Check`, `Geom=AllCheck`,
  `Geom=Step=N`, `Guess=Read`, `Guess=TCheck` are left out, with the note `Left out <words>: the geometry is written as
  coordinates under a new %chk, …`. Checkpoint mode keeps them.
- `Geom=Connectivity` is left out when no block written is a connectivity table for the atoms (a log carries none; a
  checkpoint input writes none), with the note `Left out <word>: no connectivity table is written (<why>).`

## Blocks after the geometry

| mode | blocks written |
|---|---|
| coordinates (a log with a template, an optimized .com) | every block of the template or `.com` (connectivity table, Gen/GenECP basis, SCRF Read lines), the ReadIsotopes block before the first basis, ECP or PCM block |
| a log without a template | the ReadIsotopes block |
| checkpoint | the ReadIsotopes block, then the template's SCRF Read blocks (when its route has SCRF Read); `Eps=<--eps>` when none; the `--scrf-read-line` lines added to the last block |

ReadIsotopes block: `<temperature> <pressure> [<scale>]` (298.15 1.0), then each `--isotope-line`; Gaussian reads it
after the connectivity and ModRedundant input and before the basis, ECP and PCM input (it stops on `Eps=` read as the
temperature). `--eps` and `--scrf-read-line` act only in checkpoint mode, under `SCRF=(…,Read)`: with coordinates (a
log's or a `.com`'s geometry written out) they stop, as they would change nothing (the source's solvent is kept), and
under a route without `SCRF=(…,Read)` they stop (Gaussian would not read them: a gas-phase job). A block of
ModRedundant lines only is left out, with the note `Left out the ModRedundant lines of <source> (a frequency job reads
none): …`, unless the route has `Geom=ModRedundant` or `Freq=ModRedundant` (`--freq-option ModRedundant`). A
connectivity table as the first block of a source whose route has no `Geom=Connectivity` is left out, with the note
`Left out the connectivity table of <source>: the route has no Geom=Connectivity, …` (gaussian-scan's and
gaussian-deltae's rule).

## Resources, names, atoms

| item | value |
|---|---|
| `%mem`, `%nprocshared` | `--mem`, `--nprocshared`; else the template's, then the log's (`%nproc` counts; a log without the line: its `Will use up to N processors`); none: `--write` stops, a preview shows `(give --mem)`, `(give --nprocshared)` |
| `%chk` | `--chk`, else `<stem>_freq.chk`; the stem without `_opt`, `_sp`, `_freq`, `_optfreq` |
| output | `--output`, else `<stem>_freq.com` next to the source (a file of that name is replaced) |
| title | `--title`; else the source title + ` frequency`; from a log `<log stem> frequency from final optimized geometry`; from a checkpoint without template `<chk stem> frequency` |
| charge, multiplicity | `--charge` and `--multiplicity` (both); else the log's last `Charge = … Multiplicity = …`, the template's line |
| a charge line of several pairs (counterpoise, Guess=Fragment: `0 1 0 1 0 1`) | written whole when the route keeps `Counterpoise=` or `Guess=Fragment`; `--charge`/`--multiplicity` stop (only that line knows each fragment's pair); such a route from a log stops (no `Fragment=` labels, no fragment pairs); a counterpoise `.com` of one pair stays one pair |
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
| `<option>: a frequency input written with coordinates keeps its source's solvent and writes no SCRF Read lines, so <option> would change nothing. …` | checkpoint mode: `--oldchk <chk>` with a template whose route has `SCRF=(<model>,Read)`, or `--method`, `--scrf-model <model>` |
| `<option>: the route has no SCRF=(<model>,Read) (<template>'s has none), …` (`--eps`, `--scrf-read-line` or both) | a template whose route has `SCRF=(<model>,Read)`, or no `--template-input` and `--method`, `--scrf-model <model>`, `--eps <e>` |
| `<option>: the route has no SCRF=(<model>,Read), …: --scrf-model <model> with --eps <e> writes SCRF=(<model>,Read).` | `--scrf-model <model>` |
| `<com>: its charge line '<line>' gives each fragment's charge and multiplicity too, and only it knows them: …` | step 4 without `--charge`/`--multiplicity` |
| `<com>: its charge line '<line>' has several charge and multiplicity pairs, but the route has no Counterpoise= or Guess=Fragment …` | an ONIOM or other several-pair input: the user writes it |
| `The route keeps <word>, which needs each atom's Fragment= number, but the geometry of <log> carries none: …` | `--oldchk <chk> --template-input <com>`, or `--optimized-input <com>` with the labels |
| `The route keeps <word>, which reads each fragment's charge and multiplicity; a log gives only the whole system's: …` | `--template-input <com>` with the whole charge line |
