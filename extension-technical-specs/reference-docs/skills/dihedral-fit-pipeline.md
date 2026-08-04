# `dihedral-fit-pipeline` — Fit `nharmonic` dihedrals to DFT torsion scans

> Fit OPLS-style `nharmonic` dihedral coefficients to DFT torsion scans.
> **Six stages, one folder each, REPORT.md + plots per stage. Gates pause
> for user review at every stage.** LAMMPS scans go through SLURM;
> everything else is pure stdlib + numpy + matplotlib on the login node.

**Layer**: 5 — Tune & Refit.

**Inputs** (single directory `<MOL_DIR>/`):

- `molecule.{mol2|data|lmp}`
- `gaussian_template.gjf` (only if running stage 0b — from-scratch DFT)
- `dft_scans_raw/*.csv` (only if reusing existing DFT)
- `paths_meta.json` (conformer metadata + xyz_path per scan)

**Outputs**: `<MOL_DIR>/run/` tree with per-stage REPORT, plots, and the
final coefficients.

**Dependencies**: Python 3 stdlib + numpy + matplotlib (login); Gaussian
g16 (SLURM) for stage 0b; LAMMPS for stages 2 and 4.

---

## 🛑 CRITICAL RULES FOR THE ASSISTANT 🛑

This pipeline is **strict stage-by-stage, human-in-the-loop**.

1. **NEVER pass `--no-interactive`** to any stage script unless the user
   has typed those words in chat. `gates.py` enforces this with env var
   `DIHFIT_ALLOW_AUTOPILOT` — do not set it yourself.
2. **NEVER pipe `yes`, `printf 'y\n'`, or similar** to a stage script.
3. **After each stage finishes**: print the `<stage>/REPORT.md` path and
   `<stage>/plots/` path to chat, then STOP. Wait for the user to say
   "next" / "ok" / "go".
4. **Don't accumulate garbage.** When the user confirms a change, DELETE
   the old way. Never leave "v1/v2/legacy" comments or duplicate paths.

The autopilot-bypass incident (2026-05-11) had the agent run
`results_test` stage 00 → 05/06 with `--no-interactive` and `yes "y" |`,
bypassing every human gate; the user wasted ~1 hour cancelling SLURM
bursts and wiping `results_test/`. This produced the hard guard.

---

## Pipeline overview

| Stage | Script                                                                      | Output folder                  | What it does                                                                                                                                                                                                                                   |
| ----- | --------------------------------------------------------------------------- | ------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 0     | `00_topology.py`                                                            | `00_inputs/`                   | parse `molecule.data`, detect key dihedrals, ingest DFT csvs                                                                                                                                                                                   |
| 0b    | `00a_topology_report.py`, `00b_gaussian_setup.py`, `00c_gaussian_submit.py` | `00_topology/`, `00_gaussian/` | (optional, from-scratch) generate + submit DFT scans                                                                                                                                                                                           |
| 1     | `01_dft_outlier_audit.py`                                                   | `01_dft_outlier_audit/`        | correct bad DFT points (curvature MAD + drift cross-link) → writes `dft_scans_repaired/`                                                                                                                                                       |
| 2     | `02_lammps_initial_scan.py`                                                 | `02_lammps_initial_scan/`      | T×K sweep with key dihedrals zeroed, pick smoothest scan per path (default 4×5 = 20 jobs/path)                                                                                                                                                 |
| 3     | `03_fit.py`                                                                 | `Fitting/`                     | ΔE = DFT − LAMMPS_zero, joint fit `nharmonic` per family (N selection + half-winner inside)                                                                                                                                                    |
| 4     | `04_verification.py`                                                        | `04_verification/`             | LAMMPS replay per fit candidate, 3 phases: Phase 1 = each terminal-family candidate (other zeroed); Phase 2 = top-1 terminal + each internal candidate; Phase 3 = top-1 terminal + each Phase-2 winner, **rescan terminal paths** (crosscheck) |
| 5     | `05_ordering_test.py`                                                       | `05_Ordering_test/`            | cross-path ordering check (hard-fail if non-top-2 swap)                                                                                                                                                                                        |

---

## Output structure

```
<MOL_DIR>/run/
├── MANIFEST.json
├── 00_inputs/                ← molecule.data, topology.json, dft_scans/
├── 01_dft_outlier_audit/     ← REPORT.md, plots/, dft_scans_repaired/, diagnosis_*.md
├── 02_lammps_initial_scan/   ← REPORT.md, plots/, sweep_results.csv, best_choices.json
├── Fitting/                  ← REPORT.md, plots/, coefficients.json, candidates.csv
├── 04_verification/          ← REPORT.md, plots/, iter_*, coefficients.json
├── 05_Ordering_test/         ← REPORT.md, plots/, ordering_check.json
└── all_plots/                ← flat mirror of every PNG for batch viewing
```

---

## Run

```bash
python3 dihedral-fit-pipeline/scripts/run_all.py \
    --run-root <MOL_DIR>/run \
    --data <MOL_DIR>/molecule.data \
    --dft-scans <MOL_DIR>/dft_scans_raw \
    --key-dihedrals "1-2-5-6,2-5-6-9" \
    --paths-meta <MOL_DIR>/paths_meta.json
```

Each stage pauses with a `[y/N/s]` prompt; the agent reports `REPORT.md`

- plot paths to the user and waits.

---

## Defaults (overridable at the stage CLI)

| Knob                  | Default                                                                                             |
| --------------------- | --------------------------------------------------------------------------------------------------- |
| Outlier MAD threshold | `5 × MAD` AND `> 1.0` kcal/mol; closure tol `1.0` kcal/mol                                          |
| Drift threshold       | `> 30°` from step-0 of non-scanned dihedral                                                         |
| T×K sweep grid        | T ∈ {20, 50, 100, 200} (300 K removed — bond atoms missing), K ∈ {500, 1000, 2000, 3000, 4000}      |
| Restraint mode        | **always-on** (variant B) — validated DME 2026-05                                                   |
| N (`nharmonic` terms) | elbow over 4..10, tol 0.02 kcal/mol                                                                 |
| Half-range fit        | `nharmonic` is mirror-symmetric → fit `[0,180]` = A and `[180,360]` = B; pick lower RMSE_full       |
| LAMMPS binary         | `module load lammps/7Feb2024` → `lmp_mpi` (Puma + Ocelote); user-build fallback                     |
| Partition             | env var `LAMMPS_PIPELINE_PARTITION ∈ {high_priority, standard, windfall}` — default `high_priority` |

---

## Convention fixes baked in

- DFT csv reads `actual_phi_deg` (LAMMPS sign convention),
  `drift_zone_steps` translated through the sort permutation (fix
  2026-05-11).
- `read_dft_scan` sorts by folded angle and dedupes 360° ≡ 0°; returns
  `(rows, step_for_array_idx)`.
- LAMMPS `fix restrain dihedral` uses `E = K·[1 + cos(n·φ − d)]` →
  minimum at `d + 180°`, **not** at `d`. Templates always write `d =
(target + 180 + 180) % 360 − 180`. (The pre-fix incident, 2026-05-10:
  told LAMMPS "hold T3 at 179° (trans)"; it minimised at −1° (cis); all
  ~100 scans in `02_lammps_initial_scan/` were discarded.)
- Phase-1 restraints on OTHER backbone dihedrals are kept through T = 0
  hold + minimize (variant B) — prevents conformer drift in unrestrained
  minimize.

---

## Half-range fitting (central insight)

`nharmonic = Σ A_n cos^n(φ)` is mirror-symmetric around 180°
(`cos(360 − φ) = cos(φ)`). Asymmetric DFT PES forces a compromise:

1. Fit on `[0, 180]` only → coefs A.
2. Fit on `[180, 360]` only → coefs B.
3. Apply each to the full range, compute `RMSE_full`.
4. **Lower wins**. `|RMSE_A − RMSE_B| < 0.05 kcal/mol` → tie, surfaced to
   user.

---

## Energetic ordering gate (stage 5)

After final LAMMPS replay per path:

- Sort paths by min-PE (LAMMPS) vs. min-PE (DFT).
- **Pass** if identical order.
- **Soft-warn** if top-2 swap + gap < 0.5 kcal/mol.
- **Hard-fail** if any larger swap.

Override with `--ignore-ordering` at stage 5 (logged in REPORT).

---

## Key files

```
dihedral-fit-pipeline/
├── SKILL.md
└── scripts/
    ├── 00_topology.py             ← run-root setup, ingest DFT
    ├── 00a/b/c_*.py               ← optional: generate + submit DFT (Gaussian)
    ├── 01_dft_outlier_audit.py    ← DFT smoothness + repair
    ├── 02_lammps_initial_scan.py  ← T×K sweep, pick smoothest
    ├── 03_fit.py                  ← ΔE → nharmonic fit per family (N selection + half winner inside)
    ├── 04_verification.py         ← LAMMPS replay, self-consistent loop
    ├── 05_ordering_test.py        ← cross-path ordering gate
    ├── run_all.py                 ← dispatcher
    └── lib/
        ├── data_file.py           ← LAMMPS data parser/writer
        ├── dft_loading.py         ← canonical DFT/LAMMPS loaders, sign-flip detection
        ├── dihedral_geom.py       ← compute_dihedral, fold360, angular_distance
        ├── drift.py               ← drift_per_scan_step (xyz frame audit)
        ├── gates.py               ← pause_gate (hard guard against autopilot)
        ├── lammps_runner.py       ← SLURM submit + .in template; env-var partition
        ├── nharmonic_fit.py       ← cosine-basis least-squares, pick_best_n, half_range_winner
        ├── plotting.py            ← matplotlib style
        └── reporting.py           ← write_report, mirror_plot
```

---

## Pipeline graph

```mermaid
flowchart TD
    S0[Stage 0: parse + ingest DFT] --> S0b{from scratch?}
    S0b -- yes --> SG[Stage 0b: generate + submit Gaussian scans]
    S0b -- no --> S1
    SG --> S1
    S1[Stage 1: DFT outlier audit + repair] --> G1{user OK?}
    G1 -- yes --> S2[Stage 2: T×K LAMMPS sweep, pick smoothest]
    G1 -- no --> END[stop]
    S2 --> G2{user OK?}
    G2 -- yes --> S3[Stage 3: fit nharmonic per family, half-range winner, N elbow]
    G2 -- no --> END
    S3 --> G3{user OK?}
    G3 -- yes --> S4[Stage 4: LAMMPS verification, 3-phase replay]
    G3 -- no --> END
    S4 --> G4{user OK?}
    G4 -- yes --> S5[Stage 5: cross-path ordering gate]
    G4 -- no --> END
    S5 --> OUT[final coefficients]
```

---

## Honest limitations

- **1-D `nharmonic` cannot fit OCCO × COCC coupling** (gauche-effect
  inversion in DME); residual ceiling ~4.3 kcal/mol max RMSE for DME-
  class molecules. For 2-D coupling use Smith 1993 cross term or CMAP —
  out of scope.
- **Outlier detection is local-smoothness MAD**; pathological scans
  (multi-basin DFT jumps) need manual cleanup before invocation.
- **Ordering gate is a hard requirement** — the skill refuses to ship
  FINAL coefs that swap non-top-2 conformers. Override only with
  `--ignore-ordering` (logged in REPORT).

---

## Related skills

- [`opls-pipeline`](opls-pipeline.md) — produces `molecule.data` that
  this pipeline refines.
- [`dft-charges`](dft-charges.md) — sibling Gaussian-driven workflow.
