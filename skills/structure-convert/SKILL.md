---
name: structure-convert
description: Convert a molecular structure file to another format (mol2, xyz, pdb, sdf, LAMMPS data and every other format OpenBabel reads or writes), keeping the atoms and their order and checking the result against the input. Use when the user says convert this file, I need it as xyz, mol2 or pdb, change the format, or when a skill needs a .mol2 and the input has another format. Not for wrapping or unwrapping periodic structures (use wrap-unwrap).
---

# structure-convert

Writes `<output>` from `<input>` in the format its extension names, with the same atoms in the same order.

## Inputs

| input | from | default |
|---|---|---|
| `<input>`: the structure file | file | — |
| the format wanted | user | — |
| `<output>`: the new file; its extension names the format | default | `<input>` with the new extension, in the same folder |
| OpenBabel environment, for conversions that need it | config | `ligpargen.conda_profile`, `ligpargen.conda_env` |
| scheduler account, partition and qos | config | `runner.slurm` |

## Steps

1. Convert:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/structure-convert/scripts/convert.py <input> <output>
   ```

   From `.mol2`, `.data` or `.lmp` to `.mol2`, `.xyz`, `.pdb`, `.data` or `.lmp`, the script converts at once on the login node (`ROUTE=builtin`). Every other pair runs OpenBabel in a short batch job (`ROUTE=openbabel`); wait for the job, then go to step 2.
2. After the job, read its result:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/structure-convert/scripts/convert.py status <output>
   ```

3. Act on the printed lines as in Results.

## Results

| printed | next action |
|---|---|
| `STATE=DONE`, `VERDICT=PASS`, `OUT=…` | report the path: atoms, order and positions, and the bonds where both formats carry them, match the input |
| `STATE=DONE`, `VERDICT=UNCHECKED`, `OUT=…` | report the path, and that this pair of formats cannot be read back for a check |
| `BOND_ORDERS=unknown` | tell the user the LAMMPS file carries no bond orders: the `.mol2` has bond type `un` and element-only atom types |
| `STATE=SUBMITTED`, `JOB=…` | wait for the job, then step 2 |
| `STATE=RUNNING` | wait |
| `STATE=NEEDS_DECISION` and `NEED:` (exit 10) | ask the NEED with its options; `discard it`: delete `<output>` |
| `STATE=FAILED` and `ERROR:` (exit 3) | report the message and the log it names; no output is kept |
| `STATE=FAILED` and `ERROR: convert to .mol2 first …` (exit 2) | convert to `.mol2`, then convert that `.mol2` to the format wanted |
| `STATE=FAILED` and another `ERROR:` (exit 2) | fix the path or the extension the message names |
| `STATE=FAILED` and `ERROR: molagent.json key … is not set` (exit 4) | report the key; the user sets it, then runs `/molagent:doctor` |
| `STATE=NO_SUCH_JOB` (exit 2) | no conversion to that file was started: step 1 |

## Options

None.

## Outputs

| file | content |
|---|---|
| `<output>` | the structure in the new format; charges are copied where both formats carry them |
| `.<output_name>.convert/` next to `<output>` | while a job runs: its script and log; removed when the result passes the check, kept with the log when it fails |

The built-in writers: `.xyz` with element and position; `.pdb` with CONECT bonds, and the element as atom name where the name is longer than 4 characters; `.data`/`.lmp` as LAMMPS `atom_style full` with one atom type per element, one bond type per element pair, a box of the atoms plus 20 Å on each side, and no coefficients.

## Limits

| cannot do | use instead |
|---|---|
| several molecules or frames in one file through OpenBabel | split the file; the check fails when OpenBabel writes more than one molecule |
| add missing hydrogens or repair a structure | a complete structure from the user |
| xyz, pdb or sdf straight to `.data`/`.lmp` | two conversions, through `.mol2` |
| a LAMMPS file with a force field | forcefield-opls |
| wrap or unwrap a periodic structure | wrap-unwrap |
