# gaussian-scan — modes, defaults, messages

Source: `scripts/scan_workflow.py`; every case below ran in `test_folder/gaussian-scan` (DME xyz, its Gaussian
input and log, a DME dimer).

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

| source | route | charge, multiplicity |
|---|---|---|
| `.xyz` (first frame) | `--method` and `--basis` required | `0 1`, else `--charge`, `--multiplicity` |
| `.com`, `.gjf`, `.gau`, `.inp` | its route, unless `--method` and `--basis` (both) | the file's |
| `.log`, `.out` (last geometry, as given: Input orientation) | the last route in it | the log's |

`--template-input <file>.com` (a Gaussian input with coordinates) gives its route and the blocks after its
coordinates (custom basis, ECP, `SCRF=Read` data) instead. Every point of a scan gets the same route: method,
basis, solvent, dielectric, basis/ECP blocks, tuned-omega IOPs.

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
| `--mem`, `--nprocshared` | none: the user gives them; required with `--write` |
| `--output-prefix` | `<input stem>_<scan-mode>`, sanitized; a name, not a path |
| `--summary`, `--manifest-json` | `BASE_scan_workflow_summary.txt`, `BASE_scan_manifest.json` |

## Summary notes

| note | meaning |
|---|---|
| `removed geom=connectivity ...`, `removed dangling connectivity block ...` | the source's connectivity did not match its atoms; the route keeps `geom=connectivity` only with a block of one line per atom, numbered `1..N` |
| `replaced existing job keyword option(s): ...` | `Opt(...)`, `Freq(...)` or `Scan(...)` options of the source were dropped; give one back with `--extra-keyword` |
| `com-vector requested but atomic masses are missing for ...; using centroid-vector instead.` | a dummy atom has no mass |
| `Automatic centroid/COM GIC generation is experimental.` | read `BASE_auto_gic_definition.txt` before running |

## Errors (`ERROR: <text>`, exit 1)

| text | cause |
|---|---|
| `Unsupported input file type` | suffix not `.xyz .com .gjf .gau .inp .log .out` |
| `No Gaussian route section found`, `Could not find charge/multiplicity line` | a Gaussian input without a `#` line or a charge line |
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
| `--direction atom-pair requires --direction-atoms i,j`, `Atom-pair direction must be i,j`, `XYZ vector must be like 0,0,1`, `Direction vector has zero length.` | the direction |
| `No method/basis found in source route. Provide --method and --basis.`, `Both --method and --basis are required …` | the level of theory |
| `Missing atomic masses for: …`, `Cannot build mass-center GIC; missing atomic masses for: …` | a dummy atom with `--direction com-vector` or `--gic-center mass` |
| `--write needs --mem and --nprocshared …` | the user's memory and CPU count are missing |
| `Refusing to overwrite existing file <path>. Use --force to overwrite.` | files of an earlier run |
