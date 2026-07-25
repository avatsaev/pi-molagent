---
name: structure-analyze
description: Analyze the structural features of an organic molecule (mol2 or LAMMPS .data/.lmp). Reports rings (aromatic vs. non, by size), fused ring systems, backbone bonds between ring systems, junction atoms where side chains attach, sidechain arm lengths and branching, and polymerization head/tail sites. Stand-alone structural assay; also called by downstream tools (e.g. opls-pipeline) as their first step.
---

# structure-analyze

Given a molecule in `.mol2` or LAMMPS `.data`/`.lmp`, produce a structural
summary: rings, fused ring systems, backbone bonds, junctions, sidechain arms,
and polymer head/tail sites. Use for a quick structural audit, or as the input
step for parameterization / polymer building.

## Dependencies

- **Python 3 + numpy.** No VMD, no scheduler, no `molagent.json` — this skill is
  pure local analysis and reads no environment config.
- Because it imports numpy, on an HPC honor `cluster.login_node_compute_policy`
  from `molagent.json` (the analysis is light — sub-second for typical molecules).

## Inputs / outputs

- **Input:** one `.mol2` (preferred — carries explicit bond orders) or LAMMPS
  `.data`/`.lmp`. Head/tail detection requires `.mol2`.
- **Output:** human-readable report (default) or `--json`. `--raw` adds the full
  `auto_detect` dump.

## Procedure

```bash
python3 scripts/describe_molecule.py <molecule.mol2 | molecule.data> [--json] [--raw]
```

Example (`.mol2`):
```
# atoms=187  bonds=198
Total rings: 12  (aromatic: 12, non-aromatic: 0)
Ring sizes: 9×5-mem, 3×6-mem
Ring systems (fused clusters): 3 → sizes [27, 9, 9]
Junction atoms (sp3 C: ring → sidechain): 4
Sidechain arms: 6  → heavy-atom lengths [10, 5, 3, 10, 5, 3]
Backbone bonds (inter-ring-system): 0
Polymerization HEAD atom: 31   TAIL atom: 82   (graph distance 21)
```

## What it reports

| feature | how it's found |
|---|---|
| rings + aromaticity | DFS cycle search (size 3–`max_size`), then `filter_independent_rings` drops fused-perimeter/composite cycles; a ring is aromatic if every atom is a correctly-valent sp2 species (C=3 bonds, S=2, N=2/3, furan-O=2 with sp2 neighbors) |
| ring systems | connected components over rings sharing atoms → fused cores vs. standalone rings |
| backbone bonds | inter-ring-system single bonds not inside any ring (polymer linkers) |
| junction atoms | sp3 C bonded to ≥1 ring atom and ≥1 non-ring atom |
| sidechain arms | DFS outward from each junction along non-ring heavy atoms; branch points split into arms sharing a common prefix |
| head / tail | aromatic C with exactly 1 H and exactly 2 aromatic-ring neighbors; the max-graph-distance pair is head/tail (mol2 only) |

## Scripts

| script | role |
|---|---|
| `describe_molecule.py` | one-stop wrapper: parses input, runs `detect_all` + head/tail, emits the report |
| `auto_detect.py` | core analyzer (rings, ring systems, backbone, junctions, sidechains). Validated; kept verbatim |
| `detect_head_tail.py` | polymer head/tail detection (mol2 only) |

## How opls-pipeline uses it

Called first on the input mol2: `atoms` drives the ≤200 (whole) vs. >200
(fragment) decision; sidechain arm lengths give alkyl cut sites; backbone bonds
give polymer cut sites; head/tail gives the trimer attachment atoms.

## Validated outputs

| molecule | atoms | rings | ring systems | junctions | sidechains | head/tail |
|---|---|---|---|---|---|---|
| Y6 (NFA) | 187 | 12 arom (9×5, 3×6) | 3 fused [27, 9, 9] | 4 | 6 [10,5,3]×2 | 31 / 82 (d=21) |
| BO (NFA) | 208 | 12 arom (10×5, 2×6) | 3 fused [27, 8, 9] | 4 | 6 [10,5,7]×2 | — (not a polymer) |
| PM6 (polymer) | 158 | 10 arom (8×5, 2×6) | 2 fused + 4 thiophenes | 4 | 8 [5,3]×4 | 4 / 90 (d=14) |

## Limits / failure modes

- **Ring search is capped at `max_size = 7`** (`auto_detect.py:265,759`). Molecules
  with 8–10-membered rings (e.g. an ethylenedioxy strap) are **under-counted**.
  Raising the cap needs revalidation on the molecules above (it imports numpy →
  run that check via the scheduler). Tracked as a separate fix, not changed here.
- Non-standard SYBYL types (e.g. `PM6_C1` instead of `C.ar`) fall back to
  first-letter element inference; odd inputs may need manual cleanup.
- Very strained / non-Kekulized aromatics may misclassify 5- vs. 6-membered rings.
- Head/tail requires `.mol2`; LAMMPS `.data` inputs skip it and report none.
