# `opls-pipeline` — Universal OPLS-AA force-field pipeline

> Universal OPLS-AA force-field pipeline for any organic molecule (mol2
> input). **≤ 200 atoms → LigParGen whole; > 200 atoms → fragment +
> bridges + stitch.** Both paths use VMD on the original mol2 for topology,
> then apply compressed LigParGen coefficients. Output bit-identical
> across the two paths for bonded + LJ terms; charges are per-fragment
> CM1A-LBCC by default (use `07_charges_from_log.py` for DFT CM5). Every
> improper has the central atom at position 1 (`harmonic`/`class2`
> compatible).

**Layer**: 2 — Build & Parameterize. Highest-level skill in the
parameterization stack.

**Inputs**: a single `.mol2` (one molecule, any size).

**Outputs**: `final.lmp` + `final.mol2` (OPLS-AA bonded + non-bonded
parameters populated; charges per-fragment CM1A-LBCC, optionally
overwritten by DFT CM5).

**Dependencies**: VMD 1.9.4 + TopoTools, LigParGen 2.1 + BOSS 5.1
(apptainer), SLURM, Python 3 stdlib.

---

## Decision tree

```
                ┌────────── molecule.mol2 ──────────┐
                │                                   │
            atoms ≤ 200                      atoms > 200
                │                                   │
                ▼                                   ▼
        LigParGen whole                    fragment + bridges
                │                                   │
                ▼                                   ▼
      compressor → FF.txt           LigParGen per fragment
                │                                   │
                ▼                                   ▼
       VMD on ORIGINAL              VMD on ORIGINAL mol2
   + rename types after                            │
                │                                   ▼
                ▼                              stitch
        apply FF.txt                              │
                │                                   ▼
                ▼                       fix improper centers
          fix masses                              │
                │                                   ▼
                └──────────► final.lmp + final.mol2 ◄────
```

---

## Usage

```bash
# Phase A (login) — design + carve + submit LigParGen SLURM
bash opls-pipeline/scripts/09_run_pipeline.sh \
    molecule.mol2 workdir/ --partition hp --resname-prefix MOL

# Wait for SLURM: squeue -u $USER

# Phase B (login) — validate + compress + stitch + write final
bash opls-pipeline/scripts/09b_finalize.sh \
    workdir/ --R 2 --best-available
```

Output: `workdir/final.lmp` + `workdir/final.mol2`.

---

## Scripts reference

All in `scripts/`. Numbered roughly in order of invocation.

### User-facing drivers

| Script               | Role                                                      |
| -------------------- | --------------------------------------------------------- |
| `09_run_pipeline.sh` | Phase A: design + carve + submit LigParGen                |
| `09b_finalize.sh`    | Phase B: validate + compress + VMD + stitch + write final |

### Design & fragmentation

| Script                 | Role                                                                                         |
| ---------------------- | -------------------------------------------------------------------------------------------- |
| `08_auto_design.py`    | Chooses cuts + bridge fragments. Writes `design.json`                                        |
| `03_fragment_v2.py`    | Carves one fragment with cap-H placement                                                     |
| `04_preflight_cuts.py` | Graph-only validator (coverage + 2R+1 cap separation + size cap). **Must PASS before SLURM** |

### Topology perception

| Script                  | Role                                                                                     |
| ----------------------- | ---------------------------------------------------------------------------------------- |
| `10_vmd_convert.sh`     | VMD on original mol2 → LAMMPS data (fragmented path)                                     |
| `15_vmd_whole_typed.sh` | VMD on original mol2 + rename atom types to chem-env after `guessimpropers` (whole path) |

### Force-field application

| Script                       | Role                                                                                                                                                                                                                                                                                                   |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `06_index_merge.py`          | Compressor: reads LigParGen `.lmp`, collapses redundant types, writes `FF.txt` + named mol2 + reduced `.lmp`                                                                                                                                                                                           |
| `11_apply_ff.py`             | Fill VMD skeleton's coeff sections by chem-env name match against `FF.txt` (whole path). Writes cvff impropers with integer `d, n`                                                                                                                                                                     |
| `12_stitch_v2.py`            | Multi-fragment assembler (fragmented path). Reference skeleton for topology + box; coefficients from each fragment's reduced `.lmp` via trusted-zone logic. `--best-available` = deepest trusted wins; `--zero-fill-missing` = zero coeffs for instances no fragment covers (with `MISSES.txt` report) |
| `16_fix_masses.py`           | Replace VMD's isotope-rounded masses with LigParGen atomic weights (whole path)                                                                                                                                                                                                                        |
| `17_fix_improper_centers.py` | For every improper, verify the atom at position 1 is the one bonded to the other three (the true sp2 centre). If not, reorder. Required for `improper_style harmonic`/`class2`. Applied to both paths                                                                                                  |
| `18_export_FF_from_lmp.py`   | Parse a `final.lmp` and emit a name-keyed `FF.txt`. Lossless round-trip for both paths                                                                                                                                                                                                                 |
| `19_round_trip.sh`           | `final.mol2 + final.FF.txt → new final.lmp` via VMD + `11_apply_ff` + `17_fix_improper_centers` + `16_fix_masses`. ≤ 0.03 kcal/mol drift (text-float rounding)                                                                                                                                         |
| `21_expand_types.py`         | Expand a LAMMPS data file so every atom/bond/angle/dihedral/improper instance becomes its own type. Bridge between stitched fragmented file (merged types) and `22_compress_nharmonic.py`                                                                                                              |
| `22_compress_nharmonic.py`   | Sibling of `06_index_merge.py`: chem-env grouping + name assignment **without** dihedral Fourier→nharmonic conversion (stitched data is already nharmonic; a second conversion corrupts it). Gives the fragmented output the whole-path shape (~30 atom types for Y6 vs. 11 from bare stitch)          |

### Output formatting & validation

| Script                         | Role                                                                                             |
| ------------------------------ | ------------------------------------------------------------------------------------------------ |
| `13_write_named_mol2.py`       | mol2 with chem-env atom names + original bond orders                                             |
| `01_validate_topology.py`      | LigParGen output sanity check                                                                    |
| `07_charges_from_log.py`       | Import Gaussian Hirshfeld-CM5 charges via graph isomorphism (fixes per-fragment CM1A-LBCC issue) |
| `bench_whole_vs_fragmented.py` | Per-instance regression comparator                                                               |

---

## Fundamental constraints

1. **LigParGen input must be mol2**, never SMILES (unless no structure
   exists). SMILES triggers pybel which re-perceives bonds from geometry →
   spurious bonds in strained heterocycles.
2. **Fragment target 100–150 atoms, hard cap 200.** BOSS rejects > 200
   (see [`ligpargen-from-mol`](ligpargen-from-mol.md) for the failure
   mode).
3. **Cut only single or double bonds.** Triple / amide bonds break the
   capping logic.
4. **Preflight must PASS** before SLURM submission.
5. **Trusted zone `R = 2`** for alkyl cuts, `R = 3` for ring-adjacent
   cuts. 2R+1 cap separation enforced.
6. **Charges are per-fragment CM1A-LBCC** by default — each fragment's
   charges sum to integer, not the whole molecule. For production accuracy
   use DFT CM5 charges via the [`dft-charges`](dft-charges.md) skill or
   `07_charges_from_log.py` directly.
7. **Impropers: central atom at position 1** in the final `.lmp`.
   Enforced by `17_fix_improper_centers.py` on both paths. Required for
   `improper_style harmonic` and `class2`; harmless for `cvff`. Verified
   100 % on all four example molecules.

---

## Gotchas (from production)

- **VMD on compressor-mol2 picks wrong improper centres** for ~half of
  aromatic impropers. Both paths therefore run VMD on the **original**
  mol2 to avoid this.
- **VMD's `guessimpropers` sometimes picks position-4 for aromatic sp2**
  even on the original mol2 (observed on BO and SF-PDI2: 7 and 3
  impropers respectively). `17_fix_improper_centers.py` re-detects the
  true centre via mol2 bond topology and reorders.
- **VMD writes isotope-rounded masses** (C = 12.000, S = 32.06).
  `16_fix_masses.py` overwrites with LigParGen atomic weights (C =
  12.011, S = 32.067) so both paths match.
- **Stitch must inherit VMD skeleton's box**, not write a tight bounding
  box — otherwise PBC images contribute spurious vdW. Fixed.
- **Charges differ between whole and fragmented** due to CM1A-LBCC
  per-fragment integer-sum normalization. The only remaining discrepancy
  after all other fixes.

---

## Regression

`examples/tests/y6_whole_vs_fragmented/` proves bit-identity:

- All bonded (bond, angle, dihedral, improper) + LJ pair energies match
  to LAMMPS single-point precision.
- All 42 Y6 impropers have centre at position 1 in both paths.

---

## Charge upgrade path

LigParGen ships **CM1A-LBCC** charges. For OPLS-AA accuracy in conjugated
systems, replace with DFT-derived **CM5** charges:

1. Generate a Gaussian `M06-2X / 6-31G**` single-point with `pop=Hirshfeld
geom=connectivity` (or reuse a cached log).
2. Run [`dft-charges`](dft-charges.md) on the `final.mol2` + `final.lmp`.

`dft-charges` does Weisfeiler–Lehman atom-graph isomorphism to map cached
atom IDs to the pipeline output, atomic-stages the writes, and verifies
neutrality + mol2↔lmp consistency before promoting.

---

## Known limits

- **Charges (per-fragment normalization)** — see above; remedy is DFT CM5.
- **Very large or topologically complex molecules** — auto-design may
  produce a bridge > 200 atoms that preflight correctly rejects. Options:
  manually specify fewer or better-placed cuts, OR accept the
  fragmentation gap with `--zero-fill-missing` at stitch time.
- **LigParGen upstream atom-order check** — rejects certain bridge
  topologies with `ERROR in atom order!!!` /
  `Discontinuities in Bonded terms!!!`. When triggered on a junction
  bridge, fall back to `--zero-fill-missing` and patch the affected
  junction instances manually from a reference.

---

## Related skills

- [`structure-analyze`](structure-analyze.md) — Step 0; cut-site
  selection.
- [`ligpargen-from-mol`](ligpargen-from-mol.md) — invoked per fragment.
- [`dft-charges`](dft-charges.md) — DFT CM5 charge upgrade.
- [`polymer-builder`](polymer-builder.md) — feeds polymer geometry into
  this pipeline.

---

## Credits

- Parameterization workflow: Brédas group, University of Arizona.
- Compressor `06_index_merge.py`: student's original work.
- LigParGen 2.1 / BOSS 5.1: Jorgensen group, Yale —
  <https://zarbi.chem.yale.edu/ligpargen/>.
- VMD + TopoTools: Theoretical and Computational Biophysics Group,
  University of Illinois.
