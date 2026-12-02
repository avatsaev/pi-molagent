# gaussian-deltae — the jobs, the route, the sources and the messages

Source: `scripts/deltae_workflow.py`; every row ran in `test_folder/gaussian-deltae` (255 cases on 14 of the user's
logs and 12 of their `.com` files, a complex of two of their molecules and small test inputs).

## Modes and jobs

ΔE = E(complex) − Σ factor × E(fragment).

| mode | complex job | fragment job |
|---|---|---|
| `same-geometry` | `SP`; `Opt Freq` with `--thermo` | `SP` at the complex geometry |
| `complex-opt-fragment-sp` | `Opt`; `Opt Freq` with `--thermo` | `SP` at the given geometry (an unoptimized `--complex-input`: rerun with `--complex-output` after the optimization) |
| `optimized-fragments` | `Opt`; `Opt Freq` with `--thermo` | `Opt`; `Opt Freq` with `--thermo` or `--freq-fragments-only` |
| `counterpoise` (`--bsse`, `--counterpoise`) | one `SP Counterpoise=N` job | none |

- Identical optimized fragments (charge, multiplicity, formula, atom options and the bond graph of the distance rule) share one job
  with `factor` n; `--no-deduplicate-identical-fragments`: one job each. Single points: one job each;
  `--deduplicate-sp-exact`: fragments of equal geometry (to 1e-8 Å) share one.
- `--thermo` with `same-geometry` makes only the complex `Opt Freq`, with `complex-opt-fragment-sp` the fragments stay
  single points: the summary warns; a ΔG/ΔH cycle is `optimized-fragments`.
- Counterpoise: atom ranges only, every atom in exactly one fragment; the charge line is the complex's pair and one
  pair per fragment (`--fragment-charge`, `--fragment-multiplicity`, default `0 1`); every atom `<symbol>(Fragment=n)`.

## The route

- From `--template-input`, else the complex source (a `.com`: its route; a log: its first route card); an `.xyz`: none.
- Every job: the route without `SP`, `Opt…`, `OptFreq`, `Freq…`, `Counterpoise…`, then the job word; `#P` prefix.
- `--method` and `--basis` (both) replace the first method/basis word (none: put first); other words with a slash stay.
- `--solvent <name>` writes `SCRF=(<model>,Solvent=<name>)`, `--eps <e>` writes `SCRF=(<model>,Read)` and an `Eps=<e>`
  block (wins over `--solvent`); either replaces every SCRF word; `none`, `gas`, `gas-phase`, `vacuum`: no SCRF word.
  `--scrf-model`: `IEFPCM`, `PCM`, `CPCM`, `SMD`.
- `--extra-keyword` words are appended once.
- The blocks after the atoms: the template's (Gen/GenECP basis, SCRF Read), else the complex `.com`'s, and `Eps=`.

## Connectivity

| route has `geom=connectivity` | the blocks start with | written |
|---|---|---|
| yes | a block of one line per atom, numbered 1..N | kept; note `kept geom=connectivity …` |
| yes | no such block (a log, a fragment, another atom count) | `geom=connectivity` and a numbered block removed; note `removed geom=connectivity …` |
| no | a numbered block | the block removed; note `removed dangling connectivity block …` |

## The sources

| source | geometry | charge, multiplicity | `%mem`, `%nprocshared` |
|---|---|---|---|
| log (`.log`, `.out`) | gaussian-parse-output: the last geometry as given (Input, else Z-Matrix, else Standard orientation) | the last `Charge = … Multiplicity = …`; a `Counterpoise=N` log: the first (the whole complex); none: `0 1` | its Link 0 (`%nproc` and `Will use up to N processors` count) |
| `.com`, `.gjf` | molio: Cartesian lines (freeze flags read; a Z-matrix stops) | its charge line (a counterpoise line: the first pair) | its Link 0 (`%nproc` counts) |
| `.xyz` | molio: the first frame | `0 1` | none |

- Atom labels: element symbols in any case, `X` or `Bq`. A `.com` atom's options in parentheses (`Iso=2`, `Spin=…`) are
  written back as given, its `Fragment=n` left out; a counterpoise input adds `Fragment=n` after them (`H(Iso=2,Fragment=1)`).
  An `.xyz` label keeps only its element. A label with two options separated by a comma stops (molio reads the comma
  as a separator): give each atom one option, the skill writes the fragment tags.
- `--complex-charge`, `--complex-multiplicity` override the source's.
- `%mem`, `%nprocshared`: `--mem`, `--nprocshared`; else the template's, then the complex source's; none: `--write` stops.
- Names: `<prefix>` is `--output-prefix`, else the complex file's stem (characters other than letters, digits, `_ . -`
  become `_`); `%chk=<prefix>_complex_sp.chk`, `<prefix>_<label>_sp.chk`, `<prefix>_counterpoise.chk`; titles
  `<prefix> <job> for DeltaE complex`, `<prefix> fragment <label> <job> for DeltaE`.
- `--auto-detect-fragments`: atoms closer than 1.25 × the summed radii (H 0.31, C 0.76, N 0.71, O 0.66, F 0.57, P 1.07,
  S 1.05, Cl 1.02, Br 1.20, I 1.39, Si 1.11, others 0.85 Å) are one fragment, named `frag1`, `frag2`, ….

## Errors (exit 1, `ERROR: <text>`)

| text | fix |
|---|---|
| `Provide --complex-input or --complex-output.` | step 2 |
| `[Errno 2] No such file or directory: '<file>'` | the path |
| `Unsupported file type for <path>. Use .xyz, .com/.gjf, .log/.out.` | structure-convert to `.xyz` |
| `Could not find Gaussian route section in <path>`, `Could not find charge/multiplicity line in <path>.` | the `.com` is broken: ask the user |
| `No Cartesian coordinates were found in Gaussian input <path>.`, `a Z-matrix or a line that is no Cartesian atom: …` | structure-convert to `.xyz` |
| `Unsupported or malformed atom symbol '<s>' in <path>.`, `Unsupported atom symbol '<s>' in <path>.` | the symbol in the source (numbered labels such as `C1` and LAMMPS type numbers are refused) |
| `XYZ file too short: …`, `First line of XYZ must be atom count: …`, `Bad XYZ coordinate line: …`, `the frame at line 1 lists <n> atoms but the file ends first` | the `.xyz` |
| `No usable geometry found in Gaussian output <path>.` | the job printed no geometry: rerun it |
| `No fragments were specified. …` | step 3 |
| `Fragment range must look like A:1-10,15 or A=1-10. Got: …`, `Fragment file must look like A=fragA.xyz. Got: …`, `Fragment charge must look like A=0. Got: …`, `Fragment multiplicity must look like A=1. Got: …`, `invalid literal for int() …` | the option's form |
| `Atom indices are 1-based and must be positive.`, `Atom index <n> is outside 1..<N>.`, `Fragment <label> has no atom range and no file.` | the ranges |
| `Counterpoise mode requires atom ranges from the complex, not separate fragment files.`, `Counterpoise fragment <label> has no atom indices.`, `Fragment <label> atom index <n> is outside 1..<N>.` | counterpoise: ranges of the complex only |
| `Both method and basis are required when overriding method/basis.` | both |
