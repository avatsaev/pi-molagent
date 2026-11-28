# polymer-builder: details

## Geometry

| item | value |
|---|---|
| first unit | the monomer, centred and turned so that HEAD parent → TAIL parent lies along +z |
| each next unit | a rigid copy whose entry junction atom sits `--bond-length` along the previous unit's exit C–H bond, with its own entry C–H bond pointing back along that line; the two junction H are removed. The angles at both junction atoms are the monomer's angles with the removed H |
| junction dihedral | B and C are the two junction atoms. A is a neighbour of B in B's unit and D a neighbour of C in C's unit, other than the removed H: when both junction atoms are sp3, the neighbour on the shortest bond path to the other junction atom of the same unit; otherwise the heavy neighbour with the lowest atom id in the monomer, or its lowest-id H when it has no other heavy neighbour, so the four atoms follow the file's numbering (problem 7004). Angles here carry IUPAC's sign, as RDKit's `GetDihedralDeg` measures them: positive when, looking from B to C, A–B turns clockwise onto C–D. The copy is turned about the junction bond so that a junction ends at twice its dihedral as placed plus the target, not at the target (problem 6648, open). Measured on the PM6 5-mer of the examples: the default target 0° gives 12.7, 3.3, 6.0 and 9.8°; `--junction-dihedral 35` gives 47.7, −14.5, 5.3 and 28.7°. Polystyrene's default 180° gives junctions within 7.1° of 180° in the 10-mer |
| chain shape | it follows the monomer: straight when the two removed H of the monomer point away from each other along one line, curved or helical otherwise |
| junction check | after the build the script measures every junction bond and every angle at a junction atom against the monomer; `(OK)` means within 0.5° and 0.001 Å |

## Regiochemistry and tacticity

A chain of only HH or only TT junctions does not exist: the free ends left after one junction fix what the next one can be. `--regio random` gives a mix of HT, TT and HH.

The log line `# polymer type:` follows the hybridization of the two junction atoms. A SYBYL type with `.ar` or `.2` is sp2, with `.3` sp3. A carbon whose type carries none (a bare `C`, as structure-convert writes it, or a force-field type) is sp3 with four bonded atoms and sp2 with three in a plane (angles summing to more than 350°); any other such carbon stops the build with `ERROR: cannot tell the hybridization`. Any other type (a bare `N`, `N.am`, `C.1`, `Si`) counts as neither.

| polymer type | `--tacticity` acts as |
|---|---|
| `CONJUGATED`: both junction atoms sp2, no stereocentre at the junction | conformers: a target per junction; `atac` ignores `--junction-dihedral` |
| `VINYL-like`: both sp3, classical tacticity | stereoisomers: mirrored units |
| `MIXED`: any other pair | as `CONJUGATED` |

A mirrored unit has every stereocentre of the monomer inverted, side chains included. The log prints the junction tally (`# regio=…; junctions:`).

For bulky side chains (for example C10 alkyls on a conjugated backbone), a dihedral can swing arms into the neighbouring unit; the script reports the overlaps and writes the file.

The default bond lengths follow the average C–C single bonds of Allen et al., J. Chem. Soc. Perkin Trans. 2 (1987) S1 (aryl–aryl 1.49, aryl–sp3 1.51, sp3–sp3 1.53 Å); the builder uses 1.48 for sp2–sp2, 1.51 for sp2–sp3 and 1.54 for sp3–sp3.

## Output format

`<prefix>.mol2`: atoms renumbered 1..N, unit by unit; `resid` = repeat unit; `resname` = `M001`, `M002`, …; SYBYL types and charges copied from the monomer. The script reads the file back and checks its atom count, bond count and that it forms one connected chain (`# post-write sanity check`).

## Elements

An element symbol in exact case in the SYBYL type (`Hg`, `Fe`, `C.ar`) is that element. A lower-case force-field type (GAFF `ca`, `hc`) is read as its first letter, or as `Cl`, `Br` or `Si`. Only the hydrogens matter to the build: they are the atoms the junctions remove.

## Run time

The overlap check uses a grid: a 100-mer of 15,600 atoms builds and checks in about one second.

## Requirements

The script reads no configuration, submits no job and needs no network. Formats other than `.mol2` go through structure-convert.
