# polymer-builder: details

## Geometry

| item | value |
|---|---|
| first unit | the monomer, centred and turned so that HEAD parent → TAIL parent lies along +z |
| junction H | the HEAD or TAIL id when it is an H; for a heavy atom, its H, and of two or three H the first in Python's set of its bonded atom ids: atom 2 of `examples/inputs/ps.mol2`, a CH3, gives H 11, not H 1, so HEAD 2 builds another chain than HEAD 1 |
| each next unit | a rigid copy whose entry junction atom sits `--bond-length` along the previous unit's exit C–H bond, with its own entry C–H bond pointing back along that line; the two junction H are removed. The angles at both junction atoms are the monomer's angles with the removed H |
| junction torsion | B and C are the two junction atoms. A is a neighbour of B in B's unit and D a neighbour of C in C's unit, other than the removed H: the neighbour on a shortest bond path to the other junction atom of the same unit; of several, the one of highest atomic number (a ring S before a ring C), then the one of lowest atom id; without such a path, the heavy neighbour with the lowest atom id, or its lowest-id H. The log names A and D (`# junction torsion A-B-C-D:`). The copy is turned about the junction bond until A–B–C–D is the target, with IUPAC's sign, as RDKit's `GetDihedralDeg` measures it: positive when, looking from B to C, A–B turns clockwise onto C–D. Only two neighbours of one element on equally short paths (the two ortho carbons of a para-phenylene) leave the choice to the atom ids |
| chain shape | it follows the monomer: straight when the two removed H of the monomer point away from each other along one line, curved or helical otherwise |
| junction check | after the build the script measures every junction bond and every angle at a junction atom against the monomer; `(OK)` means within 0.5° and 0.001 Å |

## Regiochemistry, torsion and tacticity

A chain of only HH or only TT junctions does not exist: the free ends left after one junction fix what the next one can be. `--regio random` gives a mix of HT, TT and HH. The log prints the junction tally (`# regio=…; junctions:`).

The log line `# polymer type:` follows the hybridization of the two junction atoms. A SYBYL type with `.ar` or `.2` is sp2, with `.3` sp3. A carbon whose type carries none (a bare `C`, as structure-convert writes it, or a force-field type) is sp3 with four bonded atoms and sp2 with three in a plane (angles summing to more than 350°); any other such carbon stops the build with `ERROR: cannot tell the hybridization`. Any other type (a bare `N`, `N.am`, `C.1`, `Si`) counts as neither.

| polymer type | junction | torsion |
|---|---|---|
| `CONJUGATED` | both atoms sp2: two rings or double bonds joined by a single bond | `--torsion-pattern same` or `random` (each junction `--torsion` or `--torsion` + 180) |
| `SATURATED` | both atoms sp3: a zig-zag of single bonds | one `--torsion`; 180 is the all-trans chain |
| `MIXED` | any other pair | one `--torsion` |

The default torsion, 180°, is that of Materials Studio's homopolymer builder.

Tacticity belongs to backbone stereocentres: the sp3 atoms of the shortest bond path from the HEAD to the TAIL parent whose two substituents off the path (the junction H not counted) differ, as colour refinement of the monomer's bonds tells them apart. The log lists them (`# backbone stereocentres:`). Polystyrene and polypropylene have one per unit; polyethylene, polyisobutylene and a conjugated backbone have none, and `--tacticity` has no effect there (`# NOTE:`). A mirrored unit has every stereocentre of the monomer inverted, side chains included. Tests: `test_folder/pb-torsion` (polystyrene, polypropylene, polyethylene, polyisobutylene, 8 conjugated monomers of the user).

## Close contacts

After the build the script runs `lib/check_contacts.py` on the chain, 1-2 and 1-3 pairs left out: FUSED is a pair closer than 1.15 × its two covalent radii (C…C 1.75 Å, C…H 1.23 Å, H…H 0.71 Å), which any program reading coordinates takes for a bond; CLASH is a pair inside 70 % of its van der Waals contact (C…C 2.38 Å, H…H 1.68 Å). Radii: Cordero et al. 2008 (covalent), Bondi 1964 (van der Waals). For bulky side chains (C10 alkyls on a conjugated backbone) a torsion can swing arms into the neighbouring unit; the script reports the pairs and writes the file.

The default bond lengths follow the average C–C single bonds of Allen et al., J. Chem. Soc. Perkin Trans. 2 (1987) S1 (aryl–aryl 1.49, aryl–sp3 1.51, sp3–sp3 1.53 Å); the builder uses 1.48 for sp2–sp2, 1.51 for sp2–sp3 and 1.54 for sp3–sp3.

## Output format

`<prefix>.mol2`: atoms renumbered 1..N, unit by unit; `resid` = repeat unit; `resname` = `M001`, `M002`, …; SYBYL types and charges copied from the monomer. The script reads the file back and checks its atom count, bond count and that it forms one connected chain (`# post-write sanity check`).

## Elements

An element symbol in exact case in the SYBYL type (`Hg`, `Fe`, `C.ar`) is that element. A lower-case force-field type (GAFF `ca`, `hc`) is read as its first letter, or as `Cl`, `Br` or `Si`. Only the hydrogens matter to the build: they are the atoms the junctions remove.

## Run time

The contact check uses a cell list: a 100-mer of 15,600 atoms builds and checks in a few seconds.

## Requirements

The script reads no configuration, submits no job and needs no network. Formats other than `.mol2` go through structure-convert.
