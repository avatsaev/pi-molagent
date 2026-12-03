# gaussian-scan — modes, defaults, messages

Source: `scripts/scan_workflow.py`; every case below ran in `test_folder/gaussian-scan` (DME xyz, its Gaussian
input and log, a DME dimer; 34 of the user's Gaussian inputs, the 21 with their own ModRedundant lines among them,
and 20 of their logs; made-up inputs for each block, label, Link 0 form, second job, counterpoise and Guess=Fragment
form, connectivity table and periodic input).

## Scan specification per mode

`relaxed`, `rigid-gaussian`: at least one `--coord TYPE:atoms:steps:step_size` or `--scan-line`. Atom ids
are 1-based in the atom order of `--input` (a log: its last geometry). `steps` above 0, `step_size` nonzero.

| TYPE | atoms | meaning | example | written |
|---|---|---|---|---|
| `B` | 2 | bond length, A | `B:1,2:10:0.05` | `B 1 2 S 10 0.05` |
| `A` | 3 | angle, deg | `A:1,2,3:12:2.0` | `A 1 2 3 S 12 2.0` |
| `D` | 4 | dihedral, deg | `D:1,2,3,4:36:10.0` | `D 1 2 3 4 S 36 10.0` |
| `L` | 4 | linear bend | `L:1,2,3,4:10:2.0` | `L 1 2 3 4 S 10 2.0` |

`--scan-line` passes any ModRedundant line as written (freeze `F`, ranges); repeatable. At most 3 active `S`
coordinates in one job; more run as separate nested jobs.

`external-rigid`, `external-relaxed`: `--fragment-fixed "A:1-12"`, `--fragment-moving "B:13-24,30"` (a `LABEL:`
prefix, 1-based, lists allowed, no shared atom). Example: `--fragment-fixed "A:1-12" --fragment-moving "B:13-24"
--direction com-vector --steps 12 --step-size 0.2 --start-offset 3.0 --method wB97XD --basis "6-31G(d,p)"`. Point `i` moves the moving fragment by `start_offset + i * step_size` A,
`i = 0 … steps-1`; one `.com` per point. `--direction`: `com-vector` (mass-weighted centres, fixed to moving),
`centroid-vector`, `xyz` with `--direction-vector 0,0,1`, `atom-pair` with `--direction-atoms i,j`.
`external-relaxed`: `--constraint-line "B 1 13 F"` (repeatable) makes the job `Opt=ModRedundant`.
`--auto-detect-fragments` proposes the fragments in a dry run: atoms within 1.25 x the sum of their covalent
radii (`lib/check_contacts.py`, 0.85 A for an element it does not list) are joined.

`gic-relaxed`: `--gic-file <file>` and/or `--gic-line "R1 = ..."`, `--gic-line "R1(NSteps=10,StepSize=0.1)"`;
`--scan-line` is GIC text here too; `--coord` is refused (ModRedundant syntax).

`auto-gic-relaxed`: two fragments as above; the GIC lines of their centre distance are written
(`--gic-center centroid|mass`, `--gic-coordinate-name`, `--steps`, `--step-size`); `--coord` and
`--scan-line` are refused. Masses: molio's standard atomic weights (H 1.008).

## Level of theory and the source file

| source | route | charge, multiplicity | atoms |
|---|---|---|---|
| `.xyz` (first frame) | `--method` and `--basis` required | `0 1`, else `--charge`, `--multiplicity` | molio's elements |
| `.com`, `.gjf`, `.gau`, `.inp` | its route, unless `--method` and `--basis` (both) | the file's charge line; a counterpoise or Guess=Fragment job: the whole line (Fragment jobs below) | each label as written (`C1`, `H(Iso=2)`, `C(Fragment=1)`, `Bq`); masses and radii of its element |
| `.log`, `.out` (last geometry, as given: Input, else Z-Matrix, else Standard orientation) | its first route card, as Gaussian printed it (lines of 70 characters joined, ended at a backslash) | its first charge line (a counterpoise log: the whole system) | molio's elements |

The method/basis word of a route is the first word `method/basis`, the method with or without options in
parentheses (`MP2(Full)/6-31G(d)`); `IOp(...)`, `ONIOM(...)`, `Gen/...` and a word starting with a digit are not
one. A route without one needs `--method` and `--basis`.

`--template-input <file>.com` (a Gaussian input with coordinates) gives its route and the blocks after its
coordinates (custom basis, ECP, `SCRF=Read` data) instead. Every point of a scan gets the same route: method,
basis, solvent, dielectric, basis/ECP blocks, tuned-omega IOPs.

The text after the coordinates of each input: the source's and the template's blocks in their order, the scan, GIC
or constraint lines before the first basis/ECP block (a block with `****` or an `El 0` line), the `SCRF=Read`
blocks last (a block with an `Eps=`, `EpsInf=` or `Solvent...=` line), one blank line between blocks. Left out of
the source and the template, each with a note (Summary notes):

| left out | what counts |
|---|---|
| a block made only of ModRedundant lines (Gaussian would read it instead of the scan lines) | every line `[type] atoms [value] [action [numbers]]`: a type `B` `A` `D` `L` `X` with 2, 3, 4, 4 (the last may be `-1`), 1 atoms, or atoms `1`-`4` without a type; atoms are numbers from 1 or `*`; an action `A` `F` `B` `K` `R` `D`, `H` and one number, `S` steps and step; any case; at least one line with a type, an action or a `*` (`B 66 39 S 30 0.2`, `* * * * F`, `d 2 5 6 9 s 36 10.0`, `1 B`) |
| everything from a `--Link1--` line on (a second job) | the line in any case, with spaces around it |

Every other block stays as it is: connectivity, basis/ECP (shell lines `S 3 1.00`, `D 1 1.00` too), `SCRF=Read`,
GIC lines (`R1 = B(1,2)`), a block of numbers only (`1 2 1.4714`), a block that mixes ModRedundant lines with other
lines. A line to keep: give it again with `--scan-line` or `--constraint-line`.

Fragment jobs: a route (the template's, else the source's) or an `--extra-keyword` with `Counterpoise=N` (or
`Counter=N`) or `Guess=Fragment=N` (also `Guess(Fragment=N)`, `Guess=(...,Fragment=N)`), and a `.com` source with a
charge line of the system and each fragment (`0 1 1 2 -1 2`, a negative multiplicity for a fragment of opposite spin):
every input keeps the keyword, the whole charge line and the atom labels (`C(Fragment=1)`), with a note;
`--charge`/`--multiplicity` other than the system's pair stop (change the source's charge line instead). A source with
one charge pair keeps it; with a template without the keyword the job has none: one pair. Such a job stops when no
atom names its fragment (a log, an `.xyz`, a `.com` of plain atoms: no input can say which atom is in which fragment;
give the job's `.com` with its labels as `--input`) and on fragment numbers after the coordinates (`C 0.0 0.0 0.0 1`:
write `C(Fragment=1) 0.0 0.0 0.0`).

A periodic input, a `.com` with translation vectors (`Tv` lines), stops: the scan inputs are of a molecule.

Solvent: gas phase by default; `--solvent toluene --scrf-model IEFPCM`; a dielectric `--scrf-model IEFPCM
--eps 3.0` writes `SCRF=(model,Read)` and an `Eps=` line after the scan, GIC and constraint lines.

## Defaults

| option | default |
|---|---|
| `--steps`, `--step-size`, `--start-offset` | `10`, `0.1`, `0.0` |
| `--direction`, `--direction-vector` | `com-vector`, `0,0,1` |
| `--job` | `sp` (`external-rigid`; another is refused without `--force`), `opt` (`external-relaxed`) |
| `--gic-route-keyword`, `--gic-coordinate-name`, `--gic-center` | `Opt=ReadAllGIC`, `Rfrag`, `centroid` |
| `NoSymm` | added to `relaxed`, `gic-relaxed`, `auto-gic-relaxed`; `--no-nosymm` leaves it out |
| `--scrf-model` | `IEFPCM` |
| `--extra-keyword <kw>` | none; repeatable |
| `--mem`, `--nprocshared` | the template's, then the input's Link 0 (`%nproc` counts); none: `--write` stops |
| `--output-prefix` | `<input stem>_<scan-mode>`, sanitized; a name, not a path |
| `--summary`, `--manifest-json` | `BASE_scan_workflow_summary.txt`, `BASE_scan_manifest.json` |

## Summary notes

| note | meaning |
|---|---|
| `removed geom=connectivity ...`, `removed dangling connectivity block ...` | the source's connectivity did not match its atoms; the route keeps `geom=connectivity` (also `Geom=Connect`) only with the connectivity table of the atoms as molio reads it (`fmt_qc.connectivity_table`): one row per atom, numbered `1..N` in order, each the atom, then pairs of a neighbour `1..N` and a bond order |
| `replaced existing job keyword option(s): ...` | `Opt(...)`, `Freq(...)` or `Scan(...)` options of the source were dropped; give one back with `--extra-keyword` |
| `com-vector requested but atomic masses are missing for ...; using centroid-vector instead.` | a dummy atom has no mass |
| `Automatic centroid/COM GIC generation is experimental.` | read `BASE_auto_gic_definition.txt` before running |
| `<file>: left out its own ModRedundant lines (Gaussian would read them, not the scan lines): <lines>` | the source's or template's ModRedundant block is not in the inputs; give a line to keep with `--scan-line` or `--constraint-line` |
| `<file>: left out everything from line <n> ('--Link1--', a second job) on.` | only the first job's route and blocks are used |
| `Counterpoise kept: every input has the whole charge line of <file>, '<line>' (the system, then each fragment), and its atom labels as written.` | every point is a counterpoise job (Gaussian runs the system and each fragment) |
| `Guess=Fragment kept: every input has the whole charge line of <file>, '<line>' (the system, then each fragment), and its atom labels as written.` | every point starts from the fragments' guess, each with its charge and multiplicity |

## Errors (`ERROR: <text>`, exit 1)

| text | cause |
|---|---|
| `input file not found: <path>` | `--input` or `--template-input` names no file |
| `Unsupported input file type` | suffix not `.xyz .com .gjf .gau .inp .log .out` |
| `No Gaussian route section found`, `Could not find charge/multiplicity line` | a Gaussian input without a `#` route line right after its Link 0 lines (a `!` comment line before them counts as none), or without a charge line |
| `no atoms after the charge and multiplicity line`, `a Z-matrix or a line that is no Cartesian atom` | no Cartesian coordinates (a header-only template, a Z-matrix) |
| `No usable geometry found in Gaussian output` | the log has no orientation block (the job stopped early) |
| `no element in line: …`, `line 1 should hold the atom count`, `the frame at line … lists … atoms but the file ends first` | a malformed `.xyz` or an unknown element |
| `--steps must be positive.`, `--step-size must be nonzero for external/GIC distance scans.` | a zero or negative count, a zero step |
| `Provide at least one --coord or --scan-line …`, `--coord must be TYPE:atoms:steps:step_size`, `Unsupported coordinate type`, `B/A/D scan requires …`, `L linear-bend scan requires exactly four atoms` | the `--coord` text |
| `Gaussian simultaneous relaxed scans should use at most 3 active S scan coordinates in one job` | 4 or more `S` coordinates |
| `--coord uses ModRedundant syntax and is not compatible with gic-relaxed.`, `--coord/--scan-line are not used in auto-gic-relaxed.`, `gic-relaxed requires --gic-file, --gic-line, and/or --scan-line …` | the flags of a GIC mode |
| `External fragment scans require --fragment-fixed and --fragment-moving`, `Fragment must look like A:1-10,15`, `Atom indices are 1-based and must be positive.`, `Fragment <L> atom index/indices outside 1..<N>`, `contains duplicate atom index/indices`, `Fixed and moving fragments overlap at atom index/indices` | the fragment lists |
| `Auto-detection found only one fragment; refusing …`, `More than two fragments were auto-detected …` | close-contact or pi-stacked molecules: give both fragments; `--force` does not override it |
| `Refusing to write fragment-scan inputs until fragments are confirmed. Use --confirm-fragments or --force.` | `--write` before the user confirmed |
| `external-rigid with a non-SP job is not allowed by default …`, `--job must be sp, opt, optfreq, or freq` | the job type |
| `--direction atom-pair requires --direction-atoms i,j`, `Atom-pair direction must be i,j`, `--direction-atoms <i,j>: both atoms must be within 1..<N>`, `XYZ vector must be like 0,0,1`, `Direction vector has zero length.` | the direction |
| `No method/basis found in source route. Provide --method and --basis.`, `Both --method and --basis are required …` | the level of theory |
| `Missing atomic masses for: …`, `Cannot build mass-center GIC; missing atomic masses for: …` | a dummy atom with `--direction com-vector` or `--gic-center mass` |
| `%mem/%nprocshared: give --mem and --nprocshared (not given, and the starting file has none).` | no `--mem` / `--nprocshared` and no `%mem` / `%nprocshared` in the template or the input (an `.xyz`) |
| `Refusing to overwrite existing file <path>. Use --force to overwrite.` | files of an earlier run |
| `<file> is a counterpoise input (charge line '<line>': the system, then each fragment): --charge/--multiplicity would change the system's pair only; …`, `<file> is a Guess=Fragment input …` | `--charge` or `--multiplicity` with a fragment-job source: change its charge line instead |
| `<file>: a counterpoise job with the fragment numbers after the coordinates ('<line>'): give each atom its fragment in the label, e.g. C(Fragment=1), and run again.`, `<file>: a Guess=Fragment job with …` | the fragment as a number after `x y z`: write it as a label option |
| `a counterpoise job (<word> in the route of <file>) needs each atom's fragment in its label, e.g. C(Fragment=1), and the charge line of the system and each fragment; no atom of <input> names its fragment: give a Gaussian input that has them as --input.`, `a Guess=Fragment job (…) needs …`, `(--extra-keyword <word>)` | a counterpoise or Guess=Fragment route with atoms that name no fragment: a log, an `.xyz`, a `.com` of plain atoms |
| `<file> has translation vectors (Tv lines, a periodic system): the scan inputs would leave them out; gaussian-scan writes the inputs of a molecule.` | a periodic `.com` |
