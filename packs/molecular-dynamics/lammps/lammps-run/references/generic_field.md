# lammps-run: the generic field of a .mol2 relax

The generic field holds the atoms, bonds and angles of the `.mol2` while the deck separates overlapping atoms. The deck writes `results/relaxed.data` without the field's coefficients; `results/relaxed.mol2` is the input `.mol2` with the relaxed coordinates.

| term | form | values |
|---|---|---|
| bond | harmonic, K = 300 kcal/mol/Å² | r0 = the sum of the two atoms' covalent radii for the bond's order; one bond type per element pair and order |
| angle | harmonic, K = 50 kcal/mol/rad² | θ0 from the SYBYL type of the centre atom: `.3` 109.5°; `.2`, `.ar`, `.pl3`, `.am` and `.cat` 120°; `.1` 180°; any other 109.5° |
| pair | `lj/cut 10.0`, geometric mixing | UFF of the element (Rappé et al., J. Am. Chem. Soc. 1992, 114, 10024–10035): ε = D, σ = x · 2^(−1/6) |
| charges, dihedrals, impropers | none | — |

The order of a bond comes from its mol2 bond type:

| mol2 bond type | order | radius of each atom |
|---|---|---|
| `1` | single | its single-bond radius |
| `2` | double | its double-bond radius |
| `3` | triple | its triple-bond radius |
| `ar`, `am` | aromatic | the mean of its single- and double-bond radius |
| any other type (`du`, `un`, `nc`) | single | its single-bond radius |

Covalent radii in Å: single and double bonds from P. Pyykkö and M. Atsumi, Chem. Eur. J. 2009, 15, 186–197 and 12770–12779; triple bonds from P. Pyykkö, S. Riedel and M. Patzschke, Chem. Eur. J. 2005, 11, 3511–3520. H has a single-bond radius only; its bonds of every order take it. An element outside this table takes the radii, the mass and the UFF parameters of carbon.

| element | single | double | triple |
|---|---|---|---|
| H | 0.32 | — | — |
| B | 0.85 | 0.78 | 0.73 |
| C | 0.75 | 0.67 | 0.60 |
| N | 0.71 | 0.60 | 0.54 |
| O | 0.63 | 0.57 | 0.53 |
| F | 0.64 | 0.59 | 0.53 |
| Si | 1.16 | 1.07 | 1.02 |
| P | 1.11 | 1.02 | 0.94 |
| S | 1.03 | 0.94 | 0.95 |
| Cl | 0.99 | 0.95 | 0.93 |
| Br | 1.14 | 1.09 | 1.10 |
| I | 1.33 | 1.29 | 1.25 |

Check `lammps-run-17` reads these r0 from the generic data file of a made-up `.mol2` with every bond type: C–C 1.50 (`1`), 1.34 (`2`), 1.42 (`ar`); C=O 1.24; C–N 1.365 (`am`), 1.14 (`3`); C–H 1.07; N–H 1.03 (`1` and `un`).

A ring whose bonds are written `1` and `2` (Kekulé form) keeps those orders: its bonds relax toward their single and double lengths (C–C 1.50 and 1.34 Å), a ring written `ar` toward 1.42 Å.
