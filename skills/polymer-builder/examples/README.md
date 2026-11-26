# polymer-builder examples

`inputs/pm6.mol2` is the PM6 repeat unit: 158 atoms, 167 bonds. These examples use HEAD = atom 106 and TAIL = atom 1, the terminal H at the two polymerization sites (bonded to C98 and C2). This page chose them; in a real run they come from the user.

| folder | N | regio | junctions | tacticity | dihedral | overlaps |
|---|---|---|---|---|---|---|
| `pm6_3mer_iso_ht` | 3 | ht | HT=2 | iso | 0° | 3 |
| `pm6_5mer_iso_ht` | 5 | ht | HT=4 | iso | 0° | 6 |
| `pm6_8mer_iso_ht` | 8 | ht | HT=7 | iso | 0° | 11 |
| `pm6_5mer_iso_ht_dih35` | 5 | ht | HT=4 | iso | 35° | 14 |
| `pm6_5mer_iso_alt` | 5 | alt | TT=2, HH=2 | iso | 0° | 0 |
| `pm6_5mer_iso_random` | 5 | random | HT=3, TT=1 | iso | 0° | 8 |
| `pm6_5mer_syn_ht` | 5 | ht | HT=4 | syn | 0° | 2 |
| `pm6_4mer_atac_ht` | 4 | ht | HT=3 | atac | 0° | 0 |

Each folder holds `polymer.mol2` and `build.log`, the script's report. Both junction atoms are sp2 carbons, so the log reports `CONJUGATED`: iso, syn and atac give different conformations, not stereoisomers. The overlaps come from PM6's side chains meeting the next unit; relaxation with lammps-run removes them.

The files are rebuilt, byte for byte, from this folder with:

```bash
B=../scripts/build_polymer.py
build() { name=$1; shift; mkdir -p outputs/$name && python3 $B inputs/pm6.mol2 --head 106 --tail 1 "$@" --output-prefix outputs/$name/polymer > outputs/$name/build.log; }
build pm6_3mer_iso_ht --n-monomers 3
build pm6_5mer_iso_ht --n-monomers 5
build pm6_8mer_iso_ht --n-monomers 8
build pm6_5mer_iso_ht_dih35 --n-monomers 5 --junction-dihedral 35
build pm6_5mer_iso_alt --n-monomers 5 --regio alt
build pm6_5mer_iso_random --n-monomers 5 --regio random
build pm6_5mer_syn_ht --n-monomers 5 --tacticity syn
build pm6_4mer_atac_ht --n-monomers 4 --tacticity atac
```
