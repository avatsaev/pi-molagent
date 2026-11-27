# opls-pipeline: rules the scripts rely on

| rule | reason |
|---|---|
| BOSS caps the LigParGen input near 200 atoms and dies silently above roughly 180 | a 184-atom bridge failed with no error message; the preflight hardcap stays at 175 mol2 atoms including caps |
| the input is a mol2 with bond orders | SMILES perception mis-assigns strained heterocycles |
| only single or double bonds outside rings are cut | an H cap cannot stand in for an aromatic, amide or triple bond or a ring bond: capping a ring bond opens the ring. `08_auto_design.py`, `08b_multibridge.py` and `04_preflight_cuts.py` decide ring membership from the topology, not from the bond labels, so a ring written in Kekulé form is protected like one written `ar` |
| caps of different fragments are at least 2R+1 bonds apart, and every atom, bond and angle is trusted in at least one fragment | preflight enforces both and prints `PREFLIGHT: PASS` before any job is submitted |
| VMD runs on the original mol2 | the compressor writes a mol2 with another atom and bond order, and `guessimpropers` then picks the wrong central atom for aromatic impropers; `final.mol2` carries the chem-env name in column 2 and the SYBYL type in column 6, so the round trip goes through `19_round_trip.sh` |
| every improper has its central atom at position 1 | `improper_style harmonic` and `class2` require it; post-processing by hand keeps the order `17_fix_improper_centers.py` → `18_apply_harmonic_impropers.py` → `23_dedupe_impropers.py`, because deduplicating first merges types the centre fix would still reorder |
| K = 136.4 tests the element symbol `O` only | Cl, F, Br and I never trigger it |
| the stitched box is the 70 Å VMD skeleton box | a tight box produces spurious periodic vdW contacts |
| charges are per-fragment CM1A-LBCC | each fragment sums to an integer, the assembled molecule need not; this is the only difference left between the whole and fragmented routes. DFT Hirshfeld-CM5 charges come from dft-charges-v2 |
| `--zero-fill-missing` gives a force field that runs but is physically wrong | missing instances get K = 0 (bond r0 = 1.5, angle theta0 = 120, nharmonic dihedral all zero, cvff improper 0/-1/2, atom mass 12.011 with zero pair coefficients), listed in `final.lmp.MISSES.txt`; patch them from a reference before any production run, and use the flag only after telling the user the output is unusable as it is |
| one molecule per run | a packed box or a multi-molecule data file is not an input |
| LigParGen/BOSS runs only through the scheduler | Phase A submits it, and the RDKit polymer-embedding fallback is a scheduled job too; the rest of Phase A and Phase B is stdlib Python plus one short text-mode VMD run inside `09b_finalize.sh` |

## Sibling skills

Found by path relative to `scripts/`; all three sit beside this skill.

| path | use |
|---|---|
| `../../structure-analyze/scripts` | imported in-process by `08_auto_design.py` (rings, ring systems) |
| `../../ligpargen-from-mol/scripts/parameterize.sh` | one LigParGen job per fragment; it reads `runner.mode` (`local` runs the job script with `bash`) and the `runner.slurm` keys |
| `../../polymer-builder/scripts/build_polymer.py` | the N-mer of a `_H=<int>_T=<int>.mol2` monomer |

`09_run_pipeline.sh` exits 1 when `MOLAGENT_PKG_ROOT` or `MOLAGENT_EFFECTIVE_CONFIG` is unset, and prints `NOTE: --partition is ignored` for a `--partition` flag. VMD is found by `$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh vmd` inside `10_vmd_convert.sh`, `15_vmd_whole_typed.sh` and `19_round_trip.sh` (an exported `$VMD` overrides it); the container runtime from `binaries.apptainer`, then again on the compute node with `command -v apptainer || command -v singularity`; BOSS and LigParGen by `$MOLAGENT_PKG_ROOT/lib/resolve_ligpargen.sh`.
