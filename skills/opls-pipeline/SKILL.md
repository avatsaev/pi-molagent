---
name: opls-pipeline
description: INTERNAL — forcefield-opls runs its scripts. It carves a molecule into fragments, parameterizes each with LigParGen, and stitches one OPLS-AA LAMMPS data file (final.lmp) back together with compressed LigParGen coefficients. Use when forcefield-opls or a maintainer runs its phase-A driver, its phase-B finalizer or its fragment scripts. Not for an OPLS-AA force field, fragmenting and stitching a large molecule, or final.lmp as the user asks for them (use forcefield-opls).
---

# opls-pipeline

Turns one `.mol2` into `final.lmp`, `final.mol2`, `final.data` and `final.FF.txt`, by one LigParGen run (whole route) or by carved fragments stitched together (fragmented route).

## Inputs

| input | from | default |
|---|---|---|
| `<input>`: one molecule as a Tripos `.mol2` with a `@<TRIPOS>MOLECULE` count line and a `@<TRIPOS>BOND` section with bond orders | file | — |
| `<workdir>`: an empty working folder | user | — |
| a polymer: its monomer named `<base>_H=<head>_T=<tail>.mol2`, HEAD and TAIL from the user | file | — |
| `<n>`: repeat units of a polymer | user | 3 |
| package root and effective config | run | `$MOLAGENT_PKG_ROOT`, `$MOLAGENT_EFFECTIVE_CONFIG`, set by pi |
| scheduler and submission mode | config | `runner.slurm.account`, `runner.slurm.default_partition`, `runner.slurm.qos`, `runner.slurm.submitter`, `runner.mode` |
| VMD with TopoTools; the container runtime | config | `binaries.vmd`; `binaries.apptainer` |
| BOSS, LigParGen and their python | config | `ligpargen.container`, `ligpargen.boss_dir`, `ligpargen.src_dir`, `ligpargen.conda_python` |

## Steps

1. Check the environment: every path is listed, VMD resolves to a file, and `partition=` names a partition. The sibling skills this one calls are in `references/rules.md`.

   ```bash
   ls -1 "$MOLAGENT_EFFECTIVE_CONFIG" <input> $MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts/09_run_pipeline.sh $MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts/09b_finalize.sh $MOLAGENT_PKG_ROOT/skills/ligpargen-from-mol/scripts/parameterize.sh $MOLAGENT_PKG_ROOT/skills/structure-analyze/scripts/auto_detect.py && $MOLAGENT_PKG_ROOT/lib/resolve_binary.sh vmd && python3 -c 'import json,os;c=json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"]));r=c.get("runner") or {};s=r.get("slurm") or {};print("mode="+str(r.get("mode")),"partition="+str(s.get("default_partition")),"account="+str(s.get("account")),"submitter="+str(s.get("submitter")))'
   ```

2. Read the atom count, the bond count and whether the input is a polymer monomer:

   ```bash
   awk '/@<TRIPOS>MOLECULE/{getline; getline; print "N_INPUT="$1; exit}' <input>; awk '{sub(/\r$/,"")} /^@<TRIPOS>BOND/{f=1;next} /^@<TRIPOS>/{f=0} f&&NF>=4&&$1+0>0{n++} END{print "N_BONDS="n+0}' <input>; basename <input> | grep -qE '_H=[0-9]+_T=[0-9]+\.mol2$' && echo POLYMER=yes || echo POLYMER=no
   ```

   `N_INPUT` and `N_BONDS` are integers above 0. `POLYMER=no`: no polymer flag. `POLYMER=yes`: ask the user, and wait for the answer: "How many repeat units should the chain have (3 when you have no preference), or is this file already the finished oligomer?" A number is `<n>`: add `--n-monomers <n>`. The finished oligomer, or the monomer as it is: add `--no-polymer-auto`.
3. Phase A designs, carves and submits; add the flags of step 2 before `2>&1`. The sizes and radii it uses, and the options of the single scripts, are in `references/defaults.md`.

   ```bash
   set -o pipefail; mkdir -p <workdir> && cd <workdir> && bash $MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts/09_run_pipeline.sh <input> <workdir> --resname-prefix FRG 2>&1 | tee <workdir>/phaseA.log; echo "PHASE_A_EXIT=$?"
   ```

   `PHASE_A_EXIT=0`, and `phaseA.log` holds `[0a/4] sanitize:`, `    preflight PASS`, `[3/4] submitting LigParGen SLURM jobs` and `[4/4] submissions complete`. Before Phase A runs again, empty `<workdir>`: Phase A submits every `*.mol2` file in it.
4. Read the route and the jobs; the cuts of the design follow `references/rules.md`:

   ```bash
   cd <workdir> && grep -E '^(N_ATOMS|DECISION|CHOSEN_CUTS|  [A-Za-z0-9_]+: size=)' design.log; grep -E '^PREFLIGHT:' preflight.log; grep -E '^\s+whole attempt (OK|FAILED)' phaseA.log; cat jobs.manifest
   ```

   `PREFLIGHT: PASS`, one `DECISION:` line, and one `<fragment>\t<jobid>\tSUBMITTED` line per fragment of `design.json`. The whole route prints `    whole attempt OK (<N> atoms) — proceeding as whole molecule`; after `whole attempt FAILED: …` the driver has redesigned with `--force-fragment` and resubmitted: run this step again. The fragmented route prints neither line; so does the whole route with `runner.mode` dry-run, which prints `    dry-run — whole-molecule validation skipped, nothing touched` instead.
5. Check that every job id of `jobs.manifest` is a number and wait, at most 4 h, until none of the jobs is in the queue, then check each fragment's LigParGen output (`references/checks.md`):

   ```bash
   cd <workdir> && ids=$(awk -F'\t' '{print $2}' jobs.manifest | paste -sd, -) && awk -F'\t' '$2 !~ /^[0-9]+$/ {print "BAD_JOB_ID " $1; bad=1} END {if (NR == 0) print "NO_JOBS"; exit bad || NR == 0}' jobs.manifest && for i in $(seq 240); do squeue -h -j "$ids" 2>/dev/null | grep -q . || break; sleep 60; done && squeue -h -j "$ids" -o 'STILL_QUEUED %i %T' 2>/dev/null; for f in $(awk '{print $1}' jobs.manifest); do printf '%s ' "$f"; awk '/^[[:space:]]*[0-9]+[[:space:]]+atoms/{print "atoms="$1; found=1; exit} END{if(!found) print "NO_ATOM_LINE"}' "$f.lammps.lmp" 2>&1; done
   ```

   A fragment with `NO_ATOM_LINE` or no file: read `.slurm/<frag>_<jobid>.log` and `.err` (with `runner.mode` local, `.ligpargen_work/<frag>/<frag>.log`), and resolve it before step 6.
6. Phase B validates, compresses, runs VMD, stitches and finalizes. Add `--zero-fill-missing` only after the user agreed to it (`references/rules.md`).

   ```bash
   set -o pipefail; cd <workdir> && bash $MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts/09b_finalize.sh <workdir> --R 2 --best-available 2>&1 | tee <workdir>/phaseB.log; echo "PHASE_B_EXIT=$?"
   ```

   `PHASE_B_EXIT=0`, and `phaseB.log` ends with `  → final.lmp + final.mol2 + final.data ready` and lists `final.lmp`, `final.mol2`, `final.data`, `final.FF.txt`.
7. Check `final.lmp` as `references/checks.md` describes: atom count, the 11 sections, masses, improper centres, no `final.lmp.MISSES.txt`. A file that fails a check goes to nobody, and `final.lmp` changes only through the scripts.
8. Check the charges (`references/checks.md`):

   ```bash
   python3 $MOLAGENT_PKG_ROOT/lib/check_charges.py <workdir>/final.lmp
   ```

   `VERDICT=PASS`: tell the user the charges are CM1A-LBCC, and that dft-charges-v2 gives DFT charges for production.
9. Only when the user edited the geometry of `final.mol2`, or asks for a verification, rebuild the data file from it and compare:

   ```bash
   cd <workdir> && bash $MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts/19_round_trip.sh final.mol2 final.FF.txt roundtrip.lmp && python3 $MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts/bench_whole_vs_fragmented.py --whole final.lmp --fragmented roundtrip.lmp; echo "CHECK_EXIT=$?"
   ```

   Its two flags are file A and file B; it compares every bonded and LJ coefficient atom instance by instance.
10. DFT charges from an N-mer Gaussian log come from dft-charges-v2; reproducing an older run with `07_charges_from_log.py` is in `references/nmer-charges.md`.

## Results

| printed | next action |
|---|---|
| step 1: a path not listed | STOP; tell the user which file or sibling skill is missing |
| step 1: `resolve_binary.sh vmd` fails, `partition=None` or empty | STOP; the user sets `binaries.vmd` or `runner.slurm.default_partition` (with account and qos where the site needs them) and runs `/molagent:doctor`; ask the user for each value |
| `N_INPUT` empty or 0, or `N_BONDS=0` | ask the user for a valid Tripos mol2 with its `@<TRIPOS>BOND` section |
| `PHASE_A_EXIT=1` and `ERROR: this script reads its paths and scheduler settings from molagent.json` | STOP; the user runs `/molagent:init`, then `/molagent:doctor` |
| `SUBMIT FAILED: <frag> (parameterize.sh exit <code>)` and `PHASE_A_EXIT=<code>` | the lines above it are parameterize.sh's message: act on its row in ligpargen-from-mol's Results; cancel each job id already in `jobs.manifest` (`scancel <id>`) before step 3 runs again |
| `PHASE_A_EXIT=1` and `CARVE FAIL <frag>`, or `PHASE_A_EXIT=1` and nothing printed; `PHASE_A_EXIT=2` and `Usage:` or `ERROR: runner.slurm.default_partition not set in molagent.json.` | `references/failures.md` |
| `PHASE_A_EXIT=3` and `DESIGN FAILED — see <workdir>/design.log`, or `PREFLIGHT FAILED — see <workdir>/preflight.log` (`preflight.log` ends `PREFLIGHT: FAIL`), each also with `(fallback)` | `references/failures.md`; nothing is submitted past a failed design or preflight |
| `PHASE_A_EXIT=4` and `ERROR: SMILES/RDKit embedding fallback also failed.`; `PHASE_A_EXIT=7` and `ERROR [3b/4]: could not establish that the whole-molecule job finished.` | `references/failures.md` |
| `BAD_JOB_ID <frag>` (step 5) with `runner.mode` local | the jobs ran in step 3: the `atoms=` lines are the check |
| any other `BAD_JOB_ID <frag>`, or `NO_JOBS` (step 5) | STOP; that fragment, or with `NO_JOBS` every one, was not submitted: read its `<frag> → job` line or the end of `phaseA.log`, then `references/failures.md` |
| `STILL_QUEUED <jobid> <state>` (step 5) | the job is still queued or running after 4 h: tell the user, and run step 5 again when the user wants to wait longer |
| `PHASE_B_EXIT=1` and `STITCH FAIL — see <workdir>/stitch.log` | find `ABORT: <N> unresolved misses` in `stitch.log`; `references/failures.md` |
| `PHASE_B_EXIT=2` and `Usage:`, `No such dir:` or `No design.json in` | `<workdir>` is not a folder of step 3: correct the path |
| `PHASE_B_EXIT` above 0 with none of those lines | a script of Phase B stopped: read the newest `*.log` of `<workdir>`, then `references/failures.md` |
| any other error or warning line | `references/failures.md` |
| `VERDICT=PASS` (step 8) | report as step 8 says |
| `VERDICT=FAIL`, or `VERDICT=NEED` and `NEED:` (step 8) | `references/checks.md` |
| `TOTAL_INSTANCE_MISMATCHES=0`, `CHECK_EXIT=0` (step 9) | the files agree |
| `TOTAL_INSTANCE_MISMATCHES=<n>`, n above 0, or `COUNT_MISMATCH:`, `CHECK_EXIT=1` | report the mismatch list; `final.lmp` stays the deliverable |
| `CHECK_EXIT=1` and `ERROR: VMD produced no data. See <log>`, or `ERROR: VMD not set` | `19_round_trip.sh` stopped: read that log; VMD as in step 1 |
| `CHECK_EXIT=2` and `Usage:` or `usage:` | correct the command of step 9 |
| step 10: `CHARGES_EXIT=1` and `ERROR: …`, `CHARGES_EXIT=2` and `usage:` | `references/nmer-charges.md` |

## Options

| option | default | meaning |
|---|---|---|
| `--resname-prefix <name>` | `FRG` in step 3 | Phase A: its first character starts every fragment's residue name |
| `--n-monomers <n>` | 3 | Phase A: repeat units built from a `_H=<int>_T=<int>.mol2` monomer |
| `--no-polymer-auto` | off | Phase A: parameterize the file as it is |
| `--force-fragment` | off | Phase A: skip the whole attempt |
| `--partition` | — | ignored, with `NOTE: --partition is ignored`: the partition comes from molagent.json |
| `--R <n>` | 2 | Phase B: trusted-zone radius of the stitch |
| `--best-available` | on in step 6 | Phase B: each missed instance from the deepest-trusted fragment |
| `--zero-fill-missing` | off | Phase B: missing instances get K = 0 (`references/rules.md`); only after the user agrees |
| `--improper-style cvff` | harmonic | Phase B: keep LigParGen's cvff impropers |
| `--assembled` | off | Phase B: re-compress a `final.lmp` written by forcefield-opls's `standin.py` |
| `--net-charge <q>` | 0 | `check_charges.py`: the charge of an ion the user confirmed |

## Outputs

| file | content |
|---|---|
| `<workdir>/final.lmp` | the force field: LAMMPS `atom_style full` with Masses, Pair, Bond, Angle, Dihedral and Improper Coeffs |
| `<workdir>/final.mol2`, `final.data`, `final.FF.txt` | the chem-env-named mol2, the VMD skeleton, the extracted force field |
| `design.json`, `design.log`, `preflight.log`, `jobs.manifest` | the route and cut list, the preflight verdict, one `<fragment>\t<jobid>\tSUBMITTED` line per fragment |
| `<frag>.mol2`, `<frag>_info.json`, `<frag>.lammps.lmp`, `<frag>_comp/`, `.slurm/<frag>_<jobid>.log` and `.err` | carved fragments, LigParGen output, compressor output, LigParGen job logs |
| `<base>.sanitized.mol2`; for a polymer `<base>_<N>mer.mol2` | the sanitized input; the built N-mer |
| `final.lmp.MISSES.txt` | only when instances were missed or zero-filled |
| `sanitize.log`, `vmd.log`, `apply_ff.log`, `fix_masses.log`, `fix_charges.log`, `fix_imp.log`, `imp_harmonic.log`, `dedupe_imp.log`, `stitch.log`, `expand.log`, `named_mol2.log`, `export_ff.log` | one log per step |

## Limits

| cannot do | use instead |
|---|---|
| raw LigParGen output (`.lmp`, `.itp`, BOSS `.z`) of a molecule of 200 atoms or fewer | ligpargen-from-mol |
| replace the charges of a `final.lmp` and `final.mol2` pair | dft-charges-v2 |
| inspect rings, side chains or the backbone | structure-analyze |
| build a polymer chain | polymer-builder |
| a box of several molecules | this skill on one molecule, then solvent-pack or merge-data |
| a SMILES input | the molecule as a mol2 |
| a molecule with no legal cut site | forcefield-opls: its STANDIN route needs no cut, when its stand-ins of at most 175 atoms cover every term |
| a ring, of any size, whose fragment would pass 170 atoms: no design holds it, and no stand-in of forcefield-opls | none: a smaller representative molecule |
| a molecule one bridge radius cannot cover: Phase A designs at radius 8 only and stops with `DESIGN FAILED` or `PREFLIGHT FAILED` | forcefield-opls: its plan tries radii 8 to 3, a multi-bridge design when a radius-8 design is written, then stand-ins |
