# lammps: workflows across several skills

Each step is one skill; read its SKILL.md at `$MOLAGENT_SKILLS/<name>/SKILL.md` and follow it. The output file of one step is the input of the next. Each skill asks its own questions.

## A polymer chain in a solvent box

| step | skill | gives |
|---|---|---|
| 1 | forcefield-opls, with the monomer, HEAD, TAIL and the chain length | the chain's data file `final.lmp`; it builds the chain itself |
| 2 | forcefield-opls, for the solvent molecule (water: `opls.sh water <outdir>`) | the solvent's data file |
| 3 | solvent-pack, on the solvent's data file, with two of a count, a density and a box | the solvent box |
| 4 | lammps-run `npt` on the box | the equilibrated box |
| 5 | merge-data, the chain first, the box second | one data file; the solvent molecules within the cutoff of the chain deleted |
| 6 | lammps-run `relax`, then `nvt` or `npt`, on the merged file | the equilibrated system |

The structure of a chain alone, without a force field: polymer-builder. A loose box of several chains to compress with NPT: solvent-pack on the chain's data file, then lammps-run `npt`.

## Molecules out of a system

extract-molecules writes the chosen molecules with atom ids 1..N, molecule by molecule. A selection by a range of atom ids, such as Colvars `atomNumbersRange`, needs each chain's ids contiguous: take the file extract-molecules writes, or check the ranges against the data file. `reset_atoms id` numbers the atoms of each processor one after another, not in the order of the old ids (`https://docs.lammps.org/reset_atoms.html`), so a chain's ids may leave their range after it.

## Other steps

| step | skill |
|---|---|
| wrap atoms into the box, or make molecules whole across its walls | wrap-unwrap |
| another file format (mol2, pdb, xyz, POSCAR, LAMMPS data or dump) | structure-convert |
| rings, backbone bonds, junction atoms and side chains of a molecule | structure-analyze |
| dihedral coefficients fitted to DFT torsion scans | dihedral-fit-pipeline |
| DFT CM5 charges in the force field | dft-charges-v2 |
