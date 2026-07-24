---
name: polymer-csp
description: Polymer crystal structure prediction (CSP) from a single monomer mol2 + Head/Tail atom IDs. Builds a dimer for a proper polymer-environment OPLS force field, enumerates backbone packing cells, populates sidechains, generates candidates with LAMMPS, ranks by OPLS energy-per-atom, dedupes to distinct basins, confirms with two-tier VASP (PBE+D3), falsifies with a recall gate, and simulates GIWAXS vs an experimental image. Use when the user mentions "crystal structure prediction", "CSP", "polymer crystal", "polymorph search", or the crystal_v2 pipeline. Mechanically driven — decisions are baked into scripts, not reasoned at runtime.
---

# polymer-csp

Universal polymer crystal-structure-prediction funnel. You give a monomer and mark the
backbone Head/Tail atoms; the skill runs everything to a GIWAXS-scored polymorph
ranking, pausing at safety gates.

**Full plain-language walkthrough of every stage, the parameter provenance, and the
analysis-discipline rules: see `PIPELINE_EXPLAINED.md`.** This file is the quick start.

## Inputs (the whole contract)
A working directory with `input/`:
- `input/polymer.mol2` — the monomer, explicit hydrogens.
- `input/config.json` — declares `head_atom_id`, `tail_atom_id` (the two TERMINAL
  CAPPING H atoms; the parent heavy anchor is auto-detected), plus `polymer_name`,
  `mol2_path`.

## Run
```bash
bash ~/.claude/skills/polymer-csp/PIPELINE/RUN_PIPELINE.sh <workdir> --confirm-ht \
     [--exp-image <abs>/experimental_giwaxs.png] \
     [--topn 60] [--tight-k 12] [--protocols "F H03 H04 H07 H10"] [--edge-frac 0.35] \
     [--from STAGE] [--to STAGE]
```
- `--confirm-ht` is required — gate 00 shows what Head/Tail resolve to and blocks
  without it.
- `--exp-image` is **OPTIONAL**: GIWAXS always simulates the patterns; it only scores
  them against a measured image if you pass one. Compare to experiment yourself if you
  prefer.
- `--from/--to STAGE` (ff|backbone|sidechain|lammps|dedupe|vasp_loose|vasp_tight|recall|giwaxs)
  runs a subrange; the pipeline is resumable.

## Stages (one dir each under the workdir)
| # | stage | what | SLURM |
|---|---|---|---|
| 00 | confirm H/T | blocking gate | no |
| 01 | FF | dimer -> LigParGen -> extract polymer FF -> verify | LigParGen + SP |
| 02 | backbone | enumerate packing cells (K = ring-systems/monomer; K=2 -> 18 cells) | no |
| 03 | sidechain | 50 conformers/cell, Method A (B deprecated) | no |
| 04 | LAMMPS | anneal+densify each; rank by e_at = PE/atom -> leaderboard, topN | yes |
| 06 | dedupe | StructureMatcher -> distinct basins (DEDUPE_REPORT.md) | yes |
| 07 | VASP loose | PBE+D3 screen, EDIFFG -0.03 | yes |
| 08 | VASP tight | final, EDIFFG -0.01, on loose top-K | yes |
| 09 | recall gate | VASP adversarial rejects — did the funnel miss a winner? | yes |
| 10 | GIWAXS | validated simulate_giwaxs.py (35/65 mix, viridis) — always simulates; scores vs experiment only if --exp-image | yes |

## Four blocking gates (STOPs on its own)
00 confirm H/T · 04 LAMMPS crash >20% · 07 loose convergence <80% · 09 recall FAIL.

## Config schema (`input/config.json`)
```json
{
  "polymer_name": "pro_e_oeg",
  "mol2_path": "input/polymer.mol2",
  "head_atom_id": 86,
  "tail_atom_id": 87,
  "sidechain_method": "A"
}
```
`head/tail_atom_id`: 1-indexed atom IDs of the two TERMINAL CAPPING H atoms (the
hydrogens polymer-builder removes to propagate the chain). The parent heavy anchor is
auto-detected from the bond graph. Give the H atoms, NOT the parent carbons — a heavy
atom with more than one heavy neighbor is rejected at step02.
Only Method A (random-walk sidechain population) is implemented; the `sidechain_method`
field is vestigial. (Method B, a deprecated rotamer portfolio, was removed — see
notes/HISTORY.md Appendix C for the record.)

## Utilities
- `PIPELINE/lib/write_poscar.py` — LAMMPS->POSCAR with POTCAR-locked species order.
- `PIPELINE/lib/analyze_stacking.py` — **ring-by-ring** pi-stacking analysis (run this;
  never judge pi-stacking from a whole-chain plane — see PIPELINE_EXPLAINED.md pitfalls).

## Reuse principle
Calls (read-only, never modifies): `structure-analyze`, `polymer-builder`,
`opls-pipeline`, optionally `dft-charges`. GIWAXS uses a vendored, byte-identical copy
of the user's validated `simulate_giwaxs.py` (`scripts/step08_giwaxs/giwaxs_reference.py`).

## Validated example
`/xdisk/ssaiev/ssaiev1/ONR_2026/crystal/crystal_v2/pipeline_smoke/full_e2e/` (H10-only
run) and `.../top10_winners/` (top-10 by VASP energy with GIWAXS + plots).
