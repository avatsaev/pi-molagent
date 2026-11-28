# opls-pipeline: rules the scripts hold to

| rule | held by |
|---|---|
| a fragment's LigParGen input has at most 175 mol2 atoms, caps included; BOSS returns nothing above roughly 180 | `size_hardcap` in `design.json`, checked by `04_preflight_cuts.py` |
| a cut is a single or double bond outside every ring; an aromatic, amide or triple bond, and every bond whose two atoms stay connected without it (a bond of a ring of any size, whatever its label), stays inside one fragment | `08_auto_design.py`, `08b_multibridge.py`, `04_preflight_cuts.py` |
| caps of different fragments are at least 2R+1 bonds apart, and every atom, bond and angle is trusted in at least one fragment | `04_preflight_cuts.py`, which prints `PREFLIGHT: PASS` before any job is submitted |
| VMD runs on the original mol2; `final.mol2` carries the chem-env name in column 2 and the SYBYL type in column 6, so the round trip goes through `19_round_trip.sh` | `09b_finalize.sh`, `19_round_trip.sh` |
| every improper has its central atom at position 1, as `improper_style harmonic` and `class2` require; post-processing by hand keeps the order `17_fix_improper_centers.py` → `18_apply_harmonic_impropers.py` → `23_dedupe_impropers.py` | `09b_finalize.sh` |
| K = 136.4 applies when one of the four atoms has the element symbol `O`; Cl, F, Br and I keep 86.6 | `18_apply_harmonic_impropers.py` |
| the stitched box is the 70 Å VMD skeleton box | `09b_finalize.sh` |
| charges are per-fragment CM1A-LBCC: each fragment sums to an integer, the assembled molecule need not, and this is the only difference left between the whole and fragmented routes | `12_stitch_v2.py` |
| `--zero-fill-missing` gives a force field that runs but is physically wrong: missing instances get K = 0 (bond r0 = 1.5, angle theta0 = 120, nharmonic dihedral all zero, cvff improper 0/-1/2, atom mass 12.011 with zero pair coefficients), listed in `final.lmp.MISSES.txt`; patch them from a reference before any production run, and use the flag only after telling the user the output is unusable as it is | `12_stitch_v2.py` |
| LigParGen and BOSS run in the jobs Phase A submits as `runner.mode` says, and the RDKit polymer-embedding fallback is a scheduler job too; the rest of Phase A and Phase B is stdlib Python plus one short text-mode VMD run inside `09b_finalize.sh` | `09_run_pipeline.sh`, `09b_finalize.sh` |

## Sibling skills

Found by path relative to `scripts/`; all three sit beside this skill.

| path | use |
|---|---|
| `../../structure-analyze/scripts` | imported in-process by `08_auto_design.py` (ring systems, backbone bonds, side-chain arms) |
| `../../ligpargen-from-mol/scripts/parameterize.sh` | one LigParGen job per fragment; it reads `runner.mode` (`local` runs the job script with `bash`) and the `runner.slurm` keys |
| `../../polymer-builder/scripts/build_polymer.py` | the N-mer of a `_H=<int>_T=<int>.mol2` monomer |

VMD is found by `$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh vmd` inside `10_vmd_convert.sh`, `15_vmd_whole_typed.sh` and `19_round_trip.sh` (an exported `$VMD` overrides it); the container runtime from `binaries.apptainer`, then again on the compute node with `command -v apptainer || command -v singularity`; BOSS and LigParGen by `$MOLAGENT_PKG_ROOT/lib/resolve_ligpargen.sh`.
