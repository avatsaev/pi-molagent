# Regression test — PM6 whole vs PM6 fragmented

Same test pattern as `y6_whole_vs_fragmented/`, applied to PM6 treated as a plain molecule (no polymer logic — the pipeline does not care that PM6 is a repeat unit).

PM6 is 158 atoms — below the 200-atom cap, so the standard pipeline goes whole. To regression-test the fragmented path, `FRAG_HARDCAP` was temporarily lowered to 120 for one run, producing 4 fragments (3 keeps + 1 bridge).

## Contents

| File / dir              | What it is                                                                                     |
| ----------------------- | ---------------------------------------------------------------------------------------------- |
| `whole/final.lmp`       | LAMMPS data from the whole path (158 atoms, 3 ring systems + 4 arms)                           |
| `whole/final.mol2`      | matching named mol2                                                                            |
| `fragmented/final.lmp`  | LAMMPS data from the fragmented path (4 fragments: fragK1=9, fragK2=66, fragK3=87, fragJ1=110) |
| `fragmented/final.mol2` | matching named mol2                                                                            |
| `sp.in`                 | LAMMPS input script (identical for both runs)                                                  |
| `sp_whole.log`          | LAMMPS log from `whole/final.lmp`                                                              |
| `sp_frag.log`           | LAMMPS log from `fragmented/final.lmp`                                                         |

## Force-fragmentation setup

```bash
cp scripts/08_auto_design.py /tmp/
sed -i 's/FRAG_HARDCAP = 200/FRAG_HARDCAP = 120/' /tmp/08_auto_design.py
python3 /tmp/08_auto_design.py pm6.mol2 run/pm6_frag/design.json
# → fragK1 (9), fragK2 (66), fragK3 (87), fragJ1 (110) — cuts at bond 8-5 and 18-14
```

Then carve, submit LigParGen, finalize — identical to any other molecule.

## Single-point comparison

LAMMPS styles (identical for both, see `sp.in`):

```
pair_style      lj/cut/coul/cut 14.0
pair_modify     mix geometric
special_bonds   lj/coul 0.0 0.0 0.5
bond_style      harmonic
angle_style     harmonic
dihedral_style  nharmonic
improper_style  cvff
```

Result (kcal/mol):

| Term               | Whole        | Fragmented   | Δ     |
| ------------------ | ------------ | ------------ | ----- |
| E_bond             | 42.77849028  | 42.77849028  | **0** |
| E_angle            | 133.78464190 | 133.78464190 | **0** |
| E_dihed            | 55.39884411  | 55.39884411  | **0** |
| E_improper         | 0.19313640   | 0.19313640   | **0** |
| E_vdwl             | -1.99240795  | -1.99240795  | **0** |
| E_mol (bonded sum) | 232.15511269 | 232.15511269 | **0** |
| E_coul             | 3.52559      | 9.99553      | 6.47  |
| E_pair             | 1.53318      | 8.00312      | 6.47  |
| **PotEng**         | 233.68829    | 240.15823    | 6.47  |

All bonded energies match to every digit LAMMPS prints. E_vdwl is bit-identical. Only Coulomb differs, from CM1A-LBCC's per-fragment normalization. Fixable by importing DFT CM5 charges via `scripts/07_charges_from_log.py`.

## Impropers

Both paths: **36/36** impropers with central atom at position 1 (verified). Harmonic-style ready.

## Reproducing

```bash
SKILL=$HOME/opls-pipeline
# Whole path (auto-selected since PM6 < 200 atoms)
bash $SKILL/scripts/09_run_pipeline.sh $SKILL/examples/inputs/pm6.mol2 work/pm6 --partition hp --resname-prefix pm6
bash $SKILL/scripts/09b_finalize.sh work/pm6 --R 2 --best-available

# Fragmented path (force with lower hardcap — see "Force-fragmentation setup" above)
# Then manual carve/submit, same as regression pattern above.

# Single-point on both final.lmp
lmp_mpi -in sp.in -var datafile work/pm6/final.lmp      -log sp_whole.log
lmp_mpi -in sp.in -var datafile work/pm6_frag/final.lmp -log sp_frag.log
```

## Note on PM6

PM6 is chemically a polymer repeat unit. **This skill does not use that information** — PM6's `.mol2` file is treated exactly the same way as Y6 or IEICO-4F (a single, closed organic molecule with H-capped termini). The pipeline produces OPLS parameters for the repeat unit as-drawn. If you need parameters for an extended polymer chain (where terminal and middle monomers have different chemistry), build an n-mer mol2 externally and feed it in as a new single-molecule input.
