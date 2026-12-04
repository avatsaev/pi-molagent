# wrap-unwrap: what each format reads and writes

The format comes from the extension of `<input>`.

| format | bonds for unwrap |
|---|---|
| LAMMPS data (`.data`, `.lmp`, `.lammps`) | the Bonds section |
| xyz | found from the distances |
| mol2 | the `BOND` section |
| pdb | `CONECT` records, when the file has any, and for each atom in no `CONECT` bond the bonds found from the distances to an atom of its own residue (same chain, residue number and residue name) or to another atom in no `CONECT` bond; a file without `CONECT`: found from the distances |

## Written

Every format is read and written by structure-convert's `molio`.

| format | positions and box | charges | the output holds |
|---|---|---|---|
| LAMMPS data | 10 decimals | as read: 6 decimals when they give the charge exactly, else the shortest exact form | every line of the input but the positions and image flags of the Atoms lines: the title, the header counts, the box (a zero `xy xz yz` line is left out), Type Labels, Masses, every Coeffs section with the comments after section names, `Atoms` with image flags and the atoms' inline comments, Velocities, Bonds, Angles, Dihedrals, Impropers; sections in the order LAMMPS writes them |
| xyz | 10 decimals; the box as `Lattice="<9 numbers>" Properties=species:S:1:pos:R:3 pbc="T T T"` in place of the input's comment line | the charges of an extended xyz that has them | the count, the comment line, then the element symbol and position of each atom (a label such as `HA` written as its element) |
| mol2 | 4 decimals; no box | as read; a file marked `NO_CHARGES` is written without charges | the `MOLECULE` header as read, `ATOM`, `BOND` and a `CRYSIN` the input has; other sections and lines before the first section are dropped |
| pdb | 3 decimals | — | `CRYST1` (when a box is known), one `ATOM` or `HETATM` line per atom with its name, residue, chain, occupancy, B-factor and element as read, `CONECT` for the bonds read from the input's `CONECT` records (none for bonds found from the distances or given with `--bonds`; none when an atom serial passes 99,999), `END`; serials past 99,999 in hybrid-36 |

An input atom with an empty element column (pdb columns 77–78) gets its element from its name and residue: `CL1` is Cl, `BR` Br; a name that reads as one letter and as a two-letter element (`FE1`: F or Fe) is read as the two-letter element and named in a `NEED_ELEMENTS` note.

## Bonds found from the distances

Two atoms are bonded when their minimum-image distance is below 1.2 × (R_i + R_j), with the covalent radii (Å) H 0.31, C 0.76, N 0.71, O 0.66, F 0.57, S 1.05, Cl 1.02, Br 1.20, I 1.39 (and the other elements in `scripts/pbc_core.py`), 0.8 Å for an element not listed. Normal covalent bonds are found; an H–H bond or a stretched bond can be missed.

The element comes from the xyz symbol, or the pdb element column, else the atom name as above, in any case: `BR`, `Br` and `br` are bromine. A force-field label is read as the element it spells: `CA` (aromatic carbon) is calcium, 1.76 Å, which bonds atoms up to 4.2 Å apart (two benzenes stacked 3.5 Å apart get 84 bonds in place of 24); a label that spells no element is read by its first letters (`HA` is H, `OW` O). For such an xyz, or a pdb without `CONECT`, give `--bonds <bonds_file>`, or convert it with elements first.
