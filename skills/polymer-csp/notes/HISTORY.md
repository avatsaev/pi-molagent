# polymer-csp — History, Benchmarks & Provenance (single record)

This is the ONE place that records **how the skill was designed, what was tested and
rejected (xtb, MACE), the correlation studies, and all VASP/GIWAXS parameter
provenance.** None of this appears in the pipeline scripts or in `PIPELINE_EXPLAINED.md`
— those describe only the current, forward-looking funnel (FF → backbone → sidechain →
LAMMPS → OPLS rank → dedupe → VASP loose → VASP tight → recall → GIWAXS). If you want
"why is it built this way / what did we try," it's here and nowhere else.

## Contents
1. Cheap-ranker campaign — why OPLS→VASP (xtb and MACE were tested and dropped)
2. VASP parameter provenance (measured vs. convention)
3. Validated results + π-stacking record (026 / 036, full_e2e, top-10)
4. LAMMPS protocol selection (6 → 5) — *appended from the original benchmark note*
5. Force-field / dimer rationale — *appended*
6. Sidechain Method A vs B (why B is deprecated) — *appended*

---

## 1. Cheap-ranker campaign — why OPLS→VASP, no xtb, no MACE

The funnel needs a *cheap* ranker to get the true low-energy family into a small VASP
shortlist. Several were tested against VASP DFT truth; only OPLS survived. **None of the
rejected methods (xtb, MACE) appear anywhere in the shipped funnel** — this section is
the only record that they were ever tried.

| cheap method vs VASP | Spearman ρ | verdict |
|---|---|---|
| **OPLS energy-per-atom (LAMMPS)** | **+0.962** (n=20), **+0.983** (n=9), **+0.980** (n=38) | **ADOPTED — the screen** |
| xtb (GFN1) e_at | +0.024 | FAIL — cannot rank; dropped |
| MACE relaxed from cheap geometry | ≈0 to −0.32 | FAIL — no-D3 cell blow-up; dropped |
| MACE single-point on VASP geometry | +1.000 | ranks zero-shot, but needs VASP geometry (not a *cheap* screen) |

Sources: `skill_test1/07_vasp_xtbcorr/REPORT.md`, `15_lammps_direct_benchmark/REPORT.md`,
`16_mace_sp_lammps/REPORT.md`, `10_mace_benchmark/`, `13_mace_relax_from_vasp/`.
Honest caveat: the OPLS↔VASP correlations are over sub-noise energy spans (14–31
meV/atom) on OPLS-"liked" structures — they validate *ranking of liked structures*, not
recall. Recall is covered separately by the stage-09 recall gate.

**Bottom line:** LAMMPS/OPLS generates and ranks; VASP confirms the top; GIWAXS
disambiguates. xtb and MACE were evaluated and are not in the pipeline.

---

## 2. VASP parameter provenance (what was measured vs. what is convention)

Distinguishes settings this project actually A/B-tested from settings taken from
organic-CSP literature. One-line summary: the *architecture* (cheap OPLS screen →
loose DFT → tight DFT, structure-adapted k-mesh) is earned by measurement; the
individual DFT knobs (ENCUT, D3, ISIF, smearing, step budgets) are standard literature
values, not locally A/B-tested.

### MEASURED — backed by a local benchmark
- **Loose→tight split (EDIFFG −0.03 → −0.01):** Spearman **ρ(loose,tight) = +0.905**
  (8 structs, both tiers converged; `07_vasp_xtbcorr/REPORT.md:11-12`). Loose reproduces
  the tight ranking; one structure (the winner) shifts 36.6 meV/atom loose→tight, so
  tightening matters at the podium. → "screen cheap, finalize tight."
- **k-mesh Γ-centered, N=round(30/L), NEVER global 1×1×1:** 72-run benchmark (6
  polymorphs × 4 EDIFFG × 3 k-choices). Γ-only puts the true global minimum *last* in
  4/6 cases (ρ=0.03–0.09); adapted half/full mesh → 6/6 correct. The Γ offset is not
  constant across structures (−1.14 eV vs −6.28 eV) — that differential is what breaks
  ranking. For these tight cells the adapted mesh is already ~[2,1,3]=6 k-points.

### CONVENTION — literature values, NOT locally A/B-tested
- **ENCUT = 520 eV** = 1.3×ENMAX(400) (Grimme/VASPKIT/OMC25). The smoke tested 450 vs
  550 (never 520); 450 showed a −30 meV/atom Pulay bias (ρ failed ≥0.95). 520 is the
  convention, not a measured optimum.
- **IVDW = 12 (D3-BJ):** no VASP D3-on/off test exists — every VASP run used D3. The
  "cells expand without dispersion" evidence is from MACE (no D3): +18.9% / +21.9% cell
  expansion, which broke MACE ranking — indirect support, not a VASP A/B measurement.
- **NSW 400/500, NELM 120/200:** convention. The smoke showed NSW=500 caps out often
  (239–1496 ionic steps; 8/16 hit the cap) — works via CONTCAR restart, not because
  400/500 was validated.
- **ISIF=3, ISMEAR=0/SIGMA=0.05:** convention with physical rationale (relax the cell;
  insulator smearing); no isolating test.
- **Shared both tiers:** PREC Accurate, EDIFF 1E-6, ALGO Normal, LREAL Auto, LASPH,
  ADDGRID, IBRION 2, POTIM 0.5. NPAR (4 loose / 6 tight) is parallel tuning, not physics.

### The "25 meV/atom noise floor" (recall gate σ_VASP = 0.025) — a safety margin, NOT measured noise
The measured loose↔tight VASP self-noise is ≤0.8 meV/atom (`skill_test1/STATUS.md`,
Test 15) — ~30× smaller than 25 meV. The 0.025 eV/atom is really the **polymorph-gap
spacing** (~22–25 meV/atom), used as a conservative k=1 recall margin. The
`recall_gate.py` comment says so.

### SLURM resources (authoritative)
Loose: 64 cores / 12 h / 80 GB. Tight: 90 cores / 48 h / 200 GB (`run_vasp.py`
TIER_SLURM). Older docs saying 24 h / 120 h / 100 h are stale.

---

## 3. Validated results + π-stacking record

**π-stacking analysis lesson (why the *rule* in PIPELINE_EXPLAINED exists):** π-stacking
was once judged by fitting one plane to a whole (twisted) backbone → ~79° → "not
stacked," which was WRONG. Measured ring-by-ring (`PIPELINE/lib/analyze_stacking.py`),
026 is in fact π-stacked. Always measure per-ring; cross-check the GIWAXS peak (~3.6 Å
→ q≈1.7 Å⁻¹) and a VESTA view.

- **026** (F, D_AB_AB_off1, VASP energy #1): **π-stacked** — 6 thiophene–thiophene pairs,
  closest 3.62 Å, plus thiophene–dioxy offset overlaps; lamellar (side-chain) 21.3 Å.
- **036** (H10, D_AB_ABF_off0, GIWAXS #1): **not π-stacked** (herringbone) — yet the best
  experiment match. So energy, density, and GIWAXS-match point at *different* structures
  in this ~1 meV/atom degenerate cluster.

**Runs on disk:**
- `.../crystal_v2/pipeline_smoke/full_e2e/` — first full end-to-end run (H10 protocol
  only, from a `--protocols` forwarding bug since fixed). Winner `H10_A_D_AB_ABF_off0_struct_036`.
- `.../crystal_v2/top10_winners/` — top-10 by VASP energy with GIWAXS + energy/density
  plots + the ring-by-ring π-stacking column.
- March-2026 production (original xtb-based design): 21 candidates; cat5_01 −5.935
  eV/atom (global min, not π-stacked), cat3_01 −5.929 (best π-stacked).
Note: a proper multi-protocol production run of the fully-fixed pipeline has not yet been done.

## 4. Step-04 improper handling (2026-07 audit)

The FF skill (opls-pipeline) delivers impropers correctly, and step01's
`final/polymer.data` carries the verified set (8 per pro_e_oeg monomer, one per sp2
aromatic carbon, center-first, correct OPLS coeffs). The bug was NOT there — it was in
`step04_lammps/01_merge_ff.py`, which must rebuild topology for each generated conformer
(conformers are emitted as atoms+bonds only). Angles/dihedrals rebuild unambiguously from
the bond graph, but impropers require knowing which atoms are sp2 centers. The original
code hardcoded that as `sp2_types = {"DI_C1","DI_C2"}` (pro_e_oeg's OPLS type names, which
are generated per-run from the input filename + a random resname + per-element counters —
so any other polymer gets different names). Result for a non-pro_e_oeg polymer: empty
improper list → LAMMPS ranks on an FF missing all aromatic-planarity terms → silent PASS.

Fix (verified by an independent blind Verifier + an adversarial Critic): step04 now COPIES
step01's verified improper list onto each conformer chain via the `old_id` bridge
(`atom_monomer_map.json` links step01 new_id→monomer old_id; the step02 cell builder links
conformer atom_id→old_id). Each chain (contiguous `n_atoms_per_chain` block) reproduces
step01's exact impropers with their exact type-ids — lossless, generic, no sp2
re-detection. Also added a fail-loud: step04 aborts if any conformer has missing FF terms.
Verified on pro_e_oeg: monomer cell = 8 impropers, dimer = 16 (chain-2 = chain-1 shifted
by n_atoms_per_chain), types 1–4 all defined, byte-identical to the step01 reference.

---
---

# APPENDIX A — LAMMPS protocol selection (original benchmark note)


# Benchmarks — protocol selection + VASP parameter studies

> **⚠️ SUPERSEDED (parts of this file).** This note predates the final pipeline. The
> original plan to **rank candidates with xtb** (an "xtb step 06", the "top-200-by-xtb"
> cost tables, and the "What to do next for the skill writer" section) was **dropped**:
> xtb failed as a cheap ranker (ρ=+0.024 vs VASP — see `PIPELINE_EXPLAINED.md`). The
> shipped funnel is **LAMMPS OPLS energy/atom ranking (step 04) → dedupe (step 06) →
> two-tier VASP loose→tight (07/08) → recall gate (09) → GIWAXS (10)** — no xtb anywhere.
> Still valid below: the **LAMMPS protocol selection** (H02 dropped; keep F/H04/H07/H10)
> and the **VASP parameter study**. Where a table shows `E_xtb`, that was merely the
> metric used during the protocol-selection campaign, not part of the current pipeline.

## Protocol selection

# LAMMPS protocol selection — locked at 5

**Date locked:** 2026-06-18
**Decision:** keep 5 of original 6 protocols. **H02 dropped.**

## Why H02 was dropped

Tested on pro_e_oeg: 5163 structures × 6 protocols → 4575 successful xtb relaxations.
H02 systematically under-performed:

| Protocol | Structures | In top 200 | Expected (random) | Actual / Expected | Min E_xtb (eV/atom) |
|---|---|---|---|---|---|
| **F** | 816 | 46 | 35.8 | **1.29×** ⭐ | −47.355 |
| H03 | 811 | 37 | 35.6 | 1.04× | −47.353 |
| H04 | 695 | 32 | 30.5 | 1.05× | −47.351 |
| H07 | 740 | 31 | 32.5 | 0.96× | −47.354 |
| H10 | 733 | 32 | 32.1 | 1.00× | −47.350 |
| **H02** | 765 | 22 | 33.6 | **0.66×** ⚠️ | **−47.337 (worst)** |

H02's failure mode:
- Schedule: "direct NPT 70K, no NVT warmup"
- It cannot escape the LAMMPS starting basin (no high-T annealing)
- Mean energy is normal but the minimum is the worst of any protocol → never finds the truly deep basins
- ~33 % under-performer on top-200 contribution

H02 saved no compute either (similar wall time per struct as the others), so dropping it is pure win.

## Locked 5 protocols

IMPORTANT (corrected 2026-07 audit): earlier versions of this table listed an "Lz (Å)"
column (4.0/4.5/5.0). **That was never real** — every protocol does `change_box all
triclinic` and relaxes the box from the data file; no Lz value from the protocol title
is ever applied. Verified byte-for-byte from the `.in` files. The ONLY differences
between protocols are: initial T, final NPT T, and the `velocity create` seed.

| Protocol | Init T / seed | Schedule (NVT→NVT→NPT) | Distinct schedule |
|---|---|---|---|
| **F** | 500 K, seed 11382 | 500 → 300 → NPT 70 K | **S1** (best overall, 1.29× expected) |
| H03 | 1000 K, seed 20784 | 1000 → 300 → NPT 70 K | **S2** |
| H04 | 1000 K, seed 17319 | 1000 → 300 → NPT 70 K | S2 (2nd seed of H03) |
| H07 | 500 K, seed 25418 | 500 → 300 → NPT 70 K | S1 (2nd seed of F) |
| H10 | 500 K, seed 1811 | 500 → 300 → NPT 150 K | **S3** (warmer final NPT) |

So there are **3 distinct thermal schedules** (S1/S2/S3), but the seed pairs are NOT
interchangeable. F≡H07 and H03≡H04 share a schedule but use different `velocity create`
seeds, and different seeds find different basins.

**Empirical proof the replicas matter (2026-07 audit).** Of the top-100 most-stable OPLS
structures in the validated foundation (`all_results.csv`, e_at = PE/n_atoms, 85/170 atoms
for monomer/dimer cells), the protocol split was:

| Protocol | top-100 | top-500 |
|---|---|---|
| H03 | 38 | 175 |
| H04 | 26 | 151 |
| F | 14 | 58 |
| H10 | 13 | 58 |
| H07 | 9 | 56 |
| H02 | 0 | 2 |

All 100 of the top-100 came from the 5 kept protocols; **H03 (dropped from the old default
`F H04 H07 H10`) was the single largest contributor at 38/100.** So dropping a "replica"
to save compute is a mistake — it discards real winners. The default was corrected to
`F H03 H04 H07 H10` (all 5). H02 stays culled (0 of top-100, 2 of top-500).

## Compute impact of dropping H02

For next polymer's step04:
- 18 backbones × 50 conformers × **5 protocols** = 4500 LAMMPS runs (was 5400)
- Saves ~17 % of step04 compute
- Lost candidates: at most 4 % from top 200 (and none from top 50)
- Net: clear win

## Where this lives in the skill

`scripts/step04_lammps/protocols/` now contains exactly 5 `.in` files:
F.in, H03.in, H04.in, H07.in, H10.in

`02_setup_jobs.py` auto-discovers these — no further code change needed.

---

## VASP protocol / parameter benchmarks

# VASP protocol for polymer crystal ranking (polymer-csp step 07)

**Date written:** 2026-06-16
**Last updated:** 2026-06-22 (smoke verdict + VASP wiki review)
**Sources:** validated production runs at `/xdisk/ssaiev/ssaiev1/ONR_2026/crystal/vasp/candidates/`
+ benchmark sweeps at `.../crystal/test_v3_run/results/`.
**Polymer family validated on:** pro_e_oeg (ProDOT-EDOT). 21 candidates ran to convergence.
**Author of empirical data:** Shamil (March 2026 production + benchmark campaign).

**Companion skill files:**
- `scripts/step07_vasp/README.md` — orientation + how to use
- `scripts/step07_vasp/tier_A.INCAR.template`, `tier_B.INCAR.template`
- `scripts/step07_vasp/run_template.sh`
- `scripts/step07_vasp/kpoints_rule.py`

## TL;DR

For polymer crystal **ranking** (not absolute energy), use:

| Parameter | Production value | Why |
|---|---|---|
| ENCUT | **520 eV** | safe converged value used in production; benchmark showed convergence already at ~400 eV but production stuck with 520 for margin |
| KPOINTS | **Gamma 4×3×3** | Gamma-centered, automatic mesh. Smaller mesh for screening (see "two-tier" below) |
| PRECISION | `PREC = Accurate` | |
| EDIFF (SCF) | `1e-5` | electronic step convergence |
| EDIFFG | default = `EDIFF × 10` = `1e-4` | force-based convergence on ionic step |
| ISMEAR | 0 | Gaussian |
| SIGMA | 0.05 | |
| LREAL | Auto | |
| IBRION | 2 | conjugate gradient |
| ISIF | **3** | relax atoms AND cell (this is mandatory for crystal RANKING) |
| NSW | 5000 | high cap; production typically converges in 100-300 steps |
| POTIM | 0.5 | |
| LCORR | .TRUE. | force consistency between F and grad(E) |
| IVDW | **12** | D3 dispersion with Becke-Johnson damping (CRITICAL for π-stack) |
| NPAR | 6 | for 90-core run; rule of thumb sqrt(N_cores) |
| LWAVE / LCHARG | .FALSE. | disk-savings; rerun if needed |

**Production cost: ~108 core-hours per structure** (90 cores × ~1.2 h CPU time at 159 ionic steps). For our pipeline this is the binding compute cost.

## Caveats of the existing ranking benchmark (Critic 2026-06-18)

The 6-polymorph ranking benchmark (`/xdisk/.../test_v3_run/results/ranking_benchmark/`) is solid for **k-points + EDIFFG** but has gaps:

1. **6 structures are all pro_e_oeg polymorphs** (verified: all 29 C / 42 H / 12 O / 2 S = 85 atoms). Energy spread 22 meV/atom = real polymorph regime. ✓ Critic's initial "different molecules" attack was wrong.
2. **2 of 6 reference runs hit NSW=5000 cap** (cat5_01_e0.001_kfull, cat3_03_e0.001_kfull). They weren't fully converged — energies are slightly approximate. Did NOT invalidate Spearman ρ=1.0 because the ordering was clear from the unconverged tail.
3. **e=−0.05 runs often terminated in 1 ionic step** because input POSCAR was already pre-relaxed (forces < 0.05 eV/Å on input). So that ARM of the benchmark tested mainly: "do half and full mesh agree on the SAME relaxed geometry?" — narrower than testing real Tier A relaxation.
4. **ENCUT was held FIXED at 550 eV** across the multi-polymorph benchmark. The 30 meV/atom shift between 450 and 550 in the single-structure benchmark may or may not be uniform across polymorphs. SMOKE TEST PENDING (see below).
5. **Half-mesh validated only for non-tight cells** (cat5_01 full = 4×3×3 → half = 2×2×2 = 8 kpts). For tight LAMMPS-relaxed cells where full mesh is [2, 1, 3] (our case), halving degenerates to [1, 1, 1] = Γ-only which is broken. **For step 07 production, use FULL struct-adapted mesh, not half.**

## ENCUT smoke test (verdict 2026-06-22)

Ran at `<workdir>/07_vasp_smoke/`: 8 structures × ENCUT 450 vs 550, full
struct-adapted mesh, EDIFFG=-0.05, NSW=500, 220 h walltime.
See `07_vasp_smoke/REPORT.md` for full details.

**Verdict: LOCK Tier A at ENCUT=520, not 450.**

- ENCUT=450 violates the community convention for ISIF=3 on PBE/C/H/O/S
  (need ≥1.3 × ENMAX = 520 to suppress Pulay stress).
- 12 h partial-relax data showed systematic -30 meV/atom shift of 450 vs 550
  with consistent sign (Pulay-stress signature) and Spearman ρ=0.86 (gate
  ≥0.95 failed). Top-3 overlap 2/3.
- Smoke also revealed **NSW=500 is undersized** for π-stack organics from xtb
  seeds — 8 of 16 monomers hit NSW cap. Going forward: restart from CONTCAR
  rather than pre-allocating huge NSW.
- Cost characterization from the smoke (PBE+D3-BJ, 64 cores):
  - 85-atom monomer: ~30 s/step @ ENCUT 450, ~45 s/step @ 550 (~30 % slower)
  - 170-atom dimer:  ~1200 s/step @ 450, ~2000 s/step @ 550 (~30× more
    expensive per step than monomer)

## VASP wiki review (2026-06-22)

Cross-referenced the VASP wiki, OMC25 dataset paper, CSP organic-salt paper,
Grimme DFT-D3 docs, How-To-DFT guide, and VASPKIT tutorials. Source-cited
parameter table:

| param   | value     | source |
|---------|-----------|--------|
| ENCUT   | 520       | 1.3 × ENMAX(400) — Grimme / How-To-DFT / VASPKIT / OMC25 |
| EDIFF   | 1E-6      | wiki default 1E-4 too loose with ISIF=3 |
| EDIFFG  | -0.03 (A) / -0.01 (B) | published CSP screen / final practice |
| NSW     | 400 (A) / 500 (B), restart from CONTCAR if cap hit | wiki guidance |
| IBRION  | 2 (CG)    | wiki "robust default" for ISIF=3 |
| IVDW    | 12 (D3-BJ) | Grimme + OMC25 consensus for PBE+organics |
| LASPH   | .TRUE.    | cheap, helps O/S |
| ADDGRID | .TRUE.    | smoother stress on soft molecular cells |
| ALGO    | Normal    | wide-gap insulator default |
| PREC    | Accurate  | required for ISIF=3 stress |
| NELM    | 120       | wiki default 60 too tight for first ionic steps |
| NELMIN  | 4         | community |
| KSPACING | 0.30 (A) / 0.20 (B) alternative | OMC25 — simpler than 30/L rule but our 30/L works |
| ISMEAR  | 0         | Gaussian, wide-gap insulator |
| SIGMA   | 0.05      | small broadening for insulator |

**Gaps still pending verification:**
- The ~30 meV/atom 450→550 shift on partial-relax data: confirm on fully
  converged geometry (when smoke completes).
- ADDGRID + LASPH impact on ranking — not isolated yet, assumed safe per
  community practice.
- KSPACING=0.30 vs our 30/L rule equivalence: 30/L ≈ KSPACING≈0.21 → our
  rule is denser than published screen practice (no harm, just cost).

## Two-tier ranking strategy (recommended)

The benchmark campaign tested 6 structures × 4 EDIFFG × 3 k-point choices = 72 runs.
**The headline finding:** k-point choice is the make-or-break parameter for CSP RANKING.

### Empirical ranking result (EDIFFG = −0.05, ENCUT = 550, all converged)

| Structure | E (gamma) | rank γ | E (half-mesh) | rank ½ | E (full mesh) | rank full |
|---|---|---|---|---|---|---|
| cat5_01 (global min) | −503.30 | **6 ❌** | −504.32 | **1 ✓** | −504.44 | **1 ✓** |
| cat3_01 | −509.85 | 2 ✓ | −504.00 | 2 ✓ | −504.12 | 2 |
| cat1_04 | −510.02 | **1 ❌** | −503.62 | 3 ✓ | −503.74 | 3 |
| cat3_03 | −508.98 | 4 ✓ | −503.56 | 4 ✓ | −503.67 | 4 |
| cat2_03 | −509.22 | **3 ❌** | −503.40 | 5 ✓ | −503.52 | 5 |
| cat6_bb00_01 | −506.82 | 5 ❌ | −502.58 | 6 ✓ | −502.59 | 6 |

- **Gamma-only k-points: 4 of 6 wrong rankings — swaps the GLOBAL MINIMUM to last place.** Unusable for CSP.
- **Half-mesh (k_a/2, k_b/2, k_c/2): 6/6 correct.** Use this for cheap tier.
- Full mesh (4×3×3 production): ground truth.

### Tier A (screen) — USE HALF K-POINTS, NOT GAMMA
- ENCUT = 450 eV (converges within ~1 meV/atom vs 520)
- KPOINTS = **half mesh** (e.g. 2×2×2 if production is 4×3×3) — **do NOT use Γ-only**
- EDIFFG = −0.05 eV/Å
- 64 cores (sweet spot — see CPU scaling section)
- ~1-2 hr wall per structure (vs 8-100 hr for tier B)

### Tier B (final)
- Full production INCAR (ENCUT=520, KPOINTS=4×3×3, EDIFFG=−0.02 eV/Å)
- Confirms ranking with publication-quality energies
- ~108 CPU-hr per structure (90 cores × ~1.2 hr wall in practice)

### Why this matters
The 5+ eV systematic offset between gamma and full k-points is **NOT constant across structures**.
For cat5_01 (the true winner) the gamma error is −1.14 eV vs full mesh.
For cat1_04 (rank 3) it's −6.28 eV.
The differential offset is what kills the ranking — gamma over-stabilizes some polymorphs more than others.

## What stays the same vs what changes between tiers

| Parameter | Tier A (cheap) | Tier B (production) | Sensitivity to ranking |
|---|---|---|---|
| ENCUT | 400 | 520 | low — 400 converged within 1 meV/atom |
| KPOINTS mesh | 2×2×2 or Γ | 4×3×3 | **moderate** — Gamma-only gives 5+ eV systematic offset, but offset is roughly constant across structures, so RANKING preserved |
| EDIFFG | -0.05 | -0.02 | low — tightening adds compute, doesn't change rank order |
| IVDW | 12 | 12 | **CRITICAL — never omit. Without dispersion, π-stack polymorphs come out wrong.** |
| ISIF | 3 | 3 | **CRITICAL — must relax cell. Fixed-cell SP is wrong for CSP.** |

## POTCAR

PBE pseudopotentials, located at:
`/xdisk/ssaiev/ssaiev1/ONR_2026/crystal/vasp/potpaw_PBE.64/`

For pro_e_oeg (and pro_e_* family): need C, H, O, S.
**Atom order in POSCAR MUST match the order POTCAR concatenated.**
Build script: `prepare_vasp.py` (see "Existing scripts" below).

## SLURM submission template (production tier B)

```bash
#!/bin/bash
#SBATCH --job-name=v_<name>
#SBATCH --partition=standard
#SBATCH --account=dlichten           # or jlbredas
#SBATCH --nodes=1
#SBATCH --ntasks=90
#SBATCH --mem=200gb
#SBATCH --time=100:00:00
#SBATCH --output=vasp_%j.out
#SBATCH --error=vasp_%j.err

module unload gnu13 openmpi5
module load intel
module load contrib
module load jlbredas/vasp/6.4.1
unset FI_VERBS_IFACE

cd $SLURM_SUBMIT_DIR
mpirun -np $SLURM_NTASKS vasp_std > work.out 2>&1
```

For Tier A: drop to 32-64 cores (sub-linear scaling above 64 for these system sizes).

## Existing scripts (reuse, don't rewrite)

| Script | Where | Purpose |
|---|---|---|
| `prepare_vasp.py` | `/xdisk/ssaiev/ssaiev1/ONR_2026/crystal/vasp/` | LAMMPS data → POSCAR + POTCAR + INCAR + KPOINTS + run.sh |
| `analyze_vasp_results.py` | `/xdisk/ssaiev/ssaiev1/ONR_2026/crystal/vasp/candidates/` | Parse OUTCAR/CONTCAR over all candidates → CSV (E, cell, forces, stresses) |
| `pi_stacking_diagnostic.py` | `.../candidates/` | dNorm (π-perpendicular dist), dLat (π-lateral offset) per ring pair |
| `export_structures.py` | `.../candidates/` | CONTCAR → mol2, PDB, LAMMPS .data |
| `compute_giwaxs_final.py` | `.../candidates/giwaxs/` | structure factor → simulated GIWAXS |

**Policy:** use these scripts as-is. Don't reimplement.

## Verified production results (pro_e_oeg, March 2026)

- 21 candidates relaxed at production tier
- All converged (ionic steps: 133-321)
- Final ranking by E_per_atom (top 3):
  - cat5_01: -5.935 eV/atom (global DFT minimum, NOT π-stacked, optimal vdW packing)
  - cat3_01: -5.929 eV/atom (best π-stacked, dNorm = 3.61 Å, dLat = 3.29 Å)
  - cat1_04: third place
- 8 structures confirmed true π-stacked (dLat < 3.5 Å)
- 3 control structures (no π-stacking but stable due to vdW)
- 10 structures discarded (false-positive π-stack or syn-backbone failures)

## Critical pitfalls (lessons learned)

1. **NEVER use gamma-only k-points for CSP ranking.** Benchmark proven on 6
   structures: gamma-only swaps the GLOBAL MINIMUM to LAST PLACE (cat5_01:
   rank 1 → rank 6). The ~5 eV systematic offset is NOT constant across
   structures — its variation is exactly what ruins the ranking. **Use at
   least half-mesh k-points.** Half-mesh agreed 6/6 with full-mesh ranking.

2. **Don't skip IVDW = 12.** Without D3-BJ dispersion, π-stacked polymorphs are
   ranked TOO HIGH in energy and the wrong winner is picked. This is the single
   most common CSP mistake for conjugated polymers.

3. **ISIF = 3 (relax cell + atoms), not ISIF = 2.** CSP without cell relaxation
   is meaningless — different polymorphs have different optimal cell volumes.

4. **NPAR matters for parallel efficiency.** For 90 cores use NPAR=6; for 64 cores
   use NPAR=4. Higher NPAR ≠ faster.

5. **CPU scaling breaks above 64 cores** for ~100-atom polymer cells. Production
   uses 90 cores anyway for memory headroom, but throughput peaks near 64.

6. **WAVECAR + CHGCAR fill disk fast.** Always set `LWAVE = .FALSE.` and
   `LCHARG = .FALSE.` unless explicitly needed for post-processing.

7. **POTCAR atom order MUST match POSCAR `species` line.** Wrong order
   silently runs but gives garbage energies. Use `prepare_vasp.py` to avoid.

## Cost estimates for the polymer-csp pipeline

For pro_e_oeg (5163 xtb-DONE candidates) the realistic compute load is:

| Stage | N structures | Cost per | Total CPU-hr |
|---|---|---|---|
| Tier A screening | top 200 by xtb | ~30 core-hr | **6000** |
| Tier B production | top 30 by Tier A | ~108 core-hr | **3200** |
| **Total VASP campaign** | | | **~9200 CPU-hr** |

**Budget context:** jlbredas group has 131,988 CPU-hr remaining → uses ~7 %.
Feasible. Spread over 2-3 weeks elapsed time with concurrent jobs.

## What to do next (for the skill writer)

When building step 07 of the skill, the orchestrator should:

1. Take top N candidates from step 06 (xtb) by E_per_atom.
2. Call `prepare_vasp.py` (existing) on each → fills VASP input files.
3. Submit each as separate SLURM job (90 cores, 100 hr walltime).
4. Wait for all to converge. Use existing `analyze_vasp_results.py` to harvest.
5. Output `vasp_results.csv` with the same schema as the pro_e_oeg run.
6. Optional follow-up: GIWAXS comparison via `compute_giwaxs_final.py`.

DO NOT reinvent the analysis scripts; they encode subtle bookkeeping (pi-stack
detection, force/stress conventions) that took benchmarks to settle.

---

# APPENDIX B — Force-field / dimer rationale (design note)

# Dimer-Based FF for PBC Bond — Scientific Review

**Verdict: SOUND-WITH-CAVEATS.**

The dimer construction is the right idea for the inter-monomer bond — it produces the correct OPLS-AA atom-type assignments and bonded coefficients for a junction that is invisible to the monomer-only run. But three concrete caveats apply: (i) end effects on the dimer cannot be ignored for short rings; (ii) CM1A-LBCC charges on the dimer are not, in general, sub-neutral, so a symmetrization step is required; (iii) for symmetric homopolymers like pro_e_oeg, the dimer is largely redundant with the monomer for everything except the alpha-C / alpha-H environment classification. For D-A polymers it is mandatory.

---

## Q1 — Is the dimer's middle bond chemically identical to the future PBC bond?

**Yes, to the level OPLS-AA can resolve.** OPLS-AA atom types are assigned from local topology (typically 1-2 bonds out, plus aromaticity/ring-membership flags). The alpha-C of mer-1's E ring bonded to the alpha-C of mer-2's PRO ring sees exactly the same first- and second-neighbor shell as the PBC-image bond in the periodic crystal: ring-C(sp2, aromatic, 5-membered, S-containing) - ring-C(sp2, aromatic, 5-membered, O-containing). Bond, angle, and proper-dihedral parameters in OPLS-AA depend only on this typing, not on the global wavefunction.

**Subtle electronic differences exist but are outside OPLS-AA's resolution.** A truly periodic chain has Bloch states with full conjugation; the dimer has HOMO/LUMO localized near the chain center with broken conjugation at the ends. This affects QM-derived charges (Q4) and weakly affects the inter-ring torsion barrier height (~1-2 kJ/mol of softening per extra unit, plateauing by tetramer). For a classical fixed-charge force field, the dimer captures essentially the asymptotic value.

## Q2 — End effects on the dimer

**For pro_e_oeg, the middle-bond quartet is safely in "polymer environment".** Atom_b (mer-1 PRO_C1) sits at the dimer's geometric center. The nearest terminal H is at the head of mer-1, which is ~5 ring-bonds away through PRO_C1 → PRO_C2 → ... → PRO terminal. That is well past the 1-4 / 1-5 horizon where OPLS-AA typing rules look. atom_c (mer-2 E_C1) is symmetric. Both type as "interior conjugated alpha-C", not as "terminal alpha-C bonded to H".

**Caveat: this only works because pro_e_oeg has two distinct ring units (PRO + E) per monomer, so a dimer has 4 rings between the two terminal Hs.** For a hypothetical polymer with a single small ring per monomer, the dimer's "middle" atoms would only be 2-3 bonds from the terminal H and could still be type-tagged as terminal. Rule of thumb: dimer is safe when the dimer has ≥ 4 conjugated rings between the two ends.

## Q3 — Other dihedrals in the monomer cell — do they need dimer FF too?

**No, for OPLS-AA bonded terms; partially yes for charges.** The intra-monomer PRO–E inter-ring dihedral (PRO_C3-PRO_C4-E_C4-E_C3) sees the same first-neighbor topology in both the monomer and the dimer (both alpha-carbons are bonded to their respective ring partner — no terminal H within the 1-4 horizon of these inner ring atoms). So OPLS atom types and dihedral coefficients will be identical between the two runs for these atoms.

**Charges will shift slightly** because CM1A-LBCC partitions Mulliken-like populations over the *whole* molecule, and the dimer's longer pi-system slightly redistributes the alpha-C charges (by experience, < 0.02 e for thiophene-like systems). This is below the 5% regression criterion and below typical CM1A-LBCC noise.

## Q4 — Charge consistency when extracting half of dimer

**Real concern. Mitigation required.** LigParGen / CM1A-LBCC enforces total Q = 0 on the WHOLE input molecule, not on chemical sub-units. The two monomer halves of a symmetric dimer will typically come out at ±(0.01–0.05) e of each other — not because of physics, but because CM1A-LBCC's bond-charge-correction layer is not symmetry-projected.

**Required mitigation: symmetrize.** For atom k in monomer A and its symmetry partner k' in monomer B, set q_k → (q_k + q_k') / 2. This (a) guarantees sub-neutrality (each monomer sums to zero), (b) restores translational symmetry the dimer broke, (c) is the standard approach in OPLS-AA polymer parameterization (Jorgensen & Tirado-Rives, J. Comput. Chem. 2005). For asymmetric D-A polymers (Q6), symmetrization is not possible; instead, use the chain-center monomer of a tetramer or pentamer and ignore the terminal monomers.

## Q5 — Sidechain considerations

**Low concern for OEG sidechains.** OPLS-AA sidechain dihedral coefficients (C-C-O-C, O-C-C-O, etc.) are heavily reused from the small-molecule training set and are not re-fit per molecule — LigParGen looks them up by type combination. So the dimer's sidechains will be assigned the same dihedral parameters as the monomer's. The only way dimer-vs-monomer would diverge is if the 3D coordinates of the input mol2 cause LigParGen to perceive a different bond order or hybridization, which is a topology-perception artifact, not chemistry. **Action: keep sidechains in extended all-anti conformations in the dimer mol2 to avoid this.**

## Q6 — D-A polymers (asymmetric monomers)

**Dimer approach is mandatory.** For PCDTBT-like D-A polymers, the inter-monomer A→D bond never occurs within a single monomer (the monomer is D-A, so the only internal bond is D-A, not A-D). Monomer-only LigParGen has zero information about the A-tail → D-head environment, so any FF used on the PBC bond would be guessed from the closest-matching internal type, which is wrong (different ring chemistry on each side).

**For symmetric homopolymers like pro_e_oeg, the inter-monomer bond IS the intra-monomer E-PRO bond by symmetry**, so the monomer-only FF already has the right bond/angle/dihedral coefs for it — the dimer mostly serves to fix the alpha-C/alpha-H typing that crystal_align breaks. So the dimer approach is sufficient for both symmetric and asymmetric cases, with the symmetric case being slightly redundant on bonded terms but cheap insurance.

## Q7 — Validation against ground truth

**FF_v3.txt is a witness, not an oracle.** It hand-curated Hirshfeld-CM5 charges + opls-pipeline-style bonded coefs, and 21 VASP winners is evidence of internal consistency, not of correctness. If dimer-FF disagrees on the inter-monomer bond, the right test is not "which matches FF_v3.txt" but "do the bond/angle/dihedral coefs match the OPLS-AA published values for the analogous bond in a fully aromatic bithiophene?" (Sancho-García & Pérez-Jiménez, J. Chem. Phys. 119, 5121, 2003, give the inter-ring torsion for 2,2'-bithiophene as V2 ≈ 7.0 kJ/mol; reproduction within ~10% indicates correctness.) Use that as the arbiter, not FF_v3.txt.

---

**Bottom line:** Proceed with dimer-FF for the PBC bond, with charge symmetrization (Q4) and a sidechain-extended starting geometry (Q5). For pro_e_oeg specifically, expect bonded coefs to match the monomer-only run within tolerance — the win is consistent atom typing across the periodic image, which prevents crystal_align from creating a typeless bond. For future D-A polymers, the dimer (or longer oligomer) is structurally necessary, not optional.

---

# DIMER_FF_DESIGN.md (Planner)

**Status:** Planner-drafted. Verdict: SOUND. Awaits final user decision per Monitor's "FINISH-CURRENT-FIRST" recommendation.

## 0. Why this rewrite

Current step-01 runs `opls-pipeline` on **monomer** mol2. LigParGen sees terminal hydrogens attached to anchor carbons. After `crystal_align` deletes those H atoms and creates the PBC bond, `expand_ff` had to hand-author bond/angle/dihedral coefficients via **equivalence mapping**. That works for symmetric polymers (pro_e_oeg) only by coincidence.

The fix: **parameterize a DIMER**. The dimer's middle bond IS chemically the future PBC bond. Take FF from the dimer's middle, project it onto the monomer cell. No equivalence map needed.

## 1. New step-01 workflow

| Sub-step | Action | Backend | Where |
|---|---|---|---|
| 1.1 | `structure-analyze` on monomer.mol2 | existing skill | LOGIN |
| 1.2 | `02_build_dimer.py` (NEW) — concatenate two monomers head-to-tail with proper geometry | our code | LOGIN |
| 1.3 | `opls-pipeline` on dimer.mol2 | existing skill | LOGIN-submits-SLURM |
| 1.4 | `04_extract_polymer_ff.py` (NEW) — pull middle-bond coefficients | our code | LOGIN |
| 1.5 | `05_crystal_align_monomer.py` — strip H/T, add PBC bond (topology only, no FF) | our code | LOGIN |
| 1.6 | `06_map_ff_to_monomer.py` — apply dimer's polymer-environment types to monomer | our code | LOGIN |
| 1.7 | `apply_ff` (reused) | existing helper | LOGIN |
| 1.8 | Verify: G1 file existence, G3 charge neutrality, G4 PBC=1.55 Å, G6 LAMMPS SP | our code + 1 SLURM job | LOGIN + 1 SLURM |

NO `expand_ff` step. NO equivalence map.

## 2. Dimer building geometry (1.2)

From `structure-analyze`: `head_atom_id`, `tail_atom_id`, terminal H IDs.

Procedure:
1. Load monomer as M1 (87 atoms for pro_e_oeg).
2. Make a copy M2 with re-indexed atom IDs.
3. Delete head-H from M2 and tail-H from M1 → 87 + 87 − 2 = 172 atoms (pro_e_oeg).
4. Place M2 so the new bond is 1.55 Å (OPLS sp2-sp2 C-C).
5. Bond angles n1-Ta-Ha and Ta-Ha-n2 = 120° (sp2 aromatic).
6. Dihedral n1-Ta-Ha-n2 = 180° (anti) — natural for biaryl.
7. Sidechains in M2: keep same conformation as M1. Clash check; retry with 0° dihedral if needed.
8. Write `dimer.mol2` with M1 first, M2 second; persist `dimer_atomid_map.json`.

## 3. Atom-count gate

- ≤200 atoms: opls-pipeline whole-mol path (clean).
- 200 < N ≤ 400: fragment path (acceptable, well-tested).
- >400: **fallback to monomer-FF + expand_ff equivalence map** (legacy flow). Emit `FALLBACK_MONOMER_FF.tag`.

For pro_e_oeg (87 mono → 172 dimer): whole-mol path.

## 4. "Middle" atoms extraction

The junction bond is recorded explicitly. Middle atoms = `{a : graph_dist(a, junction_endpoint) ≤ 1}`. Map each original monomer atom to its twin in the dimer's middle region.

Key remap: the two anchor carbons (5 and 57 in pro_e_oeg, both `PR_C4` from current run) → their middle twins, which the dimer parameterized as middle-of-chain sp2 carbons.

Output: `polymer_ff/type_rename.json`.

## 5. Dimer-FF → monomer-cell mapping

**Keep the DIMER's atom-type names** in the final monomer_crystal_out.data. Reasons:
- Universal-polymer-typed names propagate cleanly downstream.
- Single source of truth (avoid second rename hop).

The 2 formerly-terminal carbons in the monomer cell get their dimer-middle types via `type_rename.json` applied during a single rewrite pass.

## 6. Charge consistency

Take charges from dimer's **middle region only**. The middle 85 atoms (M1 minus its outer H + M1's anchor with dimer-middle charge) should sum to ≈ 0 within ±0.01 e. G3 unchanged.

If G3 fails: escalate to `dft-charges` skill.

## 7. Edge cases

1. **Asymmetric D-A polymers**: dimer still works — junction is `tail(D)-head(A)` which is the same atom-type pair every PBC crossing creates. Mandatory for these polymers.
2. **Terminal -CH3 instead of H**: `structure-analyze`'s head/tail detection supports non-H terminations. Config flag.
3. **Sidechain CH3 vs chain terminal**: `structure-analyze` discriminator (backbone path vs side arm).
4. **Aliphatic spacer** (no rings): sp3 junction → 1.54 Å, 109.5°, 180°.

## 8. Scripts

**NEW:**
- `01_structure_analyze.sh`
- `02_build_dimer.py` (~250 LOC)
- `03_opls_on_dimer.sh` (wraps existing wrapper)
- `04_extract_polymer_ff.py`
- `05_crystal_align_monomer.py` (drop type-bookkeeping; topology only)
- `06_map_ff_to_monomer.py` (rename pass)
- `08_verify.py` (rolls in G1+G3+G4+G6)
- `09_lammps_sp.slurm` (replaces existing)

**REUSE:** `apply_ff.py`

**RETIRE:** `01b_align_and_expand.slurm`, `01c_verify_charges.py`, `expand_ff` entirely.

## 9. Implementation order

1. Keep `input/pro_e_oeg.mol2` + `input/config.json` (add `"workflow": "dimer_ff"` flag).
2. Write `02_build_dimer.py` first. Visualize in VMD.
3. Wire structure-analyze → build_dimer on login.
4. Run opls-pipeline on `dimer.mol2` (SLURM, ~15 min).
5. Write `04_extract_polymer_ff.py`. Diff against current FF.txt.
6. Port `crystal_align` → `05_crystal_align_monomer.py`.
7. Write `06_map_ff_to_monomer.py`.
8. Run end-to-end. Verify G3, G4, G6.
9. Compare new Coeffs against current `expanded_ff/pro_e_oeg_crystal_out.data`.
10. Retire legacy scripts.

## Risks

- **R1 — Dimer geometry clash.** Sidechain M2 may clash with M1 at 180° dihedral. Mitigation: clash check + retry at 0°.
- **R2 — LigParGen queue.** 1 extra SLURM job.
- **R3 — Atom-type naming.** opls-pipeline mints `MOL_*` single prefix; dimer middle inherits this. Fine for universal skill (drop FF_v3.txt regression target).
- **R4 — Charge drift in dimer middle.** If CM1A-LBCC drifts, G3 catches; escalate to `dft-charges`.

---

# APPENDIX C — Sidechain Method A vs B (deprecation record)

# Method B (rotamer portfolio) — DEPRECATED for production runs

**Date:** 2026-06-13
**Decision:** Method A (random walk) is the sole production sidechain generator.
**Method B code remains in the repo** as a fallback/research tool but is **off by default** in step03 orchestration.

---

## What Method B is

`scripts/step03_sidechain/03_run_method_B.py` wraps the chemistry-aware
rotamer-portfolio generator at:
`/xdisk/ssaiev/ssaiev1/ONR_2026/crystal/crystal_v2/side-chain_population/method_B_rotamer_portfolio/sidechain_gen_rotamer.py`

It generates sidechain conformations by:
- 80% B.1: each rotatable dihedral sampled from an OPLS-Boltzmann-weighted
  rotamer distribution at 300 K (`weight_table.json`)
- 20% B.2: trans-extended (all dihedrals at 180°) with ±20° jitter

This was designed to give a "chemistry-aware" alternative to Method A's
biased random walk, hoping for more physically sensible initial
sidechain geometries.

---

## Why we dropped it from production

Across the full 18-cell × 50-conformer test on pro_e_oeg:

| | Method A | Method B |
|---|---|---|
| step03 hard-pass | 900/900 (100%) | 892/900 (99.1%) |
| step04 LAMMPS H03 smoke (M_AA × 5) | **5/5 PASS, density 1.29-1.39 g/cm³** | **0/5 PASS** |
| Failure mode | — | "Bond/angle/dihedral extent > half of periodic box length" → kspace error |

### Root cause of the LAMMPS failure

Method B's rotamer-portfolio placement extends sidechains farther than
Method A's random walk. In tight monomer cells (Ly=16.3 Å, Lz=4.5 Å for
pro_e_oeg M_AA), B's placements produce inter-atomic bonds longer than
half the box. LAMMPS's minimum-image convention then misinterprets the
bond direction, atoms are tossed out of the box on the first NVT step,
and PPPM kspace cannot compute.

Increasing Lz alone (auto-expansion based on conformer z-extent) did NOT
fix the failure — confirming the issue is geometric, not just z-room.

### Why the original pilot didn't catch this

The validated pilot used 5 hand-picked cells (M_AA, M_AB, D_AA_AAF_off0,
D_AA_AB_off1, D_AB_ABF_off0). Across these specific cells, B happened to
produce conformations compatible with LAMMPS. The full 18-cell sweep
(adding cells with tighter Y bands) exposed B's failure mode that the
pilot's cell selection missed.

---

## What this means going forward

- **Production sidechain pipeline = Method A only.** 18 cells × 50 conformers
  per polymer = 900 starts, all reach LAMMPS cleanly.
- **The step03 orchestrator (`00_run_step03.sh`) should default to A.**
  Add a `--with-B` flag for users who explicitly want B (e.g. for
  research/comparison runs).
- **Method B code stays in the repo.** It may be useful for:
  - Future polymers where A doesn't explore enough of the rotamer space
  - Re-enabling B after redesigning sidechain placement to respect box dims
  - As a benchmark for any future "Method C"

## If you re-enable Method B

You'd need to fix the placement step so that:
- Each generated conformation fits within the cell bounding box minus a
  ~0.5 Å margin in every direction
- No two bonded atoms end up more than ~Lx/2, Ly/2, Lz/2 apart
- Branched sidechains (currently linear-only in v1) are supported

Until those are addressed, **don't enable B in production.**

---

## Files NOT being deleted

- `scripts/step03_sidechain/03_run_method_B.py` — driver (kept for future)
- `scripts/step03_sidechain/lib/cell_builder_override.py` — shared by A and B
- `/xdisk/.../side-chain_population/method_B_rotamer_portfolio/` — upstream
  implementation (intact, not in this skill)

## Files DELETED from test workdir

- `03_sidechain/method_B/` (900 conformers under skill_test1)
- `04_lammps/{crystal_data,jobs}/H03/method_B/` (Method B test runs)
