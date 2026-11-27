# opls-pipeline: failures

| symptom | cause | action |
|---|---|---|
| `MOLAGENT_PKG_ROOT not set` or `MOLAGENT_EFFECTIVE_CONFIG not set` | not running inside pi | stop; the user runs `/molagent:init`, then `/molagent:doctor` |
| `ERROR: runner.slurm.default_partition not set in molagent.json.` | partition key empty | stop; ask the user for the partition, have them set the key, then `/molagent:doctor` |
| `ERROR: VMD not set and MOLAGENT_PKG_ROOT unavailable.` / `ERROR: VMD not found at <path>` | `binaries.vmd` unset or wrong | stop; ask the user for the VMD path and set `binaries.vmd`; as a standalone escape hatch only, export `VMD=<path>` |
| `ERROR: apptainer/singularity not found on node` in a job log | no container runtime on the compute node | stop; quote the line and ask the user which node type or `binaries.apptainer` path to use |
| `PREFLIGHT FAILED — see <workdir>/preflight.log` (exit 3) | an uncovered atom, bond or angle, cap separation below 2R+1, a fragment above the hardcap, or a cut inside a ring | read the `# ERRORS` block; report the violation and ask the user for better cut bonds. Only when the user accepts an incomplete force field: step 6 with `--zero-fill-missing` |
| `No legal cuts found and molecule > 200 atoms. Unfragmentable.` | every candidate bond is aromatic, amide, triple or inside a ring | stop; report that the molecule has no legal cut site; forcefield-opls's STANDIN route needs none |
| `UNCOVERED atom <id>` lines in `preflight.log` | a bridge fragment was rejected for size, leaving a gap | ask the user for cut bonds deeper in the side chains; keep the hardcaps as they are |
| `polymer-builder FAILED` for all 6 attempts, then `ERROR: SMILES/RDKit embedding fallback also failed.` (exit 4) | no overlap-free N-mer geometry could be built | report the path of `polymer_build.log`; ask the user for a pre-built oligomer mol2 and run step 3 with `--no-polymer-auto` |
| `overlap count: <n> atom pair(s) < 0.9 Å` on every attempt | monomer side chains interlock at the junction | as above |
| `<frag>: MISSING .lammps.lmp (LigParGen failed)` in `phaseB.log` | that fragment's job produced no LAMMPS output | read `.slurm/<frag>_<jobid>.log` and `.err`; fix the cause and resubmit that fragment before step 6, which skips it otherwise |
| `ERROR in atom order!!!` in a LigParGen job log | LigParGen rejects that bridge topology | report it; ask the user for a different cut, or with the user's consent run step 6 with `--zero-fill-missing` and report every entry of `final.lmp.MISSES.txt` |
| `ERROR [3b/4]: could not establish that the whole-molecule job finished` (exit 7) | the job left no `DONE` marker in `.slurm/whole_<jobid>.log`, so it is unknown whether it ran; usually the scheduler queried is not the one it was submitted to | nothing was deleted: `whole.*`, `design.json` and `jobs.manifest` are intact. Check `squeue -u $USER -n lpg_whole`. When the job did finish and `whole.lammps.lmp` is good, run `09b_finalize.sh $WORKDIR` directly; for the fragmented route, empty `$WORKDIR` and run again with `--force-fragment` |
| `whole attempt FAILED: MISSING` or `BAD(atoms=<n>,exp=<m>,sections=<b>)` | BOSS died silently or truncated the whole-molecule output | none: the driver already redesigned with `--force-fragment` and resubmitted; step 4 again |
| `STITCH FAIL` plus `ABORT: <N> unresolved misses. No output written.` | an instance has no trusted fragment | step 6 runs with `--best-available` already; when it still aborts, read `final.lmp.MISSES.txt` and ask the user for cuts that cover those atoms |
| `INCONSISTENCIES (by section)` non-zero in `stitch.log` | two trusted fragments disagree on a coefficient | not blocking; the deepest-trusted fragment wins. Report the counts |
| `TOTAL_MISSES=<n>` with n > 0 in `apply_ff.log` | a VMD-perceived type has no entry in `FF.txt` | report the printed `MISS <section>` type names; the missing coefficients are absent from `final.lmp`, so the file goes to nobody |
| `ERROR: target has no Masses block AND no parseable ...` in `fix_masses.log` | VMD omitted the Masses block (halogens or other elements it cannot infer) and the reference `_reduced.lmp` did not cover the names | report the listed type names; the force field has no masses and is unusable |
| `# Masses FAILURE (no ref, no element guess)` in `fix_masses.log` | the same, per type | as above |
| a printed mass equals exactly `12.000` | the mass fix did not apply | read `fix_masses.log`; report which types kept isotope masses |
| `WARN no name for atom_id <id>` in `vmd.log` | the compressor mol2 has fewer atoms than the original | stop and report; the type renaming is incomplete |
| `# WARN: <n> atoms had NO xyz match — kept original` in `fix_charges.log` | the LigParGen geometry and the VMD skeleton disagree at 2 decimals | report `n`; those atoms kept the input mol2 charges |
| `WARN: atom count mismatch — target=<n> ref=<m>` in `fix_charges.log` | whole-route output and LigParGen output differ in size | stop and report; the file goes to nobody |
| `no impropers — copied unchanged` in `dedupe_imp.log` | the molecule has no improper instances | expected for acyclic aliphatics |
| `final.lmp.MISSES.txt` exists after step 6 | instances were missed or zero-filled | report every listed instance as physically meaningless before the user runs anything |
| `TOTAL_INSTANCE_MISMATCHES` > 0 in step 9 | the regenerated file disagrees with `final.lmp` | report the mismatch list; `final.lmp` stays the deliverable |
