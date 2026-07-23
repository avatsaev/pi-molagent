---
name: opls-pipeline
description: Universal OPLS-AA force-field pipeline for any organic molecule (mol2 input). ≤ 200 atoms → try LigParGen whole first (automatic fallback to fragmentation if BOSS fails); > 200 atoms → fragment + bridges + stitch. Both paths use VMD on the original mol2 for topology, then apply compressed LigParGen coefficients. Output bit-identical across the two paths for bonded + LJ terms; charges are per-fragment CM1A-LBCC by default (use 07_charges_from_log.py for DFT CM5). Every improper has the central atom at position 1 (harmonic-compatible), and duplicate improper types are merged losslessly so both paths emit the same minimal set.
---

# opls-pipeline

Given a `.mol2` file, produce a LAMMPS data file with OPLS-AA bonded + non-bonded parameters populated. Every input is treated as a single molecule.

## Usage

```bash
# Phase A (login): design + carve + submit LigParGen SLURM
bash scripts/09_run_pipeline.sh molecule.mol2 workdir/ --partition hp --resname-prefix MOL

# Wait for SLURM. Then Phase B (login): validate + compress + stitch + write final
bash scripts/09b_finalize.sh workdir/ --R 2 --best-available
```

Output: `workdir/final.lmp` + `workdir/final.mol2`.

## Decision

```
atoms ≤ 200 → try LigParGen whole first → compressor → VMD on original + rename types → apply FF → fix masses → fix improper centers → dedupe improper types → final
               └─ if BOSS fails at run time (missing / truncated output) → automatic fallback to the fragmented path below
atoms >  200 → fragment + bridges → LigParGen per frag → compressors → VMD on original → stitch → fix improper centers → dedupe improper types → final
```

The whole attempt is validated automatically (output present, atom count == input, required sections present); `09_run_pipeline.sh` re-runs the designer with `--force-fragment` and resubmits fragments if it failed.

## Scripts (in `scripts/`)

| Script | Role |
|---|---|
| `09_run_pipeline.sh` | Phase A driver |
| `09b_finalize.sh` | Phase B driver |
| `08_auto_design.py` | fragment plan |
| `03_fragment_v2.py` | carve one fragment |
| `04_preflight_cuts.py` | pre-submit validator |
| `10_vmd_convert.sh` | VMD on original (fragmented path) |
| `15_vmd_whole_typed.sh` | VMD on original + rename types (whole path) |
| `06_index_merge.py` | LigParGen output compressor → FF.txt |
| `11_apply_ff.py` | apply FF.txt to VMD skeleton (whole path) |
| `12_stitch_v2.py` | stitch fragments (fragmented path) |
| `16_fix_masses.py` | VMD isotope masses → LigParGen atomic weights (whole path) |
| `17_fix_improper_centers.py` | put central atom at position 1 for every improper (required by `improper_style harmonic` / `class2`) |
| `23_dedupe_impropers.py` | merge improper types that share a coefficient + atom-type signature (lossless); run on both paths so whole and fragmented emit the same minimal improper set |
| `18_export_FF_from_lmp.py` | extract a name-keyed `FF.txt` from a `final.lmp`. Lossless for both whole and fragmented outputs (fragmented was repaired by 21 + 22 below). |
| `19_round_trip.sh` | regenerate a LAMMPS `.lmp` from `final.mol2 + final.FF.txt` via VMD + 11_apply_ff + 17_fix_improper_centers + 16_fix_masses. Works for both paths. |
| `21_expand_types.py` | expand a LAMMPS data file so every atom has a unique type (needed before re-running a compressor on a stitched file). |
| `22_compress_nharmonic.py` | sibling of `06_index_merge.py` that preserves **already-nharmonic** dihedral coefficients verbatim (no Fourier re-conversion). Used after stitch + expand to re-compress the fragmented output into whole-path-shape with unique name-per-coefficient. |
| `13_write_named_mol2.py` | named mol2 output |
| `01_validate_topology.py` | LigParGen output sanity check |
| `07_charges_from_log.py` | import DFT CM5 charges (fixes per-fragment issue) |
| `bench_whole_vs_fragmented.py` | regression comparator |

Low-level LigParGen call: `~/.claude/skills/ligpargen-from-mol/scripts/parameterize.sh` (apptainer + SLURM).
Structural audit: `~/.claude/skills/structure-analyze/scripts/describe_molecule.py`.

## Fundamental constraints

1. **mol2 input to LigParGen**, not SMILES (pybel mis-perceives strained heterocycles).
2. **Fragment target 100–150 atoms, hard cap 200.** BOSS rejects > 200.
3. **Cut only single / double bonds.** Triple / amide break capping.
4. **Preflight must PASS** before SLURM.
5. **Trusted zone R = 2** for alkyl, R = 3 ring-adjacent. 2R+1 cap separation enforced.
6. **Charges are per-fragment CM1A-LBCC.** For whole-molecule accuracy, use `07_charges_from_log.py` with a Gaussian DFT CM5 log.
7. **Every improper central atom is at position 1** in the final file (enforced by `17_fix_improper_centers.py`). Required for `improper_style harmonic` or `class2`. Verified on the bundled example molecules.

## Gotchas

- **VMD on compressor-mol2 picks wrong improper centers** for ~half of aromatic impropers. Both paths run VMD on the ORIGINAL mol2 to avoid this.
- **VMD's `guessimpropers` sometimes picks position-4 for aromatic sp2** even on the original mol2 (observed on some fused-ring aromatic acceptors). `17_fix_improper_centers.py` re-detects the true central atom via mol2 bond topology and reorders.
- **VMD writes isotope-rounded masses** (C=12.000, S=32.06). `16_fix_masses.py` overwrites with LigParGen atomic weights (C=12.011, S=32.067) so both paths match.
- **Stitch must inherit VMD skeleton's box**, not write a tight bounding box — otherwise PBC images contribute spurious vdW. Fixed.
- **Charges differ between whole and fragmented** due to CM1A-LBCC per-fragment integer-sum normalization. Only remaining discrepancy after all other fixes.

## Regression

The bundled regression test (under `examples/tests/`) runs a LAMMPS single-point that proves all bonded (bond, angle, dihedral, improper) + LJ energies are bit-identical between the whole and fragmented paths, with every improper center at position 1 in both.

## Dependencies

- Python 3 stdlib only (no numpy / rdkit / openbabel for orchestration)
- VMD 1.9.4 + TopoTools (`/home/u20/ssaiev/vmd/bin/vmd`)
- LigParGen 2.1 + BOSS 5.1 (apptainer image `/home/u20/ssaiev/boss_runtime.sif`)
- SLURM (UArizona Puma / Ocelote, `jlbredas` account)

See `README.md` for install steps and detailed architecture.
