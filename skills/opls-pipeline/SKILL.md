---
name: opls-pipeline
description: Build a LAMMPS data file with OPLS-AA bonded + non-bonded parameters for any organic molecule from a mol2. Molecules up to ~200 atoms are parameterized whole by LigParGen (with automatic fallback to fragmentation if BOSS fails); larger molecules are fragmented, parameterized per fragment with bridge coverage, and stitched back together. Both paths give numerically identical bonded and LJ parameters, proven by a bundled LAMMPS single-point regression.
---

# opls-pipeline

Given a `.mol2`, produce `final.lmp` (LAMMPS data with all coefficients) +
`final.mol2`. Every input is treated as a single molecule. For a molecule that
fits in one LigParGen run (≤ ~200 atoms) prefer the sibling skill
`ligpargen-from-mol`; use this skill for large molecules, polymers, and anything
needing fragmentation.

## Dependencies  (resolved from molagent.json — this skill hardcodes nothing)

| need              | molagent.json key(s)                                            | resolved via                     |
|-------------------|------------------------------------------------------------------|----------------------------------|
| scheduler         | `runner.mode`, `runner.slurm.*`                                  | read in the drivers              |
| VMD + TopoTools   | `binaries.vmd`                                                   | `lib/resolve_binary.sh vmd`      |
| container runtime | `binaries.apptainer`                                             | resolved at runtime on the node  |
| BOSS + LigParGen  | `ligpargen.container` / `boss_dir` / `src_dir` / `conda_python`   | `lib/resolve_ligpargen.sh`       |

Sibling skills: `structure-analyze` (topology, called first) and
`ligpargen-from-mol` (the per-fragment LigParGen/BOSS call). If a config key is
missing, the resolver states exactly what to set and to run `/molagent:doctor`.
An explicit `$VMD` still overrides, so the VMD wrappers also work standalone.

## Usage

```bash
# Phase A — design + carve + submit LigParGen jobs
bash scripts/09_run_pipeline.sh molecule.mol2 workdir/ [--resname-prefix MOL]

# wait for jobs, then Phase B — validate + compress + stitch + write final
bash scripts/09b_finalize.sh workdir/ --R 2 --best-available
```
Scheduler settings come from `molagent.json`; there is no `--partition` flag.
Output: `workdir/final.lmp` + `workdir/final.mol2`.

## Decision

```
atoms ≤ 200 → LigParGen whole → compressor → VMD on ORIGINAL + rename types →
              apply FF → fix masses → fix improper centers → dedupe → final
              └─ if BOSS fails (missing/truncated output) → auto-fallback to ↓
atoms > 200 → fragment + bridges → LigParGen per fragment → compressors →
              VMD on ORIGINAL → stitch → fix improper centers → dedupe → final
```
The whole attempt is validated automatically (output present, atom count matches,
required sections present); on failure `09_run_pipeline.sh` re-runs the designer
with `--force-fragment` and resubmits fragments.

## Architecture

```
 molecule.mol2 ──→ 08_auto_design.py   (whole vs fragment)
                          │
        ┌─────────────────┴──────────────────┐
     whole (≤200)                     fragmented (>200)
        │                                    │
  LigParGen whole                  03_fragment_v2.py × N
        │                          04_preflight_cuts.py (must PASS)
  06_index_merge (→ FF.txt)        LigParGen × N → 06_index_merge each
        │                                    │
  15_vmd_whole_typed.sh            10_vmd_convert.sh
  (VMD on ORIGINAL + rename)       (VMD on ORIGINAL)
        │                                    │
  11_apply_ff.py                   12_stitch_v2.py  (trusted-zone selection)
  16_fix_masses.py                           │
        └──────────────┬─────────────────────┘
                       ▼
        17_fix_improper_centers.py → 23_dedupe_impropers.py
                       ▼
             13_write_named_mol2.py → final.lmp + final.mol2
```

**Why both paths run VMD on the ORIGINAL mol2:** the compressor re-emits a mol2
with different atom/bond ordering, and VMD's `guessimpropers` then picks the
wrong central atom for aromatic impropers. Running on the original preserves the
ordering required by `improper_style harmonic` / `class2`.

## Scripts

| script | role |
|---|---|
| `09_run_pipeline.sh` | Phase A driver: design → carve → submit |
| `09b_finalize.sh` | Phase B driver: validate → compress → VMD → stitch/apply → final |
| `08_auto_design.py` | choose cuts + bridge fragments → `design.json` |
| `03_fragment_v2.py` / `04_preflight_cuts.py` | carve one fragment / pre-submit validator (must PASS) |
| `10_vmd_convert.sh` / `15_vmd_whole_typed.sh` | VMD on the original mol2 (fragmented / whole path) |
| `06_index_merge.py` | compressor: LigParGen `.lmp` → `FF.txt` (converts OPLS-Fourier → nharmonic) |
| `22_compress_nharmonic.py` | sibling compressor preserving ALREADY-nharmonic dihedrals verbatim (used after stitch; a second conversion would corrupt them) |
| `21_expand_types.py` | expand merged types to one-per-instance, bridging stitch output into `22` |
| `11_apply_ff.py` / `12_stitch_v2.py` | apply FF by name (whole) / assemble fragments by trusted zone (fragmented) |
| `16_fix_masses.py` | VMD isotope masses → LigParGen atomic weights |
| `17_fix_improper_centers.py` | put the true central atom at position 1 (required by harmonic/class2) |
| `23_dedupe_impropers.py` | losslessly merge duplicate improper types (run after 17) |
| `13_write_named_mol2.py` | named mol2 output |
| `18_export_FF_from_lmp.py` / `19_round_trip.sh` | extract `FF.txt` from a final.lmp / regenerate a `.lmp` from mol2 + FF |
| `07_charges_from_log.py` | import Gaussian Hirshfeld-CM5 charges (fixes per-fragment charges) |
| `01_validate_topology.py` / `bench_whole_vs_fragmented.py` | LigParGen output check / regression comparator |

## Fundamental constraints

1. **mol2 input to LigParGen**, never SMILES (pybel mis-perceives strained heterocycles).
2. **Fragment target 100–150 atoms, hard cap 200** — BOSS rejects larger.
3. **Cut only single / double bonds** — triple / amide break capping.
4. **Preflight must PASS** before submission.
5. **Trusted zone R = 2** (alkyl), **R = 3** (ring-adjacent); 2R+1 cap separation enforced.
6. **Charges are per-fragment CM1A-LBCC** (each fragment sums to an integer, not the
   whole molecule). For production accuracy use DFT CM5 via `07_charges_from_log.py`.
7. **Every improper has its central atom at position 1** (enforced by `17`).

## Gotchas

- VMD on the compressor mol2 picks wrong improper centers → both paths use the original.
- `guessimpropers` can still pick position 4 on some fused aromatics → `17` re-detects and reorders.
- VMD writes isotope-rounded masses (C=12.000) → `16` restores LigParGen weights (C=12.011).
- Stitch inherits the VMD skeleton's box, not a tight bounding box (else spurious PBC vdW).
- Whole vs fragmented charges differ by per-fragment CM1A-LBCC normalization — the
  only remaining discrepancy between the two paths.
- `--zero-fill-missing` writes physically meaningless K=0 coefficients; it always
  emits `<output>.MISSES.txt` listing exactly which instances were faked. Patch
  them from a reference before production use.

## Regression — the acceptance gate

`examples/tests/` holds frozen whole-vs-fragmented outputs for y6 and pm6. Any
change to this skill must keep them identical:

```bash
python3 scripts/bench_whole_vs_fragmented.py \
    --whole      examples/tests/y6_whole_vs_fragmented/whole/final.lmp \
    --fragmented examples/tests/y6_whole_vs_fragmented/fragmented/final.lmp
# require: TOTAL_INSTANCE_MISMATCHES=0
```

## Known limits

- Auto-design may produce a bridge > 200 atoms that preflight correctly rejects →
  specify better cuts, or accept the gap with `--zero-fill-missing` (then patch the misses).
- LigParGen rejects some bridge topologies (`ERROR in atom order!!!`) → fall back to
  `--zero-fill-missing` and patch the affected junctions from a reference.

## Credits

- Workflow developed in the Brédas group (University of Arizona).
- `06_index_merge.py` compressor — student's original work.
- LigParGen 2.1 / BOSS 5.1 — Jorgensen group, Yale (https://zarbi.chem.yale.edu/ligpargen/).
- VMD + TopoTools — Theoretical and Computational Biophysics Group, UIUC.
