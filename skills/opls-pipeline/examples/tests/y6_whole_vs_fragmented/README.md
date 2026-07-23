# Regression test — Y6 whole vs Y6 fragmented

**Purpose:** prove the two code paths (whole-molecule and fragmented+stitch) produce numerically identical force fields when given the same input geometry.

Y6 has 187 atoms — small enough to go through the whole path without fragmentation. By force-fragmenting it (a one-time exception: temporarily lower `FRAG_HARDCAP` from 200 to 160 in `08_auto_design.py`), the same molecule is parameterized by two completely different code paths. If they match, the pipeline is sound.

## Contents

| File / dir              | What it is                                                                                                        |
| ----------------------- | ----------------------------------------------------------------------------------------------------------------- |
| `whole/final.lmp`       | LAMMPS data from the whole-molecule path                                                                          |
| `whole/final.mol2`      | matching named mol2                                                                                               |
| `fragmented/final.lmp`  | LAMMPS data from the fragmented path (5 fragments: 3 keeps + 2 bridges, cuts in the middle of the C10 alkyl arms) |
| `fragmented/final.mol2` | matching named mol2                                                                                               |
| `sp.in`                 | LAMMPS input script for single-point energy (identical for both)                                                  |
| `sp_whole.log`          | LAMMPS log from the whole `final.lmp`                                                                             |
| `sp_frag.log`           | LAMMPS log from the fragmented `final.lmp`                                                                        |

## How the fragmentation was forced

Y6 auto-designs as `whole` because 187 ≤ 200. To regression-test the fragmented path on the same molecule, the hardcap was temporarily lowered:

```bash
cp scripts/08_auto_design.py /tmp/
sed -i 's/FRAG_HARDCAP = 200/FRAG_HARDCAP = 160/' /tmp/08_auto_design.py
python3 /tmp/08_auto_design.py y6.mol2 run/y6_frag/design.json
# → 5 fragments: fragK1 (157 atoms), fragK2/K3 (17 each), fragJ1/J2 (45 atoms, bridges)
```

Then carve, submit LigParGen, finalize — exactly like any other molecule.

## Single-point comparison

LAMMPS styles (identical for both runs, see `sp.in`):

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
| E_bond             | 31.83183864  | 31.83183864  | **0** |
| E_angle            | 330.56737473 | 330.56737473 | **0** |
| E_dihed            | 21.60230824  | 21.60230824  | **0** |
| E_improper         | 0.12707661   | 0.12707661   | **0** |
| E_vdwl             | 36.78567940  | 36.78567940  | **0** |
| E_mol (bonded sum) | 384.12859822 | 384.12859822 | **0** |
| E_coul             | 8.82115      | 15.10855     | 6.29  |
| E_pair             | 45.60683     | 51.89423     | 6.29  |
| **PotEng**         | 429.73543    | 436.02283    | 6.29  |

**All bonded energies match to every digit LAMMPS prints. E_vdwl is bit-identical.**

## What accounts for the 6.29 kcal/mol E_coul difference

CM1A-LBCC charges sum to integer **per fragment**, not globally across the whole molecule. Example:

- Whole-path Σq = 0.000 (enforced integer on the whole molecule)
- Fragmented-path Σq = +0.026 (each fragment sums to integer, but those integers don't add to the whole's integer)

This is a known LigParGen behavior, documented in `SKILL.md` and fixed by importing DFT CM5 charges via `scripts/07_charges_from_log.py` (needs a Gaussian Hirshfeld-CM5 log).

## Improper central-atom placement

The pipeline uses `17_fix_improper_centers.py` to enforce central-atom-at-position-1 in every improper. This is **required** for `improper_style harmonic` and `class2` (where position 1 IS definitively the central atom). It is harmless for `cvff`.

All 42 Y6 impropers in both paths have center at position 1 (verified). Across the other three example molecules (see `../../README.md`): BO 40/40, IEICO-4F 68/68, SF-PDI2 76/76 — the fix-pass reorders a handful (0, 7, 0, 3 respectively) of VMD-emitted impropers that land at position 4.

## Reproducing

```bash
# From the skill root:
SKILL=$HOME//opls-pipeline

# Whole
bash $SKILL/scripts/09_run_pipeline.sh $SKILL/examples/inputs/y6.mol2 work/y6 --partition hp --resname-prefix y6
# Wait for SLURM. Then:
bash $SKILL/scripts/09b_finalize.sh work/y6 --R 2 --best-available

# Fragmented (force)
cp $SKILL/scripts/08_auto_design.py /tmp/ && \
  sed -i 's|FRAG_HARDCAP = 200|FRAG_HARDCAP = 160|' /tmp/08_auto_design.py && \
  sed -i "s|HERE = Path(__file__).parent.resolve()|HERE = Path('$SKILL/scripts').resolve()|" /tmp/08_auto_design.py
# Use the modified 08_auto_design + manual carve/submit (see session transcript for the one-time exception pattern).

# Single-point (both final.lmp)
lmp_mpi -in sp.in -var datafile work/y6/final.lmp      -log sp_whole.log
lmp_mpi -in sp.in -var datafile work/y6_frag/final.lmp -log sp_frag.log
```

## Conclusion

- All bonded force-field terms (bond, angle, dihedral, improper) and LJ pair parameters are **numerically identical** between the two paths to 8 decimal places.
- Coulomb energy differs by 6.29 kcal/mol purely from per-fragment CM1A-LBCC charge normalization (documented limit, fixable with DFT charges).
- No other differences.

The fragmentation + stitching logic does not corrupt the force field.
