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

The sibling skills structure-analyze, ligpargen-from-mol and polymer-builder sit beside this one (`references/rules.md`).

## Steps

1. Check the environment: every path is listed, VMD resolves to a file, and `partition=` names a partition.

   ```bash
   ls -1 "$MOLAGENT_EFFECTIVE_CONFIG" <input> $MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts/09_run_pipeline.sh $MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts/09b_finalize.sh $MOLAGENT_PKG_ROOT/skills/ligpargen-from-mol/scripts/parameterize.sh $MOLAGENT_PKG_ROOT/skills/structure-analyze/scripts/auto_detect.py && $MOLAGENT_PKG_ROOT/lib/resolve_binary.sh vmd && python3 -c 'import json,os;c=json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"]));r=c.get("runner") or {};s=r.get("slurm") or {};print("mode="+str(r.get("mode")),"partition="+str(s.get("default_partition")),"account="+str(s.get("account")),"submitter="+str(s.get("submitter")))'
   ```

2. Read the atom count and whether the input is a polymer monomer:

   ```bash
   awk '/@<TRIPOS>MOLECULE/{getline; getline; print "N_INPUT="$1; exit}' <input>; basename <input> | grep -qE '_H=[0-9]+_T=[0-9]+\.mol2$' && echo POLYMER=yes || echo POLYMER=no
   ```

   `N_INPUT` is an integer above 0. `POLYMER=no`: no polymer flag. `POLYMER=yes`: `--n-monomers <n>`, or `--no-polymer-auto` when the file already is the finished oligomer or the user wants the monomer as it is.
3. Phase A designs, carves and submits; add the flags of step 2 before `2>&1`:

   ```bash
   mkdir -p <workdir> && cd <workdir> && bash $MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts/09_run_pipeline.sh <input> <workdir> --resname-prefix FRG 2>&1 | tee <workdir>/phaseA.log
   ```

   `phaseA.log` holds `[0a/4] sanitize:`, `    preflight PASS`, `[3/4] submitting LigParGen SLURM jobs` and `[4/4] submissions complete`. Run Phase A again only in an emptied `<workdir>`: stale `*.mol2` files would be submitted again.
4. Read the route and the jobs:

   ```bash
   cd <workdir> && grep -E '^(N_ATOMS|DECISION|CHOSEN_CUTS|  [A-Za-z0-9_]+: size=)' design.log; grep -E '^PREFLIGHT:' preflight.log; grep -E '^\s+whole attempt (OK|FAILED)' phaseA.log; cat jobs.manifest
   ```

   `PREFLIGHT: PASS`, one `DECISION:` line, and one `<fragment>\t<jobid>\tSUBMITTED` line per fragment of `design.json`. The whole route prints `    whole attempt OK (<N> atoms) — proceeding as whole molecule`; after `whole attempt FAILED: …` the driver has redesigned with `--force-fragment` and resubmitted: run this step again. Neither line: the wait cap was hit; wait for the job yourself in step 5.
5. Wait until no job of `jobs.manifest` is in the queue, then check each fragment's LigParGen output (`references/checks.md`):

   ```bash
   cd <workdir> && squeue -j $(awk '{print $2}' jobs.manifest | paste -sd, -); for f in $(awk '{print $1}' jobs.manifest); do printf '%s ' "$f"; awk '/^[[:space:]]*[0-9]+[[:space:]]+atoms/{print "atoms="$1; found=1; exit} END{if(!found) print "NO_ATOM_LINE"}' "$f.lammps.lmp" 2>&1; done
   ```

   A fragment with `NO_ATOM_LINE` or no file: read `.slurm/<frag>_<jobid>.log` and `.err`, and resolve it before step 6.
6. Phase B validates, compresses, runs VMD, stitches and finalizes:

   ```bash
   cd <workdir> && bash $MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts/09b_finalize.sh <workdir> --R 2 --best-available 2>&1 | tee <workdir>/phaseB.log
   ```

   `phaseB.log` ends with `  → final.lmp + final.mol2 + final.data ready` and lists `final.lmp`, `final.mol2`, `final.data`, `final.FF.txt`.
7. Check `final.lmp` as `references/checks.md` describes: atom count, the 11 sections, masses, improper centres, no `final.lmp.MISSES.txt`. A file that fails a check goes to nobody, and `final.lmp` is never edited by hand.
8. Check the charges:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/lib/check_charges.py <workdir>/final.lmp
   ```

   `VERDICT=PASS`: tell the user the charges are CM1A-LBCC, and that dft-charges-v2 gives DFT charges for production.
9. Only when the user edited the geometry of `final.mol2`, or asks for a verification, rebuild the data file from it and compare:

   ```bash
   cd <workdir> && bash $MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts/19_round_trip.sh final.mol2 final.FF.txt roundtrip.lmp && python3 $MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts/bench_whole_vs_fragmented.py --whole final.lmp --fragmented roundtrip.lmp
   ```

   Its two flags are file A and file B; it compares every bonded and LJ coefficient atom instance by instance.
10. DFT charges from an N-mer Gaussian log come from dft-charges-v2; reproducing an older run with `07_charges_from_log.py` is in `references/nmer-charges.md`.

## Results

| printed | next action |
|---|---|
| step 1: a path not listed | STOP; tell the user which file or sibling skill is missing |
| step 1: `resolve_binary.sh vmd` fails, `partition=None` or empty | STOP; the user sets `binaries.vmd` or `runner.slurm.default_partition` (with account and qos where the site needs them) and runs `/molagent:doctor`; ask for any value, never guess it |
| `N_INPUT` empty or 0 | ask the user for a valid Tripos mol2 |
| exit 3 (`PREFLIGHT FAILED`), exit 4 (no polymer geometry), exit 7 (whole job unknown), `PREFLIGHT: FAIL` | `references/failures.md`; no job is submitted past a failed preflight |
| `STITCH FAIL — see <workdir>/stitch.log` | find `ABORT: <N> unresolved misses` in `stitch.log`; `references/failures.md` |
| any other error or warning line | `references/failures.md` |
| `VERDICT=PASS` (step 8) | report as step 8 says |
| `VERDICT=FAIL`: only `molecule totals` or `system total`, by at most 0.5 e | the per-fragment CM1A-LBCC leftover. Ask: "final.lmp adds up to <total> e instead of 0. Spread the leftover evenly over all atoms so it is exactly neutral? (yes / no)". Yes: `python3 $MOLAGENT_PKG_ROOT/lib/spread_charge.py <workdir>/final.lmp <workdir>/final.mol2`, then step 8 again. No: the charges are not usable as they are |
| `VERDICT=FAIL`: `signs` or `charges present` | the charges were never applied or landed on the wrong atoms: report the failed lines and `fix_charges.log` (whole route) or `stitch.log` (fragmented route); the charges are not usable |
| `VERDICT=FAIL`: a larger total | atoms went unmatched in the stitch: report it; no spreading |
| `VERDICT=NEED` and `NEED:` | ask the NEED with its options |
| `TOTAL_INSTANCE_MISMATCHES=0` (step 9) | the files agree |
| `TOTAL_INSTANCE_MISMATCHES=<n>`, n above 0 | report the mismatch list; `final.lmp` stays the deliverable |

## Options

| option | default | meaning |
|---|---|---|
| `--resname-prefix <name>` | `FRG` in step 3 | Phase A: its first character starts every fragment's residue name |
| `--n-monomers <n>` | 3 | Phase A: repeat units built from a `_H=<int>_T=<int>.mol2` monomer |
| `--no-polymer-auto` | off | Phase A: parameterize the file as it is |
| `--force-fragment` | off | Phase A: skip the whole attempt |
| `--partition` | — | ignored: the partition comes from molagent.json |
| `--R <n>` | 2 | Phase B: trusted-zone radius of the stitch |
| `--best-available` | on in step 6 | Phase B: each missed instance from the deepest-trusted fragment |
| `--zero-fill-missing` | off | Phase B: missing instances get K = 0 (`references/rules.md`); only after the user agrees |
| `--improper-style cvff` | harmonic | Phase B: keep LigParGen's cvff impropers |
| `--assembled` | off | Phase B: re-compress a `final.lmp` written by forcefield-opls's `standin.py` |
| `--net-charge <q>` | 0 | `check_charges.py`: the charge of an ion the user confirmed |

`references/defaults.md` lists every hardcoded value and the script options the drivers do not expose.

## Outputs

| file | content |
|---|---|
| `<workdir>/final.lmp` | the force field: LAMMPS `atom_style full` with Masses, Pair, Bond, Angle, Dihedral and Improper Coeffs |
| `<workdir>/final.mol2`, `final.data`, `final.FF.txt` | the chem-env-named mol2, the VMD skeleton, the extracted force field |
| `design.json`, `design.log`, `preflight.log`, `jobs.manifest` | the route and cut list, the preflight verdict, one `<fragment>\t<jobid>\tSUBMITTED` line per fragment |
| `<frag>.mol2`, `<frag>_info.json`, `<frag>.lammps.lmp`, `<frag>_comp/` | carved fragments, LigParGen output, compressor output |
| `<base>.sanitized.mol2`; for a polymer `<base>_<N>mer.mol2` | the sanitized input; the built N-mer |
| `.slurm/<frag>_<jobid>.log`, `.err` | LigParGen job logs |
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
| a molecule with no legal cut site | forcefield-opls: its STANDIN route needs none |
