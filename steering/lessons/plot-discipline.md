---
name: Plot discipline
description: Rules and conventions for figures across all projects
type: lesson
refers_to_skill: plot-standards
---

## Rules
(Defaults, frame, fonts, decorations, file format — see plot-standards SKILL.md)
- Zero overlap, ever — legends, labels, annotations must never touch data.
- Suggest annotations in chat first; never add them to the plot unilaterally.
- Verify settings by reading the script, not by rendering and viewing PNGs.
- Never Read PNG/PDF files unless the user explicitly asks.
- For "style swap" requests, edit rcParams on the existing script; do not rebuild the pipeline.
- Grep the generating script before claiming a feature cannot be reproduced.
- After data replacement, audit EVERY downstream output for staleness before claiming done.
- After renaming labels, grep `rebuild_all.py` for old strings — stale filters silently produce empty data.csv.

## Audience-friendly naming
(See plot-standards SKILL.md for the principle.)
- Slide/paper figures: rename pipeline codes (`cat5_01`, `lzd4`, `bb_180_180`, `H03_z40_1000`) to `P1..P20` ranked by DFT energy (lowest = P1).
- Apply the same `P1..PN` scheme across all polymers so cross-polymer plots align.
- Keep a `polymorph_mapping.csv` (internal_name, polymer, rank, audience_name) next to the figure for traceability.
- Internal codes OK in debug plots, diagnostic outputs, and CSVs the user is analyzing directly.

### ONR-2026 polymer short names (Option B)
| Internal | Short |
|---|---|
| pro_alkyl_out | P-C10 |
| poly_ether_alkyl_branched_out | P-C10/C6 |
| polyester_linear_new_out | P-est-C11 |
| polyester_branched_out | P-est-C10/C6 |
| pro_oeg_out | P-OEG |
| pro_ampth_oeg_alk_out | P-OEG+C10 |
| pro_ampth_oeg_branched_out | P-OEG+C10/C6 |
| pro_e_alkyl_out | PE-C10 |
| pro_e_ether_out | PE-C10/C6 |
| pro_e_ester_out | PE-est-C10/C6 |
| pro_e_oeg_out | PE-OEG |
| pro_e_ampth_out | PE-C10/C6+OEG |
| poly_2e_ampt | P2E-C10/C6+OEG |

### ONR-2026 solvent short names
chloroform→CHCl3 | chlorobenzene→PhCl | o_dichlorobenzene→o-DCB | toluene→Tol | o_xylene→o-Xyl | anisole→Anis | cyclohexane→cHex | 1_3_dioxane→1,3-Diox | 1_4_dioxane→1,4-Diox | dmso→DMSO

### Canonical polymer order (ONR-2026)
P-C10, P-C10/C6, P-est-C11, P-est-C10/C6, P-OEG, P-OEG+C10, P-OEG+C10/C6, PE-C10, PE-C10/C6, PE-est-C10/C6, PE-OEG, PE-C10/C6+OEG, P2E-C10/C6+OEG. Override only if the figure's message demands it; document why inline.

## Comparison plot parity checklist
When two (or more) plots will sit side-by-side, they MUST share:
- x-axis sort rule (one rule applied to every dataset; e.g. DFT rank, density).
- y-axis range.
- color scheme (same colors mean the same physical thing in both plots).
- legend labels AND legend position.
- figure size.
Data may differ; structure cannot. Different x-tick names are OK if the sort RULE matches. If no common sort/color mapping exists, ask the user — do not guess.

## What NOT to put on plots
Plot only the requested core data. Do NOT add:
- Outlined shapes / rims / highlighter markers (e.g. green squares on miscible heatmap cells).
- Callout annotation text ("DMSO synergy", "OEG region").
- `axvspan` / `axhspan` range highlights.
- Reference or trend lines (exception: standard y=x in predicted-vs-actual).
- Numeric annotations above bars or near points.
- Outlier text labels.
- Decorative legends that duplicate axis labels.
Allowed: data labels that ARE the data (heatmap cell values, stacked-bar % segments, R/R² in scatter titles).
