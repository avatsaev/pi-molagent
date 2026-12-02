# gaussian-adiabatic-ip-ea — what prepare writes, what analyze reads, the messages

Source: `scripts/adiabatic_ip_ea.py`; every row ran in `test_folder/gaussian-adiabatic-ip-ea` (185 cases: the user's
IP/EA project of DTDO_8/9/10_3d at tuned wB97XD and at M06-2X — the six neutral reoptimizations, the cation and anion
optimizations, `EP_EA/adiabatic_IP_EA_summary.tsv` —, the tuned-omega workflow's optimizations, natalie's neutral,
cation and anion optimizations of four TPT oligomers, 21 more of the user's optimization logs, and made-up water
logs and inputs); its readers were compared value by value with the earlier ones on 501 logs and 3371 `.com`/`.gjf`
files of the user (`harness/equiv.py`).

## The route of the ion inputs

- The route: `--template-input`'s route lines, joined (gaussian-input-builder `read_gaussian_input`); else the
  log's first route card, the route the user's input gave, its echo lines joined as Gaussian cut them at 70
  characters (gaussian-parse-output `parse_route_cards`); in the 20 test cases whose route changed, the ion route is
  the one made from the route of the log's archive block (else of its first route echo). A log of several jobs gives
  the first job's route; `--template-input` with the last job's input gives that one.
- Every word named `Opt`, `Freq`, `SP`, `Scan`, `IRC`, `Force`, `TD` or `TDA` (its part before `=` or `(`) is removed —
  `Opt=ModRedundant` and `opt(maxcycles=200)` too —, then `Opt` is added at the end, then each `--extra-keyword`
  unless a word of its name is there, and `#P` in front. A word with a slash (the method/basis word, `IOP(3/107=…)`)
  is never removed; every other word stays as written.

| the log's first route (test) | the ion route |
|---|---|
| `#P wB97XD/6-31G(d,p) IOP(3/107=0157300000) IOP(3/108=0157300000) Opt NoSymm SCF=XQC Integral(Grid=UltraFine)` | `#P wB97XD/6-31G(d,p) IOP(3/107=0157300000) IOP(3/108=0157300000) NoSymm SCF=XQC Integral(Grid=UltraFine) Opt` |
| `# B3LYP/6-31+g(d,p) opt freq EmpiricalDispersion=GD3` (an Opt Freq) | `#P B3LYP/6-31+g(d,p) EmpiricalDispersion=GD3 Opt` |
| `#p wb97xd/6-31g(d,p) Opt=ModRedundant iop(3/107=0289700000,3/108=0289700000)` | `#P wb97xd/6-31g(d,p) iop(3/107=0289700000,3/108=0289700000) Opt` |
| `# M062X/6-31g** opt(maxcycles=200) scf=xqc guess=read geom=check` | `#P M062X/6-31g** scf=xqc guess=read geom=check Opt` |
| `#p opt M062X/6-31g** geom=connectivity` | `#P M062X/6-31g** geom=connectivity Opt` |

- Words that need more input than the two inputs carry are written as they are: `Gen`, `GenECP` (a basis block),
  `SCRF=(…,Read)` (its Eps lines), `Geom=Connectivity` (a connectivity block), `Geom=Check`, `Geom=AllCheck`,
  `Guess=Read` (a checkpoint; the inputs hold the coordinates and a new `%chk`). Add the block, or take the word
  out, before the job runs.

## Geometry, charge, Link 0, names

| item | value |
|---|---|
| geometry | the log's last Input orientation, else Z-Matrix, else Standard (gaussian-parse-output `log_source`); each atom by its element symbol, 8 decimals; on 201 test geometries in another frame than the Standard one every interatomic distance equals the Standard one within 1e-5 Å |
| neutral | `--neutral-charge`, `--neutral-multiplicity`; else the log's last `Charge = … Multiplicity = …` line; else 0 and 1 (also with `--template-input`) |
| ions | `--cation-charge`, `--anion-charge`, else the neutral's charge + 1 and − 1; `--cation-multiplicity`, `--anion-multiplicity`, else 2 and 2 |
| Link 0 | `%chk=<file stem>.chk`; `%mem`, `%nprocshared`: `--mem`, `--nprocshared`, else the template's, then the log's (`%nproc`, else the log's `Will use up to N processors`); none: the run stops; no other Link 0 line |
| title | `<prefix> adiabatic IP cation optimization`, `<prefix> adiabatic EA anion optimization` |
| `<prefix>` | `--prefix`, else the log's stem; each run of characters other than letters, digits, `_ . + -` becomes `_` (`my mol+1.log` → `my_mol+1`) |
| an existing input | the run stops unless `--force`; the cation input is written before the anion's is checked, so an existing anion input leaves a new cation input; the prepare summary is replaced |
| warnings | after the `Wrote:` lines, when the neutral log has no `Optimization completed` or no `Normal termination of Gaussian` line |

## What analyze reads

| value | read from | by |
|---|---|---|
| energy | the last `SCF Done:  E(…) = …` line with `A.U. after` or `a.u. after` (open-shell logs print the second); a last line cut before it is skipped | gaussian-parse-output `parse_scf_energies` |
| `*_normal` (1 or 0) | any `Normal termination of Gaussian` line; an Opt Freq whose Freq step failed after the Opt counts as normal | this script |
| a WARNING | no `Optimization completed` line (gaussian-parse-output `parse_optimization`), or no normal termination; printed after `EA_ad`, and listed in the `.md` | this script |

IP_ad = (E(cation) − E(neutral)) × 27.211386245988 eV, EA_ad = (E(neutral) − E(anion)) × 27.211386245988 eV. On the
user's six DTDO molecule–method pairs the printed values equal `EP_EA/adiabatic_IP_EA_summary.tsv` (6 of 6). The
summaries are `<output prefix>_adiabatic_ip_ea_summary.tsv` and `.md`; an existing one stops the run unless `--force`.

## Errors (exit 1, `ERROR: <text>`)

| text | fix |
|---|---|
| `[Errno 2] No such file or directory: '<file>'` | the path; for a summary: the folder of `--output-prefix` |
| `[Errno 21] Is a directory: '<path>'` | a log file, not a folder |
| `Could not find Gaussian route section in <file>` | a template with a `#` route line |
| `No usable Gaussian route found in <log>; provide --template-input` | `--template-input <neutral_com>` |
| `No final orientation geometry found in <log>` | a Gaussian log with a geometry |
| `%mem/%nprocshared: give --mem and --nprocshared (not given, and the starting file has none).` | `--mem <gb>GB --nprocshared <cores>` |
| `Refusing to overwrite <file>; use --force` | `--force`, or another `--prefix` |
| `No SCF Done energy found in <log>` | the job never finished an SCF |
| `Summary output exists; use --force` | `--force`, or another `--output-prefix` |
