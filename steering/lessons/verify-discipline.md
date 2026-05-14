---
name: Verify discipline
description: Operational habits to audit before claiming; extends CLAUDE.md Analysis Discipline
type: lesson
refers_to: CLAUDE.md Analysis Discipline 1-6
---

Extends CLAUDE.md Analysis Discipline. Rules below add operational tactics, not principles.

## Rules

1. On anomaly: enumerate candidate causes, run cheapest test first. Don't jump to physical reasoning.
2. After data replacement / re-run, audit EVERY downstream output for timestamps and staleness.
3. Before claiming "X can't be reproduced," grep for the original generator script in the project tree.
4. Verify settings by READING the code, not by rendering figures. Render only to check layout/data fit.
5. Do not Read PNG / PDF files unless the user explicitly asks. Verify via the script that produced them.
6. When the user says "check X," investigate X first; do not assume X is already known.
7. When testing a style or skill, swap rcParams on an existing script. Don't rebuild the pipeline.
8. Always cross-check `group polymer type ...` in run.in vs actual atom types in the data file.

## Past incidents (most instructive)

- **2026-05-03 — chi=−18 mystery.** Three wrong physical guesses (chunk bias, etc.) before the real cause (dt mismatch between files) surfaced via a grep. → Audit ALL inputs with data first; only then invoke physical reasoning.
- **2026-05-08 — 18 productions wrong groups.** `group polymer type > 4` inverted because data file was polymer-first, not solvent-first. All interaction*.txt corrupt for 2 days. → Always grep atom-type counts vs run.in group definitions before trusting outputs.
- **2026-04-16 — unconverged reference.** Ranking claim built on a calculation that hit its iteration cap silently. → "Tightest setting" ≠ "valid reference"; check status before metrics.
- **plot rcParams.** Multiple cycles of rendering and re-rendering instead of just reading the style file. → Trust own code.
