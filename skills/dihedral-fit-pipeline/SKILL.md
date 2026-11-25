---
name: dihedral-fit-pipeline
description: Fit OPLS-style LAMMPS `nharmonic` dihedral coefficients to DFT torsion scans, stage by stage, with a mandatory user review gate after every stage. Use when the user says "fit the dihedral", "fit torsion parameters", "dihedral fit pipeline", "refit the backbone dihedral", "my LAMMPS torsion profile does not match DFT", "get nharmonic coefficients from a Gaussian scan", or names a run-root produced by this pipeline. Optionally also generates and submits the Gaussian relaxed scans first. LAMMPS scans go through SLURM; prepare/submit modes are stdlib-only and run on the login node, and every analysis step (numpy + matplotlib) runs as a short SLURM job through `scripts/on_node.sh`.
---

# dihedral-fit-pipeline

Produces `nharmonic` dihedral coefficient sets for up to two dihedral families of one
molecule, each verified by a LAMMPS replay against the DFT potential-energy surface,
plus a per-stage `REPORT.md` + PNG plots the user must review before the next stage runs.

## When to use

- The user asks to fit / refit torsion (dihedral) parameters of a molecule against a DFT scan.
- The user has `*_pes.csv` Gaussian scan output plus optimized-geometry `.xyz` files and wants LAMMPS `nharmonic` coefficients.
- The user has only a molecule and wants the DFT scans generated, submitted, parsed AND fitted (stages 00a-00c then the fitting stages).
- The user points at an existing `run/` directory from this pipeline and asks to continue, re-run, or inspect a stage.

Do NOT use when:
- The user wants the base OPLS-AA force field (atom types, charges, all bonded terms) -> use `opls-pipeline` (or `ligpargen-from-mol` for a single small molecule).
- The user wants ring / backbone / sidechain topology only -> use `structure-analyze`.
- The user wants DFT-derived charges -> use `dft-charges`.
- The molecule has more than 2 distinct key-dihedral families to fit -> stop and tell the user this pipeline handles at most 2 (terminal + internal).

## Dependencies

| need | molagent.json key | resolved via |
|---|---|---|
| LAMMPS module + binary written into the generated `submit.slurm` | `binaries.lammps_module`, `binaries.lammps`, `binaries.lammps_fallback` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" lammps`; the template writes FIXED values — patch them (Step 6) |
| Gaussian module + scratch dir written into the generated `submit.slurm` | `binaries.gaussian`, `cluster.module_load_cmd`, `cluster.scratch_dir` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" gaussian`; template writes FIXED values — patch them (Step 2) |
| submission mode | `runner.mode` | read first; if it is not `slurm`, stop — every scan stage submits with `sbatch` |
| account / partition / qos / submitter / walltime in every generated `submit.slurm` | `runner.slurm.account`, `.default_partition`, `.qos`, `.submitter`, `.request_walltime_h` | read, then patch the generated `submit.slurm` before every `sbatch` (Steps 2 and 6) |
| partition override for the LAMMPS jobs and `scripts/on_node.sh` | — | `export LAMMPS_PIPELINE_PARTITION=<name>` only to leave `runner.slurm.default_partition`; it drops the qos |
| Python with numpy + matplotlib for the analysis steps run by `scripts/on_node.sh` | `binaries.python` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python` |
| sibling skill `structure-analyze` (Steps 1 and 4) | — | `$MOLAGENT_PKG_ROOT/skills/structure-analyze/scripts/describe_molecule.py`; auto-resolved relative to `scripts/`, not overridable |

`lammps_defaults.*` and `skills.dihedral_fit_pipeline.outlier_mad_factor` / `.outlier_min_kcal`
are NOT read by any script (see Limits) — the generated `opls.in` style lines and the stage-01
thresholds are compiled into the scripts.

The only environment lever the stage-02/04/05 job scripts expose is
`LAMMPS_PIPELINE_PARTITION`, consumed by `_slurm_partition_block()` in
`scripts/lib/lammps_runner.py`. It takes **any** partition name literally — there
is no fixed list of accepted values:

- **unset** → `runner.slurm.default_partition`, plus `account` and `qos` from
  `runner.slurm.*` (each directive emitted only when its value is non-empty).
- **set** → that partition name verbatim, with the configured `account` but
  **no `qos`**, because a non-default partition rarely accepts the default qos.

If no partition can be resolved from either source, the script exits with an
error naming `runner.slurm.default_partition`. It never falls back to a
hardcoded partition, account or qos.

```bash
export LAMMPS_PIPELINE_PARTITION=<partition name>   # only to override the default
```

CHECK (after Step 6 prepare): the `#SBATCH --partition=` line of a generated `submit.slurm`
equals `runner.slurm.default_partition`, or your override if you exported one.
ON FAIL: the partition is empty in both config and environment — set
`runner.slurm.default_partition` and re-run `/molagent:doctor`. Do not hand-patch
the generated scripts and do not invent a partition name.

If a submitted job is rejected for an invalid account, partition or qos: STOP, print the
`sbatch` stderr, and ask the user for the correct `runner.slurm.*` values. Do not retry
with a guessed partition.

## Inputs / outputs

Input directory `<MOL_DIR>` (paths below are relative to it):

```
molecule.mol2                 # required for stage 00b; mol2 ONLY (see Limits)
molecule.data                 # LAMMPS data file, production force-field state (stages 00-05)
gaussian_template.gjf         # only for stage 00b: %chk, %nproc, %mem, #p line, blank, title, blank, "charge mult"
dft_scans_raw/*_pes.csv       # only when reusing existing DFT scans
paths_meta.json               # required (schema below)
```

Each `*_pes.csv` needs this header (exactly what stage 00c writes):
`step,constraint_angle_deg,actual_phi_deg,E_Hartree,E_kcal_per_mol_rel_global`
- `constraint_angle_deg` — fallback angle when `actual_phi_deg` is absent.
- `actual_phi_deg` — the angle stage 01 actually uses; preferred over `constraint_angle_deg`
  because the Gaussian constraint and the conventional dihedral can differ in SIGN, which
  silently mis-aligns DFT against LAMMPS for asymmetric paths. `angle_deg` is the last fallback.
- `E_kcal_per_mol_rel_global` — all paths on ONE common energy reference; required by the
  stage-05 ordering test. `E_kcal_per_mol` is a fallback.
- `step` — original scan-step index; used to map drift zones onto the angle-sorted array,
  and the order in which the LAMMPS scans replay the DFT angles.
Any start angle and step size work: every LAMMPS scan replays exactly the `actual_phi_deg`
angles of the DFT scan it is compared with, in DFT step order.
A CSV with any other column names parses to ZERO rows and that scan is skipped silently.

`paths_meta.json` maps each scan CSV stem (with or without the `_pes` suffix) to metadata.
Every key below is used by a later stage; a missing key silently degrades the run:

```json
{
  "<scan_name>_pes": {
    "scanned_atoms": [1, 2, 5, 6],
    "xyz_path": "/abs/path/to/scan_optimized.xyz",
    "family": "COCC",
    "conformer": "TXT (t,g+,t)"
  }
}
```

- `scanned_atoms` — 1-based atom IDs of the scanned quartet, matching `molecule.data`.
- `xyz_path` — multi-frame xyz, one frame per scan step, same atom order as `molecule.data`.
- `family` — the coefficient family this scan belongs to. At most 2 distinct values.
- `conformer` — 3-part label `"(D1,D2,D3)"`; `D1` and `D3` of the same class (`t`/`g`) marks the path symmetric, which selects mirror repair in stage 01.

Outputs, under `<MOL_DIR>/run/` (= `<RUN_ROOT>`):

```
MANIFEST.json
00_inputs/            molecule.data, topology.json, dft_scans/, dft_scans_repaired/
01_dft_outlier_audit/ REPORT.md, plots/, corrections.json, diagnosis_<scan>.md
02_lammps_initial_scan/ REPORT.md, plots/, submit_specs.json, job_ids.json, sweep_results.csv, best_choices.json
Fitting/              REPORT.md, plots/, candidates.json
04_verification/      phase1|phase2|phase3/{submit_specs.json, job_ids.json, ranking.json, plots/}, winners.json
05_Ordering_test/     REPORT.md, plots/, all_specs.json, ordering.json
all_plots/            flat copy of every PNG
```

The final deliverable is the coefficient list in `Fitting/candidates.json` for the
`(scan, half)` pair that wins stage 04 and passes stage 05.

## Procedure

Hard rules that apply to every step below:

1. NEVER pass `--no-interactive` to any stage script unless the user typed those exact words in chat. NEVER set `DIHFIT_ALLOW_AUTOPILOT`. NEVER pipe `yes`, `printf 'y\n'`, or any input into a stage script.
2. Every stage script writes all of its artifacts, then calls an interactive gate that reads stdin. In a non-interactive shell that gate raises `EOFError` AFTER printing a `GATE:` banner. A traceback that appears AFTER the `GATE:` banner means the stage SUCCEEDED. A traceback with no `GATE:` banner means the stage FAILED.
3. After each stage: print the stage's `REPORT.md` path and `plots/` path to chat, then STOP. Do not start the next stage until the user replies `next` / `ok` / `go`.
4. Do not run `scripts/run_all.py` (see Failure modes).
5. `--mode prepare` and `--mode submit` are stdlib-only: run them directly on the login node.
   Stage 01, stage 03 and every `--mode collect` import numpy + matplotlib: run them through
   `"$SKILL/scripts/on_node.sh" <script> --run-root "$RUN_ROOT" [args]`, which submits a
   short SLURM job, waits for it, prints its output and deletes its log.

Set these once per session:

```bash
MOL_DIR=<absolute path to the molecule directory>
RUN_ROOT=$MOL_DIR/run
SKILL="$MOLAGENT_PKG_ROOT/skills/dihedral-fit-pipeline"
```

### Step 0 — Decide the entry point

Run:

```bash
ls "$MOL_DIR"; ls "$MOL_DIR"/dft_scans_raw 2>/dev/null | head
```

- If `dft_scans_raw/` contains at least one `*_pes.csv` -> skip to Step 4.
- Else -> the DFT scans must be generated first; continue to Step 1.

CHECK: `$MOL_DIR/paths_meta.json` exists.
ON FAIL: stop and ask the user: "paths_meta.json is missing. For each scan I need `scanned_atoms`, `xyz_path`, `family`, `conformer`. Provide the file or the values." Do not invent metadata.

### Step 1 — Topology report and proposed scan list (from-scratch path only)

```bash
python3 "$SKILL/scripts/00a_topology_report.py" --mol-dir "$MOL_DIR"
```

CHECK: `$MOL_DIR/results_pipeline/00_topology/dihedrals_proposed.json` and `REPORT.md` exist.
ON FAIL (`ERROR: no molecule.{mol2,data,lmp} found`): stop, ask the user for the molecule file.
ON FAIL (`already populated`): re-run with `--force` only after the user approves overwriting.

CHECK: `dihedrals_proposed.json` `approved_dihedrals_for_scan` is a non-empty list of 4-atom quartets.
ON FAIL (empty list): the molecule has rings — stage 00a proposes quartets only for ring-free
molecules. Do NOT run Step 2; ask the user for the explicit `a-b-c-d` quartets and write them
into `approved_dihedrals_for_scan`.
ON FAIL (`structure-analyze failed: ...`): report the stderr and stop; do not hand-write the
topology JSON.

Report `REPORT.md` to the user and ask verbatim: "Approve the proposed dihedral list, or edit
`approved_dihedrals_for_scan` in dihedrals_proposed.json?" Allowed answers: `approve` / `edited` / `stop`.

### Step 2 — Generate Gaussian scan inputs (from-scratch path only)

```bash
python3 "$SKILL/scripts/00b_gaussian_setup.py" --mol-dir "$MOL_DIR"
```

Each approved quartet gets `results_pipeline/00_gaussian/<a-b-c-d>/{scan.gjf,submit.slurm}`,
pre-rotated so the scanned dihedral starts at 0.0 deg, with footer `D a b c d S 36 10.000000`
(37 points, 10 deg step).

CHECK: `results_pipeline/00_gaussian/manifest.json` exists, its `jobs` list is non-empty and
its length equals the number of approved quartets, and for every job in it
`|starting_phi| < 0.05` deg.
ON FAIL (`gaussian_template.gjf` missing): stop and ask the user for the template header.
ON FAIL (`starting_phi` not ~0): stop and report; the scan grid will not land on 0,10,20,... .

Before submitting, patch `submit.slurm` partition/qos/account/walltime and the Gaussian
`module load` / scratch-dir lines to the `runner.slurm.*` and `cluster.*` values (they are
written with fixed values). Show the user the diff and ask: "Submit these N Gaussian jobs?"
Allowed answers: `yes` / `no`.

### Step 3 — Submit, wait, collect the Gaussian scans (from-scratch path only)

```bash
python3 "$SKILL/scripts/00c_gaussian_submit.py" --mol-dir "$MOL_DIR" --mode submit
JIDS=$(python3 -c "import json,sys; print(','.join(j['job_id'] for j in json.load(open(sys.argv[1]))))" \
    "$MOL_DIR/results_pipeline/00_gaussian/job_ids.json")
squeue -h -j "$JIDS" | wc -l          # repeat until it prints 0
python3 "$SKILL/scripts/00c_gaussian_submit.py" --mol-dir "$MOL_DIR" --mode collect
```

CHECK: `collect_summary.json` lists every job with `"status": "complete"` and `n_steps` >= 36.
ON FAIL (`missing log`): read `<job dir>/slurm-*.out`, report the error, stop.
ON FAIL (`no completed steps`): read `<job dir>/scan.log` for the Gaussian error, report, stop.
ON FAIL (`n_steps` < 36): the scan terminated early; report the step count and stop.

Then copy each `results_pipeline/00_gaussian/<a-b-c-d>/scan_pes.csv` to
`$MOL_DIR/dft_scans_raw/<scan_name>_pes.csv`, giving every scan a UNIQUE `<scan_name>`
(stage 00 globs `*_pes.csv` and the file stem becomes the `paths_meta.json` key; copying
without renaming overwrites all but one scan). Then write `paths_meta.json` pointing
`xyz_path` at each job's `scan_optimized.xyz`. Ask the user for the `family` and
`conformer` label of each scan; do not guess them.

### Step 4 — Stage 00: run-root setup, topology, DFT ingest

```bash
python3 "$SKILL/scripts/00_topology.py" \
    --run-root "$RUN_ROOT" \
    --data "$MOL_DIR/molecule.data" \
    --dft-scans "$MOL_DIR/dft_scans_raw" \
    --key-dihedrals "1-2-5-6,2-5-6-9" \
    --paths-meta "$MOL_DIR/paths_meta.json" \
    --hold-dihedrals "<a-b-c-d,...>"
```

`--hold-dihedrals` lists non-scanned dihedrals that every LAMMPS scan holds at their DFT
starting angle, so the LAMMPS path keeps the DFT conformer. For a ring-free molecule the
backbone dihedrals are already held and the flag can be left out. For a ring-bearing molecule
nothing else is held without it: ask the user which inter-ring dihedrals to hold; do not
choose them. Each quartet must be a dihedral of `molecule.data`.

`--key-dihedrals AUTO` is allowed ONLY when the molecule has no rings. If
`MANIFEST.json.n_rings > 0`, explicit `a1-a2-a3-a4` quartets are mandatory (the script
exits with `Auto-detect of inter-ring dihedral quadruplets not yet implemented`).

CHECK: `$RUN_ROOT/MANIFEST.json` exists; `key_dihedrals` is non-empty; `dft_scans` lists
every input CSV.
ON FAIL (`run_root ... is not empty`): ask the user "Overwrite the existing run at $RUN_ROOT?"
Allowed answers: `overwrite` (re-run with `--force`) / `new path` / `stop`.
ON FAIL (`no *_pes.csv files`): the DFT directory has the wrong file suffix; report and stop.

### Step 5 — Stage 01: DFT outlier audit and repair

```bash
"$SKILL/scripts/on_node.sh" 01_dft_outlier_audit.py --run-root "$RUN_ROOT"
```

Each anomaly's candidates are the point and its two neighbours (`i-1, i, i+1`). Repair uses
the ORIGINAL energies: mirror `E(360-phi)` for a symmetric conformer, neighbour mean
otherwise. All numeric thresholds (curvature, drift zone, extrapolation, closure window) are
in Defaults below.

CHECK: `$RUN_ROOT/00_inputs/dft_scans_repaired/` contains one `.csv` per input scan, and
`$RUN_ROOT/01_dft_outlier_audit/REPORT.md` exists.
ON FAIL (`no DFT scans in 00_inputs/dft_scans/`): re-run Step 4.
ON FAIL (traceback before the `GATE:` banner): read the traceback; a `KeyError` on an atom ID
means `paths_meta.scanned_atoms` does not match `molecule.data` numbering — stop and ask the user.
ON FAIL (a scan has no `.csv` in `dft_scans_repaired/` and no traceback appeared): that CSV's
header does not match the schema in Inputs; fix the header, then re-run Step 4 and Step 5.

Report to the user: `REPORT.md`, `plots/`, and every `diagnosis_<scan>.md` whose
`drift_zone_overlap` is `yes`. A drift-zone overlap means the DFT geometry structurally
rearranged; say so explicitly and ask whether to re-run that DFT scan with the drifting
dihedral restrained. Allowed answers: `accept repair` / `rerun dft` / `skip repair`
(-> re-run this step with `--no-repair-drift-zone`).

### Step 6 — Stage 02: LAMMPS T x K robustness sweep

Three separate commands. Do not use `--mode auto` (it blocks in a foreground poll loop).

```bash
python3 "$SKILL/scripts/02_lammps_initial_scan.py" --run-root "$RUN_ROOT" --mode prepare
```

This zeros every dihedral type passing through each key central bond (the `LAMMPS_zero`
baseline), replaces the coordinates with DFT frame 0 of each path, restrains every
non-scanned dihedral listed in `topology.json` `heavy_atom_backbone_dihedrals` or in
`--hold-dihedrals` at its frame-0 value, and writes one
directory per `(path, T_init, K_max)` combination: 4 temperatures x 5 restraint constants =
20 jobs per path. Each job runs one LAMMPS minimisation per DFT scan point, at the DFT angle.

CHECK: `02_lammps_initial_scan/submit_specs.json` `specs` length == n_paths * 20.
ON FAIL (`[WARN] no xyz for <name>`): that path was skipped; fix `paths_meta.xyz_path` and re-run.
ON FAIL (`opls.in render failed validation`): stop and report the listed issues; do not edit the template.
CHECK (stdout): for every path the `[prepare] <scan>: ... other-key-dihedral targets: [...]`
list is non-empty.
ON FAIL (the list is `[]`): no non-scanned dihedral is held during the scan, so neighbouring
torsions can flip away from the DFT conformer. Ask the user: "Which non-scanned dihedrals
should every LAMMPS scan hold? (re-run Step 4 with --hold-dihedrals), or continue with only
the scanned dihedral restrained?" Allowed answers: the quartets / `continue` / `stop`.

Then patch the generated job scripts — every `(path, T, K)` directory got the same fixed
template:

```bash
grep -h -e '--partition' -e '--account' -e '--qos' -e '--time' -e 'module load' -e 'LMP=/' \
    "$RUN_ROOT"/02_lammps_initial_scan/*/submit.slurm | sort -u
```

CHECK: every printed line matches the resolved `runner.slurm.*`, `cluster.module_load_cmd` +
`binaries.lammps_module`, and `binaries.lammps` / `binaries.lammps_fallback` values.
ON FAIL: rewrite those lines in every `submit.slurm` under the stage directory
(`find "$RUN_ROOT/02_lammps_initial_scan" -name submit.slurm`), show the user the diff, and
ask: "Submit these N LAMMPS jobs?" Allowed answers: `yes` / `no`.
Stages 04 (phase 1/2/3) and 05 write the same template — repeat this patch after every
`--mode prepare`.

```bash
python3 "$SKILL/scripts/02_lammps_initial_scan.py" --run-root "$RUN_ROOT" --mode submit
```

CHECK: `job_ids.json` length == `submit_specs.json` `specs` length.
ON FAIL (`[submit ERROR]`): read the stderr line; if it names account/partition/qos, apply the
Dependencies rule and stop.

```bash
JIDS=$(python3 -c "import json,sys; print(','.join(j['job_id'] for j in json.load(open(sys.argv[1]))))" \
    "$RUN_ROOT/02_lammps_initial_scan/job_ids.json")
squeue -h -j "$JIDS" | wc -l          # repeat until it prints 0
"$SKILL/scripts/on_node.sh" 02_lammps_initial_scan.py --run-root "$RUN_ROOT" --mode collect
```

CHECK: `best_choices.json` has one entry per path; `sweep_results.csv` has no row whose
`status` is `MISSING new.txt` or `EMPTY new.txt`.
ON FAIL (some rows not `ok`, but each path still has >= 1 `ok` row): report the count of failed
`(T,K)` cells to the user and continue.
ON FAIL (a path has ZERO `ok` rows): read `<that path dir>/slurm-*.out` and `1.out`; report the
LAMMPS error and stop. `bond atoms missing` means the temperature was too high — ask the user
whether to re-run prepare with a lower `--t-init` list.

### Step 7 — Stage 03: fit nharmonic candidates

```bash
"$SKILL/scripts/on_node.sh" 03_fit.py --run-root "$RUN_ROOT"
```

Per scan: residual = DFT(repaired) - LAMMPS_zero(best T,K from stage 02). The `nharmonic`
form `E = sum A_n cos^n(phi)` is mirror-symmetric about 180 deg, so an asymmetric DFT surface
cannot be fitted in one pass. Two candidates are produced and BOTH are kept: `half_A` fitted
on `[0,180]`, `half_B` fitted on `[180,360]`, each evaluated over the full range. N is chosen
by elbow: sweep N from 4 upward and stop at the first N whose next-N RMSE improvement is
< 0.02 kcal/mol, extending to at most N = 15 while the improvement stays >= 0.02.

CHECK: `Fitting/candidates.json` exists and each family holds exactly `2 * n_scans_in_family`
candidates; `Fitting/REPORT.md` exists.
ON FAIL (`missing .../best_choices.json`): re-run Step 6 collect.
ON FAIL (`[skip] <key>: no new.txt`): the winning `(T,K)` directory has no result; re-run Step 6.
ON FAIL (`[skip] <key>: empty DFT csv`): re-run Step 5.

Report `plots/fit_overlay_<scan>.png` and `plots/rmse_vs_n_<scan>_half{A,B}.png` to the user.

### Step 8 — Stage 04: verification replay, phase 1 (terminal family)

The terminal family is auto-selected as the key dihedral whose end atoms have the lowest
heavy-atom degree; the other is the internal family. Both are printed by the script — copy
those two lines into chat.

```bash
python3 "$SKILL/scripts/04_verification.py" --run-root "$RUN_ROOT" --phase 1 --mode prepare
python3 "$SKILL/scripts/04_verification.py" --run-root "$RUN_ROOT" --phase 1 --mode submit
JIDS=$(python3 -c "import json,sys; print(','.join(j['job_id'] for j in json.load(open(sys.argv[1]))))" \
    "$RUN_ROOT/04_verification/phase1/job_ids.json")
squeue -h -j "$JIDS" | wc -l          # repeat until it prints 0
"$SKILL/scripts/on_node.sh" 04_verification.py --run-root "$RUN_ROOT" --phase 1 --mode collect
```

Each terminal candidate is plugged into the same zeroed baseline as stage 02 (internal family
left at zero) and replayed over every terminal-family path. Ranking key is `max_rmse` = the
worst per-path RMSE vs DFT. Winners are all candidates within 0.10 kcal/mol of the best
`max_rmse`.

CHECK: `04_verification/phase1/ranking.json` exists and at least one row has `"is_winner": true`.
ON FAIL (`no candidates for terminal family <F>`): `paths_meta.family` does not match what
stage 03 wrote; print `Fitting/candidates.json` keys and stop.
ON FAIL (a row's `max_rmse` is `Infinity`): that candidate's scans produced no `new.txt`; read
`<dir>/slurm-*.out` and stop.

### Step 9 — Stage 04 phase 2 (internal family)

Only run if the molecule has a second key dihedral. Requires phase 1 `ranking.json`.

```bash
python3 "$SKILL/scripts/04_verification.py" --run-root "$RUN_ROOT" --phase 2 --mode prepare
python3 "$SKILL/scripts/04_verification.py" --run-root "$RUN_ROOT" --phase 2 --mode submit
JIDS=$(python3 -c "import json,sys; print(','.join(j['job_id'] for j in json.load(open(sys.argv[1]))))" \
    "$RUN_ROOT/04_verification/phase2/job_ids.json")
squeue -h -j "$JIDS" | wc -l          # repeat until it prints 0
"$SKILL/scripts/on_node.sh" 04_verification.py --run-root "$RUN_ROOT" --phase 2 --mode collect
```

The rank-1 terminal candidate is held fixed; each internal candidate is replayed over every
internal-family path. Same 0.10 kcal/mol winner tolerance.

CHECK: `04_verification/phase2/ranking.json` exists with at least one `"is_winner": true`.
ON FAIL (`no candidates for internal family <F>`): same action as Step 8.

### Step 10 — Stage 04 phase 3 (crosscheck)

```bash
python3 "$SKILL/scripts/04_verification.py" --run-root "$RUN_ROOT" --phase 3 --mode prepare
python3 "$SKILL/scripts/04_verification.py" --run-root "$RUN_ROOT" --phase 3 --mode submit
JIDS=$(python3 -c "import json,sys; print(','.join(j['job_id'] for j in json.load(open(sys.argv[1]))))" \
    "$RUN_ROOT/04_verification/phase3/job_ids.json")
squeue -h -j "$JIDS" | wc -l          # repeat until it prints 0
"$SKILL/scripts/on_node.sh" 04_verification.py --run-root "$RUN_ROOT" --phase 3 --mode collect
```

Rank-1 terminal coefficients plus each phase-2 winner are plugged in together, and the
TERMINAL paths are rescanned. This proves the chosen internal coefficients do not shift the
terminal surface.

CHECK: `04_verification/phase3/summary.json` exists.
DECISION: for every row, if `max_diff_vs_phase1 > 0.5` kcal/mol, report that internal candidate
as coupled and ask the user: "Internal candidate c<NN> shifts the terminal PES by <x> kcal/mol.
Drop it from the winner set, or keep it?" Allowed answers: `drop` / `keep`.

`winners.json` and `04_verification/REPORT.md` are written only when a single interactive run
reaches the end of the script with every gate approved. Their absence is not an error — the
`phase1/ranking.json` and `phase2/ranking.json` files are the authoritative winner records and
are what stage 05 reads.

### Step 11 — Stage 05: cross-path energetic ordering test

```bash
python3 "$SKILL/scripts/05_ordering_test.py" --run-root "$RUN_ROOT" --mode prepare
python3 "$SKILL/scripts/05_ordering_test.py" --run-root "$RUN_ROOT" --mode submit
JIDS=$(python3 -c "import json,sys; print(','.join(j['job_id'] for j in json.load(open(sys.argv[1]))))" \
    "$RUN_ROOT/05_Ordering_test/job_ids.json")
squeue -h -j "$JIDS" | wc -l          # repeat until it prints 0
"$SKILL/scripts/on_node.sh" 05_ordering_test.py --run-root "$RUN_ROOT" --mode collect
```

Every (terminal winner x internal winner) combination is run over ALL paths of BOTH families.
Existing phase-2 and phase-3 scans are reused when the terminal index equals the phase-1 rank-1
index. Each family's paths are ranked by their minimum PE and the LAMMPS ordering is compared
to the DFT ordering.

CHECK: `05_Ordering_test/ordering.json` exists.
DECISION, in this order:
1. If at least one combo has `terminal_match == true` AND `internal_match == true` -> that combo is the FINAL answer. If more than one qualifies, pick the one whose terminal candidate has the lowest phase-1 `max_rmse`.
2. If no combo matches in both families -> STOP. Do not ship coefficients. Report `plots/DFT_<family>_ordering.png` next to `plots/LAMMPS_<combo>__<family>.png` and ask the user: "No coefficient combination reproduces the DFT conformer ordering. Re-run with more DFT paths, accept an ordering-violating fit, or stop?" Allowed answers: `more paths` / `accept anyway` / `stop`.

ON FAIL (`FileNotFoundError` on `phase2/ranking.json`): run Step 9 first.

### Step 12 — Deliver

Extract the winning coefficient list from `Fitting/candidates.json` — match on
`family`, `scan`, and `half` of the winning combo — and give the user, for each family:
the `family` name, the atom quartet, `N`, and the coefficient list in `nharmonic` order
(`A_0 A_1 ... A_{N-1}`), plus the `Dihedral Coeffs` line to paste into their data file.
Do not write these into the user's production data file unless asked.

## Defaults

| knob | default | override |
|---|---|---|
| key-dihedral detection | `AUTO` (ring-free molecules only) | `00_topology.py --key-dihedrals "a-b-c-d,..."` |
| run-root must be empty | enforced | `00_topology.py --force` |
| LAMMPS scan angles | the DFT scan's `actual_phi_deg` values, in step order | none |
| Gaussian scan footer | `S 36 10.000000` (37 points) | edit `gaussian_template.gjf` / the approved list |
| outlier curvature threshold | `max(5.0 * MAD, 1.0)` kcal/mol | none — hardcoded in the stage script |
| extrapolation-residual flag | > 3.0 kcal/mol | none |
| drift-zone threshold | > 30 deg from step 0 | none |
| repair inside a drift zone | repair + flag | `01_dft_outlier_audit.py --no-repair-drift-zone` |
| closure auto-fix window | symmetric AND gap < 0.3 kcal/mol; never above 1.0 | none |
| `T_init` sweep | `20,50,100,200` K | `02_lammps_initial_scan.py --t-init "..."` |
| `K_max` sweep | `500,1000,2000,3000,4000` | `02_lammps_initial_scan.py --k-max "..."` |
| LAMMPS electrostatics | single molecule, non-periodic shrink-wrapped box (`boundary s s s`), `lj/cut/coul/cut 12.5 30.0`: LJ cutoff 12.5 Å, Coulomb over every atom pair up to 30 Å | `LJ_CUTOFF_A`, `COUL_CUTOFF_A` in `scripts/lib/lammps_runner.py` |
| restraints on non-scanned backbone dihedrals | on, held through the T=0 hold and the minimize; applies to `heavy_atom_backbone_dihedrals` plus `--hold-dihedrals`; inactive when both are empty | `--restraint-mode fit-only` (removes them at T=0) or `--no-other-restraints` |
| restraint target convention | `fix restrain dihedral` uses `E = K[1+cos(n*phi - d)]`, whose minimum is at `phi = d + 180`, so the template writes `d = ((target_deg + 180 + 180) mod 360) - 180` | none |
| parallel stage-02 variant directory | none | `02_lammps_initial_scan.py --stage-suffix _tag` |
| best-scan selection | lowest cyclic RMS `d2E`, tie-break lowest `max|d2E|` | edit `best_choices.json` before Step 7 |
| N sweep | 4..10, extend to 15 while RMSE gain >= 0.02 kcal/mol | none |
| half-range candidates | both A `[0,180]` and B `[180,360]` kept | none |
| verification `T_init` / `K_max` | 20 K / 500 | none (not exposed on the CLI) |
| co-winner tolerance | 0.10 kcal/mol of the best `max_rmse` | none |
| SLURM poll interval | 30 s (stages 02/04/05), 60 s (stage 00c) | none |
| LAMMPS job resources | 1 node, 1 task, 4 GB, 02:00:00 | none |
| stage script mode | `auto` (prepare+submit+wait+collect) | always pass `--mode prepare` / `submit` / `collect` explicitly |

## Limits

- At most **2** dihedral families (terminal + internal). With 3 or more distinct `family` values, phases 2/3 and stage 05 pair only the first and last ordered quartets — refuse and tell the user.
- With exactly **1** key dihedral, only phase 1 runs; stages 04 phase 2/3 and 05 cannot run. Say so before starting.
- 1-D `nharmonic` cannot represent coupling between two torsions (e.g. an OCCO x COCC gauche-effect inversion). If stage 04 `max_rmse` stays above ~4 kcal/mol for every candidate, stop and tell the user a 2-D cross term or CMAP is required — that is out of scope for this skill.
- Stage 00b reads coordinates from `molecule.mol2` only. It assigns element symbol `C` to every atom of a `.data`/`.lmp` file, which silently produces an all-carbon Gaussian input. If only a `.data` file exists, refuse stage 00b and ask the user for a mol2.
- Stage 00c maps atomic numbers to symbols for H, C, N, O, F, S only; any other element becomes `X` in `scan_optimized.xyz`. Refuse the 00b/00c path for molecules containing other elements.
- Outlier detection is a local-smoothness test. A scan with genuine multi-basin DFT jumps must be cleaned manually before Step 5; do not raise the thresholds to hide them.
- Every LAMMPS scan treats one molecule in vacuum, matching the gas-phase DFT scan: a
  non-periodic shrink-wrapped box and plain Coulomb with a 30 Å cutoff. Prepare measures the
  molecule's largest atom-atom distance and requires it to be below 30 Å.
- Never run LAMMPS, Gaussian, or the SLURM job scripts directly on the login node; every scan goes through `sbatch`.
- `topology.json` `heavy_atom_backbone_dihedrals` is populated only for ring-free molecules.
  For a ring-bearing molecule, stages 02/04/05 hold only the scanned dihedral plus
  `--hold-dihedrals`, and stage 01's drift cross-link falls back to the `--key-dihedrals` quartets.
- The generated `opls.in` writes its own style lines (`boundary s s s`,
  `lj/cut/coul/cut 12.5 30.0`, `pair_modify mix geometric`, `special_bonds lj/coul 0.0 0.0 0.5`,
  `dihedral_style nharmonic`, `improper_style harmonic`) and the stage-01 thresholds are
  compiled in; `lammps_defaults.*` and `skills.dihedral_fit_pipeline.outlier_*` are NOT read.
  The fitted coefficients go into production runs that use PPPM: the charges, LJ parameters,
  mixing rule and `special_bonds` must match production; the Coulomb method may differ.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `structure-analyze failed: ...` / `ERROR: structure-analyze produced no JSON` | sibling `structure-analyze` skill missing from the package tree, or the molecule file is unparseable | report the stderr and stop; never hand-write `topology.json` |
| `approved_dihedrals_for_scan` is `[]` after Step 1 | ring-bearing molecule; 00a proposes quartets only for ring-free molecules | get explicit quartets from the user before Step 2 |
| `[prepare] <scan>: ... other-key-dihedral targets: []` | ring-bearing molecule run without `--hold-dihedrals` | ask the user which dihedrals to hold; re-run Step 4 with `--hold-dihedrals` |
| a scan is missing from `dft_scans_repaired/` with no traceback | raw CSV header does not match the required column names | fix the header, re-run Step 4 then Step 5 |
| `EOFError` / `input(): lost sys.stdin` printed after a `GATE:` banner | the stage completed and hit its interactive review gate in a non-interactive shell | expected; verify the stage's CHECK, report `REPORT.md` + `plots/` to the user, wait for `next` |
| `HARD STOP: --no-interactive was passed but DIHFIT_ALLOW_AUTOPILOT ...`, exit code 2 | a stage was launched with `--no-interactive` | remove the flag and re-run; never set the env var |
| `run_all.py` aborts at `03_fit.py` with `unrecognized arguments: --mode auto` | the dispatcher passes a flag `03_fit.py` does not accept | run each stage individually as in this procedure |
| `ERROR: run_root '<p>' is not empty` | previous run present | ask the user, then `--force` or a fresh `--run-root` |
| `Auto-detect of inter-ring dihedral quadruplets not yet implemented` | `--key-dihedrals AUTO` on a ring-bearing molecule | re-run Step 4 with explicit `a-b-c-d` quartets |
| `[WARN] no xyz for <name>; skipping path-specific structure` | `paths_meta.xyz_path` missing or wrong | fix `paths_meta.json`, re-run Step 4 and Step 6 prepare |
| `opls.in render failed validation` | an unsubstituted token or malformed `fix`/`unfix` line in the rendered input | stop and report the listed issues verbatim |
| stage-02 row status `MISSING new.txt` for a whole path | the SLURM job died | read `<dir>/slurm-*.out` and `<dir>/1.out`; report the LAMMPS error |
| LAMMPS log says `bond atoms missing` | `T_init` too high for that molecule | re-run Step 6 prepare with a lower `--t-init` list |
| `[submit ERROR] ... Invalid account or partition` | job script values do not match `runner.slurm.*` | stop, report stderr, ask for the correct values |
| `ERROR: largest atom-atom distance ... is not below the 30.0 A Coulomb cutoff` at Step 6 prepare | the molecule is larger than the Coulomb cutoff | ask the user which cutoff to use, set `COUL_CUTOFF_A` in `scripts/lib/lammps_runner.py` to it, re-run Step 6 prepare |
| stage-03 `[skip] ... no new.txt` | the `(T,K)` winner directory has no result | re-run Step 6 submit/collect |
| `ERROR: no candidates for terminal/internal family <F>` | `paths_meta.family` does not match a key in `Fitting/candidates.json` | print the candidate keys, fix `paths_meta.json`, re-run from Step 4 |
| a candidate's `max_rmse` is `Infinity` | none of its replay scans produced `new.txt` | read that candidate's `slurm-*.out`, report, stop |
| no combo passes the stage-05 ordering test | the fitted coefficients invert the DFT conformer ordering | STOP; do not ship coefficients; ask the user (Step 11 decision 2) |
