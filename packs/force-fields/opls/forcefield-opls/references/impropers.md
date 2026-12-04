# Impropers

An improper holds an atom with three neighbours (the centre) in the plane of those three. LAMMPS computes it from the
four atoms of an `Impropers` line I J K L.

## The angle LAMMPS uses

| fact | value | source |
|---|---|---|
| angle of improper_style cvff and harmonic | the dihedral between plane I,J,K and plane J,K,L: a fold about the line through atoms 2 and 3, the hinge | LAMMPS improper_cvff.cpp, improper_harmonic.cpp; test forcefield-opls-38 |
| what the order changes | only which pair is on the hinge: the line reversed, or atoms 1 and 4 exchanged, give the same angle | test forcefield-opls-38 |
| hinge of the centre and one neighbour | flat at 180° | LAMMPS improper_harmonic.cpp |
| cvff, K [1 + d cos(n φ)] with d = −1, n = 2 | 2 K sin²δ for a bend δ from flat | LAMMPS improper_cvff.cpp |
| harmonic, K (χ − χ0)² | flat when χ0 is the flat value of its hinge | LAMMPS improper_harmonic.cpp |

## Which impropers, in which order

Every route writes the impropers of the mol2 VMD reads (the molecule on the WHOLE and FRAGMENTED routes, the chain on the
STANDIN and REUSE routes) by LigParGen's own rule (`ff_steps.ligpargen_improper_lines`), so a molecule gets the same
impropers on every route.

| step | what the skill does | source |
|---|---|---|
| numbering | LigParGen's: the heavy atom closest to the mean of the heavy-atom coordinates first (of equal distances the lower id); then passes over the heavy atoms in input order, each adding every atom bonded to one already numbered, until all are numbered; then the hydrogens the same way | LigParGen 2.1 as `ligpargen.src_dir` holds it, whose renumbering keeps the bonds: tools/utilities.py buildProperOrderAtomIndexLst |
| lines | one on every C and N with exactly three neighbours: n0, centre, n1, n2, the neighbours in that numbering; the lines in the numbering of their centres | tools/geometry.py generateImproperDihedrals |
| K | the K of the four atom names in FF.txt, LigParGen's K of that chemical environment | 11_apply_ff |
| other centres | an improper VMD puts on another atom with three neighbours (S, P) is left out on the WHOLE route and for a chain from a stored basis; the job log and REPORT.md count them. On the FRAGMENTED and STANDIN routes the stitch and the stand-in assembly need a coefficient for it, which LigParGen does not write: the build stops, naming that improper | `17_ligpargen_impropers` line, `logs/fix_imp.log`; `logs/stitch.log`, `logs/assemble.log` |
| C and N centres of the rule other than VMD's | the build stops with an ERROR (exit 3) naming the atoms | test forcefield-opls-40 |
| the rule against LigParGen | LigParGen's own files line for line: pm6.mol2 36 of 36 and y6 42 of 42 from the mol2 alone, in LigParGen's listing order | test forcefield-opls-35 |

## The options

| option | coefficients | `improper_style` | source |
|---|---|---|---|
| `cvff` (default) | K [1 + d cos(n φ)]: LigParGen's K, d = −1, n = 2 | `cvff` | tests forcefield-opls-35, -38 |
| `harmonic` | K_h (χ − χ0)²: K_h = 2 K, χ0 = 180° (the centre at position 2, on the hinge); a d other than −1 or an n other than 2 stops the build | `harmonic` | test forcefield-opls-37 |

## Energies

On the WHOLE route `verify` compares every improper and dihedral term with LigParGen's own file, at the coordinates of
`final.lmp` and with every atom moved 0.05 Å; cvff gives LigParGen's energies term by term (test forcefield-opls-38).

## harmonic against cvff

| bend δ from flat | E_harmonic / E_cvff = (δ / sin δ)² | source |
|---|---|---|
| 0° | 1 (exact) | 2K δ² against 2K sin²δ |
| 9.9° | 1.01 | the same |
| 21.9° | 1.05 | the same |
| 30.5° | 1.10 | the same |
| 90° and more | other potentials: cvff falls back to 0 at 180°, the harmonic rises | the same |
