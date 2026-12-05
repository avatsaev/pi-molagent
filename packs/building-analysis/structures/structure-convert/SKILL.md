---
name: structure-convert
description: Convert a structure file to another format (mol2, sdf, mol, pdb, mmCIF, CIF, xyz, extxyz, gro, LAMMPS data and dump, POSCAR, Gaussian and ORCA files, and all OpenBabel formats), keeping every atom in its order with its id and reading the result back as a check; also puts new positions into an existing file and removes atom overlaps with UFF. Use when the user says convert this file, I need it as xyz, pdb, mol2 or POSCAR, change the format, take the geometry from the log, relax the overlaps, or a skill needs another format. Not for wrapping or unwrapping periodic structures (use wrap-unwrap).
metadata:
  optional: openbabel
---

# structure-convert

Writes `<output>` from `<input>` in the format its file name names, with the same atoms in the same order, and reports what the new format kept, lost and changed.

## Inputs

| input | from | default |
|---|---|---|
| `<input>`: the structure file | file | — |
| the format to write | user | — |
| `<output>`: the new file; its extension, or a name like `POSCAR` or `data.<name>`, names the format | default | `<input>` with the extension of that format, in the same folder |
| the frame of a file with several (trajectory, optimization, models) | default | the last |
| `<template>`: the structure the positions belong to, for positions from a log, dump or xyz | user | — |
| OpenBabel, for formats that are not built in | config | `ligpargen.conda_profile`, `ligpargen.conda_env` |
| scheduler settings, for OpenBabel jobs | config | `runner.slurm` |

## Steps

1. See which formats are built in, and what each holds. The format to write is the one the user or the calling skill named; none named: ask the user which, and wait.

   ```bash
   python3 $MOLAGENT_SKILLS/structure-convert/scripts/convert.py formats
   ```

2. Positions from a Gaussian or ORCA output, a LAMMPS dump or an xyz file, when the user has the structure they belong to (the `.mol2` or `.data` the run started from): ask for that file and use it as `<template>`; the names, types, charges, bonds and force field come from it, the positions from `<input>`.
3. Convert:

   ```bash
   python3 $MOLAGENT_SKILLS/structure-convert/scripts/convert.py <input> <output>
   ```

   With a template: add `--template <template>`. Another frame: add `--frame <n>`. Built-in pairs convert at once (`ROUTE=builtin`); other pairs run OpenBabel (`ROUTE=openbabel`) here when it finishes within 30 s, else as a batch job (`STATE=SUBMITTED`).
4. After `STATE=SUBMITTED`: wait until the job `<job_id>` of the `JOB=` line has left the queue, which is when `squeue -h -j <job_id>` prints nothing; then read its result:

   ```bash
   python3 $MOLAGENT_SKILLS/structure-convert/scripts/convert.py status <output>
   ```

5. Act on the printed lines as in Results. Details on each format are in `references/formats.md`.

## Results

| printed | next action |
|---|---|
| `STATE=DONE`, `VERDICT=PASS`, `OUT=…` | report the path and the `KEPT`, `LOST`, `CHANGED` and `NOTE` lines: the file was read back and matches |
| `VERDICT=UNCHECKED` | report the path, and that OpenBabel's file cannot be read back for a check, or, with `ORDER=not checked: the input has no 3D positions` (a SMILES or InChI input), that the file has no real 3D positions |
| `ORDER=…` | part of the report: atom order kept, or put in atom-id order for a LAMMPS file listed out of order |
| `FRAME=<k> of <n>` | tell the user which frame was written; another one: step 3 with `--frame <n>` |
| `BONDS=0` | tell the user the file has no bonds; for bonds: step 3 with `--template <template>`, or with `--bonds guess` |
| `LOST=` names bond orders (a `.mol2` from a LAMMPS data file or a pdb) | tell the user; for a `.mol2` with bond orders: step 3 with `--bonds guess` |
| `RELAX=UFF`, `CLOSE_PAIRS=…`, `CLOSEST=…`, `BONDS_CHANGED=…` | report them: overlapping pairs before and after, the closest non-bonded pair, each bond whose length changed more than 0.1 Å |
| `STATE=SUBMITTED`, `JOB=…` | step 4 |
| `STATE=RUNNING`, `JOB=…` | the job is still queued or running: step 4 |
| `STATE=DONE` alone (step 4) | the result was read before: report `<output>` |
| `STATE=DRY_RUN`, `SCRIPT=…` | report the job script; `runner.mode` is `dry-run`, so nothing ran |
| `STATE=NEEDS_DECISION` and `NEED:` (exit 10) | ask the NEED with its options; `discard it`: delete `<output>` |
| `STATE=FAILED` and `ERROR: … frame <n> asked, the file has <k>` (exit 3) | step 3 with `--frame` from 1 to `<k>` |
| `STATE=FAILED` and another `ERROR:` (exit 3) | report the message and the log it names; no output is kept |
| `STATE=FAILED` and `ERROR: … give --template …` (exit 2) | the input has no elements (a dump without an element column): ask for `<template>`, step 3 |
| `STATE=FAILED` and another `ERROR:`, or a usage message (exit 2) | fix the path, the extension or the option the message names; `--frame` counts from 1 |
| `STATE=FAILED` and `ERROR: molagent.json key … is not set` (exit 4) | report the key; the user sets it and runs `/molagent:doctor`; without OpenBabel, `--bonds none` or `--template` |
| `STATE=NO_SUCH_JOB` (exit 2) | no conversion to that file was started: step 3 |

## Options

| option | default | meaning |
|---|---|---|
| `--frame <n>` | the last | frame `<n>` (from 1) of a file with several |
| `--template <template>` | — | positions (and cell) from `<input>`, everything else from `<template>`: same atoms in the same order; a `.mol2` or `.data` template written to its own format keeps every other line |
| `--bonds <mode>` | `auto` | `auto`: the input's bonds, guessed by OpenBabel for a `.mol2`, `.sdf` or `.mol` from an input without bonds · `guess`: guessed for any output · `none`: no bonds |
| `--minimize` | off | remove atom overlaps with OpenBabel UFF (500 steepest-descent, then 2000 conjugate-gradient steps), a batch job of up to 4 h; `.mol2` in and out, only positions change |
| `--fill-cell` | off | a CIF with symmetry operations gives the full cell instead of the listed atoms |
| `--padding <a>` | `20` | vacuum in Å on each side of a cell made for a structure without one |
| `--from <format>`, `--to <format>` | from the file names | name the formats, as `formats` lists them |

## Outputs

| file | content |
|---|---|
| `<output>` | the structure in the new format |
| `.<output_name>.convert/` next to `<output>` | while OpenBabel runs: its files and log; removed once the result is checked, kept with the log when it fails |

## Limits

| cannot do | use instead |
|---|---|
| write a Gaussian input | gaussian-input-builder |
| a LAMMPS data file with a force field | forcefield-opls |
| rewrite a LAMMPS data file without a template | `--template <data file>`: new positions, the force field kept |
| several frames into one file | one conversion per frame |
| SYBYL atom types for an input without them: its `.mol2` has the elements as types | `--template <typed .mol2 of the same atoms>` |
| a 3D structure from SMILES, missing hydrogens, a repaired structure | a complete 3D structure from the user |
| wrap or unwrap a periodic structure | wrap-unwrap |
| a relaxation with a real force field, or MD | lammps-run |
