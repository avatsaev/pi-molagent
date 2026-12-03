# Impropers: the three options

An improper holds an atom with three neighbours (the centre) in the plane of those three. LAMMPS computes it from the
four atoms of an `Impropers` line I J K L.

## The angle LAMMPS uses

| fact | value | source |
|---|---|---|
| angle of improper_style cvff and harmonic | the dihedral between plane I,J,K and plane J,K,L: a fold about the line through atoms 2 and 3, the hinge | LAMMPS improper_cvff.cpp, improper_harmonic.cpp; test forcefield-opls-38 |
| what the order changes | only which pair is on the hinge: the line reversed, or atoms 1 and 4 exchanged, give the same angle | test forcefield-opls-38 (LigParGen's order against the order of final.lmp, cos within 1e-15) |
| hinge of the centre and one neighbour | flat at 180° | the whole-route verify of pm6 and y6 (runs r9_refinal) |
| hinge of two neighbours | flat at 0° | the same |
| cvff, K [1 + d cos(n φ)] with d = −1, n = 2 | 2 K sin²δ for a bend δ from flat, the same for either hinge | LAMMPS improper_cvff.cpp |
| harmonic, K (χ − χ0)² | flat only when χ0 is the flat value of its hinge; with the other one about K π² at the flat geometry | LAMMPS improper_harmonic.cpp |

## Who writes which order

| writer | order of an improper | source |
|---|---|---|
| LigParGen 2.1 ("generated with LigParGen (israel.cabezadevaca@yale.edu)") | the centre second: hinge of the centre and one neighbour; 9502 of 9502 impropers of 343 distinct stored outputs | a survey of the stored LigParGen LAMMPS files |
| the older LigParGen ("Created by LigParGen - (Written by Leela S. Dodda)") | the centre first: hinge of two neighbours; 3208 of 3464 impropers of 158 distinct files, the other 256 without an atom bonded to the other three | the same survey |
| VMD TopoTools (guessimpropers, retypeimpropers) | the centre first or last; pm6: 21 of 36 first, 15 last | runs r9_improper_verify (VMD rerun) |

## The options

| option | atoms and order | coefficients, `improper_style` | source |
|---|---|---|---|
| `cvff` (default) | each improper with LigParGen's four atoms in LigParGen's order, from the LigParGen run that gave its coefficients: the molecule's own (whole route, atoms mapped by coordinates), the fragment's (fragmented, by its atom map), the stand-in's (stand-ins, by environment hash), the basis's carried in the bundle (`ligpargen_impropers.json`; chains, by the place in the unit blocks, by atom names around a junction) | LigParGen's K, d, n; `cvff` | tests forcefield-opls-35, -38 |
| `harmonic-converted` | as `cvff` | K = K_cvff n²/2 (2 K_cvff), χ0 = 180° with the centre at position 2 or 3, 0° at 1 or 4; K = 0 stays 0; another d or n, or no centre: the build stops; `harmonic` | test forcefield-opls-37 |
| `harmonic-optimized`: custom optimized parametrization (unpublished; reference to follow) | VMD's impropers, the centre exchanged with the atom at position 1 (the other two places as VMD gives them) | K = 136.4 with an O among the four atoms, else 86.6; χ0 = 0; `harmonic` | test forcefield-opls-36 |

| where LigParGen's order cannot be taken | what the build does | source |
|---|---|---|
| an improper VMD has and LigParGen has not (VMD only) | VMD's order with the centre moved to position 1, the coefficients by name (harmonic-converted: χ0 0) | `17_ligpargen_impropers` count line, `logs/fix_imp.log` |
| an improper LigParGen has and VMD has not (LigParGen only, such as K = 0 on an atom with four neighbours) | left out | the same line |
| two neighbours with the same environment (stand-ins) or name (chains) where one is on the hinge | the lower atom id; counted as "by rule" | the same line |

## Energies

| molecule | option | E_imp (kcal/mol), LAMMPS run 0 | source |
|---|---|---|---|
| pm6 (whole) | cvff | 0.583999287513, equal to LigParGen's own file at the same coordinates (total PE 242.272303455294 both) | runs r9_sp |
| pm6 (whole) | harmonic-converted | 0.585886634871 | runs r9_sp |
| pm6 (whole) | harmonic-optimized | 2.328494931888 | runs r9_sp |
| y6 (whole) | cvff, harmonic-converted, harmonic-optimized | 0.473702869616 (equal to LigParGen's own file), 0.476431242687, 11.655943537715 | runs r9_sp |
| pm6 (fragmented) | cvff, harmonic-converted, harmonic-optimized | 0.578408462285, 0.580264469951, 2.328494931888; 8 of 36 impropers on another hinge than the whole route, as each fragment's LigParGen run chose it | runs r9_sp, r9_hinge |

## harmonic-converted against cvff

| bend δ from flat | E_harmonic / E_cvff = (δ / sin δ)² | source |
|---|---|---|
| 0° | 1 (exact) | runs r9_improper_verify, section 4.3 |
| 9.9° | 1.01 | the same, scan of two pm6 centres |
| 21.9° | 1.05 | the same |
| 30.5° | 1.10 | the same |
| 90° and more | other potentials: cvff falls back to 0 at 180°, the harmonic rises | the same |
