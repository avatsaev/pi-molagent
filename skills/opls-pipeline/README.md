# opls-pipeline

Universal **OPLS-AA force-field pipeline** for any organic molecule. Takes a `.mol2` and produces a LAMMPS data file with all bonded and non-bonded parameters populated.

- Small molecules (≤ 200 atoms): the whole structure is parameterized by LigParGen in one pass. If BOSS fails on the whole molecule (it hard-caps around 200 atoms), the pipeline automatically falls back to fragmentation.
- Larger molecules (> 200 atoms): fragmented into pieces ≤ 200 atoms, parameterized independently with bridge fragments covering every cut, then stitched back into the full molecule.

Both paths go through VMD/TopoTools for topology perception and then apply the compressed LigParGen coefficients. The two paths produce **numerically identical** output for all bonded terms (bond, angle, dihedral, improper) and LJ pair parameters — validated with a bundled LAMMPS single-point energy regression test. Duplicate improper types are then merged losslessly (`23_dedupe_impropers.py`), so both paths also emit the same minimal set of improper types.

## Dependencies

Designed for the UArizona HPC (Puma / Ocelote). Orchestration runs on the login node (stdlib-only Python + shell); compute goes to SLURM.

| Component | Version | Where | Notes |
|---|---|---|---|
| Python 3 | ≥ 3.8 | login + compute | standard library only on login; no numpy / rdkit / openbabel / torch |
| VMD + TopoTools | 1.9.4 | `/home/u20/ssaiev/vmd/bin/vmd` | topology perception |
| LigParGen 2.1 + BOSS 5.1 | in apptainer | `/home/u20/ssaiev/boss_runtime.sif` | OPLS-AA parameter generation. Invoked through sibling `ligpargen-from-mol` skill |
| apptainer (or singularity) | system | `/usr/bin/apptainer` | runs boss_runtime |
| SLURM | system | `sbatch` | Account: `jlbredas` |

No `pip install` required — orchestration scripts only use the Python standard library.

### Sibling skills this one depends on

- `structure-analyze` — rings, sidechains, head/tail detection. Called by `08_auto_design.py`.
- `ligpargen-from-mol` — thin wrapper around LigParGen + BOSS inside apptainer; submits the SLURM job. Called by `09_run_pipeline.sh` per fragment.

## Install / deploy

1. Copy `opls-pipeline/` into `~/.claude/skills/` on the target account.
2. Verify sibling skills: `~/.claude/skills/structure-analyze/` and `~/.claude/skills/ligpargen-from-mol/` exist.
3. Verify VMD: `/home/u20/ssaiev/vmd/bin/vmd -dispdev text -e /dev/null 2>&1 | head -3` should print VMD banner.
4. Verify BOSS container: `apptainer exec /home/u20/ssaiev/boss_runtime.sif ligpargen --help 2>&1 | head -3` should print help.
5. Verify SLURM: `va` (your allocation), `job-limits jlbredas` (CPU/mem headroom).

No compilation. Scripts are invoked directly.

## Usage

For a molecule `molecule.mol2`:

```bash
# Phase A — auto-design → carve → submit LigParGen SLURM jobs
bash ~/.claude/skills/opls-pipeline/scripts/09_run_pipeline.sh \
    molecule.mol2 workdir/ --partition hp --resname-prefix MOL

# Wait for jobs: squeue -u $USER

# Phase B — validate, compress, VMD, stitch, write final.lmp + final.mol2
bash ~/.claude/skills/opls-pipeline/scripts/09b_finalize.sh \
    workdir/ --R 2 --best-available
```

Output:
- `workdir/final.lmp` — LAMMPS data file (masses, coefficients, atoms, bonds, angles, dihedrals, impropers)
- `workdir/final.mol2` — same geometry + chem-env atom names (for Materials Studio / VMD visualization)

Every input is treated as a single molecule.

## Pipeline architecture

```
                          ┌─────────────────────┐
 molecule.mol2 ─────────→ │  08_auto_design.py  │   decide whole vs fragment
                          └──────────┬──────────┘
                                     │
                ┌────────────────────┴────────────────────┐
                │ whole (≤ 200 atoms)    fragmented (> 200)│
                ▼                                         ▼
     ┌──────────────────────┐      ┌─────────────────────────────────┐
     │  LigParGen whole     │      │ 03_fragment_v2.py  × N fragments│
     └──────────┬───────────┘      │ 04_preflight_cuts.py  (validate)│
                │                  │ LigParGen  × N fragments        │
                ▼                  └─────────────────┬───────────────┘
     ┌──────────────────────┐                        │
     │  06_index_merge      │   06_index_merge per fragment
     │  (compressor → FF)   │                        │
     └──────────┬───────────┘                        │
                │                                    │
     ┌──────────────────────┐      ┌─────────────────────────────────┐
     │ 15_vmd_whole_typed   │      │ 10_vmd_convert.sh               │
     │ (VMD on ORIGINAL +   │      │ (VMD on ORIGINAL mol2)          │
     │  rename types after) │      └─────────────────┬───────────────┘
     └──────────┬───────────┘                        │
                │                                    │
     ┌──────────────────────┐      ┌─────────────────────────────────┐
     │ 11_apply_ff.py       │      │ 12_stitch_v2.py                 │
     │ (keys FF.txt by name)│      │ (keys coeffs by atom position)  │
     └──────────┬───────────┘      └─────────────────┬───────────────┘
                │                                    │
     ┌──────────────────────┐                        │
     │ 16_fix_masses.py     │   (stitch already pulls LigParGen masses)
     │ (→ LigParGen masses) │                        │
     └──────────┬───────────┘                        │
                │                                    │
                └────────────────┬───────────────────┘
                                 ▼
                 ┌───────────────────────────────┐
                 │ 17_fix_improper_centers.py    │
                 │ (central atom → position 1)   │
                 └───────────────┬───────────────┘
                                 │
                                 ▼
                       ┌──────────────────────┐
                       │ 13_write_named_mol2  │
                       └──────────────────────┘
                                 │
                                 ▼
                    final.lmp + final.mol2
```

**Why both paths run VMD on the *original* mol2:** the compressor re-emits a mol2 with different atom/bond ordering; VMD's `guessimpropers` running on that compressor-mol2 picks the wrong central atom for aromatic impropers. Running VMD on the original preserves the correct ordering (central atom at LAMMPS position 1, required by harmonic / class2 improper styles and good practice for cvff).

## Scripts reference

All in `scripts/`. Numbered roughly in order of invocation.

**User-facing drivers:**
- `09_run_pipeline.sh` — Phase A: design + carve + submit LigParGen.
- `09b_finalize.sh` — Phase B: validate + compress + VMD + stitch/apply + write final.

**Design & fragmentation:**
- `08_auto_design.py` — chooses cuts + bridge fragments. Writes `design.json`.
- `03_fragment_v2.py` — carves one fragment with cap H placement.
- `04_preflight_cuts.py` — graph-only validator (coverage + 2R+1 cap separation + size cap). Must PASS before SLURM.

**Topology perception:**
- `10_vmd_convert.sh` — VMD on original mol2 → LAMMPS data (fragmented path).
- `15_vmd_whole_typed.sh` — VMD on original mol2 + rename atom types to chem-env after `guessimpropers` (whole path).

**Force-field application:**
- `06_index_merge.py` — compressor; reads LigParGen `.lmp`, collapses redundant types, writes `FF.txt` + named mol2 + reduced `.lmp`.
- `11_apply_ff.py` — fill VMD skeleton's coeff sections by chem-env name match against `FF.txt` (whole path). Writes cvff impropers with integer `d, n`.
- `12_stitch_v2.py` — multi-fragment assembler (fragmented path). Reference skeleton for topology + box; coefficients from each fragment's reduced `.lmp` via trusted-zone logic. `--best-available` = deepest trusted wins; `--zero-fill-missing` = zero coeffs for instances no fragment covers (with a `MISSES.txt` report).
- `16_fix_masses.py` — replace VMD's isotope-rounded masses with LigParGen atomic weights (whole path).
- `17_fix_improper_centers.py` — for every improper, verify the atom at position 1 is the one bonded to the other three (the true sp2 center). If not, reorder. Required for `improper_style harmonic` / `class2`. Applied to both paths.
- `23_dedupe_impropers.py` — merge improper types that share a coefficient + atom-type signature (central-atom type + sorted neighbor types). Lossless (an improper type is only a coefficient container; instances keep their atoms and order), so energies are unchanged. Run on both paths so whole and fragmented emit the same minimal improper set.
- `18_export_FF_from_lmp.py` — parse a `final.lmp` and emit a name-keyed `FF.txt`. Lossless round-trip for both whole and fragmented outputs (fragmented path now re-compresses via `21 + 22` so its final.lmp has the same one-name-per-coefficient invariant as whole).
- `19_round_trip.sh` — `final.mol2 + final.FF.txt → new final.lmp` via VMD + `11_apply_ff` + `17_fix_improper_centers` + `16_fix_masses`. Produces a file matching the original to ≤ 0.03 kcal/mol (text-float rounding only).
- `21_expand_types.py` — expand a LAMMPS data file so every atom/bond/angle/dihedral/improper instance becomes its own type. Used as a bridge between the stitched fragmented file (merged types) and `22_compress_nharmonic.py` (which assumes one-atom-per-type input, the format LigParGen emits).
- `22_compress_nharmonic.py` — sibling of `06_index_merge.py`. Does chem-env grouping + name assignment **without** dihedral Fourier-to-nharmonic conversion (our stitched data is already nharmonic; a second conversion would corrupt it). Applied after stitch on fragmented outputs to give them the whole-path shape (recovering the whole-molecule atom-type granularity rather than the coarser bare-stitch typing).

**Output formatting:**
- `13_write_named_mol2.py` — mol2 with chem-env atom names + original bond orders (for Materials Studio / VMD).

**Validation & helpers:**
- `01_validate_topology.py` — LigParGen output sanity check.
- `07_charges_from_log.py` — import Gaussian Hirshfeld-CM5 charges via graph isomorphism. Fixes per-fragment CM1A-LBCC charge issue.
- `bench_whole_vs_fragmented.py` — per-instance regression comparator.

## Fundamental constraints

1. **LigParGen input must be mol2**, never SMILES (unless no structure exists). SMILES triggers pybel which re-perceives bonds from geometry → spurious bonds in strained heterocycles.
2. **Fragment size target 100–150 atoms, hard cap 200.** Larger → BOSS rejects. Smaller → thin trust zones.
3. **Cut only single or double bonds.** Triple / amide bonds break capping.
4. **Preflight must PASS** before SLURM submission.
5. **Trusted zone `R = 2`** for alkyl cuts, `R = 3` for ring-adjacent cuts.
6. **Charges are per-fragment CM1A-LBCC** — each fragment's charges sum to integer, not the whole. For production accuracy use DFT CM5 charges via `07_charges_from_log.py`.
7. **Impropers: central atom at position 1** in the final `.lmp`. Enforced by `17_fix_improper_centers.py` on both paths. Required for `improper_style harmonic` and `class2`; harmless for `cvff`. Verified on the bundled example molecules.

## Examples

See `examples/`:
- `inputs/` — several experimentally-characterized organic semiconductor mol2 files (non-fullerene acceptors) used as examples.
- `outputs/<molecule>/final.lmp` + `final.mol2` — pipeline output for each.
- `tests/` — regression test proving bit-identity of the two paths (LAMMPS single-point logs inside).

See `examples/README.md` for interpretation.

## Known limits

- **Charges (per-fragment normalization)** — CM1A-LBCC sums to integer per fragment, not globally. Solution: DFT CM5 log + `07_charges_from_log.py`.
- **Very large or topologically complex molecules** — auto-design may produce a bridge > 200 atoms that preflight correctly rejects. Options: manually specify fewer or better-placed cuts, or accept the fragmentation gap (with `--zero-fill-missing` at stitch time).
- **LigParGen upstream atom-order check** — rejects certain bridge topologies with `ERROR in atom order!!!` / `Discontinuities in Bonded terms!!!`. When triggered on a junction bridge, fall back to `--zero-fill-missing` and patch the affected junction instances manually from a reference.

## Credits

- Parameterization workflow developed in the Brédas group (University of Arizona).
- Compressor `06_index_merge.py` — student's original work.
- LigParGen 2.1 / BOSS 5.1 — Jorgensen group, Yale. See https://zarbi.chem.yale.edu/ligpargen/
- VMD + TopoTools — Theoretical and Computational Biophysics Group, University of Illinois.
