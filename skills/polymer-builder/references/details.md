# polymer-builder: details

## Geometry

| item | value |
|---|---|
| first unit | the monomer, centred and turned so that HEAD parent → TAIL parent lies along +z |
| each next unit | a rigid copy whose entry junction atom sits `--bond-length` along the previous unit's exit C–H bond, with its own entry C–H bond pointing back along that line; the two junction H are removed. The angles at both junction atoms are the monomer's angles with the removed H |
| junction dihedral | the copy is turned about the junction bond until the dihedral A–B–C–D is `--junction-dihedral`; B and C are the junction atoms, A and D a heavy neighbour of each (for sp3 junctions, the neighbour on the backbone path to the unit's other junction atom) |
| chain shape | it follows the monomer: straight when the two removed H of the monomer point away from each other along one line, curved or helical otherwise |
| junction check | after the build the script measures every junction bond and every angle at a junction atom against the monomer; `(OK)` means within 0.5° and 0.001 Å |

## Regiochemistry and tacticity

| setting | result |
|---|---|
| `--regio ht` | `→ → → → →`: N − 1 HT junctions |
| `--regio alt` | `→ ← → ← →`: junctions alternate TT and HH. A chain of only HH or only TT junctions does not exist: the free ends left after one junction fix what the next one can be |
| `--regio random` | each unit flipped with 50 % probability: a mix of HT, TT and HH |

The log line `# polymer type:` reads the SYBYL types of the junction atoms, and tacticity follows it:

| polymer type | `--tacticity iso` | `syn` | `atac` |
|---|---|---|---|
| `CONJUGATED`: both junction atoms sp2, no stereocentre at the junction | every junction at `--junction-dihedral` | alternately the dihedral and the dihedral + 180° | a random dihedral at each junction; `--junction-dihedral` has no effect |
| `VINYL-like`: both sp3, classical tacticity | every unit as the monomer | every other unit mirrored: alternating configurations | random units mirrored |
| `MIXED`: one of each, or a type without hybridization | as `CONJUGATED` | as `CONJUGATED` | as `CONJUGATED` |

A mirrored unit has every stereocentre of the monomer inverted, side chains included. The log lists the mirrored units (`# tacticity: mirrored units`) and prints the junction tally (`# regio=…; junctions:`). `--seed` changes only `atac` and `random`.

For bulky side chains (for example C10 alkyls on a conjugated backbone), a dihedral can swing arms into the neighbouring unit; the script reports the overlaps and writes the file.

## Defaults by junction type

| junction atoms | `--junction-dihedral` | `--bond-length` |
|---|---|---|
| sp2–sp2 (aromatic or conjugated C) | 0° | 1.48 Å |
| sp2–sp3 | 0° | 1.51 Å |
| sp3–sp3 | 180° (trans backbone) | 1.54 Å |

The bond lengths are the average C–C single-bond lengths of Allen et al., J. Chem. Soc. Perkin Trans. 2 (1987) S1 (aryl–aryl 1.49, aryl–sp3 1.51, sp3–sp3 1.53); the builder uses 1.54 for sp3–sp3.

## Output format

`<prefix>.mol2`: atoms renumbered 1..N, unit by unit; `resid` = repeat unit; `resname` = `M001`, `M002`, …; SYBYL types and charges copied from the monomer. The script reads the file back and checks its atom count, bond count and that it forms one connected chain (`# post-write sanity check`).

## Elements

An element symbol in exact case in the SYBYL type (`Hg`, `Fe`, `C.ar`) is that element. A lower-case force-field type (GAFF `ca`, `hc`) is read as its first letter, or as `Cl` or `Br`. Only the hydrogens matter to the build: they are the atoms the junctions remove.

## Run time

The overlap check uses a grid: a 100-mer of 15,600 atoms builds and checks in about one second.

## Requirements

The script reads no configuration, submits no job and needs no network. Formats other than `.mol2` go through structure-convert.
