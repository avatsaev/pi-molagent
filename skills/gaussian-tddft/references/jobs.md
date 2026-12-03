# gaussian-tddft — jobs, routes, names and messages

Source: `scripts/excited_state.py`; every row ran in `test_folder/gaussian-tddft` (187 cases on 27 of the user's logs,
their .com/.chk files, the user's tuned-omega inputs, and small test inputs).

## Jobs

| flags | jobs written | TD option |
|---|---|---|
| vertical, no root | one | `TD=(<Singlets|Triplets|50-50>,NStates=N)`, N = `--nstates` or 30 |
| one root n | one | `TD=(<family>,NStates=n+3,Root=n)`; with `--nstates N`: NStates = max(N, n) |
| roots n1, n2, … of one family | one per root | common NStates = max(roots) + 3 |
| roots with `--manifold both` | a Singlets and a Triplets job per root | (no 50-50 root) |
| opt, optfreq or freq without a root | one, Root=1 of the family (S1; T1 with triplets) | NStates = 4 |
| `--adiabatic` | the excited-state Opt jobs, and a GS Opt unless a same-level GS reference is given or the source is one | — |

`--request` words: `adiabatic` → opt (and the adiabatic workflow); `opt freq`, `opt+freq`, `optfreq` → optfreq;
`frequency`, `freq` → freq (checked before optimize); `optimize`, `optimization` → opt; otherwise vertical. `TDA` →
TDA. `both`, `50-50`, `singlet and triplet` → both; `triplet` or T<n> → triplets; else singlets. Every S<n>/T<n> in it
is a root and overrides `--roots`.

The source is a same-level GS reference when it is an optimized log (or its related log, or a checkpoint) whose
optimization finished and none of `--method`, `--basis`, `--solvent`, `--scrf-model`, `--eps`, `--scrf` is given;
`--force-gs-reference-opt` writes the GS Opt anyway.

## Routes

- From the template route (else `# <method>/<basis>`): the method/basis word replaced, TD/TDA, Opt, OptFreq, Freq,
  SP, NMR, IRC words removed, the one TD option added, then `Opt`, `Opt Freq` or `Freq` for the job.
- Every TD/TDA route: `NoSymm` (a Symmetry word removed). Opt and optfreq (or `--add-ultrafine`, `--add-xqc`):
  `Integral(Grid=UltraFine)` (other Integral options kept) and `SCF=XQC` (other SCF options kept, QC removed).
- Checkpoint mode (`--oldchk`, a checkpoint source, or `--use-checkpoint-if-available` with an existing `%chk`):
  `Geom=Check Guess=Read`, no coordinates. Coordinate mode (any other): the route's Geom=Check, AllCheck, Step and
  Guess=Read, Checkpoint, TCheck are left out, with a note: the new `%chk` holds nothing to read (Gaussian stops: 'Atom
  specifications unexpectedly found in input stream', 'No data on chk file').
- Opt Freq (`--job optfreq`) with IOp words: the Opt step, then `--Link1--` and a Freq step on the same `%chk` (no
  `%OldChk`), with no title or atoms: the same route words with Freq for Opt and `Geom=AllCheck Guess=Read` for the
  Geom and Guess words (the IOps, TD option, UltraFine and XQC repeated), and the same blocks but a connectivity table.
  Gaussian passes no route IOp to the Freq step of Opt Freq (gaussian.com/iop). Without IOp words: `Opt Freq`.
- Geom=Connectivity stays only with a connectivity table written (a log carries none: else left out, with a note);
  a source's connectivity table under a route without Geom=Connectivity (checkpoint mode, the GS reference Opt) is
  left out, with a note.
- Blocks of ModRedundant lines only are left out, with a note (the job written reads none; Gaussian would read them as
  the next section, e.g. the basis or the PCM input). With `--eps` the source's SCRF Read block is left out, with a
  note: Gaussian reads only the first PCM block. `--eps` writes only `Eps=<e>`: a note says that EpsInf, the optical
  dielectric that affects excitation energies, is then Gaussian's default for the route's solvent (water, as the route
  names none; gaussian.com/scrf: unspecified parameters default to the solvent's values); EpsInf of its own comes from
  a template or source with its own EpsInf line in its SCRF Read block, without `--eps`.
- Charge line: a counterpoise or Guess=Fragment `.com` (`0 1 0 1 0 1`): the whole line when the route written keeps
  Counterpoise= or Guess=Fragment (one pair would make every fragment neutral), else the system's pair, with a note
  (Guess=Fragment becomes Guess=Read in checkpoint mode). Such a route stops on atoms without `Fragment=` numbers (a
  log's, or a fragment number written after the coordinates) and on a log's pair alone; an ONIOM charge line stops.
- Solvent: `--scrf` as written (`SCRF=` added when missing); else `--eps` → `SCRF=(<model>,Read)` and an `Eps=<e>`
  block; else `--solvent` → `SCRF=(<model>,Solvent=<name>)`; model IEFPCM; the old SCRF word removed.
- Duplicate words: the last one kept, IOP words all kept (tuned ω uses two).
- GS reference Opt: the same method, basis and solvent, `Opt`; no NoSymm, UltraFine, XQC, Geom or Guess words.
- Method: the route's (`RB3LYP`/`UB3LYP`-style prefixes dropped), else wB97XD; basis the route's, else 6-31G(d,p).
  B3LYP gives a charge-transfer warning; `B3LYP Gen` written as two words is read as `B3LYP/Gen`.

## Source, names, resources

| item | value |
|---|---|
| `--optimized-output` | gaussian-parse-output: the last job's last geometry as given (Input, else Z-Matrix, else Standard orientation), the last `Charge = … Multiplicity = …`, the first route as printed, `%chk`/`%mem`/`%nprocshared`, the last complete `Frequencies --` table (any below 0 stops, step 5); with `--template-input` the template's route and blocks, the log's Link 0 over the template's |
| `--input-com` | the parts of the `.com` (gaussian-input-builder; its first job: a later job after `--Link1--` is left out, with a note; a counterpoise or Guess=Fragment charge line with each fragment's pair), its atoms by molio with the labels as written (freeze flags understood, a Z-matrix stops); the related `<stem>.log/.out`, `_opt`, `_optfreq` gives the geometry and `%OldChk` |
| `--oldchk` | the route, title, charge and multiplicity of `--template-input` or `--input-com`; no atoms |
| base | `--output-prefix`, else the source stem without `_final_geometry` |
| files | `<base>_<label>.com`, `%chk=<base>_<label>.chk`; `--output <file>` for a single job |
| labels | `<td|tda>_<S|T><root>_<job>` for a root; `<td|tda>_<singlets|triplets|5050>_n<N>_<job>` without; `gs_reference_opt` |
| title | `<base> <label>` |
| `%mem`, `%nprocshared` | `--mem`, `--nprocshared`; else the source's (`%nproc` counts); none: `--write` stops |

## Errors (exit 2, `ERROR: <text>`)

| text | fix |
|---|---|
| `Provide --input-com, --optimized-output, or --oldchk.` | a source flag |
| `Optimized output/log not found: <path>`, `Input .com not found: <path>` | the path |
| `--oldchk mode requires --template-input or --input-com …` | `--template-input <com>` |
| `Could not find Gaussian route section in <file>` | a Gaussian input with a `#` line |
| `Could not find charge/multiplicity line in <file>` | the user's input has no `charge multiplicity` line (or is Geom=AllCheck) |
| `The route keeps <word>, which needs each atom's Fragment= number, but the atoms written carry none (…)` | `--oldchk <chk> --template-input <com>`, or a `.com` of the geometry with each atom written `O(Fragment=1)` |
| `The route keeps <word>, which reads each fragment's charge and multiplicity; a log gives only the whole system's: …` | `--template-input <com>` with the whole charge line |
| `<file>: its charge line '<line>' gives the pairs of the ONIOM layers, …` | write the ONIOM input by hand |
| `a Z-matrix or a line that is no Cartesian atom: …` | Cartesian coordinates (structure-convert) |
| `Source frequency output contains N imaginary frequency/frequencies …` | step 5 |
| `Route contains standalone Gen/GenECP but no clear Method/Basis token. …` | a template with `Method/Gen` |
| `No explicit coordinates available; …`, `No coordinates available for explicit-coordinate Gaussian input.` | `--oldchk` + `--template-input`, or a source with coordinates |
| `Charge/multiplicity are required to write Gaussian input.` | `--template-input` with a charge line |
| `Adiabatic workflow needs a GS reference, but no coordinates are available to prepare GS optimization.` | `--gs-reference-output <log>`, or `--optimized-output` |
| `--nstates must be positive.`; `Could not parse root/state value '<x>'. …`; `Root/state indices must be positive integers.` | an integer ≥ 1; roots as `1,2,3` |
| `%mem/%nprocshared: give …` | `--mem <gb>GB`, `--nprocshared <cores>` |
