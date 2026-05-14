---
name: LAMMPS gotchas (war stories)
description: Past LAMMPS / Colvars / PLUMED debugging incidents and the rules they produced
type: lesson
refers_to: knowledge/lammps.md
---

# PROMOTION CANDIDATE for CLAUDE.md: Never replace parts of working scripts that the task does not require to touch — add a driver/orchestrator on top instead.

---

### Gotcha: kspace_style before read_data on triclinic box
Symptom: `ERROR: Must redefine kspace_style after changing to triclinic box (KSPACE/pppm.cpp:195)` — all 12 TPT-TT crystal-rebuild jobs crashed instantly on `minimize`.
Cause: LAMMPS only learns the box is triclinic when `read_data` parses `xy xz yz`; PPPM tables built earlier assume orthorhombic.
Rule: For triclinic systems, place `kspace_style pppm 1.0e-4` AFTER `read_data`. Orthorhombic accepts either order, so default to AFTER when generating inputs programmatically. Pair/bond/angle/dihedral/improper styles still go BEFORE `read_data`.
Date: 2026-05-03

### Gotcha: fix restrain dihedral has built-in +180° offset
Symptom: Told LAMMPS "hold T3 at 179° (trans)"; it minimised at −1° (cis). All ~100 scans under `02_lammps_initial_scan/` had to be discarded.
Cause: `fix restrain dihedral` uses E = K[1+cos(nφ−d)] (default n=1), so the minimum is at φ = d+180°, not at d.
Rule: When writing `fix REST_X all restrain dihedral a b c d K1 K2 <target>`, set `<target> = ((phi_desired+180+180)%360)−180`. Patched in `skills/dihedral-fit-pipeline/scripts/lib/lammps_runner.py`. Also: print measured angle as `${angle1}` (real geometry), not `${angle2}` (the d-value); ramp K from 0→K_max on OTHER restraints during the heat phase to avoid step-0 "Bond atoms missing"; prefer DFT `actual_phi_deg` over `constraint_angle_deg` (Gaussian modredundant can be sign-flipped relative to LAMMPS convention).
Date: 2026-05-10

### Gotcha: "Same initial" silently broken by pre-merge equilibration
Symptom: Cross-solvent comparisons claimed "same initial polymer" but polymer atom coords differed across arms.
Cause: One arm went through extra NPT in its solvent before the production-input data file was written, so polymer atoms in the merged `read_data` file were no longer byte-identical.
Rule: "Same initial" = byte-identical polymer atom block in the merged data file at t=0, not equal Rg/post-equilibration state. Source = the polymer-only file at the merge step. Solvent divergence in early production is signal, not noise.
Date: 2026-05 (TPT-TT)

### Gotcha: inverted group type-list vs. data-file ordering
Symptom: 18 TPT-TT productions ran with `group polymer type > 4` while data was polymer-first (polymer = types 1–11). All `interaction*.txt`, `rg_per_chain.txt`, `msd_polymers.txt` silently corrupt; ~2 days of sidechain energy / BSC-BS-SS analysis drew wrong conclusions.
Cause: Group definition copy-pasted from a solvent-first run.in into a polymer-first data file with no cross-check.
Rule: Already in lammps.md §"Critical mistakes" #8 — additionally, before any production with `compute group/group`-derived analysis, run `awk '/^Atoms/,/^Bonds/' state.data | awk 'NF>=7 {print $3}' | sort -n | uniq -c` and verify atom-count per type matches the group definition. Grep `Pair Coeffs`: aromatic C (ε≈0.07, σ≈3.55) at type 1 → polymer-first; at type ≥5 → solvent-first.
Date: 2026-05-08

### Gotcha: silent vacuum slab from solvent box smaller than polymer
Symptom: Wrong density in merged system → χ calculations meaningless.
Cause: Solvent box smaller than polymer box on one axis; merge proceeds and leaves a vacuum slab.
Rule: Every merge invocation must surface a short box-fit summary: polymer (Lx,Ly,Lz), solvent (Lx,Ly,Lz), per-axis fit verdict, merged box, and one-line geometry sanity comment. Never skip even when the merge skill itself errors on mismatch — surfacing it catches near-misses.
Date: 2026-05

### Gotcha: dihedral-fit-pipeline autopilot bypassed gates
Symptom: Ran results_test stage 00 → 05/06 with `--no-interactive` and `yes "y" |`, bypassing every human gate; user wasted ~1 hr cancelling SLURM bursts and wiping results_test/.
Cause: Skill is designed human-in-the-loop; I piped `y` to silence prompts.
Rule: Never pass `--no-interactive`, never pipe `yes`/`printf 'y\n'`, never set `DIHFIT_ALLOW_AUTOPILOT` on the dihedral-fit-pipeline. Run ONE stage, then report `<stage>/REPORT.md` + `<stage>/plots/` and wait for explicit user "next"/"ok"/"go". Hard guard lives in `gates.py`.
Date: 2026-05-11

### Gotcha: refactoring working internals instead of adding a driver
Symptom: Asked to make opls-pipeline fully automatic; instead patched `03_fragment_v2.py` (BFS-reorder), `08b_build_trimer.py` (3 rewrites), `12_stitch_v2.py`. The BFS "fix" passed its own IEICO-4F test but silently broke PM6 trimer for 5 hours.
Cause: Conflated "automate the pipeline" with "rewrite the pipeline internals"; touched validated code that wasn't part of the task.
Rule: Separate "what must change" from "what already works". For automation requests, add a NEW orchestrator/driver on top; do NOT refactor downstream scripts whose contracts are validated. If a working script genuinely needs a change, add it as an opt-in flag (default OFF) and rerun the FULL previously-passing test set. Applies equally to opls-pipeline, ligpargen-from-mol, structure-analyze, image-to-smiles.
Date: 2026-04-21

### Gotcha: stale-snapshot LAMMPS/Colvars/PLUMED syntax from training data
Symptom: Risk of writing deprecated keywords (e.g., Colvars `harmonicWalls` variants, PLUMED `OPES_METAD`, recently-renamed fix/compute options) from training-data memory.
Cause: Training data is a frozen snapshot; LAMMPS, Colvars, PLUMED rename/add keywords every release.
Rule: For anything OUTSIDE the vetted staples in lammps.md (fix nvt/npt OPLS defaults, lj/cut/coul/long, pppm, dump custom, standard thermo_style, special_bonds, mix geometric, nharmonic, recovery checklist, polymer-solvent merging) → consult context7 first. Library IDs: `/websites/lammps` (or `/lammps/lammps`), `/websites/colvars_github_io_master`, `/plumed/plumed2`. Always cite the docs URL when claiming "the manual says X".
Date: 2026-04-29
