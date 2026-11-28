# wrap-unwrap: what each format reads and writes

The format comes from the extension of `<input>`.

| format | bonds for unwrap |
|---|---|
| LAMMPS data (`.data`, `.lmp`, `.lammps`) | the Bonds section |
| xyz | found from the distances |
| mol2 | the `BOND` section |
| pdb | `CONECT` records, when the file has any: an atom in no `CONECT` bond then gets no bond, so a molecule without `CONECT` stays cut; a file without `CONECT`: found from the distances |

## Written

| format | positions and box | charges | the output holds |
|---|---|---|---|
| LAMMPS data | 10 decimals | as read: 6 decimals when they give the charge exactly, else the shortest exact form | the title, the counts, the box, Masses, every Coeffs section (Pair, PairIJ, Bond, Angle, Dihedral, Improper and the class2 ones), `Atoms # full` with image flags and the atoms' inline comments, Velocities, Bonds, Angles, Dihedrals, Impropers; dropped: the comments after the section names, the other header lines, and Type Labels sections (Atom, Bond, Angle, Dihedral, Improper) that stand before Masses, where LAMMPS `write_data` puts them |
| xyz | positions 10 decimals, box 6 | — | the count, a comment line `Lattice="<lx> 0.0 0.0 0.0 <ly> 0.0 0.0 0.0 <lz>" Properties=species:S:1:pos:R:3` in place of the old one, then element and position for each atom |
| mol2 | 4 decimals; no box | as for LAMMPS data | the `MOLECULE` section as read, `ATOM` and `BOND`; other sections and lines before the first section are dropped |
| pdb | 3 decimals | — | `CRYST1` (when a box is known), one `ATOM` line per atom (a `HETATM` becomes `ATOM`, occupancy `1.00`, B-factor `0.00`, an empty chain `A`), `CONECT` for the bonds read from the input's `CONECT` records (none for bonds found from the distances or given with `--bonds`), `END`; other records are dropped |

The element in columns 77–78 of a pdb output is the input's; an input line with these columns empty gets one from the letters of the atom name: the first two when the second is lower case, else the first, so `CL1`, `BR` and `FE` become C, B and F.

## Bonds found from the distances

Two atoms are bonded when their minimum-image distance is below 1.2 × (R_i + R_j), with the covalent radii (Å) H 0.31, C 0.76, N 0.71, O 0.66, F 0.57, S 1.05, Cl 1.02, Br 1.20, I 1.39 (and the other elements in `scripts/pbc_core.py`), 0.8 Å for an element not listed. Normal covalent bonds are found; an H–H bond or a stretched bond can be missed.

The element comes from the xyz symbol, or the pdb element column, else the atom name as above, in any case: `BR`, `Br` and `br` are bromine. The field holds an element symbol. A force-field label is read as the element it spells: `CA` (aromatic carbon) is calcium, 1.76 Å, which bonds atoms up to 4.2 Å apart (two benzenes stacked 3.5 Å apart get 84 bonds in place of 24); a label that spells no element (`HA`) gets 0.8 Å. For such an xyz, or a pdb without `CONECT`, give `--bonds <bonds_file>`, or convert it with elements first.
