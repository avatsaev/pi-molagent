# polymer-builder examples

Built on the PM6 monomer (158 atoms, 167 bonds). Head = atom 106 (dangling H at one polymerization site), tail = atom 1 (dangling H at the other). The script auto-resolves to the heavy parents (98 and 2).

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

| Directory                   | N   | Chains | Regio      | Junction tally | Tacticity | Dihedral | Overlaps |
| --------------------------- | --- | ------ | ---------- | -------------- | --------- | -------- | -------- |
| `pm6_3mer_1ch_iso_ht`       | 3   | 1      | ht         | HT=2           | iso       | 0°       | 3        |
| `pm6_5mer_1ch_iso_ht`       | 5   | 1      | ht         | HT=4           | iso       | 0°       | 6        |
| `pm6_8mer_1ch_iso_ht`       | 8   | 1      | ht         | HT=7           | iso       | 0°       | 11       |
| `pm6_5mer_1ch_iso_alt`      | 5   | 1      | **alt**    | **TT=2, HH=2** | iso       | 0°       | **0**    |
| `pm6_5mer_1ch_iso_random`   | 5   | 1      | **random** | HT=3, TT=1     | iso       | 0°       | 8        |
| `pm6_5mer_1ch_iso_ht_dih35` | 5   | 1      | ht         | HT=4           | iso       | 35°      | 14       |
| `pm6_5mer_1ch_syn_ht`       | 5   | 1      | ht         | HT=4           | syn       | 0°       | 2        |
| `pm6_5mer_3ch_syn_ht`       | 5   | 3      | ht         | HT=12          | syn       | 0°       | 6        |
| `pm6_4mer_2ch_atac_ht`      | 4   | 2      | ht         | HT=6           | atac      | 0°       | **0**    |

Every subdirectory contains `polymer.mol2`, `polymer.data`, `build.log` (the script's stdout with the audit + warnings).

## Interpretation

**Junction dihedral.** The script aligns each junction to a target dihedral (default 0° = coplanar rings). For PM6 the coplanar configuration brings aromatic rings in-plane across the junction but puts some side-chain atoms close to ring atoms of the previous monomer → a few overlaps < 0.9 Å are reported. At 35° (a more realistic inter-ring torsion for real conjugated polymers) the geometry has different clashes (side-chains rotate into each other). Either is a valid starting geometry — MD relaxation will pick the real minimum.

**Tacticity on PM6 is conformer-level.** Because both junction atoms are sp2 aromatic, iso/syn/atac are not true stereoisomers for PM6 — they are different backbone conformations. The audit message explains this every run.

**Overlaps** are expected for sp2-sp2 junctions with bulky side chains (PM6's C10 arms). The script warns but writes the file; you relax in LAMMPS afterwards.

**Atactic with seed=42 lands clean.** Random rotations happen to miss clashes this time; try `--seed 7` or a different value to see other outcomes.

## How these were generated

```bash
# Isotactic builds (coplanar, default)
for N in 3 5 8; do
    python3 ../scripts/build_polymer.py inputs/pm6.mol2 \
        --head 106 --tail 1 --n-monomers $N --n-chains 1 \
        --tacticity iso --output-prefix outputs/pm6_${N}mer_1ch_iso/polymer
done

# Iso at 35° junction dihedral — typical for real conjugated polymers
python3 ../scripts/build_polymer.py inputs/pm6.mol2 \
    --head 106 --tail 1 --n-monomers 5 --n-chains 1 \
    --tacticity iso --junction-dihedral 35 \
    --output-prefix outputs/pm6_5mer_1ch_iso_dih35/polymer

# Syndiotactic 1 chain
python3 ../scripts/build_polymer.py inputs/pm6.mol2 \
    --head 106 --tail 1 --n-monomers 5 --n-chains 1 \
    --tacticity syn --output-prefix outputs/pm6_5mer_1ch_syn/polymer

# Syn 3 chains with 35 Å spacing
python3 ../scripts/build_polymer.py inputs/pm6.mol2 \
    --head 106 --tail 1 --n-monomers 5 --n-chains 3 \
    --tacticity syn --inter-chain-spacing 35 \
    --output-prefix outputs/pm6_5mer_3ch_syn/polymer

# Atactic 2 chains
python3 ../scripts/build_polymer.py inputs/pm6.mol2 \
    --head 106 --tail 1 --n-monomers 4 --n-chains 2 \
    --tacticity atac --inter-chain-spacing 35 \
    --output-prefix outputs/pm6_4mer_2ch_atac/polymer
```

## Using downstream

```bash
bash opls-pipeline/scripts/09_run_pipeline.sh \
    outputs/pm6_3mer_1ch_iso/polymer.mol2 work/pm6_3mer_ff \
    --partition hp --resname-prefix pm6
# wait for SLURM
bash opls-pipeline/scripts/09b_finalize.sh \
    work/pm6_3mer_ff --R 2 --best-available
```
