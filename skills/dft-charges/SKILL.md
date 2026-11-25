---
name: dft-charges
description: Replace the CM1A-LBCC charges in an existing OPLS-AA `final.mol2` + `final.lmp` pair with DFT Hirshfeld-CM5 charges from a Gaussian single point (M06-2X / 6-31G**, gas phase, no optimization). Either reuses a cached Gaussian `.com` + `.log` pair for the same molecule (atom-graph isomorphism mapping) or generates the `.com` and submits a fresh Gaussian job through the scheduler. Use when the user says "DFT charges", "CM5 charges", "Hirshfeld charges", "M06-2X charges", "replace the LigParGen charges", "better charges for my force field", or hands over an old Gaussian log and asks to apply its charges to a LAMMPS data file.
---

# dft-charges

> **SUPERSEDED by `dft-charges-v2`. Do not invoke this skill for charges.**
> `dft-charges-v2` is the single entry point for DFT charges: it handles the
> charges-before-force-field order, polymers via an oligomer plus a three-set
> JSON sidecar, and `Opt` as well as `SP`. This skill remains on disk only
> because v2 calls `02_extract_cm5.py`, `00_make_gaussian_com.py`,
> `03_map_atoms.py` and `04_apply_to_mol2.py` from here, unchanged.
> Known limits that motivated the replacement: SP only (never optimizes), and it
> refuses to start unless a `final.mol2` + `final.lmp` pair already exists, so it
> can only ever run *after* the force field.

Patches only the charge columns of `final.mol2` (USER_CHARGES, column 9) and
`final.lmp` (Atoms section, column 4) with Hirshfeld-CM5 charges taken from a
Gaussian single-point log. No other coefficient, type, mass, or coordinate is
modified.

## When to use

- The working directory already contains a `final.mol2` + `final.lmp` pair from
  `opls-pipeline` (or `ligpargen-from-mol`) and the user wants DFT/CM5 charges
  instead of CM1A-LBCC.
- The user supplies an existing Gaussian `.log` (+ its `.com`) for the same
  molecule and wants those charges applied.
- Do NOT use to build the force field itself → run `opls-pipeline` (> 200 atoms)
  or `ligpargen-from-mol` (≤ 200 atoms) first, then this skill.
- Do NOT use for generic Gaussian work (optimizations, frequencies, torsion
  scans) → `gaussian-sp`, `gaussian-scan`, `dihedral-fit-pipeline`.
- Do NOT use when the molecule's net charge ≠ 0 (see Limits).
- Do NOT use on a multi-molecule / packed-box data file (see Limits).

## Dependencies

| need | molagent.json key | resolved via |
|---|---|---|
| Gaussian module + install root | `binaries.gaussian_module`, `cluster.module_load_cmd` | NOT read by anything: `scripts/01_run_dft.slurm` carries its own fixed `module load` line and `GAUSS_EXEDIR`. Do not edit the job file; if that module name is invalid on this cluster, stop and ask the user (see Failure modes). |
| submission mode | `runner.mode` | read from `$MOLAGENT_EFFECTIVE_CONFIG` (step 5) |
| account / partition / qos / submitter | `runner.slurm.account`, `runner.slurm.default_partition`, `runner.slurm.qos`, `runner.slurm.submitter`, `runner.slurm.fallback_partitions` | read from `$MOLAGENT_EFFECTIVE_CONFIG` (step 5) |
| Gaussian scratch dir | `cluster.scratch_dir` | passed as `SCR=` to the job (step 6) |
| DFT method / basis / population | `skills.dft_charges.method`, `skills.dft_charges.basis`, `skills.dft_charges.pop` | read in step 4 and compared with the script defaults (`M062X` / `6-31g**` / `pop=Hirshfeld`); export `DFT_FUNCTIONAL` / `DFT_BASIS` only when they differ, using Gaussian keyword spelling (`M062X`, never `M06-2X`) |

`scripts/01_run_dft.slurm` still carries fixed `#SBATCH` account, partition and
qos directives; step 6 overrides them on the submitter command line with the
values read from the config. Never edit the config values into the job file.

## Inputs / outputs

Everything is relative to `$WORKDIR` (the directory holding the force field).

Inputs:
- `final.mol2` — OPLS-AA mol2, atom lines must have ≥ 9 columns (charge in col 9).
- `final.lmp` — LAMMPS `atom_style full` data file, Atoms lines ≥ 7 columns.
- Optional cached pair: `<name>.com` (must contain a `geom=connectivity` route
  and its connectivity block) + `<name>.log` (must contain the block
  `Hirshfeld charges, spin densities, dipoles, and CM5 charges`).

Outputs:
- `final.mol2`, `final.lmp` — patched in place (promoted only after verification).
- `final.cm1a-lbcc.mol2`, `final.cm1a-lbcc.lmp` — pre-patch backup, written once
  on the first run; used for rollback.
- Fresh path only: `final.com`, `final.log`, `final.chk`, `g16-<jobid>.out`.
- `final.charges` and `final.atom-map` are intermediates and are deleted by the
  driver on success.

Staging: the patchers write `final.dft.mol2` / `final.dft.lmp`; the driver
promotes them over `final.*` only after `06_verify_neutrality.py` exits 0. Any
earlier failure leaves the live `final.*` at the LigParGen state.

## Procedure

Set these once, then follow the steps in order:

```bash
SKILL_DIR="$MOLAGENT_PKG_ROOT/skills/dft-charges"
WORKDIR=<absolute path to the directory containing final.mol2 and final.lmp>
cd "$WORKDIR"
```

### 1. Preflight the working directory

```bash
ls -1 "$WORKDIR/final.mol2" "$WORKDIR/final.lmp"
awk '/^@<TRIPOS>ATOM/{s=1;next} /^@<TRIPOS>/{s=0} s&&NF>=9{n++} END{print "mol2_atoms="n+0}' "$WORKDIR/final.mol2"
```

CHECK: both files are listed AND `mol2_atoms=` is greater than 0.
ON FAIL: stop. If a file is missing, tell the user to produce the force field
first with `opls-pipeline`. If `mol2_atoms=0`, the mol2 has no charge column —
stop and ask the user to regenerate `final.mol2` from `opls-pipeline`.
Record this number as `N_ATOMS`; every later count must equal it.

### 2. Net-charge gate

Ask the user verbatim:
"What is the net charge of this molecule? Answer with a single integer."
Allowed answers: any integer.

CHECK: the answer is the integer `0` → continue to step 3.
ON FAIL: any other integer → STOP. Say: "This skill only supports
net-neutral molecules; the charge extractor forces the sum to exactly 0."
Do not run any script.

### 3. Cache decision

Ask the user verbatim:
"Do you have an existing Gaussian `.com` (with `geom=connectivity`) and `.log`
(with a CM5 population block) for THIS exact molecule? Reply with both absolute
paths, or reply `no` to run a fresh DFT job."
Allowed answers: two absolute paths, or `no`.

If two paths were given, validate them:

```bash
CACHED_COM=<path to .com>
CACHED_LOG=<path to .log>
grep -c "geom=connectivity" "$CACHED_COM"
grep -c "Hirshfeld charges, spin densities, dipoles, and CM5 charges" "$CACHED_LOG"
```

CHECK: both `grep -c` print a number ≥ 1.
ON FAIL: report which file failed, then treat this as `no` and continue with the
fresh path (step 4).

- Cache valid → skip to step 8.
- Answer was `no`, or validation failed → continue to step 4.

### 4. Generate the Gaussian input (fresh path only)

```bash
"$SKILL_DIR/scripts/run.sh" --workdir "$WORKDIR" --fresh
```

`run.sh --fresh` writes `final.com` and exits without submitting anything.
Ignore the `va && job-limits ...` and `sbatch` lines that `run.sh --fresh`
prints: they name a fixed account and use the job file's built-in partition
and qos. Submit only through steps 5-6.

```bash
python3 -c "import json,os;c=json.load(open(os.environ['MOLAGENT_EFFECTIVE_CONFIG']));print((c.get('skills') or {}).get('dft_charges'))"
```

CHECK: the printed `method` equals `M06-2X` and `basis` equals `6-31G**` (the
same level the script already writes) -> export nothing.
ON FAIL: if `method` or `basis` differs, re-run this step with `DFT_FUNCTIONAL`
/ `DFT_BASIS` set to those values in Gaussian keyword spelling (strip hyphens
from the functional: `M062X`, not `M06-2X`). If the command prints `None` or
raises `KeyError: 'MOLAGENT_EFFECTIVE_CONFIG'`, keep the script defaults and
continue.

To change method/basis/resources, export the env vars BEFORE this command
(`run.sh` passes no flags through), e.g.
`DFT_BASIS=6-311g** DFT_NPROC=32 DFT_MEM=80GB "$SKILL_DIR/scripts/run.sh" --workdir "$WORKDIR" --fresh`.

CHECK: stderr prints `# 00_make_gaussian_com: <N> atoms, ...` with `<N>` equal to
`N_ATOMS` from step 1, AND line 4 of `final.com` starts with `# pop=Hirshfeld`.

```bash
sed -n '1,4p' "$WORKDIR/final.com"
```

ON FAIL: if the atom count differs, stop — the mol2 parse is inconsistent; report
it. If line 4 lacks `pop=Hirshfeld`, stop — CM5 charges cannot be produced
without it.

### 5. Resolve scheduler settings from config (fresh path only)

```bash
MODE=$(python3 -c 'import json,os;print(json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("runner",{}).get("mode","slurm"))')
ACCOUNT=$(python3 -c 'import json,os;print(json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("runner",{}).get("slurm",{}).get("account",""))')
PARTITION=$(python3 -c 'import json,os;print(json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("runner",{}).get("slurm",{}).get("default_partition",""))')
QOS=$(python3 -c 'import json,os;print(json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("runner",{}).get("slurm",{}).get("qos",""))')
SUBMITTER=$(python3 -c 'import json,os;print(json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("runner",{}).get("slurm",{}).get("submitter","sbatch"))')
SCRATCH=$(python3 -c 'import json,os;print(json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("cluster",{}).get("scratch_dir","/tmp/$SLURM_JOB_ID"))')
echo "MODE=$MODE ACCOUNT=$ACCOUNT PARTITION=$PARTITION QOS=$QOS SUBMITTER=$SUBMITTER SCRATCH=$SCRATCH"
```

CHECK: `MODE=slurm` AND `ACCOUNT` is non-empty AND `PARTITION` is non-empty.
ON FAIL:
- `MODE` is not `slurm` → STOP and ask the user: "runner.mode is `$MODE`; this
  skill has no local Gaussian path. Run the DFT elsewhere and re-invoke with
  `--cached-com` / `--cached-log`, or set runner.mode to slurm."
- `ACCOUNT` or `PARTITION` empty → STOP; tell the user to set
  `runner.slurm.account` / `runner.slurm.default_partition` in molagent.json and
  run `/molagent:doctor`.
- `KeyError: 'MOLAGENT_EFFECTIVE_CONFIG'` or the file does not exist → STOP;
  tell the user to load the molagent extension and run `/molagent:doctor`.
  Never hardcode an account, partition, qos or module name.

### 6. Submit the Gaussian job (fresh path only)

```bash
va && job-limits "$ACCOUNT"
QOS_ARG=""; [ -n "$QOS" ] && QOS_ARG="--qos=$QOS"
# The job assigns SCR literally, so a config value containing $SLURM_JOB_ID can
# never expand inside it; fall back to the job's own /tmp default in that case.
case "$SCRATCH" in *'$'*) SCRATCH=/tmp;; esac
echo "SCR=$SCRATCH"
cd "$WORKDIR" && INPUT_COM=final.com SCR="$SCRATCH" "$SUBMITTER" \
    --account="$ACCOUNT" --partition="$PARTITION" $QOS_ARG \
    "$SKILL_DIR/scripts/01_run_dft.slurm"
```

If `va` / `job-limits` are not installed, skip that line and submit directly.
Never run `g16` on the login node.

CHECK: `SCR=` prints a path containing no `$`, AND the submitter prints
`Submitted batch job <JOBID>`.
ON FAIL: read the submitter's error verbatim. If it rejects the partition or
qos, retry with the entries of `runner.slurm.fallback_partitions` in listed
order; if all are rejected, stop and ask the user which partition to use. Do not
invent a partition.

### 7. Wait for the job and validate the log (fresh path only)

```bash
squeue -j <JOBID>
```

Repeat until the job no longer appears, then:

```bash
grep -c "Normal termination of Gaussian" "$WORKDIR/final.log"
grep -c "Hirshfeld charges, spin densities, dipoles, and CM5 charges" "$WORKDIR/final.log"
```

CHECK: both counts ≥ 1.
ON FAIL: read `g16-<JOBID>.out` and the last 40 lines of `final.log`, report the
Gaussian error to the user, and do not resubmit blindly.

Then set:

```bash
CACHED_COM="$WORKDIR/final.com"
CACHED_LOG="$WORKDIR/final.log"
```

### 8. Extract, map and patch

```bash
"$SKILL_DIR/scripts/run.sh" --workdir "$WORKDIR" \
    --cached-com "$CACHED_COM" --cached-log "$CACHED_LOG"
```

This runs, in this fixed order: `02_extract_cm5.py` (last CM5 block in the log →
`final.charges`, residual distributed evenly over all atoms so the sum is exactly
0 at 6 decimals), `03_map_atoms.py` (Weisfeiler-Lehman atom-graph isomorphism
`.com` ↔ `final.mol2` → `final.atom-map`), `04_apply_to_mol2.py`,
`05_apply_to_lmp.py` (both apply the identical values, no further
redistribution), `06_verify_neutrality.py`, then promotes the staged files.

CHECK, on stderr, all five lines present and every atom count equal to `N_ATOMS`:
- `# 02_extract_cm5: <N> atoms, ...`
- `# 03_map_atoms: <N> atoms mapped (all elements match per-pair); ...`
- `# 04_apply_to_mol2: <N> atoms patched, total q = ...`
- `# 05_apply_to_lmp: <N> atoms patched, total q = ...`
- `# 06_verify_neutrality: PASS ...`
plus the final line `-> final.mol2 + final.lmp updated with DFT-CM5 charges`.

ON FAIL: match the exact error text against the Failure modes table below and
take the listed action. The driver runs with `set -e`, so a failure here leaves
`final.mol2` / `final.lmp` untouched at the LigParGen state — never hand-patch
the files yourself.

### 9. Independent re-verification

```bash
cd "$WORKDIR"
python3 "$SKILL_DIR/scripts/06_verify_neutrality.py" final.mol2 final.lmp
cmp -s final.mol2 final.cm1a-lbcc.mol2; echo "changed=$?"
cmp -s final.lmp  final.cm1a-lbcc.lmp;  echo "changed=$?"
```

CHECK: `PASS` is printed AND both `changed=` lines print `1`.
ON FAIL: `changed=0` means nothing was patched — stop and report to the user; do
not re-run. A `FAIL:` line means the promoted files are inconsistent — roll back
with step 10 and report.

Report to the user: number of atoms patched, total charge from the `PASS` line,
and the backup paths.

### 10. Rollback (only when the user asks, or after a step-9 FAIL)

```bash
cd "$WORKDIR"
cp final.cm1a-lbcc.mol2 final.mol2
cp final.cm1a-lbcc.lmp  final.lmp
```

CHECK: `python3 "$SKILL_DIR/scripts/06_verify_neutrality.py" final.mol2 final.lmp` prints `PASS`.
ON FAIL: stop and report; the backup itself is inconsistent.

## Defaults

| item | default | override |
|---|---|---|
| functional | `M062X` | `DFT_FUNCTIONAL` env, or `--functional` when calling `scripts/00_make_gaussian_com.py` directly |
| basis set | `6-31g**` | `DFT_BASIS` env, or `--basis` |
| population analysis | `pop=Hirshfeld` (route line, fixed) | none — CM5 charges require it |
| net charge | `0` | `DFT_CHARGE` env, or `--charge` (but see Limits) |
| multiplicity | `1` | `DFT_MULT` env, or `--mult` |
| `%nprocshared` | `64` | `DFT_NPROC` env, or `--nproc`; must equal the job's `--ntasks` |
| `%mem` | `160GB` | `DFT_MEM` env, or `--mem`; must be ≤ the job's `--mem` |
| job resources | `--nodes=1 --ntasks=64 --mem=160gb --time=12:00:00` | pass `--ntasks=` / `--mem=` / `--time=` to the submitter in step 6 |
| Gaussian output log | `${INPUT_COM%.com}.log` | `OUTPUT_LOG` env at submit time |
| Gaussian scratch | `/tmp` | `SCR` env at submit time; use `cluster.scratch_dir` only when its value contains no `$` (step 6) |
| CM5 block used from the log | the LAST one in the file | none |
| charge precision | 6 decimals, exact multiples of 1e-6 | none |
| neutrality tolerance | \|Σq\| ≤ 1e-6 | none |
| mol2 ↔ lmp per-atom agreement | ≤ 5e-7 | none |

## Limits

- **Net charge must be 0.** `02_extract_cm5.py` forces the sum to exactly 0 and
  `06_verify_neutrality.py` rejects \|Σq\| > 1e-6, so an ion would receive
  silently wrong charges. For a charged species: STOP and tell the user.
- **Single molecule only.** Do not run on a packed box or multi-molecule data
  file — patch the single-molecule `final.*` here, then rebuild the system with
  `solvent-pack` / `merge-data`.
- **Cached `.com` and `final.mol2` must be the same molecular graph:** equal atom
  count, equal element histogram, isomorphic connectivity, identical H-count per
  heavy atom. Any mismatch aborts `03_map_atoms.py` with exit 1 — never force it,
  never edit the map by hand. A different *conformer* is acceptable; a different
  tautomer, protonation state or isomer is not.
- **Single point at the input geometry, gas phase.** This skill never optimizes a
  geometry. If the user wants an optimization first, hand off to `gaussian-sp` /
  `gaussian-freq` and come back with the resulting `.com` + `.log`.
- **Login node runs stdlib Python only** (`cluster.login_node_python_stdlib_only`).
  Steps 1–5 and 8–10 are pure stdlib and login-safe. The Gaussian job in step 6
  MUST go through the scheduler.
- **Charges only.** Bonded terms, LJ parameters, masses, atom types, coordinates
  and box are never modified. To change those, re-run `opls-pipeline`.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `No final.mol2 in <dir>` / `No final.lmp in <dir>` | wrong workdir, or force field not built | run `opls-pipeline` first; re-check `$WORKDIR` |
| `CM5 header not found in <log>` | the log ran without `pop=Hirshfeld`, or the job died early | regenerate the `.com` (step 4) and rerun the DFT; do not reuse that log |
| `ERROR: atom count mismatch: cached N, ours M` | the cached log is a different molecule or a fragment | ask the user for the correct pair, or take the fresh path |
| `ERROR: element histogram mismatch` | different molecule / different H count | same as above |
| `WL bucket sizes differ — graphs not isomorphic` | connectivity differs (missing bonds in the `.com`, extra ring closures) | confirm the `.com` has a complete `geom=connectivity` block; if it does, the molecules differ — take the fresh path |
| `H-count-per-heavy-atom mismatch (tautomer or graph difference)` | tautomer / protonation mismatch | STOP and ask the user; never override |
| `element-symbol mismatch on mapped pairs` | mapping-logic defect | STOP and report the printed pairs; do not patch |
| `ERROR: incomplete mapping: X our_ids but Y pairs in map` | `final.charges` shorter than `final.atom-map` (truncated log) | re-check the log is complete (`Normal termination`), rerun step 8 |
| `# 04_apply_to_mol2: 0 atoms patched` | mol2 atom lines have < 9 columns (no charge column) | regenerate `final.mol2` with `opls-pipeline`; do not add columns by hand |
| `# 05_apply_to_lmp: 0 atoms patched` | Atoms header is not `Atoms` or `Atoms # ...`, or lines have < 7 columns | fix the data file to `atom_style full` layout via `opls-pipeline` |
| `FAIL: mol2 total q = ...` / `FAIL: lmp total q = ...` | patch incomplete | compare the patched counts against `N_ATOMS`; files were not promoted, so re-run step 8 after fixing the cause |
| `FAIL: atom-id set mismatch` | `final.mol2` and `final.lmp` do not share the same atom IDs | both must come from one `opls-pipeline` run; regenerate them together |
| `FAIL: mol2 vs lmp per-atom diff > 5e-7` | mol2 and lmp atom ordering disagree | same as above |
| submitter rejects partition or qos | config values not valid on this cluster | retry with `runner.slurm.fallback_partitions` in order; then ask the user |
| no `Normal termination of Gaussian` in the log | Gaussian crashed (SCF failure, scratch full, walltime) | read `g16-<JOBID>.out`; if scratch-related set `SCR` from `cluster.scratch_dir`; resubmit only after the cause is identified |
| `module load` error or `g16: command not found` in `g16-<JOBID>.out`, and no `final.log` was created | the module name / install root fixed inside `scripts/01_run_dft.slurm` is not valid on this cluster | STOP; quote the error line and ask the user for the correct Gaussian module name; do not edit the job file |
| Gaussian error naming a path that contains a literal `$SLURM_JOB_ID` | `SCR` was submitted with an unexpanded `cluster.scratch_dir` placeholder | resubmit step 6 with `SCR=/tmp` |
| step 9 prints `changed=0` | the patch produced identical files | STOP and report; the DFT charges were not applied |
