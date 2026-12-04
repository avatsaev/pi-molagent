# polymer-builder examples

`inputs/pm6.mol2` is the PM6 repeat unit: 158 atoms, 167 bonds; these examples use HEAD = atom 106 and TAIL = atom 1, the terminal H at the two polymerization sites (bonded to C98 and C2). `inputs/ps.mol2` is the polystyrene repeat unit: 18 atoms, with HEAD = atom 1 and TAIL = atom 4. This page chose them; in a real run they come from the user.

| folder | N | regio | junctions | torsion | tacticity | close contacts |
|---|---|---|---|---|---|---|
| `pm6_3mer_ht` | 3 | ht | HT=2 | 180° | — | 28 FUSED, 90 CLASH |
| `pm6_5mer_ht` | 5 | ht | HT=4 | 180° | — | 56 FUSED, 180 CLASH |
| `pm6_8mer_ht` | 8 | ht | HT=7 | 180° | — | 98 FUSED, 315 CLASH |
| `pm6_5mer_ht_t0` | 5 | ht | HT=4 | 0° | — | none |
| `pm6_5mer_ht_t35` | 5 | ht | HT=4 | 35° | — | none |
| `pm6_5mer_alt` | 5 | alt | TT=2, HH=2 | 180° | — | none |
| `pm6_5mer_regio_random` | 5 | random | HT=3, TT=1 | 180° | — | 42 FUSED, 135 CLASH |
| `pm6_5mer_torsion_random` | 5 | ht | HT=4 | random: 180, 0, 0, 0° | — | 14 FUSED, 45 CLASH |
| `ps_10mer_iso` | 10 | ht | HT=9 | 180° | iso | none |
| `ps_10mer_syn` | 10 | ht | HT=9 | 180° | syn: units 2, 4, 6, 8, 10 mirrored | none |
| `ps_10mer_atac` | 10 | ht | HT=9 | 180° | atac: units 3, 4, 5, 9, 10 mirrored | none |

Each folder holds `polymer.mol2` and `build.log`, the script's report. Every junction bond has the default length (1.48 Å for PM6's sp2 carbons, 1.54 Å for polystyrene's sp3 carbons) and every angle at a junction atom equals the monomer's (`# junction check: … (OK)`). The torsions are A–B–C–D of `references/details.md`: for PM6 the ring S atoms 92 and 3, so S–C–C–S, 0° syn and 180° anti; for polystyrene atoms 3 and 2 of neighbouring units. PM6 is `CONJUGATED` with no backbone stereocentre, so no tacticity; polystyrene is `SATURATED` with one stereocentre per unit (atom 3): iso, syn and atac give isotactic, syndiotactic and atactic chains. At anti junctions the side chains of this PM6 conformer reach into the neighbouring unit; the log lists those pairs closest first, and step 6 of SKILL.md relaxes them.

The files are rebuilt, byte for byte, from this folder with:

```bash
B=../scripts/build_polymer.py
build() { name=$1; mono=$2; h=$3; t=$4; shift 4; mkdir -p outputs/$name && python3 $B inputs/$mono --head $h --tail $t "$@" --output-prefix outputs/$name/polymer > outputs/$name/build.log; }
build pm6_3mer_ht pm6.mol2 106 1 --n-monomers 3
build pm6_5mer_ht pm6.mol2 106 1 --n-monomers 5
build pm6_8mer_ht pm6.mol2 106 1 --n-monomers 8
build pm6_5mer_ht_t0 pm6.mol2 106 1 --n-monomers 5 --torsion 0
build pm6_5mer_ht_t35 pm6.mol2 106 1 --n-monomers 5 --torsion 35
build pm6_5mer_alt pm6.mol2 106 1 --n-monomers 5 --regio alt
build pm6_5mer_regio_random pm6.mol2 106 1 --n-monomers 5 --regio random
build pm6_5mer_torsion_random pm6.mol2 106 1 --n-monomers 5 --torsion-pattern random
build ps_10mer_iso ps.mol2 1 4 --n-monomers 10
build ps_10mer_syn ps.mol2 1 4 --n-monomers 10 --tacticity syn
build ps_10mer_atac ps.mol2 1 4 --n-monomers 10 --tacticity atac
```
