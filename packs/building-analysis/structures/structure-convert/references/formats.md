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
| LAMMPS data | the mass in `Masses`: within 0.01 of a standard weight, that element; else the element in the line's comment (`# C`) when its standard weight is within 0.1 of the mass, when no element's is, or when the mass is that of a united-atom CH2 or CH4 group (14.027 or 16.043, within 0.01): `40.0 # CA` is Ca, `15.035 # C` C, `12.0 # CA` C; else the nearest standard weight within 0.1 (`NOTE=`), with a NEED for a united-atom CH2 or CH4 mass; any other mass, `--template` |
| LAMMPS dump | the `element` column; else the `mass` column: the nearest standard weight within 0.1, with a NEED for a united-atom CH2 or CH4 mass (as for data), and `X` for any other mass; without both columns, `--template` |
| xyz, POSCAR | the symbol, or an atomic number; POSCAR without an element line: the comment line |

A name that reads both as one element plus a label and as a two-letter element (`FE`, `CA` in a ligand) gives a NEED. Deuterium and tritium stay D and T in pdb, mmcif, cif, sdf, mol, gro and data; other formats write H (`CHANGED=`).

## Bonds

| format | holds |
|---|---|
| mol2 | bonds and orders `1 2 3 ar am du un nc` |
| sdf, mol | bonds and orders 1 2 3, 4 for aromatic, 8 for unknown; amide (`am`) is written as 1 |
| pdb | CONECT bonds without orders |
| data | bonds without orders; written with one bond type per element pair |
| Gaussian input | the connectivity section of `geom=connectivity` (an order may carry a D exponent, `1.0D0`); without the keyword, a block of one line per atom, numbered 1..N, of neighbour and order pairs, with the note `a connectivity table after the coordinates was read; the route has no geom=connectivity` (`check.mjs` 14) |

`--bonds guess` on an input with bonds: the input's bonds stay, in their order, with OpenBabel's orders, when OpenBabel finds the same bonds; else OpenBabel's bonds are written and the NEED names the missing and the new ones.

`molio.elements` also holds, for other skills, the covalent radius of each element Z 1..103 (`COVALENT`: Cordero et al. 2008 as RDKit 2025.09 lists them) and the standard atomic weights (`MASS`).

## Atom types and charges

| field | rule |
|---|---|
| mol2 atom types | the input's SYBYL types; an input without them gets its elements as types |
| partial charges (mol2, data, dump, extxyz) | 6 decimals when they give the charge exactly, else the shortest exact form; each charge reads back equal |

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

Several MOLECULE records (mol2), SD records, MODELs (pdb, mmcif), xyz or gro blocks, dump timesteps, and the geometries a Gaussian or ORCA output prints are frames. The last one is written unless `--frame <n>` asks for another. Gaussian outputs give the `Input orientation` geometries, else the `Z-Matrix orientation` ones, else the `Standard orientation` ones (`NOTE=`).

| Gaussian output | rule |
|---|---|
| a log of several jobs (Opt Freq, `--Link1--`) | the last frame is the last job's, of the first kind above that the last job prints (the whole log's only when the last job prints none); `--frame <n>` counts the blocks of the kind the whole log prints first |
| rows of atomic number -2 (the translation vectors of a periodic job) | no atoms: three are the cell, one or two a `NOTE=` (`the 1 translation vectors (1D periodic) are not kept`) |
| rows of atomic number -1 (the dummy atoms a `Z-Matrix orientation` lists) | `X` atoms, in their place in the table |

| Gaussian input atom line | read as |
|---|---|
| label, x, y, z (and an ONIOM layer, link atom ...) | the atom |
| label, an integer at or below 0, x, y, z | the integer is the freeze code (0 optimized, -1 frozen, another negative number a rigid fragment) |
| label, a positive integer and three more numbers | a Z-matrix line: refused (`a Z-matrix or a line that is no Cartesian atom`) |
| `Tv` x, y, z | a translation vector: three are the cell, else a `NOTE=` |

## Template

`--template <file>` takes positions, and the cell and image flags when the input has them, from `<input>`, and everything else from `<file>`. Both must have the same atoms in the same order (and the same ids where both have ids). A `.mol2` template written as `.mol2`, or a `.data` template written as `.data`, keeps every other line of the template as it is: the force field of a data file survives.

## LAMMPS data with its force field, for other skills

`molio.lammps_full` reads and writes a whole atom_style full data file for a script of another skill: `read(path)` gives a `DataFile`, `write(d, path)` writes it.

| part | held as |
|---|---|
| title, header counts, box (`xy xz yz` too) | `title`, `header`, `box` |
| atoms | `atoms`: id, mol, type, charge, x, y, z, image flags, the line's comment |
| every other section (Masses, all Coeffs, type labels, Velocities, Bonds, Angles, Dihedrals, Impropers) | its lines with their comments; `rows(name)` gives a topology section as id, type, atom ids; `coeffs(name)` a Masses or Coeffs section as type, rest of line |

An unchanged `DataFile` is written back with the same numbers: on 183 data files of the users and of the package tests every atom field, bond and section line read back equal, and the LAMMPS single-point energy of 4 users' files (578 to 58,676 atoms) was unchanged to all printed digits. `read` stops with `DataError` on another atom style, an Atoms line of other than 7 or 10 values, an atom id given twice, and a Bonds, Angles, Dihedrals or Impropers line that names an atom not in Atoms or lacks a value.

## OpenBabel

Formats that are not built in go through OpenBabel. Its result is converted back to xyz by OpenBabel and compared with the input (`VERDICT=PASS`); formats OpenBabel cannot read back, and inputs without 3D positions (SMILES, InChI and the other formats of `NO_POSITIONS`), give `VERDICT=UNCHECKED`. A run that does not finish within 30 s on the login node becomes a batch job (4 GB, 30 min) with the `runner.slurm` account, partition and qos.
