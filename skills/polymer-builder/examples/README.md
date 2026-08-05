# polymer-builder examples

Built on the PM6 monomer (158 atoms, 167 bonds). These examples use head = atom 106 and tail = atom 1 — both dangling H at the two polymerization sites; the script auto-resolves them to the heavy parents 98 and 2.

**That assignment is this page's choice, not a property of the file.** HEAD and TAIL always come from the user (SKILL.md step 2), and the skill never derives them. For a regioregular `ht` homopolymer like PM6 the two sites are interchangeable, so head = 1 / tail = 106 gives the same polymer with the chain running the other way. Use whichever the user states; do not "correct" them against this page.

## `inputs/pm6.mol2`

PM6 conjugated-polymer repeat unit. Junction atoms are both sp2 aromatic C → no stereocenter → iso/syn/atac are conformers, not stereoisomers. The on-run audit message makes this explicit every time:

```
# polymer type: CONJUGATED (both junction atoms are sp2).
#   No stereocenter at the junction → iso/syn/atac produce
#   conformers, not stereoisomers. Use 'iso' for the standard
#   regioregular head-to-tail coplanar chain; 'syn' for
#   alternating side-chain orientation; 'atac' for random.
```

## `outputs/`

| Directory | N | Chains | Regio | Junction tally | Tacticity | Dihedral | Overlaps |
|---|---|---|---|---|---|---|---|
| `pm6_3mer_1ch_iso_ht` | 3 | 1 | ht | HT=2 | iso | 0° | 3 |
| `pm6_5mer_1ch_iso_ht` | 5 | 1 | ht | HT=4 | iso | 0° | 6 |
| `pm6_8mer_1ch_iso_ht` | 8 | 1 | ht | HT=7 | iso | 0° | 11 |
| `pm6_5mer_1ch_iso_alt` | 5 | 1 | **alt** | **TT=2, HH=2** | iso | 0° | **0** |
| `pm6_5mer_1ch_iso_random` | 5 | 1 | **random** | HT=3, TT=1 | iso | 0° | 8 |
| `pm6_5mer_1ch_iso_ht_dih35` | 5 | 1 | ht | HT=4 | iso | 35° | 14 |
| `pm6_5mer_1ch_syn_ht` | 5 | 1 | ht | HT=4 | syn | 0° | 2 |
| `pm6_5mer_3ch_syn_ht` | 5 | 3 | ht | HT=4 (× 3 chains) | syn | 0° | 6 |
| `pm6_4mer_2ch_atac_ht` | 4 | 2 | ht | HT=3 (× 2 chains) | atac | 0° | **0** |

The junction tally is **per chain** — an N-mer has N−1 junctions in each chain, however many chains you build. Under `--regio random` chains can differ, and the log then names each chain separately.

Every subdirectory contains `polymer.mol2`, `polymer.data`, `build.log` (the script's stdout with the audit + warnings).

## Interpretation

**Junction dihedral.** The script aligns each junction to a target dihedral (default 0° = coplanar rings). For PM6 the coplanar configuration brings aromatic rings in-plane across the junction but puts some side-chain atoms close to ring atoms of the previous monomer → a few overlaps < 0.9 Å are reported.

Twisting to 35° — a more realistic inter-ring torsion for a real conjugated polymer — makes the *count* worse here, not better: the 5-mer goes from **6 overlaps to 14**, because PM6's C10 arms rotate into each other. A 10-mer goes from 14 to 31. This is why the overlap gate (SKILL.md step 6) measures every remedy and reverts the ones that do not help, rather than assuming a twist relieves a clash. Both geometries are valid starting points and MD relaxation finds the real minimum either way; the overlap count is a construction diagnostic, not a ranking of physical realism.

**Tacticity on PM6 is conformer-level.** Because both junction atoms are sp2 aromatic, iso/syn/atac are not true stereoisomers for PM6 — they are different backbone conformations. The audit message explains this every run.

**Overlaps** are expected for sp2-sp2 junctions with bulky side chains (PM6's C10 arms). The script warns but writes the file; you relax in LAMMPS afterwards.

**Atactic with seed=42 lands clean.** Random rotations happen to miss clashes this time; try `--seed 7` or a different value to see other outcomes.

## How these were generated

Run from this `examples/` directory. Every build is deterministic at `--seed 42`,
so these commands reproduce the shipped files byte for byte.

```bash
B=../scripts/build_polymer.py

# Isotactic, head-to-tail, coplanar junctions
for N in 3 5 8; do
    python3 $B inputs/pm6.mol2 --head 106 --tail 1 \
        --n-monomers $N --n-chains 1 --regio ht --tacticity iso \
        --junction-dihedral 0 --inter-chain-spacing 12.0 --seed 42 \
        --output-prefix outputs/pm6_${N}mer_1ch_iso_ht/polymer \
        | tee outputs/pm6_${N}mer_1ch_iso_ht/build.log
done

# Same 5-mer at a 35° junction dihedral
python3 $B inputs/pm6.mol2 --head 106 --tail 1 \
    --n-monomers 5 --n-chains 1 --regio ht --tacticity iso \
    --junction-dihedral 35 --inter-chain-spacing 12.0 --seed 42 \
    --output-prefix outputs/pm6_5mer_1ch_iso_ht_dih35/polymer \
    | tee outputs/pm6_5mer_1ch_iso_ht_dih35/build.log

# Alternating TT-HH, and regiorandom
for R in alt random; do
    python3 $B inputs/pm6.mol2 --head 106 --tail 1 \
        --n-monomers 5 --n-chains 1 --regio $R --tacticity iso \
        --junction-dihedral 0 --inter-chain-spacing 12.0 --seed 42 \
        --output-prefix outputs/pm6_5mer_1ch_iso_$R/polymer \
        | tee outputs/pm6_5mer_1ch_iso_$R/build.log
done

# Syndiotactic, 1 chain
python3 $B inputs/pm6.mol2 --head 106 --tail 1 \
    --n-monomers 5 --n-chains 1 --regio ht --tacticity syn \
    --junction-dihedral 0 --inter-chain-spacing 12.0 --seed 42 \
    --output-prefix outputs/pm6_5mer_1ch_syn_ht/polymer \
    | tee outputs/pm6_5mer_1ch_syn_ht/build.log

# Syndiotactic, 3 chains at 35 Å spacing
python3 $B inputs/pm6.mol2 --head 106 --tail 1 \
    --n-monomers 5 --n-chains 3 --regio ht --tacticity syn \
    --junction-dihedral 0 --inter-chain-spacing 35 --seed 42 \
    --output-prefix outputs/pm6_5mer_3ch_syn_ht/polymer \
    | tee outputs/pm6_5mer_3ch_syn_ht/build.log

# Atactic, 2 chains at 35 Å spacing
python3 $B inputs/pm6.mol2 --head 106 --tail 1 \
    --n-monomers 4 --n-chains 2 --regio ht --tacticity atac \
    --junction-dihedral 0 --inter-chain-spacing 35 --seed 42 \
    --output-prefix outputs/pm6_4mer_2ch_atac_ht/polymer \
    | tee outputs/pm6_4mer_2ch_atac_ht/build.log
```

## Using downstream

```bash
bash ../opls-pipeline/scripts/09_run_pipeline.sh \
    outputs/pm6_3mer_1ch_iso_ht/polymer.mol2 work/pm6_3mer_ff \
    --resname-prefix pm6
# wait for SLURM
bash ../opls-pipeline/scripts/09b_finalize.sh \
    work/pm6_3mer_ff --R 2 --best-available
```

Partition, account and QOS are not passed on the command line — they come from
`molagent.json` (`runner.slurm`). A `--partition` argument is accepted and
ignored, with a note on stderr.
