# gaussian-adiabatic-ip-ea — what prepare writes, what analyze reads, the messages

Source: `scripts/adiabatic_ip_ea.py`; every row ran in `test_folder/gaussian-adiabatic-ip-ea` (275 cases: the user's
IP/EA project of DTDO_8/9/10_3d at tuned wB97XD and at M06-2X — the six neutral reoptimizations, the cation and anion
optimizations, `EP_EA/adiabatic_IP_EA_summary.tsv` —, the tuned-omega workflow's optimizations, another user's neutral,
cation and anion optimizations of four TPT oligomers with their `.gjf` files and that user's two finished restarts, the NBD
optimizations with `geom=connectivity` and their `.gjf` files, ring S8 at M06-2X and at B3LYP-D3, 21 more of the user's
optimization logs, Gaussian's own counterpoise and tuned Opt Freq logs (`test_folder/gaussian-oracle`), and made-up
water logs and inputs); its readers were compared value by value with the earlier ones on the user's logs and
`.com`/`.gjf` files and Gaussian's test inputs and logs (`harness/equiv.py`, `equiv_r2.py`, `survey_r3.py`, `equiv_r3.py`).

## The route of the ion inputs

- The route: `--template-input`'s route lines, joined (gaussian-input-builder `read_gaussian_input`); else the
  log's first route card, the route the user's input gave, its echo lines joined as Gaussian cut them at 70
  characters (gaussian-parse-output `parse_route_cards`). A log of several jobs gives the first job's route;
  `--template-input` with the last job's input gives that one.
- Every word named `Opt`, `Freq`, `SP`, `Scan`, `IRC`, `Force`, `TD` or `TDA` (its part before `=` or `(`) is removed —
  `Opt=ModRedundant` and `opt(maxcycles=200)` too —, then `Opt` is added at the end, then each `--extra-keyword`
  (below), then the words that need more input (below), and `#P` in front. A word with a slash (the method/basis
  word, `IOP(3/107=…)`) is never removed by the job rule; every other word stays as written.
- An `--extra-keyword` takes the place of the route's words of its name, the first in place, the others removed, with
  `NOTE: --extra-keyword <word> replaces the route's <word>`; a word the route has but for case leaves the route as it
  is; a word of a new name goes at the end. The name: the part before `=` or `(` in lower case (`Opt=Tight` replaces
  the job rule's `Opt`; `SCF=Tight` replaces `SCF=(XQC,MaxCycle=512)`; `Int` and `Integral` are two names); any
  other word with a slash is `methodbasis` (`wB97XD/6-31G(d,p)` replaces `M062X/6-31G(d,p)`); an IOp word replaces the
  IOp words whose settings it all sets (`IOp(3/107=…,3/108=…)` replaces `IOP(3/107=…)` and `IOP(3/108=…)`); an IOp
  word that sets only some settings of a route IOp word stops the run.

| the log's first route (test) | the ion route |
|---|---|
| `#P wB97XD/6-31G(d,p) IOP(3/107=0157300000) IOP(3/108=0157300000) Opt NoSymm SCF=XQC Integral(Grid=UltraFine)` | `#P wB97XD/6-31G(d,p) IOP(3/107=0157300000) IOP(3/108=0157300000) NoSymm SCF=XQC Integral(Grid=UltraFine) Opt` |
| the same, `--extra-keyword SCF=(XQC,MaxCycle=512)` | `#P wB97XD/6-31G(d,p) IOP(3/107=0157300000) IOP(3/108=0157300000) NoSymm SCF=(XQC,MaxCycle=512) Integral(Grid=UltraFine) Opt` and a `NOTE:` line |
| `# B3LYP/6-31+g(d,p) opt freq EmpiricalDispersion=GD3` (an Opt Freq) | `#P B3LYP/6-31+g(d,p) EmpiricalDispersion=GD3 Opt` |
| `#p wb97xd/6-31g(d,p) Opt=ModRedundant iop(3/107=0289700000,3/108=0289700000)` | `#P wb97xd/6-31g(d,p) iop(3/107=0289700000,3/108=0289700000) Opt` |
| `# M062X/6-31g** opt(maxcycles=200) scf=xqc guess=read geom=check` | `#P M062X/6-31g** scf=xqc Opt` and two `NOTE:` lines |
| `#p opt(restart) M062X/6-31g** geom=allcheck guess=read SCF=(QC,MaxCycle=256)` | `#P M062X/6-31g** SCF=(QC,MaxCycle=256) Opt` and two `NOTE:` lines |
| `#p opt M062X/6-31g** geom=connectivity` | `#P M062X/6-31g** Opt` and a `NOTE:` line; with its `.gjf`: `#P M062X/6-31g** geom=connectivity Opt` and the `.gjf`'s connectivity table |

The words that need more than the two inputs carry (the neutral's geometry and a new `%chk`); an option of a word
of several options is taken out alone (`Geom=(Check,NewDefinition)` becomes `Geom=(NewDefinition)`), each change
named in a `NOTE:` line after the `Wrote:` lines:

| route word | without `--template-input` | with `--template-input` |
|---|---|---|
| `Geom=Check`, `Geom=AllCheck`, `Geom=(…,Step=N)`; `Guess=Read` (`Check`, `Checkpoint`) | taken out | taken out |
| `Geom=Connectivity` | taken out | kept with the template's connectivity table (its first block after the coordinates: line k is k, then pairs of atom and bond order, one line per atom of the neutral); else taken out |
| `Gen`, `GenECP`, `ExtraBasis`, `ExtraDensityBasis`, `Pseudo=Read`, `Pseudo=Cards` | the run stops, no file | the template's blocks from the first one with `****` or an `El 0` line (gaussian-input-builder `contains_basis_block`) to the end, SCRF Read blocks aside; none: the run stops |
| `SCRF=(…,Read)` | the run stops, no file | the template's blocks with an `Eps=`, `EpsInf=` or `Solvent…=` line (`has_scrf_read_lines`); none: the run stops |
| `ChkBasis` | the run stops, no file | the run stops |
| `Counterpoise=N` (`Counter=N`), `Guess=Fragment=N`: each atom's `Fragment=` number and each fragment's charge line, which the ion inputs (the log's atoms, one charge line) cannot carry | the run stops, no file | the run stops unless the template's route has neither (it is the route written) |

The template's blocks after a `--Link1--` line belong to its next job; its other blocks (ModRedundant lines) are not
written. The blocks are written after the atoms in the template's order.

## Geometry, charge, Link 0, names

| item | value |
|---|---|
| geometry | the last job's last Input orientation, else Z-Matrix, else Standard (gaussian-parse-output `log_source`); each atom by its element symbol, 8 decimals; on 201 test geometries in another frame than the Standard one every interatomic distance equals the Standard one within 1e-5 Å |
| neutral | `--neutral-charge`, `--neutral-multiplicity`; else the log's last `Charge = … Multiplicity = …` line; else 0 and 1 (also with `--template-input`) |
| ions | `--cation-charge`, `--anion-charge`, else the neutral's charge + 1 and − 1; `--cation-multiplicity`, `--anion-multiplicity`, else 2 and 2 |
| Link 0 | `%chk=<file stem>.chk`; `%mem`, `%nprocshared`: `--mem`, `--nprocshared`, else the template's, then the log's (`%nproc`, else the log's `Will use up to N processors`); none: the run stops; no other Link 0 line |
| title | `<prefix> adiabatic IP cation optimization`, `<prefix> adiabatic EA anion optimization` |
| `<prefix>` | `--prefix`, else the log's stem; each run of characters other than letters, digits, `_ . + -` becomes `_` (`my mol+1.log` → `my_mol+1`) |
| an existing input | the run stops unless `--force`; the cation input is written before the anion's is checked, so an existing anion input leaves a new cation input; the prepare summary is replaced |
| notes, warnings | after the `Wrote:` lines: the `NOTE:` lines, then a `WARNING:` when the neutral log has no `Optimization completed` or no `Normal termination of Gaussian` line |

## What analyze reads

| value | read from | by |
|---|---|---|
| energy | in the job holding the log's last `SCF Done` (a log of several jobs: below), the last `SCF Done:  E(…) = …` line with `A.U. after` or `a.u. after` (open-shell logs print the second) of the whole system: a counterpoise log's fragment calculations (`Counterpoise: doing calculation for fragment …` up to the next whole-system one) are left out; a last line cut before it is skipped; an Opt Freq whose route card has an IOp word and whose last `SCF Done`, after Gaussian's `Link1:  Proceeding to internal job step number` line (the Freq step), differs from the last before it: that last before it, the optimization's, with a `NOTE:` line naming both (Gaussian runs the Freq step without the route's IOp words; its own Opt Freq of tuned water: −75.3143544734 used, not −75.3152911703) | gaussian-parse-output `system_scf_energies`; this script |
| `*_normal` (1 or 0) | 1 when the log's last job or step (after its last `Initial command:` or `Proceeding to internal job step` line) ends with `Normal termination of Gaussian`; an Opt Freq whose Freq step failed or was cut after the Opt, a log whose second job failed or was cut: 0 | gaussian-parse-output `parse_termination` |
| a WARNING for a log | no `Optimization completed` line (gaussian-parse-output `parse_optimization`), or `*_normal` 0 | this script |
| a NOTE for a log of several jobs | the energy and the route compared are those of the job holding the log's last `SCF Done`: a job of the input starts at an ` Initial command:` line after a termination line (an input's `--Link1--`; Gaussian's own Freq step of an Opt Freq belongs to its job). Gaussian's own Opt, then `--Link1--` Freq with the IOps repeated, is compared on the Freq job's route (the tuned level: no warning); a second job at another level gets the level WARNING | this script |
| a WARNING for the level of theory | each log's route card of the job its energy comes from (its first route card when it holds one job): the method and basis of its method/basis word (gaussian-parse-output `parse_method_basis`; a route without one: the last `SCF Done` label and `Standard basis` line), its IOp settings (as integers: `0157300000` = `157300000`; `IOp(3/107=…,3/108=…)` = `IOp(3/107=…) IOp(3/108=…)`), its SCRF options and its `EmpiricalDispersion` options (the word whole or shortened down to `Empiri`, as Gaussian's own inputs write `Empiri=PFD`; `GD2`, `GD3`, `GD3BJ`, `PFD`; each as a set: `EmpiricalDispersion=(gd3bj)` = `EmpiricalDispersion=GD3BJ`, none = no word); case aside, an `R`, `U` or `RO` before the method aside; one WARNING for each part that differs between any two of the three logs | this script |

The `NOTE:` lines, then the `WARNING:` lines, follow `EA_ad`; both are listed in the `.md` (Notes, Warnings). Spellings of one basis or method (`6-31G**` and
`6-31G(d,p)`, `PBE0` and `PBE1PBE`) count as different; the grid is not compared. On the user's files: the
tuned-wB97XD neutral of DTDO_8_3d with the M06-2X cation and anion gives IP_ad = 11.336401 eV, EA_ad = -4.211838 eV
and two WARNING lines (method/basis, IOp values); the untuned neutral of `01_normal_opt` with the tuned ions one (IOp
values); ring S8 at M06-2X (`c8_sulfur/dft/S8_H2`) with S8 at B3LYP-D3 two (method/basis, dispersion); the six
molecule–method triples, the wrong-start triple and none for the other user's TPT oligomers.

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
| `<word> needs a basis/ECP block, which a log does not hold: give --template-input with the neutral's input file` | `--template-input <neutral_com>` |
| `<word> needs SCRF Read lines (Eps=...), which a log does not hold: give --template-input with the neutral's input file` | `--template-input <neutral_com>` |
| `<word> needs a basis/ECP block, which <file> does not hold`, `<word> needs SCRF Read lines (Eps=...), which <file> does not hold` | a template with the block after its coordinates |
| `<word> reads the basis from the neutral's checkpoint, which the ion inputs do not use: give --template-input whose route names the basis` | a template whose route names the basis |
| `--extra-keyword <word> sets <settings> of the route's <word> but not <settings>: give one --extra-keyword with all of them` | one `--extra-keyword` with every setting of that IOp word |
| `<word> needs each atom's Fragment= number and each fragment's charge and multiplicity, which the ion inputs (the log's atoms, one charge line) do not carry: give --template-input whose route has no Counterpoise= or Guess=Fragment` | a template whose route has neither, or the user's own ion inputs |
| `%mem/%nprocshared: give --mem and --nprocshared (not given, and the starting file has none).` | `--mem <gb>GB --nprocshared <cores>` |
| `Refusing to overwrite <file>; use --force` | `--force`, or another `--prefix` |
| `No SCF Done energy found in <log>` | the job never finished an SCF |
| `Summary output exists; use --force` | `--force`, or another `--output-prefix` |

Several stops of one route are one line, joined by `; `.
