---
name: opls-pipeline
description: INTERNAL — its phase-B finalizer and fragment scripts are called by the forcefield-opls skill. Do not invoke directly and do not offer it to the user; for any request about OPLS, OPLS-AA, force fields, fragmenting and stitching a large molecule, or producing final.lmp, use forcefield-opls instead, which calls this. Carves a large molecule into fragments, applies compressed LigParGen coefficients and stitches a complete OPLS-AA LAMMPS data file back together.
---

# opls-pipeline

Takes one `.mol2` (one molecule per run) and produces `final.lmp` (LAMMPS
`atom_style full` data file with Masses, Pair, Bond, Angle, Dihedral and
Improper Coeffs), `final.mol2` (chem-env-named), `final.data` (VMD skeleton) and
`final.FF.txt` (extracted force field). The whole and fragmented routes emit the
same bonded and LJ coefficients; only the charges differ between them (see
Limits).

## When to use

- The user hands over a `.mol2` and wants OPLS-AA bonded + LJ parameters for
  LAMMPS, at any size.
- The molecule is larger than 200 atoms, or is a polymer monomer that must first
  be grown into an N-mer, so a single LigParGen/BOSS run cannot cover it.
- Do NOT use when the user only wants raw LigParGen output files (`.lmp`, `.itp`,
  BOSS `.z`) for a molecule of 200 atoms or fewer → `ligpargen-from-mol`.
- Do NOT use to replace charges on an existing `final.lmp` / `final.mol2` pair →
  `dft-charges`.
- Do NOT use to only inspect rings / sidechains / backbone of a structure →
  `structure-analyze`.
- Do NOT use to only build a polymer chain geometry → `polymer-builder`.
- Do NOT use to build a multi-molecule box → run this skill on the single
  molecule first, then `solvent-pack` / `merge-data`.

## Dependencies

| need | molagent.json key | resolved via |
|---|---|---|
| package root + effective config | — | `09_run_pipeline.sh` hard-requires the env vars `MOLAGENT_PKG_ROOT` and `MOLAGENT_EFFECTIVE_CONFIG` and exits 1 if either is unset; run inside pi |
| scheduler account / partition / qos / submitter | `runner.slurm.account`, `runner.slurm.default_partition`, `runner.slurm.qos`, `runner.slurm.submitter` | read from `$MOLAGENT_EFFECTIVE_CONFIG` by `ligpargen-from-mol/scripts/parameterize.sh` (per-fragment jobs) and by `09_run_pipeline.sh` (RDKit-embedding fallback job). There is no `--partition` flag; `09_run_pipeline.sh` prints `NOTE: --partition is ignored` if you pass one |
| submission mode | `runner.mode` | read inside `parameterize.sh`; `local` runs the generated job script with `bash` instead of submitting |
| VMD + TopoTools | `binaries.vmd` | `$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh vmd` inside `10_vmd_convert.sh`, `15_vmd_whole_typed.sh`, `19_round_trip.sh`; an exported `$VMD` overrides and skips the resolver |
| container runtime | `binaries.apptainer` | read from config, then re-resolved on the compute node with `command -v apptainer \|\| command -v singularity` |
| BOSS container + LigParGen + conda python | `ligpargen.container`, `ligpargen.boss_dir`, `ligpargen.src_dir`, `ligpargen.conda_python` | `$MOLAGENT_PKG_ROOT/lib/resolve_ligpargen.sh` |
| sibling skills | — | resolved by path relative to this script directory: `../../structure-analyze/scripts` (imported in-process by `08_auto_design.py`), `../../ligpargen-from-mol/scripts/parameterize.sh`, `../../polymer-builder/scripts/build_polymer.py`. All three must exist beside this skill |
| box edge, fragment-size thresholds, improper K values, polymer retry list | — | hardcoded in the scripts, no config key and no flag (see Defaults) |

## Inputs / outputs

Inputs:
- `$INPUT` — one `.mol2`, one molecule, with a `@<TRIPOS>MOLECULE` count line and
  a `@<TRIPOS>BOND` section carrying bond orders. Never a SMILES string.
- Optional polymer form: a monomer mol2 whose filename ends in
  `_H=<int>_T=<int>.mol2` (head atom id, tail atom id), which triggers automatic
  N-mer construction.

Outputs in `$WORKDIR`:
- `final.lmp`, `final.mol2`, `final.data`, `final.FF.txt` — the deliverables.
- `design.json` + `design.log` — route decision and cut list.
- `preflight.log` — must contain `PREFLIGHT: PASS`.
- `jobs.manifest` — `<fragment>\t<jobid>\tSUBMITTED`, one line per fragment.
- `<frag>.mol2`, `<frag>_info.json`, `<frag>.lammps.lmp`, `<frag>_comp/` — carved
  fragments, LigParGen output, compressor output.
- `<base>.sanitized.mol2` and, for the polymer path, `<base>_<N>mer.mol2`.
- `.slurm/<frag>_<jobid>.log` and `.err` — LigParGen job logs.
- `final.lmp.MISSES.txt` — written only when instances were missed or zero-filled.
- Per-step logs: `sanitize.log`, `vmd.log`, `apply_ff.log`, `fix_masses.log`,
  `fix_charges.log`, `fix_imp.log`, `imp_harmonic.log`, `dedupe_imp.log`,
  `stitch.log`, `expand.log`, `named_mol2.log`, `export_ff.log`.

## Procedure

Set these once. All script paths are absolute, so `cwd` only decides where a
stray log lands; run every command from `$WORKDIR`.

```bash
SKILL_DIR="$MOLAGENT_PKG_ROOT/skills/opls-pipeline"
INPUT=<absolute path to the input .mol2>
WORKDIR=<absolute path to an empty working directory>
mkdir -p "$WORKDIR" && cd "$WORKDIR"
```

### 1. Preflight the environment

```bash
echo "PKG=$MOLAGENT_PKG_ROOT"
echo "CFG=$MOLAGENT_EFFECTIVE_CONFIG"
ls -1 "$MOLAGENT_EFFECTIVE_CONFIG" "$INPUT" \
      "$SKILL_DIR/scripts/09_run_pipeline.sh" \
      "$SKILL_DIR/scripts/09b_finalize.sh" \
      "$MOLAGENT_PKG_ROOT/skills/ligpargen-from-mol/scripts/parameterize.sh" \
      "$MOLAGENT_PKG_ROOT/skills/structure-analyze/scripts/auto_detect.py"
"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" vmd
python3 -c 'import json,os;c=json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"]));r=c.get("runner") or {};s=r.get("slurm") or {};print("mode="+str(r.get("mode")),"partition="+str(s.get("default_partition")),"account="+str(s.get("account")),"submitter="+str(s.get("submitter")))'
```

CHECK: `PKG=` and `CFG=` are both non-empty, all six paths are listed by `ls`,
`resolve_binary.sh vmd` prints one existing executable path, and `partition=` is
neither empty nor `None`.
ON FAIL:
- `PKG=` or `CFG=` empty → STOP; tell the user to run `/molagent:init` then
  `/molagent:doctor`, because `09_run_pipeline.sh` aborts on the unset variable.
- a sibling path missing → STOP; tell the user which sibling skill is missing.
  Do not copy or patch scripts.
- `resolve_binary.sh vmd` fails → STOP; tell the user to set `binaries.vmd` in
  molagent.json and run `/molagent:doctor`.
- `partition=None` or empty → STOP; tell the user to set
  `runner.slurm.default_partition` (plus account/qos if the site needs them).
  Never invent a partition name.

### 2. Record the input atom count and the polymer decision

```bash
N_INPUT=$(awk '/@<TRIPOS>MOLECULE/{getline; getline; print $1; exit}' "$INPUT")
echo "N_INPUT=$N_INPUT"
basename "$INPUT" | grep -E '_H=[0-9]+_T=[0-9]+\.mol2$' && echo "POLYMER=yes" || echo "POLYMER=no"
```

CHECK: `N_INPUT` is an integer greater than 0, and exactly one of `POLYMER=yes` /
`POLYMER=no` is printed.
ON FAIL: `N_INPUT` empty or 0 → STOP; the mol2 has no parseable count line, ask
the user for a valid Tripos mol2.

Then choose the Phase A flags with these hard conditions:
- `POLYMER=no` → use no polymer flags.
- `POLYMER=yes` and the user did not ask for a specific chain length → add
  `--n-monomers 3`.
- `POLYMER=yes` and the user asked for an N-mer with N != 3 → add
  `--n-monomers N`.
- `POLYMER=yes` but the user says the file is already a finished oligomer, or
  wants the monomer parameterized as-is → add `--no-polymer-auto`.

### 3. Run Phase A (design, carve, submit)

```bash
cd "$WORKDIR"
bash "$SKILL_DIR/scripts/09_run_pipeline.sh" "$INPUT" "$WORKDIR" \
    --resname-prefix FRG 2>&1 | tee "$WORKDIR/phaseA.log"
```

Append the polymer flags chosen in step 2 before the `2>&1`. Do not pass
`--partition`; it is ignored.

CHECK: `phaseA.log` contains `[0a/4] sanitize:`, `    preflight PASS`,
`[3/4] submitting LigParGen SLURM jobs` and `[4/4] submissions complete`.
ON FAIL: match the printed error in the Failure modes table and take the listed
action. Exit code 3 means preflight failed; exit code 4 means the polymer
geometry could not be built. Do not re-run Phase A in the same `$WORKDIR`
without first emptying it, or stale `*.mol2` files will be resubmitted.

### 4. Read the route decision and the job list

```bash
grep -E '^(N_ATOMS|DECISION|CHOSEN_CUTS|  [A-Za-z0-9_]+: size=)' "$WORKDIR/design.log"
grep -E '^PREFLIGHT:' "$WORKDIR/preflight.log"
cat "$WORKDIR/jobs.manifest"
FRAGS=$(python3 -c 'import json,sys;print(" ".join(f["name"] for f in json.load(open(sys.argv[1]))["fragments"]))' "$WORKDIR/design.json")
STRUCT_MOL2=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["input_mol2"])' "$WORKDIR/design.json")
N_STRUCT=$(awk '/@<TRIPOS>MOLECULE/{getline; getline; print $1; exit}' "$STRUCT_MOL2")
echo "FRAGS=$FRAGS  STRUCT_MOL2=$STRUCT_MOL2  N_STRUCT=$N_STRUCT"
```

CHECK: `preflight.log` prints `PREFLIGHT: PASS`; `design.log` prints exactly one
`DECISION:` line; `jobs.manifest` has one line per name in `FRAGS`, and every
line's second field is a non-empty number; `N_STRUCT` is an integer greater
than 0.
ON FAIL:
- `PREFLIGHT: FAIL` → read the `# ERRORS` block in `preflight.log` and act per
  the Failure modes table. Never submit jobs past a failed preflight.
- a manifest job id is empty → read `phaseA.log` around that fragment name and
  act per the Failure modes table.
- `FRAGS` is `whole` and `N_STRUCT` > 200 → STOP and report; the design and the
  structure disagree.

### 5. Confirm the whole-molecule attempt (only when `FRAGS` is exactly `whole`)

```bash
grep -E '^\s+whole attempt (OK|FAILED)' "$WORKDIR/phaseA.log"
```

CHECK: the line `    whole attempt OK (<N> atoms) — proceeding as whole molecule`
is present with `<N>` equal to `N_STRUCT`.
ON FAIL: if the line reads `whole attempt FAILED: ...`, the driver has already
re-designed with `--force-fragment` and resubmitted fragment jobs — re-run step 4
to pick up the new `FRAGS` and `jobs.manifest`, then continue. If neither line is
present, the wait cap was hit; go to step 6 and wait on the job id yourself.

### 6. Wait for the LigParGen jobs and verify their output

```bash
JOBIDS=$(awk '{print $2}' "$WORKDIR/jobs.manifest" | paste -sd, -)
squeue -j "$JOBIDS"
```

Repeat `squeue` until no job of that list is listed any more, then:

```bash
for F in $FRAGS; do
  printf '%s ' "$F"
  awk -v f="$F" '/^[[:space:]]*[0-9]+[[:space:]]+atoms/{print "atoms="$1; found=1; exit} END{if(!found) print "NO_ATOM_LINE"}' \
      "$WORKDIR/$F.lammps.lmp" 2>&1
done
```

CHECK: every fragment prints `atoms=<n>` with `<n>` greater than 0, and for the
whole path `<n>` equals `N_STRUCT`.
ON FAIL: for each fragment with no file or `NO_ATOM_LINE`, read
`$WORKDIR/.slurm/<F>_<jobid>.log` and `.err` and act per the Failure modes table.
A fragment whose `.lammps.lmp` never appears will be skipped by Phase B and will
leave coefficient gaps, so resolve it before step 7.

### 7. Run Phase B (validate, compress, VMD, stitch/apply, finalize)

```bash
cd "$WORKDIR"
bash "$SKILL_DIR/scripts/09b_finalize.sh" "$WORKDIR" --R 2 --best-available \
    2>&1 | tee "$WORKDIR/phaseB.log"
```

CHECK: `phaseB.log` ends with `  → final.lmp + final.mol2 + final.data ready`
and lists `final.lmp`, `final.mol2`, `final.data`, `final.FF.txt`.
ON FAIL: `STITCH FAIL — see <workdir>/stitch.log` → read `stitch.log`, find the
`ABORT: <N> unresolved misses` line and act per the Failure modes table. Any
other non-zero exit → read the log named in the message. Do not hand-edit
`final.lmp`.

### 8. Verify the finalized force field

```bash
cd "$WORKDIR"
awk '/^[[:space:]]*[0-9]+[[:space:]]+atoms/{print "FINAL_ATOMS="$1; exit}' final.lmp
for S in "Masses" "Pair Coeffs" "Bond Coeffs" "Angle Coeffs" "Dihedral Coeffs" "Improper Coeffs" "Atoms" "Bonds" "Angles" "Dihedrals" "Impropers"; do
  printf '%s=%s\n' "$S" "$(grep -cE "^[[:space:]]*$S([[:space:]]|#|$)" final.lmp)"
done
awk '/^[[:space:]]*Masses/{s=1;next} /^[[:space:]]*Atoms/{s=0} s&&NF>=2{print $2}' final.lmp | sort -u | head -20
grep -E '^# 17_fix_improper_centers' fix_imp.log
grep -E '^impropers:' dedupe_imp.log
ls -1 final.lmp.MISSES.txt 2>/dev/null || echo "NO_MISSES_FILE"
```

VMD/TopoTools writes six of the eleven section headers with a **leading space**
(` Masses`, ` Atoms # full`, ` Bonds`, ` Angles`, ` Dihedrals`, ` Impropers`), so
every command above tolerates leading whitespace. Anchoring them at `^` reports 0
for all six on a perfectly good file. Do not "simplify" the `[[:space:]]*` back out.

CHECK, all of them:
- `FINAL_ATOMS=` equals `N_STRUCT` from step 4.
- Every section name printed above has count `1` (a `0` for any `Coeffs`
  section means that section is missing).
- No mass in the printed list is exactly `12.000`; carbon appears as `12.011`.
- `fix_imp.log` prints `# 17_fix_improper_centers: <total> impropers, <fixed>
  reordered, ...`.
- `dedupe_imp.log` prints an `impropers:` summary line.
- `NO_MISSES_FILE` is printed.
ON FAIL:
- `FINAL_ATOMS` != `N_STRUCT` → STOP and report; the structure and the force
  field disagree, do not hand the file to the user.
- a `Coeffs` count of `0` → read `apply_ff.log` (whole path) or `stitch.log`
  (fragmented path) and act per the Failure modes table.
- a mass of `12.000` → the mass fix did not apply; read `fix_masses.log` and act
  per the Failure modes table.
- `final.lmp.MISSES.txt` exists → open it and report every listed instance to the
  user as physically meaningless before they run anything.

### 9. Report the charge state

```bash
cd "$WORKDIR"
python3 "$MOLAGENT_PKG_ROOT/lib/check_charges.py" final.lmp
```

The charge check: the molecule adds up to a whole number within 0.001 e and to 0
(`--net-charge Q` only for an ion the user confirmed), H is positive, O and F are
negative. It prints one line per check and `VERDICT=`.

CHECK: `VERDICT=PASS`.
ON FAIL:
- `signs` or `charges present` failed → the charges were never applied or landed
  on the wrong atoms. Read `fix_charges.log` (whole path) or `stitch.log`
  (fragmented path), report the failed lines verbatim, and do not present the
  charges as usable.
- only `molecule totals` / `system total` failed by at most 0.5 e → the
  per-fragment CM1A-LBCC leftover. Ask the user, verbatim: "final.lmp adds up to
  <total> e instead of 0. Spread the leftover evenly over all atoms so it is
  exactly neutral? (yes / no)". Only on yes:
  `python3 "$MOLAGENT_PKG_ROOT/lib/spread_charge.py" final.lmp final.mol2`, then
  run the check again. On no, the charges are not usable as they are.
- a larger miss → atoms went unmatched in the stitch; report it, do not spread.
- `VERDICT=NEED` → ask the printed NEED question verbatim.

Then tell the user the charges are CM1A-LBCC; for production accuracy run the
`dft-charges-v2` skill on this `final.mol2`.

### 10. Round-trip check (only when the user edited `final.mol2` geometry, or asks for verification)

```bash
cd "$WORKDIR"
bash "$SKILL_DIR/scripts/19_round_trip.sh" final.mol2 final.FF.txt roundtrip.lmp
python3 "$SKILL_DIR/scripts/bench_whole_vs_fragmented.py" \
    --whole final.lmp --fragmented roundtrip.lmp
```

The comparator's two flags are just "file A" and "file B"; it compares every
bonded and LJ coefficient at the atom-instance level.

CHECK: `TOTAL_INSTANCE_MISMATCHES=0`.
ON FAIL: a non-zero count means the regenerated file disagrees with `final.lmp`;
report the printed mismatch list and keep `final.lmp` as the deliverable.

### 11. Transfer DFT charges from an N-mer Gaussian log (only on request)

> **SUPERSEDED by `dft-charges-v2`. Do not use this step for new work.**
> `dft-charges-v2` covers the same N-mer → repeat-unit transfer and does it
> better: it picks the oligomer length itself, produces three charge sets
> (interior, head-terminal, tail-terminal) instead of one, normalizes them so a
> chain of **any** length is exactly neutral, and records provenance in a JSON
> sidecar. This step writes only a single `.lmp` at one fixed chain length.
> `07_charges_from_log.py` stays on disk for reproducing older runs.

Use this step ONLY when the user has a Gaussian log whose atom count does NOT
equal `final.lmp`'s — specifically a trimer/N-mer log whose charges must land on
a single repeat unit. For an equal-atom-count log, use the `dft-charges` skill
instead; its mapper requires matching atom counts and cannot do this.

```bash
cd "$WORKDIR"
python3 "$SKILL_DIR/scripts/07_charges_from_log.py" \
    final.lmp <absolute path to the Gaussian .log> final.cm5.lmp \
    --middle-unit <N_UNITS> <UNIT>
python3 "$MOLAGENT_PKG_ROOT/lib/check_charges.py" final.cm5.lmp
```

`--middle-unit N_UNITS UNIT` matches only one unit of the log's graph onto the
data file: for a 3-mer log donating charges to the middle repeat unit, use
`--middle-unit 3 2`. Omit the flag entirely when the log and `final.lmp` describe
the same molecule.

CHECK: `final.cm5.lmp` exists AND the script printed no unmatched-atom count AND
the charge check printed `VERDICT=PASS`.
ON FAIL: unmatched atoms, or a graph-isomorphism failure → STOP, keep `final.lmp`
(CM1A-LBCC) as the deliverable, and report that the log's connectivity does not
match the data file. Never hand-edit charges.

## Defaults

| item | default | override |
|---|---|---|
| whole vs fragmented threshold | 200 atoms (`WHOLE_ATTEMPT_MAX`); the whole route is attempted first at or below it | none; hardcoded in `scripts/08_auto_design.py`. `09_run_pipeline.sh --force-fragment` skips the whole attempt |
| fragment size target | 100–150 atoms, written into `design.json` as `size_target` | none |
| cut-selection hardcap / bridge hardcap / bridge-merge limit / preflight hardcap | 170 / 150 / 130 / 175 atoms | none; four separate hardcoded values in `scripts/08_auto_design.py`. Do not collapse them into one number — each gates a different stage |
| trusted-zone radius passed to stitch | `--R 2` (alkyl) | `09b_finalize.sh --R N`; `08_auto_design.py --R-ring-adj 3` sets the wider ring-adjacent radius at design time |
| bridge growth radius | 8 bonds by BFS, extended through a full ring system when the boundary hits an aromatic/amide/triple bond | `08_auto_design.py --radius N` (not exposed by the drivers) |
| missing-instance policy in stitch | abort with `ABORT: <N> unresolved misses` | `09b_finalize.sh --best-available` (pick the deepest-trusted fragment per instance) or `--zero-fill-missing` (see Limits) |
| assembled input | `09b_finalize.sh <workdir> --assembled` skips fragment compression and stitching and only re-compresses `<workdir>/final.lmp` written by `forcefield-opls/scripts/standin.py` (needs `skeleton.data` and `design.json` in `<workdir>`) | none |
| charge model | CM1A-LBCC | none through this skill; `parameterize.sh --charge-model CM1A` only if called directly |
| BOSS geometry optimization | `-o 0` (no optimization; the input geometry is kept) | none through this skill |
| LigParGen output formats requested | `lammps,boss` | none |
| fragment residue name | first character of `--resname-prefix` + 2 digits from `$RANDOM` | `--resname-prefix <NAME>` changes the first character only |
| improper style | `harmonic`, K = 86.6 kcal/mol/rad², equilibrium angle 0°, and K = 136.4 when any of the four atoms is element O | `09b_finalize.sh --improper-style cvff` keeps LigParGen-native cvff (K, d = -1, n = 2) |
| VMD box | 70 Å cubic, 90/90/90 | none; hardcoded in the `09b_finalize.sh` calls to the VMD wrappers |
| VMD topology perception | `topo retypebonds` / `guessangles` / `guessdihedrals` / `guessimpropers tolerance 180` | none |
| polymer N-mer length | 3 monomers when the filename matches `_H=<int>_T=<int>.mol2` | `--n-monomers N`, or `--no-polymer-auto` to skip the build |
| polymer build attempts | 6 in fixed order: iso/30°, iso/60°, syn/180°, atac/30° seed 7, atac/60° seed 7, atac/30° seed 17; regio `ht`, bond length 1.54 Å; first attempt with 0 atom pairs closer than 0.9 Å wins | none; hardcoded in `scripts/09_run_pipeline.sh`. Final fallback is an RDKit embedding job through the scheduler |
| whole-attempt wait inside Phase A | 480 polls × 5 s (40 min) before the driver stops blocking | none |
| stitch coefficient tolerance | 1e-6 | `12_stitch_v2.py --tolerance` (not exposed by the drivers) |
| charge-sum sanity gate (step 9) | \|Σq\| ≤ 0.5, a transfer-sanity check only, not a physical requirement | none |

## Limits

- **BOSS caps the LigParGen input near 200 atoms** and dies silently above
  roughly 180: a 184-atom bridge failed with no error message. That is why the
  preflight hardcap stays at 175 mol2 atoms including caps.
- **The input must be a mol2, never SMILES.** SMILES perception mis-assigns
  strained heterocycles.
- **Only single or double bonds may be cut.** Aromatic, amide, triple and
  ring-closure bonds are forbidden as cut sites: capping breaks on them.
- **Cap separation must be at least 2R+1 bonds** between caps of different
  fragments, and every atom, bond and angle of the molecule must be trusted in at
  least one fragment. Preflight enforces both; it must print `PREFLIGHT: PASS`
  before any job is submitted.
- **VMD must run on the ORIGINAL mol2**, which both routes do. The compressor
  re-emits a mol2 with different atom and bond ordering, and `guessimpropers`
  then picks the wrong central atom for aromatic impropers. Never point a VMD
  wrapper at a compressor mol2. `final.mol2` carries the chem-env name in column
  2 and SYBYL in column 6, which is why the round-trip goes through
  `19_round_trip.sh` instead of a bare VMD call.
- **Every improper must have its true central atom at position 1**, as
  `improper_style harmonic` and `class2` require. If you re-run post-processing
  by hand, keep the order `17_fix_improper_centers.py` →
  `18_apply_harmonic_impropers.py` → `23_dedupe_impropers.py`; deduplicating
  first merges types that the center fix would still have reordered.
- **The K = 136.4 branch tests the element symbol `O` only.** Cl, F, Br and I
  never trigger it.
- **The stitched box is the 70 Å VMD skeleton box, not a tight bounding box.** A
  tight box produces spurious periodic vdW contacts; leave the box as written.
- **Charges are per-fragment CM1A-LBCC.** Each fragment sums to an integer, so
  the assembled molecule need not. This is the only remaining difference between
  the whole and fragmented routes. For production accuracy replace them with
  DFT Hirshfeld-CM5 charges via the `dft-charges` skill.
- **`--zero-fill-missing` produces a force field that runs but is physically
  wrong**: missing instances get K = 0 (bond r0 = 1.5, angle theta0 = 120,
  nharmonic dihedral all-zero, cvff improper 0/-1/2, atom mass 12.011 with zero
  pair coefficients). The faked instances are listed in `final.lmp.MISSES.txt`;
  patch them from a reference before any production run. Use the flag only after
  reporting to the user that the output is unusable as-is.
- **One molecule per run.** Do not point this skill at a packed box or a
  multi-molecule data file.
- **LigParGen/BOSS runs only through the scheduler.** Phase A submits it; the
  RDKit polymer-embedding fallback is also a scheduled job. Everything else in
  Phase A and Phase B is stdlib Python plus one short text-mode VMD run per
  molecule inside `09b_finalize.sh`.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `MOLAGENT_PKG_ROOT not set` or `MOLAGENT_EFFECTIVE_CONFIG not set` | not running inside pi | STOP; tell the user to run `/molagent:init` then `/molagent:doctor` |
| `ERROR: runner.slurm.default_partition not set in molagent.json.` | partition key empty | STOP; ask the user for the partition, have them set the key, re-run `/molagent:doctor` |
| `ERROR: VMD not set and MOLAGENT_PKG_ROOT unavailable.` / `ERROR: VMD not found at <path>` | `binaries.vmd` unset or wrong | STOP; ask the user for the VMD path, set `binaries.vmd`; only as a standalone escape hatch export `VMD=<path>` |
| `ERROR: apptainer/singularity not found on node` in a job log | no container runtime on the compute node | STOP; quote the line and ask the user which node type or `binaries.apptainer` path to use |
| `PREFLIGHT FAILED — see <workdir>/preflight.log` (exit 3) | uncovered atom/bond/angle, cap separation below 2R+1, or a fragment above the hardcap | read the `# ERRORS` block; report the specific violation and ask the user for better cut bonds. Only if the user accepts an incomplete force field, re-run step 7 with `--zero-fill-missing` |
| `No legal cuts found and molecule > 200 atoms. Unfragmentable.` | every candidate bond is aromatic, amide, triple or a ring closure | STOP; report that the molecule has no legal cut site and ask the user how to proceed |
| `UNCOVERED atom <id>` lines in `preflight.log` | a bridge fragment was rejected for size, leaving a gap | ask the user for cut bonds deeper in the sidechains; do not raise the hardcaps |
| `polymer-builder FAILED` repeated for all 6 attempts, then `ERROR: SMILES/RDKit embedding fallback also failed.` (exit 4) | no overlap-free N-mer geometry could be built | report the path of `polymer_build.log`; ask the user for a pre-built oligomer mol2 and re-run step 3 with `--no-polymer-auto` |
| `overlap count: <n> atom pair(s) < 0.9 Å` on every attempt | monomer sidechains interlock at the junction | same as above |
| `<frag>: MISSING .lammps.lmp (LigParGen failed)` in `phaseB.log` | that fragment's job produced no LAMMPS output | read `.slurm/<frag>_<jobid>.log` and `.err`; fix the cause and resubmit that fragment before re-running step 7 — Phase B silently drops it otherwise |
| `ERROR in atom order!!!` in a LigParGen job log | LigParGen rejects that bridge topology | report it; ask the user for a different cut, or with the user's consent run step 7 with `--zero-fill-missing` and report every entry of `final.lmp.MISSES.txt` |
| `ERROR [3b/4]: could not establish that the whole-molecule job finished` (exit 7) | the job left no `DONE` marker in `.slurm/whole_<jobid>.log`, so it is unknown whether it ran. Usually the scheduler being queried is not the one it was submitted to | **nothing was deleted** — `whole.*`, `design.json` and `jobs.manifest` are intact. Check `squeue -u $USER -n lpg_whole`. If the job did finish and `whole.lammps.lmp` is good, run `09b_finalize.sh $WORKDIR` directly; if you want the fragmented route, empty `$WORKDIR` and re-run with `--force-fragment` |
| `whole attempt FAILED: MISSING` or `BAD(atoms=<n>,exp=<m>,sections=<b>)` | BOSS died silently or truncated the whole-molecule output | none — the driver already re-designed with `--force-fragment` and resubmitted; re-run step 4 |
| `STITCH FAIL` plus `ABORT: <N> unresolved misses. No output written.` | some instance has no trusted fragment | re-run step 7 with `--best-available` (already the default in step 7); if it still aborts, read `final.lmp.MISSES.txt` and ask the user for cuts that cover those atoms |
| `INCONSISTENCIES (by section)` non-zero in `stitch.log` | two trusted fragments disagree on a coefficient | not blocking; the deepest-trusted fragment wins. Report the counts to the user |
| `TOTAL_MISSES=<n>` with n > 0 in `apply_ff.log` | a VMD-perceived type has no entry in `FF.txt` | report the printed `MISS <section>` type names; the missing coefficients are absent from `final.lmp`, so do not hand it over |
| `ERROR: target has no Masses block AND no parseable ...` in `fix_masses.log` | VMD omitted the Masses block (halogens or other elements it cannot infer) and the reference `_reduced.lmp` did not cover the names | report the listed type names; the force field has no masses and is unusable |
| `# Masses FAILURE (no ref, no element guess)` in `fix_masses.log` | same cause, per-type | same as above |
| a printed mass equals exactly `12.000` | the mass fix did not apply | read `fix_masses.log`; report which types kept isotope masses |
| `WARN no name for atom_id <id>` in `vmd.log` | the compressor mol2 has fewer atoms than the original | STOP and report; the type renaming is incomplete |
| `# WARN: <n> atoms had NO xyz match — kept original` in `fix_charges.log` | the LigParGen geometry and the VMD skeleton disagree at 2 decimals | report `n`; those atoms kept the input mol2 charges |
| `WARN: atom count mismatch — target=<n> ref=<m>` in `fix_charges.log` | whole-path output and LigParGen output differ in size | STOP and report; do not hand over the file |
| `no impropers — copied unchanged` in `dedupe_imp.log` | the molecule has no improper instances | expected for acyclic aliphatics; nothing to do |
| `final.lmp.MISSES.txt` exists after step 7 | instances were missed or zero-filled | open it and report every listed instance as physically meaningless before the user runs anything |
| `TOTAL_INSTANCE_MISMATCHES` > 0 in step 10 | the regenerated file disagrees with `final.lmp` | report the mismatch list; keep `final.lmp` as the deliverable |
