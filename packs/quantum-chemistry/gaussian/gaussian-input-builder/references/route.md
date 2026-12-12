# gaussian-input-builder — how the route and the blocks are decided

Source: `scripts/prepare_input.py` and its databases `data/functionals.txt`, `data/basis_sets.txt`,
`data/solvents.txt`; checks in `test/skills/gaussian-input-builder/check.mjs`.
The text is written by `scripts/gaussian_input.py`, which the other gaussian skills import.

## Job

| user wording | `--job` | route keywords |
|---|---|---|
| single point, energy, SP | `sp` | `SP` |
| optimize, geometry optimization | `opt` (also without `--job`) | `Opt` |
| frequency, vibrational | `freq` | `Freq` |
| opt+freq, optimization then frequency | `optfreq` | `Opt Freq` |
| TDDFT, excited states, absorption | `tddft` | `TD(NStates=n)`, `--td-states` (10) |
| NMR | `nmr` | `NMR NoSymm` |
| transition state, TS | `ts` | `Opt=(TS,CalcFC) Freq`; `--ts-noeigentest`: `Opt=(TS,CalcFC,NoEigenTest) Freq` |
| the user's own route | `custom` + `--route "<text>"` | the text as given, unchecked |

Any other word stops (exit 1). A scan is written by gaussian-scan, an IRC by gaussian-irc (`--job irc` stops, exit 2).

`ts`: Gaussian's curvature test (EigenTest) stays on: it stops an optimization that leaves the saddle point; NoEigenTest only for large computing budgets (gaussian.com/opt). `Freq` gives the imaginary frequencies that gaussian-diagnose checks.

## Method, basis, dispersion

| item | rule |
|---|---|
| functional | `--method` checked against `data/functionals.txt` (its Gaussian keyword is written); not found: written as given with a note; `default`: B3LYP; not given or `unknown`: `NEED: method` (exit 10) |
| dispersion | B3LYP gets `EmpiricalDispersion=GD3BJ`; a functional marked with built-in dispersion (wB97XD) none; `--dispersion GD3BJ|GD3|none` |
| basis | `--basis`; `default`: 6-31G(d,p) below 100 atoms, 6-31G(d) from 100; not given or `unknown`: `NEED: basis` (exit 10) |
| coverage | every element checked against `data/basis_sets.txt`; a basis not listed: `6-31*`/`6-311*` Z 1-36, STO-3G 1-54, def2* up to 86, cc-pV*/aug-cc-pV* 1-18 and 20-36, LANL2DZ 1-57 and 72-83 |

A basis that does not cover an element stops with `Requested basis '<b>' may be unavailable or inappropriate for:
<elements>` until the user picks one:

| answer | flags |
|---|---|
| mixed GenECP, LANL2DZ on those atoms | `--auto-lanl2dz-for-unsupported` (Z 11-57 and 72-83 only; else `LANL2DZ is not available/recommended…`) |
| the user's Gaussian-format files per element | `--element-basis <El>=<file>`, `--element-ecp <El>=<file>` (route `GenECP`; `--basis` stays a normal basis for the other atoms; `--save-mixed-basis-file <f>` keeps the block) |
| one block for all atoms | `--basis Gen --basis-block-file <f>`, with `--ecp-block-file <f>` for GenECP |
| another basis | `--basis` |
| the requested basis anyway | `--force-basis` (say in the report that it was not verified) |

Basis and ECP numbers come from the user's files or https://www.basissetexchange.org/, never from memory.

## Solvent

| request | flags |
|---|---|
| gas phase | none (or `--solvent gas`) |
| a named solvent | `--solvent <name> --scrf-model IEFPCM` (`PCM`, `CPCM`, `SMD`) |
| its dielectric from the database, as Read input | `--solvent <name> --eps-from-solvent-db --scrf-model IEFPCM` |
| a dielectric constant | `--eps <value> --scrf-model IEFPCM` |
| a mixture, experimental dielectric | `--mixed-solvent-experimental-eps <value>` |
| a mixture by volume | one `--mixed-solvent-volume-component "<name>:phi=<0-1>"` per component (also `<name>:percent=30`, `<name>=0.30`, `<name>:30%`) |
| a mixture by amount | one `--mixed-solvent-component "<name>:amount=<n>,MW=<g/mol>,density=<g/ml>,eps=<value>"` per component |
| more SCRF Read lines | `--scrf-read-line "EpsInf=2.0"` (repeatable) |

Precedence when several are given: experimental mixture > volume mixture > amount mixture > `--eps` >
`--eps-from-solvent-db`. A mixture: `eps_mix = sum phi_i eps_i`, the fractions normalised when they do not sum to 1.0: an approximation, poor for
non-ideal mixtures. Read input writes `SCRF=(<model>,Read)` and an `Eps=` block after the coordinates; SMD with an
Eps alone is no complete custom solvent (give all SMD descriptors with `--scrf-read-line`, or use IEFPCM).
`solvent`, `scrf`, `pcm`, `smd`, `with solvent` name no solvent and stop.

## Symmetry (route keywords only; the coordinates are not symmetrized)

| request | flags | keyword |
|---|---|---|
| Gaussian decides | none | — |
| follow the detected symmetry | `--symmetry follow` | `Symmetry=Follow` |
| loose / highest | `--symmetry loose` | `Symmetry=Loose` |
| off | `--symmetry nosymm` | `NoSymm` |
| a point group | `--point-group D6h` | `Symmetry=(PG=D6h,Follow)` |
| on an axis | `--point-group C2v --symmetry-axis Z` | `Symmetry=(PG=C2v,Axis=Z,Follow)` |
| loose | `--point-group Oh --symmetry loose` | `Symmetry=(PG=Oh,Loose,Follow)` |

A point-group keyword on a distorted C1 geometry does not make it symmetric: the user symmetrizes in GaussView
(Tools, Point Group, Enable Point Group Symmetry, tolerance, Symmetrize, save under a new name).

## The file

`%chk=<title>.chk`, `%mem=<GB>GB`, `%nprocshared=<n>`, the route, blank, title, blank, charge and multiplicity, the
coordinates at 8 decimals, blank, each block (Gen/GenECP, ECP, SCRF Read) and a blank after it; the file ends in
an empty line. Name `<title>.com` in `--out-dir`, `<title>` = `<name>_<job>`; an existing name gets `_01`, `_02`.

## Errors (exit 1, `ERROR: <text>`)

| text | action |
|---|---|
| `Charge/multiplicity <q> <m> is not electron-count consistent`, `Charge <q> is unreasonably large` | ask the user again |
| `Could not find solvent '<name>' in <db>` | `--eps <value>` from the user |
| `Mixed-solvent component '<n>' is missing MW/density/eps`, `Mixed-solvent volume component must look like solvent:phi=0.30…` | complete or rewrite the component |
| `Unsupported --symmetry value`, `--symmetry-axis must be X, Y, or Z.` | fix the flag |
| `Element-specific basis/ECP was provided for element(s) not present in the structure` | an element the structure has |
| `Basis/ECP file not found for <El>`, `--element-basis must look like Element=path` | the path or the form |
| `Unknown --job '<word>'` | a job of the table |

`STATE=NEEDS_INPUT` and `NEED:` lines (exit 10): the method or the basis was not given; the user names one or answers `default`.

## For other skills

`from gaussian_input import …` (`sys.path.insert(0, "$MOLAGENT_SKILLS/gaussian-input-builder/scripts")`):

| function | gives |
|---|---|
| `com_text(link0, route, title, charge, multiplicity, atoms, blocks, fragment_pairs)`, `link0_lines(oldchk, chk, mem, nproc)`, `route_line(chunks)` | the text of an input (`%key=value`; a key without a value `%key`, as `%NoSave`; `title=None`: Geom=AllCheck, no title, charge or atoms; `fragment_pairs`: the fragments' charge and multiplicity pairs after the system's) |
| `read_gaussian_input(path)` → `GaussianInput`, `input_atoms(ginp)` | the parts of the first job of a `.com` (Link 0, route, title, charge and multiplicity, coordinate lines, blocks; `link1_line`: the line index of its `--Link1--`, the next job's start); a charge line `q m` or `q,m`; one of several pairs (counterpoise, Guess=Fragment) with `fragments=True`: `charge_mult` the system's, `fragment_pairs` the rest (a fragment's multiplicity may be negative), without it `charge_mult` None and the line the first coordinate line; an inline `!` comment no part of the route; its atoms by molio with the labels as written |
| `split_route_tokens`, `strip_route_hash`, `normalize_route_prefix`, `has_job(route, word)`, `word_options(word)`, `route_items(route)`, `remove_job_tokens(tokens, patterns)` | the words of a route; a word's name and options (`Geom=(Check,NewDefinition)`: `geom`, `[Check, NewDefinition]`); its items (words cut at `,` and `/` outside parentheses, and an ONIOM word's levels) |
| `has_geom_check`, `has_geom_allcheck`, `has_guess_read`, `has_gen_basis`, `has_chkbasis`, `has_scrf_read` | an item with that name and option: Geom=Check, Geom=(Check,...), Geom(AllCheck); Guess=(Mix,Read); Gen or GenECP and ChkBasis as a word of their own, after a `/`, or in an ONIOM level; SCRF=(PCM,Read), SCRF(PCM,Read), SCRF=Read |
| `is_method_basis_word`, `method_basis_parts`, `is_method_item`, `is_basis_item`, `level_names()` | the method/basis word (`B3LYP/6-31G(d)`, `rmp2=full/3-21g`; not a `/` between other words: `td=(...)/6-31+g*`, `stable=icdiag/3-21g`, `rhf/freq=(...)`; no ONIOM or IOp word) and its two parts; a method item (`data/functionals.txt`, each exchange with each correlation part, HF, MP2 and the other wavefunction, semi-empirical, compound and MM methods; an R, U, RO or G before it); a basis item (`data/basis_sets.txt` with its polarization and diffuse marks, Gen, GenECP, ChkBasis) |
| `replace_method_basis(tokens, method, basis, chkbasis=False)`, `replace_basis_with_chkbasis(tokens)` | the method and/or basis put in place of the route's (below); the basis replaced by ChkBasis (of the method/basis word, else the basis item: a Gen or GenECP word too; an ONIOM route: ValueError) |
| `has_scrf_read_lines`, `contains_basis_block`, `extract_scrf_read_blocks` | the blocks after the coordinates |
| `resources(mem, nproc, write, *sources)` | `%mem`, `%nprocshared`: the user's, else the first source's (`%nproc` counts); none: a ValueError with `write` |
| `checkpoint_reference_status(chk, base_dir)` | an old checkpoint: the name, where it was found, whether it exists |

`replace_method_basis(tokens, method, basis, chkbasis)`: the route's method/basis word gets the method and/or basis
(its first part is the method, the rest the basis). A route without one has its separate method and basis items
replaced where they stand:

| the route has | `--method` and `--basis` | `--method` only | `--basis` only |
|---|---|---|---|
| a method item and a basis item (`opt 6-31g(d,p) m062x`) | both replaced | the method | the basis |
| a method item only (`pm6 freq`) | ValueError | the method | ValueError |
| a basis item only (`test 3-21G`) | ValueError | ValueError | the basis |
| neither (`SP Geom=Check`) | `<method>/<basis>` first | `<method>/ChkBasis` first with `chkbasis` (an input that reads its basis from the checkpoint), else ValueError | ValueError |
| several method or basis items (`ghf lsda`), an ONIOM word | ValueError | ValueError | ValueError |
