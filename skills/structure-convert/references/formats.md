# structure-convert: formats

`convert.py formats` lists the built-in formats and what each holds. This file gives the rules behind that list.

## Atom order and ids

| case | rule |
|---|---|
| every format | atom k of the output is atom k of the input |
| LAMMPS data and dump | atoms are put in atom-id order first; `ORDER=` says so when the file listed them otherwise |
| output with atom ids (mol2, pdb, mmcif, gro, data, dump) | the input ids when they are unique positive numbers, else 1..N (`CHANGED=`) |
| output without ids (xyz, sdf, cif, POSCAR) | atoms are numbered by position; `LOST=atom ids` only when the input ids were not 1..N |
| pdb above 99,999 atoms, residues above 9,999 | hybrid-36 serials (`A0000`), as VMD and OpenMM write them; no CONECT records |
| gro above 99,999 atoms | numbers wrap at 100,000 as GROMACS writes them; they are unwrapped on reading |

## Elements

| format | source of the element |
|---|---|
| mol2 | the SYBYL type (`C.ar` is C); a type that is no element in exact case (GAFF `ca`) gives way to the atom name |
| pdb, mmcif | the element column; empty: the atom name, with the residue (`CA` in ALA is carbon, in residue CA calcium) |
| gro | the atom name and residue, as for pdb; the writer renames an atom whose name does not read back as its element |
| LAMMPS data | the mass in `Masses`; a mass of no element: the element in the line's comment (`# C`) |
| LAMMPS dump | the `element` or `mass` column; without them, `--template` |
| xyz, POSCAR | the symbol, or an atomic number; POSCAR without an element line: the comment line |

A name that reads both as one element plus a label and as a two-letter element (`FE`, `CA` in a ligand) gives a NEED. Deuterium and tritium stay D and T in pdb, sdf, mol and data; other formats write H (`CHANGED=`).

## Bonds

| format | holds |
|---|---|
| mol2 | bonds and orders `1 2 3 ar am du un nc` |
| sdf, mol | bonds and orders 1 2 3, 4 for aromatic, 8 for unknown; amide (`am`) is written as 1 |
| pdb | CONECT bonds without orders |
| data | bonds without orders; written with one bond type per element pair |
| Gaussian input | the connectivity section of `geom=connectivity` |

`--bonds auto` asks OpenBabel for bonds only when the output is mol2, sdf or mol and the input format holds none (xyz, gro, POSCAR, cif, quantum-chemistry files, a pdb without CONECT).

## Cells

| case | rule |
|---|---|
| pdb, mmcif, cif, mol2, gro, data, dump | the cell is written in the standard orientation (a along x, b in the xy plane); a cell in another orientation is rotated there with the atoms (`CHANGED=`) |
| POSCAR, extxyz | any orientation; nothing rotates |
| a cell origin (LAMMPS `xlo ylo zlo`) | kept by data and dump; the other formats start at 0, positions unchanged |
| an output that needs a cell (cif, gro, POSCAR, data, dump) and an input without one | the atoms' extent plus `--padding` on each side |
| CIF with symmetry operations | the listed atoms and a NEED; `--fill-cell` writes the full cell, listed atoms first |
| POSCAR | order kept: each run of one element is one species block, and the POTCAR lists the same blocks |

## Frames

Several MOLECULE records (mol2), SD records, MODELs (pdb, mmcif), xyz or gro blocks, dump timesteps, and the geometries a Gaussian or ORCA output prints are frames. The last one is written unless `--frame <n>` asks for another. Gaussian outputs give the `Input orientation` geometries, else the `Standard orientation` ones (`NOTE=`).

## Template

`--template <file>` takes positions, and the cell and image flags when the input has them, from `<input>`, and everything else from `<file>`. Both must have the same atoms in the same order (and the same ids where both have ids). A `.mol2` template written as `.mol2`, or a `.data` template written as `.data`, keeps every other line of the template as it is: the force field of a data file survives.

## OpenBabel

Formats that are not built in go through OpenBabel. Its result is converted back to xyz by OpenBabel and compared with the input (`VERDICT=PASS`); formats OpenBabel cannot read back give `VERDICT=UNCHECKED`. A run that does not finish within 30 s on the login node becomes a batch job (2 GB, 30 min) with the `runner.slurm` account, partition and qos.
