# polymer-builder examples

`inputs/pm6.mol2` is the PM6 repeat unit: 158 atoms, 167 bonds; these examples use HEAD = atom 106 and TAIL = atom 1, the terminal H at the two polymerization sites (bonded to C98 and C2). `inputs/ps.mol2` is the polystyrene repeat unit: 18 atoms, with HEAD = atom 1 and TAIL = atom 4. This page chose them; in a real run they come from the user.

| folder | N | regio | junctions | tacticity | junction targets | junction dihedrals, measured | overlaps |
|---|---|---|---|---|---|---|---|
| `pm6_3mer_iso_ht` | 3 | ht | HT=2 | iso | 0° | 12.7, 3.3° | 18 |
| `pm6_5mer_iso_ht` | 5 | ht | HT=4 | iso | 0° | 12.7, 3.3, 6.0, 9.8° | 37 |
| `pm6_8mer_iso_ht` | 8 | ht | HT=7 | iso | 0° | 12.7, 3.3, 6.0, 9.8, −0.3, 12.6, 0.3° | 58 |
| `pm6_5mer_iso_ht_dih35` | 5 | ht | HT=4 | iso | 35° | 47.7, −14.5, 5.3, 28.7° | 14 |
| `pm6_5mer_iso_alt` | 5 | alt | TT=2, HH=2 | iso | 0° | −168.7, −8.4, 22.6, −30.8° | 1 |
| `pm6_5mer_iso_random` | 5 | random | HT=3, TT=1 | iso | 0° | 12.7, 3.4, 25.3, 48.2° | 17 |
| `pm6_5mer_syn_ht` | 5 | ht | HT=4 | syn | 180, 0, 180, 0° | −167.3, −4.5, −169.7, −0.6° | 8 |
| `pm6_4mer_atac_ht` | 4 | ht | HT=3 | atac | −129.8, 9.0, 99.0° | −117.1, −122.7, 160.3° | 0 |
| `ps_10mer_iso` | 10 | ht | HT=9 | iso | 180° | within 7.1° of 180° | 0 |
| `ps_10mer_syn` | 10 | ht | HT=9 | syn: units 2, 4, 6, 8, 10 mirrored | 180° | within 9.6° of 180° | 0 |
| `ps_10mer_atac` | 10 | ht | HT=9 | atac: units 3, 4, 5, 9, 10 mirrored | 180° | within 12.1° of 180° | 0 |

Each folder holds `polymer.mol2` and `build.log`, the script's report. Every junction bond has the default length (1.48 Å for PM6's sp2 carbons, 1.54 Å for polystyrene's sp3 carbons) and every angle at a junction atom equals the monomer's (`# junction check: … (OK)`). The junction dihedrals are A–B–C–D of `references/details.md`, measured with RDKit: for PM6 atoms 3 and 2 of one unit and 98 and 89 of the next, for polystyrene atoms 2 and 3 of one unit and 2 and 3 of the next. They miss their targets: each junction ends at twice its dihedral as placed plus the target (problem 6648, open). PM6 is `CONJUGATED`: iso, syn and atac give different conformations. Polystyrene is `VINYL-like`: iso, syn and atac give isotactic, syndiotactic and atactic chains. Every PM6 overlap is a pair of atoms of neighbouring units; in the head-to-tail chains both atoms of each pair belong to side chains. The log lists the pairs closest first; step 6 of SKILL.md relaxes them.

The files are rebuilt, byte for byte, from this folder with:

```bash
B=../scripts/build_polymer.py
build() { name=$1; mono=$2; h=$3; t=$4; shift 4; mkdir -p outputs/$name && python3 $B inputs/$mono --head $h --tail $t "$@" --output-prefix outputs/$name/polymer > outputs/$name/build.log; }
build pm6_3mer_iso_ht pm6.mol2 106 1 --n-monomers 3
build pm6_5mer_iso_ht pm6.mol2 106 1 --n-monomers 5
build pm6_8mer_iso_ht pm6.mol2 106 1 --n-monomers 8
build pm6_5mer_iso_ht_dih35 pm6.mol2 106 1 --n-monomers 5 --junction-dihedral 35
build pm6_5mer_iso_alt pm6.mol2 106 1 --n-monomers 5 --regio alt
build pm6_5mer_iso_random pm6.mol2 106 1 --n-monomers 5 --regio random
build pm6_5mer_syn_ht pm6.mol2 106 1 --n-monomers 5 --tacticity syn
build pm6_4mer_atac_ht pm6.mol2 106 1 --n-monomers 4 --tacticity atac
build ps_10mer_iso ps.mol2 1 4 --n-monomers 10
build ps_10mer_syn ps.mol2 1 4 --n-monomers 10 --tacticity syn
build ps_10mer_atac ps.mol2 1 4 --n-monomers 10 --tacticity atac
```
