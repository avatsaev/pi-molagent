---
name: polymer-csp
description: Polymer crystal structure prediction (CSP) from ONE monomer mol2 plus the two terminal capping H atom IDs. Builds a dimer to get a polymer-environment OPLS force field, enumerates backbone packing cells, populates sidechain conformers, relaxes candidates with LAMMPS, ranks by OPLS energy-per-atom, dedupes to distinct basins, relaxes with two-tier VASP (PBE+D3-BJ), runs an adversarial recall gate, and simulates GIWAXS patterns (scored against a measured image only if one is supplied). Use when the user says "crystal structure prediction", "CSP", "polymer crystal", "predict the packing", "polymorph search", "crystal_v2 pipeline", or asks which polymorph of a conjugated polymer is most stable.
---

# polymer-csp

Produces, under one working directory: a polymer-environment OPLS force field, an
energy-ranked list of distinct predicted crystal packings, VASP(PBE+D3-BJ)-relaxed
CONTCARs for the top candidates, a recall-gate verdict, and simulated GIWAXS patterns.

## When to use

- User asks to predict / search / rank the crystal packing or polymorphs of a
  conjugated polymer from a monomer.
- User names the CSP pipeline, the recall gate, or asks "which packing is lowest
  energy" for a polymer.
- Do NOT use to parameterize one small molecule → `ligpargen-from-mol`.
- Do NOT use to build a finite polymer chain or a bulk amorphous cell →
  `polymer-builder`, then `opls-pipeline`.
- Do NOT use for a non-conjugated polymer, a monomer with ring-containing
  sidechains, or a monomer with > 6 backbone ring systems → see **Limits**.

## Dependencies

No script in this skill reads molagent.json; each value below is embedded in the listed
file. On a mismatch, act per **Failure modes**.

| need | molagent.json key | resolved via |
|---|---|---|
| scheduler account + partition (+ qos for the stage-04 jobs) | `runner.slurm.{account,default_partition,qos}` | `#SBATCH` lines in `PIPELINE/stage06_dedupe/run_dedupe.sh`, `PIPELINE/stage09_recall_gate/run_recall.sh`, `scripts/step08_giwaxs/run_giwaxs.sh`, `scripts/step07_vasp/run_template.sh`, `scripts/step01_ff/07_verify.py`; `--account/--partition/--qos` defaults in `scripts/step04_lammps/02_setup_jobs.py` and the inline `sbatch` in `scripts/step04_lammps/00_run_step04.sh` |
| LAMMPS module + `lmp_mpi` | `binaries.lammps_module`, `binaries.lammps` | `module load` line in the job template of `scripts/step04_lammps/02_setup_jobs.py` and in `scripts/step01_ff/07_verify.py` |
| LAMMPS relax protocols | — | protocol templates in `scripts/step04_lammps/protocols/` |
| VASP modules + `vasp_std` + HDF5 pin | no key — embedded | `module load` and `LD_LIBRARY_PATH` lines in `scripts/step07_vasp/run_template.sh` |
| POTCAR library | no key — embedded | `PP_DIR` in `PIPELINE/stage07_vasp/run_vasp.py` |
| BOSS + LigParGen | `ligpargen.*` | resolved by the sibling skill `ligpargen-from-mol`, called from `scripts/step01_ff/03_opls_on_dimer.sh` |
| python env with numpy + pymatgen + pygidsim | no key — embedded | conda profile + env activated inside `run_dedupe.sh`, `run_recall.sh`, `run_giwaxs.sh`, `scripts/step04_lammps/00_run_step04.sh` |
| sibling skills `structure-analyze`, `polymer-builder`, `opls-pipeline`, `ligpargen-from-mol` | — | `$MOLAGENT_PKG_ROOT/skills/<name>/scripts`, embedded in `scripts/step01_ff/{01_structure_analyze.sh,02_build_dimer.sh,03_opls_on_dimer.sh}`; they ship with this package |

## Inputs / outputs

Inputs — create `<workdir>/input/` containing exactly:

| file | content |
|---|---|
| `input/polymer.mol2` | ONE monomer repeat unit, explicit hydrogens, ≤ 500 atoms |
| `input/config.json` | `polymer_name`, `mol2_path`, `head_atom_id`, `tail_atom_id` |
| (optional) experimental GIWAXS `.png` | absolute path, passed with `--exp-image` |

`head_atom_id` / `tail_atom_id` are the 1-indexed IDs of the two **terminal capping H
atoms** — the hydrogens removed to propagate the chain. Give the H atoms, never the
parent heavy atoms; the heavy anchor is auto-detected from the bond graph.

Outputs, relative to `<workdir>`:

| path | content |
|---|---|
| `01_ff_generation/final/polymer.data` | polymer-environment OPLS LAMMPS data |
| `02_backbone/{summary.csv,data/,mol2/}` | enumerated packing cells |
| `03_sidechain/method_A/summary_index.csv` | sidechain conformers per cell |
| `04_lammps/results.csv` | PE / VOL / DENSITY per relaxed candidate |
| `05_opls_screen/{leaderboard.csv,topN.csv}` | ranked by `e_at = PE/n_atoms` |
| `06_dedupe/{distinct.csv,DEDUPE_REPORT.md}` | distinct basins |
| `07_vasp/loose/results_loose.csv`, `07_vasp/tight/results_tight.csv` | DFT energies |
| `09_recall_gate/{recall_results.json,recall_table.md}` | PASS / FAIL verdict |
| `08_giwaxs/per_struct/<gid>/pattern.png`, `08_giwaxs/REPORT.md` | patterns; REPORT.md only with `--exp-image` |
| `OVERVIEW.md` | full funnel accounting |

## Procedure

Set these once, before any other command. Every later command uses `$WD`, so
assign it first or they run against an empty path:

```bash
SKILL_DIR="$MOLAGENT_PKG_ROOT/skills/polymer-csp"
WD=<absolute path to the working directory>
mkdir -p "$WD" && cd "$SKILL_DIR"
echo "WD=$WD"; echo "SKILL_DIR=$SKILL_DIR"
```

CHECK: `WD=` and `SKILL_DIR=` both print a non-empty absolute path, and `$WD`
exists.
ON FAIL: `WD=` empty → assign it explicitly; do not run any later step until it
prints a path.

Every command below is run from `$SKILL_DIR`. Each stage command is resumable and
blocks until its SLURM jobs finish (hours to days for stages 6–10).

Launch each stage command in the background and poll it; never re-launch a stage whose
log is still growing:

```bash
mkdir -p "$WD/logs"
nohup <stage command> > "$WD/logs/<stage>.log" 2>&1 &
echo $! > "$WD/logs/<stage>.pid"
# poll:
kill -0 $(cat "$WD/logs/<stage>.pid") 2>/dev/null && tail -5 "$WD/logs/<stage>.log"
```

The stage is finished when `kill -0` fails; apply that stage's CHECK to its log.

### 1. Create the working directory and config

```bash
mkdir -p "$WD/input"
cp <user monomer>.mol2 "$WD/input/polymer.mol2"
cp templates/config.template.json "$WD/input/config.json"
# then edit polymer_name, head_atom_id, tail_atom_id in "$WD/input/config.json"
```

CHECK: `python3 -c "import json;c=json.load(open('$WD/input/config.json'));print(c['head_atom_id'],c['tail_atom_id'])"` prints two different non-zero integers.
ON FAIL: stop and ask the user: "Give the 1-indexed atom IDs of the two terminal capping H atoms in polymer.mol2 (head and tail)." Allowed answer: two integers. Do not guess them.

### 2. Gate 00 — confirm Head/Tail (blocking)

```bash
python3 PIPELINE/lib/confirm_ht.py "$WD"
```

This exits 2 by design and prints the resolved HEAD and TAIL atoms.
CHECK: both printed lines show `type=H`.
ON FAIL (`type` is not H, or "not in mol2", or "head_atom_id == tail_atom_id"): stop; ask the user for corrected IDs and repeat step 2.
Then show the two printed lines to the user and ask verbatim: "Confirm HEAD and TAIL above are the terminal capping H atoms — proceed? (yes / no)". `yes` → step 3. `no` → stop and wait for corrected IDs.

### 3. Stage 01 — force field from a dimer

```bash
bash PIPELINE/RUN_PIPELINE.sh "$WD" --confirm-ht --from ff --to ff
```

CHECK: `$WD/01_ff_generation/verification/STATUS.json` has `"status": "PASS"` (gates G1–G6).
ON FAIL: read `$WD/01_ff_generation/verification/REPORT.md` and the failing sub-stage's `STATUS.json`; report the failing gate to the user and stop. Do not proceed with a FAIL force field.
ALSO REPORT: `python3 -c "import json;print(json.load(open('$WD/01_ff_generation/opls_dimer/STATUS.json'))['charge_warning'])"`.
If the printed text starts with `fragmented path`, tell the user the dimer was
parameterized in fragments, so the CM1A-LBCC charges are fragment-derived, and offer the
`dft-charges` skill before a production VASP/GIWAXS run. If it starts with `whole path`,
say nothing further.

### 4. Stage 02 — backbone packing cells

```bash
bash PIPELINE/RUN_PIPELINE.sh "$WD" --from backbone --to backbone
```

CHECK: `$WD/02_backbone/STATUS.json` has `"status": "PASS"`; record `K` and `cell_count`.
ON FAIL with `K=<n> ring systems` and n > 6, or `monomer mol2 has <N> atoms`: stop and tell the user the input is not a single repeat unit (see **Limits**).
ON FAIL with "no aromatic ring", "do not form a simple path", or "expected exactly 1 inter-ring bond": stop — the backbone topology is unsupported.

### 5. Stage 03 — sidechain conformers

```bash
bash PIPELINE/RUN_PIPELINE.sh "$WD" --from sidechain --to sidechain
```

Seeds per cell are auto-scaled from `cell_count` (see **Defaults**); override with `--n-conf N`.
CHECK: `$WD/03_sidechain/STATUS.json` has `"status": "PASS"` (requires `n_cells` == cell count AND `hard_rate` ≥ 0.50).
ON FAIL with "reachable from more than one junction" or "contains a ring": stop — unsupported sidechain topology (see **Limits**).
ON FAIL with `hard_rate` < 0.50: rerun this step with `--n-conf 100`; if it still fails, stop and report `$WD/03_sidechain/REPORT.md`.

### 6. Stage 04 — LAMMPS relaxation + OPLS ranking (gate: crash > 20%)

```bash
bash PIPELINE/RUN_PIPELINE.sh "$WD" --from lammps --to lammps --topn 60
```

CHECK: the driver prints `attempted=… done=… crash=…%` with crash ≤ 20, and `$WD/05_opls_screen/leaderboard.csv` exists.
ON FAIL (`GATE FAIL: crash rate …% > 20%`): stop. Open one `$WD/04_lammps/jobs/<protocol>/method_A/<cell>/struct_001/lammps.log`, report the LAMMPS error to the user, and do not proceed.
ON warning `only <n> ranked (< --min 60)`: report the low yield to the user before continuing.
ON warning `top-N <n> > --max 600`: rerun this step with a smaller `--topn`.

### 7. Stage 06 — dedupe to distinct basins

```bash
bash PIPELINE/RUN_PIPELINE.sh "$WD" --from dedupe --to dedupe
```

CHECK: `$WD/06_dedupe/distinct.csv` exists and has ≥ 1 data row; if it has exactly 1, report to the user that the funnel collapsed to a single basin, then continue.
ON FAIL (`dedupe produced no distinct.csv`): read `$WD/06_dedupe/dedupe_*.err` and report; a pymatgen import error means the conda env in `run_dedupe.sh` is wrong — report it, do not edit the script.
Report the `Candidates in / Distinct basins out / Duplicates collapsed` lines from `$WD/06_dedupe/DEDUPE_REPORT.md` to the user.

### 8. Stage 07 — VASP loose screen (gate: convergence < 80%)

```bash
bash PIPELINE/RUN_PIPELINE.sh "$WD" --from vasp_loose --to vasp_loose
```

Non-converged structures are automatically resubmitted up to 2 times (SCF on large
cells is a non-deterministic draw; INCARs set `LWAVE=.FALSE.`/`LCHARG=.FALSE.`, so each
resubmit is a clean independent draw).
CHECK: the driver prints `loose convergence n/m = p%` with p ≥ 80.
ON FAIL (p < 80): stop. Ranking on mostly-failed DFT is forbidden. Inspect one
`$WD/07_vasp/loose/<gid>/vasp_*.err`, report the cause, and ask the user before rerunning
this step with `--vasp-retries 4`.

### 9. Stage 08 — VASP tight final

```bash
bash PIPELINE/RUN_PIPELINE.sh "$WD" --from vasp_tight --to vasp_tight --tight-k 12
```

CHECK: `$WD/07_vasp/tight/results_tight.csv` exists and has ≥ 1 row with `converged=True`.
ON FAIL (0 converged): stop and report; do not run the recall gate or GIWAXS.

### 10. Stage 09 — recall gate (blocking falsifier)

```bash
bash PIPELINE/RUN_PIPELINE.sh "$WD" --from recall --to recall
```

CHECK: the driver prints `RECALL VERDICT: PASS`.
ON FAIL (`VERDICT: FAIL`): STOP. Do NOT run GIWAXS. Report `$WD/09_recall_gate/recall_table.md`
to the user and state that a rejected structure relaxed below the fail bar and is
structurally distinct — the generator missed a winner. Ask the user: "Widen the screen
(rerun from stage 04 with a larger --topn) or stop here? (widen / stop)".
ALSO CHECK: `n_rejects_missing` in `$WD/09_recall_gate/recall_results.json` is 0.
If it is > 0, report that those falsification attempts never ran — the PASS is weaker
than it looks.

### 11. Stage 10 — GIWAXS

```bash
# with a measured pattern (absolute path):
bash PIPELINE/RUN_PIPELINE.sh "$WD" --from giwaxs --to giwaxs --exp-image /abs/path/experimental_giwaxs.png
# without one (simulate only):
bash PIPELINE/RUN_PIPELINE.sh "$WD" --from giwaxs --to giwaxs
```

Ask the user first, verbatim: "Do you have a measured GIWAXS image to score against? (path / no)". A path → use `--exp-image <path>`. `no` → run without it.
CHECK: at least one `$WD/08_giwaxs/per_struct/*/pattern.png` exists; with `--exp-image`, `$WD/08_giwaxs/REPORT.md` also exists.
ON FAIL (`GIWAXS produced no patterns`): read `$WD/08_giwaxs/giwaxs_*.err` and report.
ON FAIL (`no converged tight structures to score`): go back to step 9.

### 12. Report

```bash
python3 PIPELINE/lib/overview.py "$WD"
```

CHECK: `$WD/OVERVIEW.md` exists.
Report to the user: K, cell count, candidates relaxed, distinct basins, VASP tight
winner `gid` + `e_at`, recall verdict, and the GIWAXS winner from
`$WD/08_giwaxs/REPORT.md` if it exists.

### 13. π-stacking analysis (only if the user asks about π-stacking)

Run ring-by-ring, on SLURM, on one relaxed structure. Take the account, partition and
conda env from the shipped dedupe wrapper, which embeds them:

```bash
ACCOUNT=$(sed -n 's/^#SBATCH --account=//p' PIPELINE/stage06_dedupe/run_dedupe.sh)
PARTITION=$(sed -n 's/^#SBATCH --partition=//p' PIPELINE/stage06_dedupe/run_dedupe.sh)
ENVSETUP=$(grep -E '^(source .*conda\.sh|conda activate )' PIPELINE/stage06_dedupe/run_dedupe.sh | tr '\n' ';')
sbatch --account="$ACCOUNT" --partition="$PARTITION" \
       --nodes=1 --ntasks=2 --mem=8gb --time=00:20:00 \
       --output="$WD/stacking_%j.out" \
       --wrap="$ENVSETUP python3 $(pwd)/PIPELINE/lib/analyze_stacking.py $WD/07_vasp/tight/<gid>/CONTCAR"
```

CHECK: `ACCOUNT`, `PARTITION` and `ENVSETUP` are all non-empty before submitting, and
`$WD/stacking_<jobid>.out` then contains a line starting `VERDICT:`.
ON FAIL (any of the three empty, or `ModuleNotFoundError: No module named 'pymatgen'`):
stop and report the missing value or module. Never substitute a hand-computed
chain-plane angle (see **Limits**).

## Defaults

| quantity | default | override |
|---|---|---|
| sidechain seeds per cell | auto-scaled: 50 if `cells × 50 × 5 ≤ 10000`, else cut toward floor 10 | `--n-conf N` |
| LAMMPS protocols | auto: all 5 (`F H03 H04 H07 H10`); when cut, priority `F H04 H10 H03 H07` | `--protocols "F H04 H10"` |
| total-job budget | 10000 (`PIPELINE/lib/autoscale.py`) | none — edit is out of scope |
| structs per cell | all | `--max-per-cell N` |
| OPLS top-N to dedupe | 60 | `--topn N` |
| ranking warn band | warn if ranked < 60 or top-N > 600 | `--min` / `--max` on `scripts/step04_lammps/06_rank_opls.py` |
| loose tops promoted to tight | 12 | `--tight-k N` |
| VASP non-convergence retries | 2 | `--vasp-retries N` |
| GIWAXS edge-on fraction | 0.35 (face-on 0.65); mosaic 12° edge / 15° face is fixed physics | `--edge-frac F` |
| dimer build | N=2 monomers, 1 chain, `--regio ht`, `--tacticity iso` | none |
| sidechain method | A (random walk); `sidechain_method` in config.json is not read | none |
| charges | CM1A-LBCC, neutralized by uniform residual spread; whole-dimer path preferred, fragmented path flagged in `opls_dimer/STATUS.json` `charge_warning`; `charge_model` in config.json is not read | none |
| geometry constants | PBC backbone bond 1.55 Å, π-stack z 3.80 Å, monomer Lz 4.5 Å, dimer Lz 9.0 Å, cap C–H 1.09 Å, Ly buffer 4.0 Å | none |
| dimer-cell length filter | rotamer pairs whose Lx differ by > 0.1 Å are skipped | none |
| StructureMatcher (dedupe + recall) | `ltol=0.2, stol=0.3, angle_tol=5, primitive_cell=True` | none — locked |
| recall fail bar | `min(loose e_at of converged tight tops) − 1.0 × 0.025 eV/atom` | none |
| adversarial reject sample | 5 near-misses + densest/sparsest in 5 energy windows + 1 worst-case control | `--n-near` / `--windows` on `pick_rejects.py` |
| k-mesh | `Ni = max(1, round(30 Å / Li))`, Gamma-centred; never Γ-only | `Rk` arg of `kpoints_rule.py` |
| VASP both tiers | ENCUT 520, PREC Accurate, EDIFF 1E-6, ISMEAR 0/SIGMA 0.05, LASPH, ADDGRID, IBRION 2, ISIF 3, IVDW 12 (D3-BJ), LWAVE/LCHARG `.FALSE.` | none |
| VASP loose vs tight | loose EDIFFG −0.03, NSW 400, NELM 120, NPAR 4, 64 tasks; tight EDIFFG −0.01, NSW 500, NELM 200, NPAR 6, 90 tasks | none |
| VASP resources | mem = max(tier floor, 0.6 GB/atom) capped at 440 GB; walltime = max(tier floor, 0.09 h/atom) capped at 48 h loose / 96 h tight | none |
| LAMMPS job resources | 16 cores, 16 GB, 24 h per (protocol, cell) job | `--cores` / `--time` on `scripts/step04_lammps/02_setup_jobs.py` |

## Limits

Refuse and hand off / stop — do not work around any of these:

- `K` (backbone ring systems per monomer) must be **1–6**. K ≥ 7 exceeds the job budget → stop.
- Monomer must be **≤ 500 atoms** and a single repeat unit. More → stop and ask for one monomer.
- Every backbone ring system must contain an **aromatic ring** (conjugated backbones only) → stop otherwise.
- Backbone ring systems must form a **simple path** from head to tail, with **exactly one** inter-ring bond between consecutive systems → stop otherwise.
- Elements restricted to **C, H, N, O, S** → stop otherwise.
- Sidechains must be **acyclic trees**, each belonging to exactly one junction. Ring-containing or junction-bridging sidechains → stop.
- Head/Tail must be **terminal H atoms with exactly one heavy neighbor**. A heavy atom, or an H with ≠ 1 heavy neighbor, is rejected at stage 02 → stop.
- Never run stage 06/09/10 workers, LAMMPS, VASP, pymatgen, or pygidsim on the login node. Every such step goes through the shipped SLURM wrapper.
- Never run GIWAXS after a recall-gate FAIL.
- Never judge π-stacking from a whole-chain plane angle — conjugated backbones twist, so a single chain plane is meaningless. Use step 13 only, and cross-check against the GIWAXS peak (a ~3.6 Å stack → q ≈ 1.7 Å⁻¹).
- Do not drop a LAMMPS protocol to save compute: all 5 contribute distinct winners; the auto-scaler is the only sanctioned way to reduce them.
- Never edit the shipped scripts to fix an environment mismatch. Report the mismatch and the file that embeds the value instead.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `confirm_ht.py` exits 2 | gate 00 not acknowledged | show HEAD/TAIL, ask the user, rerun stage ff with `--confirm-ht` |
| `ERROR: <label> atom id N is not in <mol2>` | wrong ID in config.json | stop, ask user for correct IDs |
| `ERROR: terminal H atom N has 0/2 heavy neighbors` | a heavy atom or bridging H was given as head/tail | stop, ask for the capping H IDs |
| `ring_systems field is not a list of atom-ID lists` | `structure-analyze` output too old | stop and report; the sibling skill must emit `ring_systems` + `aromatic_rings` as atom lists |
| step01 STATUS `FAIL` at `04_extract_polymer_ff` | net charge after symmetrization > 0.01 e | stop, report `01_ff_generation/polymer_ff/charge_symmetrize.log` |
| step01 STATUS `FAIL` at `05_crystal_align` | PBC bond ≠ 1.55 ± 0.05 Å, or atom overlap < 0.7 Å | stop, report `crystal_aligned/STATUS.json`; usually wrong head/tail anchors |
| step01 G5 gate fails with missing coefficients | FF did not cover every bonded term | stop, report `final/STATUS.json` `missing_*` counts |
| step02 `PBC bond = x (expected 1.55±0.1)` or `bond p-q outside 0.9-3.0 A` | cell geometry broken | stop, report `02_backbone/verification/REPORT.md` |
| stage 04 `GATE FAIL: crash rate > 20%` | bad force field or bad starting geometry | stop, read one `lammps.log`, report |
| stage 07 `loose convergence < 80%` | SCF/hardware failures | stop, read one `vasp_*.err`; only rerun with more `--vasp-retries` after the user agrees |
| `POTCAR missing for <element>` | element absent from the POTCAR library | stop, report the missing element and the `PP_DIR` path in `PIPELINE/stage07_vasp/run_vasp.py` |
| `elements [...] not in PREFERRED_ORDER` | element outside the supported set | stop, report |
| `sbatch: invalid account / partition / qos`, `module: command not found`, `conda.sh: No such file` | stage scripts embed cluster values | stop; report the embedded value and the file that embeds it (see **Dependencies**). Do NOT edit the script |
| `libhdf5_fortran.so.310: cannot open` | VASP module/HDF5 mismatch | stop, report the `module load` / `LD_LIBRARY_PATH` lines in `scripts/step07_vasp/run_template.sh` |
| `No such file or directory: .../skills/<name>/scripts/...` | `MOLAGENT_PKG_ROOT` is unset or a sibling skill is missing from the package | stop, report which sibling skill directory is missing |
| recall `VERDICT: FAIL` | funnel discarded a true low-energy polymorph | stop, ask widen-or-stop (step 10) |
| `n_rejects_missing > 0` | some adversarial VASP jobs left no CONTCAR | report that the PASS is weaker; offer to rerun stage recall |
| `no rejects below the top-N cut` | `--topn` covers the whole leaderboard | rerun stage 04 with a smaller `--topn`, or report that the gate cannot run |
| `ERROR: no converged tight structures to score` | every tight relaxation failed | stop, return to stage 08 |
