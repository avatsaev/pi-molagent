# Skill standard

Every skill in `packs/<field>/<pack>/` follows this file. skill-standard's `scripts/skill_check.py` checks it.

## Folder

| path | content |
|---|---|
| `packs/<field>/<pack>/<name>/SKILL.md` | the instructions, in the form below |
| `packs/<field>/<pack>/<name>/scripts/` | the code the instructions run: one script per job of the skill |
| `packs/<field>/<pack>/<name>/references/<topic>.md` | knowledge read only when a step names it: limits, what the skill was tested on, defaults and the source of each value |
| `packs/<field>/<pack>/<name>/examples/` | example inputs and the outputs the skill made from them |
| `packs/<field>/<pack>/<name>/data/` | reference data the scripts read |
| `test/skills/<name>/check.mjs` | the permanent checks of the skill, one per fixed problem (`references/sharpen.md` of skill-standard) |

A skill that needs outside programs names them in its frontmatter (`metadata`, below): `requires` for those it always starts, `optional` for those only some modes start.

## Reuse

A skill is a building block. Each step that a skill of the package already does is done by that skill's script; the new skill calls it.

| step | owner | call |
|---|---|---|
| read or write a structure file (mol2, sdf, pdb, xyz, LAMMPS data and dump, CIF, POSCAR, Gaussian, ORCA) | structure-convert | `molio` in Python (`sys.path.insert(0, "$MOLAGENT_SKILLS/structure-convert/scripts")`); a LAMMPS data file with its force field: `molio.lammps_full`; the atom and bond records of a mol2: `molio.mol2_rows`; `convert.py` from the shell; a step that works on an RDKit molecule reads it with RDKit's own reader |
| rings, fused systems, backbone, side chains of a molecule | structure-analyze | `auto_detect.py`, `describe_molecule.py` |
| a polymer chain from a monomer and HEAD/TAIL | polymer-builder | `build_polymer.py` |
| read a trajectory frame by frame (LAMMPS text dump, xyz, extended xyz, gro, multi-model pdb) | structure-convert | `molio.stream.frames(path, first=, last=, every=)`; `molio.stream.count(path)` |
| wrap or unwrap under periodic boundaries, a structure or a trajectory | wrap-unwrap | `wrap.py`, `unwrap.py`; per frame in Python: `pbc_traj` (`topology`, `Continuous`, `per_frame`, `real_positions`) |
| keep some molecules of a LAMMPS data file | extract-molecules | `extract.py` |
| merge two LAMMPS data files | merge-data | `merge.py` |
| pack copies of a molecule into a box | solvent-pack | `pack.py` |
| an OPLS-AA force field | forcefield-opls | `opls.sh` |
| DFT CM5 charges | dft-charges-v2 | its scripts |
| minimise or equilibrate with LAMMPS | lammps-run | `lammps.sh` |
| the stages of a multi-stage equilibration (21-step, annealing) | lammps-equilibrate | `protocol.stages()`, `protocol.body()` |
| why a LAMMPS run stopped, or whether it ended sound | lammps-diagnose | `check_log.py` |
| continue a stopped LAMMPS run | lammps-restart | `continue_run.py` |
| the thermo blocks of a LAMMPS log, with or without their time | lammps-thermo | `lammps_thermo.blocks(path)`; `lammps_thermo.read(path)` |
| whether a time series has settled | equilibration-check | `eqcheck.py` |
| radius of gyration and end-to-end distance per molecule | traj-rg | `rg.py`; a trajectory with molecules and masses in Python: `trajmol.Trajectory` |
| mean squared displacement and diffusion coefficient | traj-msd | `msd.py` |
| radial distribution function and coordination number | traj-rdf | `rdf.py` |
| a Gaussian input; values from a Gaussian output | gaussian-input-builder; gaussian-parse-output | `prepare_input.py`; `parse_output.py` |
| check atomic charges; spread a leftover charge; close contacts in a structure | the package | `lib/check_charges.py`; `lib/spread_charge.py`; `lib/check_contacts.py` |
| read the settings (`molagent.json`, `site.json`); submit a job | the package | `lib/molagent_config.py`; `lib/molagent_runner.py` |

1. Before writing a script, find the step in the table and in the skills' descriptions; call the owner's script with its options.
2. A step the owner cannot do yet, and that is part of the owner's job: add it to the owner, through skill-standard, then call it.
3. A step that is a job of its own becomes its own skill and a row of this table, even when one skill calls it so far.
4. A skill's scripts are as few as its jobs: steps that always run together are one script; a function used by two scripts lives in one module of the skill.
5. A change that moves a step to its owner proves itself as `references/sharpen.md` says: the old and the new code give the same output files, or the same numbers, on the same inputs.

## SKILL.md form

````markdown
---
name: <name>
description: <What it does>. Use when <trigger phrases>. Not for <case> (use <skill>).
---

# <name>

<One sentence: what the skill produces.>

## Inputs

| input | from | default |
|---|---|---|

## Steps

1. <One action: its command in a code block, what to check, the next step.>

## Results

| printed | next action |
|---|---|

## Options

| option | default | meaning |
|---|---|---|

## Outputs

| file | content |
|---|---|

## Limits

| cannot do | use instead |
|---|---|
````

| part | rule |
|---|---|
| `name` | the folder name; lowercase letters, digits and single hyphens; at most 64 characters |
| `description` | one line; at most 600 characters; starts with a letter; contains `Use when`; no `: ` or ` #` inside; `Not for` only when another skill covers the case; its opening, up to the first `. `, `; ` or ` - `, says in at most 110 characters what the skill does and what sets it apart from the other skills of its pack, as molagent's lists show only that |
| other keys | only `disable-model-invocation: true`, for a skill that only other skills run; and `metadata:` with the line `  requires: <ids>` (lowercase program ids separated by spaces) for the outside programs a skill needs, then the line `  optional: <ids>` for those only some of its modes start (named by the script and the mode; the skill is ready without them), each at most once, not counted in the length |
| sections | the six above, in this order, no others; `###` subheadings allowed; an empty section reads `None.`; Steps and Results are never empty |
| Inputs `from` | `user`: the step asks the user · `config`: a `molagent.json` key · `file`: a file from the user or an earlier step · `run`: the command just run or its output · `default`: the value in the default column |
| Results | every STATE, VERDICT and NEED value the scripts print, and every exit code they return |
| length | at most 150 lines |

## Writing rules

1. Write each fact once, as an instruction: what to do, not what to avoid.
2. Leave out history, reasons, past runs and comparisons with earlier versions.
3. Every command, script, option and default exists in the scripts.
4. Write paths to a skill's files in full in every command: `$MOLAGENT_SKILLS/<name>/scripts/<file>`. Each code block runs on its own, so it defines every variable it uses.
5. Placeholders in commands are `<lowercase_name>`; replace every one before running the command.
6. Site values stay in the settings: account, partition and qos in `site.json`, program paths in `molagent.json`; the scripts read them.
7. The step that needs a `user` input asks for it and waits for the answer.
8. A `NEED:` from a script goes to the user with exactly the options it lists. `STOP` ends the run.
9. More than two items go in a table or a numbered list.
10. A detail needed only in some runs goes to `references/`; the step that needs it names the file. Each fact there names its source: a test in `test/skills/<name>/`, an example in `examples/`, a run, or a publication.
