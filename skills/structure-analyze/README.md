# structure-analyze — Step-by-Step Walkthrough

Shamil Saiev, 2026-04-21.

Stand-alone skill for auditing the geometry of any organic molecule before you do anything else with it. Companion to `opls-pipeline` (which calls this skill as Step 0), but also useful on its own.

---

## 0. What it tells you

Given a `.mol2` or LAMMPS `.data`/`.lmp`:

| feature                        | example (Y6)         | why you care                                        |
| ------------------------------ | -------------------- | --------------------------------------------------- |
| atom count                     | 187                  | drives the ≤ 200 / > 200 size decision              |
| total rings (aromatic vs. not) | 12 (all aromatic)    | sanity check against expected structure             |
| ring sizes                     | 9×5-mem, 3×6-mem     | do we have thiophenes? benzenes? pyrimidines?       |
| ring systems (fused clusters)  | 3 → [27, 9, 9] atoms | fused cores can't be cut through                    |
| junction atoms                 | 4                    | the sp3 C branching points where side chains attach |
| sidechain arms                 | 6 → [10,5,3,10,5,3]  | candidate alkyl cut sites for fragmentation         |
| backbone bonds                 | 0                    | inter-ring-system single bonds (polymer linkers)    |
| HEAD / TAIL                    | 31 / 82 (d=21)       | polymer attachment sites for neighbor monomers      |

---

## 1. Layout

```
structure-analyze/
├── SKILL.md                       — condensed skill descriptor
├── README.md                      — this walkthrough
└── scripts/
    ├── describe_molecule.py       — one-stop wrapper (use this)
    ├── auto_detect.py             — core ring / sidechain / junction detector
    └── detect_head_tail.py        — polymer head/tail detection
```

---

## 2. One-line usage

```bash
python3 structure-analyze/scripts/describe_molecule.py molecule.mol2
```

Add `--json` for machine-readable output, `--raw` for the full auto_detect dump.

Human-readable output:

```
# describe_molecule.py — molecule.mol2
# atoms=187  bonds=198
# ---- ring system ----
Total rings: 12  (aromatic: 12, non-aromatic: 0)
Ring sizes: 9×5-mem, 3×6-mem
Ring systems (fused clusters): 3 → sizes [27, 9, 9]
  3 fused multi-ring system(s); 0 standalone ring(s)
# ---- side chains ----
Junction atoms (sp3 C: ring → sidechain): 4
Sidechain arms: 6  → heavy-atom lengths [10, 5, 3, 10, 5, 3]
# ---- polymer / backbone ----
Backbone bonds (inter-ring-system): 0
Backbone dihedrals: 0
Polymerization HEAD atom: 31
Polymerization TAIL atom: 82
HEAD↔TAIL graph distance: 21
```

---

## 3. How each piece works

### 3.1 `describe_molecule.py` — the orchestrator

1. If input is `.mol2`: parses it directly in Python (atoms + bonds only, no VMD). Builds an in-memory data dict matching auto_detect's parser output. **No VMD in the loop** — `topo retypebonds` and distance-based bond guessing can add spurious bonds that break sp2 / aromaticity detection.
2. If input is `.data` / `.lmp`: uses auto_detect's built-in LAMMPS parser.
3. Calls `auto_detect.detect_all()` in-process.
4. If mol2, also calls `detect_head_tail.py` as a subprocess (needs explicit bond orders).
5. Summarizes into a clean report, JSON or markdown.

### 3.2 `auto_detect.py` — ring / sidechain / junction detector

Student's script, kept verbatim. Core steps:

- **Bond graph:** adjacency dict from the bond list.
- **Ring detection:** DFS cycle-finding for sizes 3-7, then filter composite rings (two kinds: edge-set symmetric difference catches fused rings; atom-subset envelope catches perimeter rings over fused pairs).
- **Ring classification:** aromatic if every atom is a correctly-valent sp2 species:
  - C with exactly 3 bonds
  - S with exactly 2 bonds (thiophene)
  - N with 2 or 3 bonds (pyridine/pyrrole)
  - O with 2 bonds AND adjacent ring-Cs are sp2 (furan)
  - anything else → non-aromatic
- **Ring systems:** connected components over rings-sharing-atoms → fused cores and isolated rings.
- **Backbone bonds:** inter-ring-system single bonds not inside any ring.
- **Junctions:** sp3 C (4 bonds) bonded to at least one ring atom and at least one non-ring atom.
- **Sidechain arms:** DFS from each junction outward along non-ring heavy-atom bonds; branch points split into separate arms sharing the common prefix.

### 3.3 `detect_head_tail.py` — polymer attachment sites

Algorithm:

1. Find every aromatic C with exactly 1 hydrogen substituent and exactly 2 aromatic ring-neighbors.
2. Compute pairwise graph distances (BFS) among all such candidates.
3. The pair at maximum graph distance is HEAD/TAIL.

For symmetric monomers, head and tail are chemically equivalent. For asymmetric ones, graph topology picks the most terminal pair.

Requires mol2 (needs explicit bond orders to identify aromatic bonds). Does not run on LAMMPS data.

---

## 4. Input format notes

### mol2 (preferred)

- Carries explicit bond orders: `1` single, `2` double, `ar`/`Ar` aromatic.
- Atom element inferred from SYBYL type (`C.ar`, `S.3`, `N.am` → C, S, N).
- Fully authoritative connectivity.

### LAMMPS `.data` / `.lmp`

- Bonds are listed by type id only. Aromaticity must be re-inferred from bond count.
- Ring detection still works; head/tail detection does NOT (requires explicit bond orders).
- Useful for auditing already-parameterized structures.

---

## 5. Validated outputs

| molecule                  | atoms | rings               | ring systems                   | junctions | sidechains        | head/tail                  |
| ------------------------- | ----- | ------------------- | ------------------------------ | --------- | ----------------- | -------------------------- |
| **Y6** (NFA)              | 187   | 12 arom (9×5, 3×6)  | 3 fused [27, 9, 9]             | 4         | 6 [10,5,3,10,5,3] | 31 / 82 (d=21)             |
| **BO** (NFA)              | 208   | 12 arom (10×5, 2×6) | 3 fused [27, 8, 9]             | 4         | 6 [10,5,7,10,5,7] | — (not polymerizable, NFA) |
| **PM6** (polymer monomer) | 158   | 10 arom (8×5, 2×6)  | 2 fused BDT/BDD + 4 thiophenes | 4         | 8 [5,3]×4         | 4 / 90 (d=14)              |

---

## 6. Known limitations

- Non-standard SYBYL types (e.g., `PM6_C1` instead of `C.ar`) may confuse element inference. Fall-back uses first letter of atom name. Common cases are handled; odd inputs may need manual cleanup.
- Very strained or non-Kekulized aromatic systems may misclassify 6- vs. 5-member rings.
- Head/tail requires mol2 (needs explicit bond orders). LAMMPS `.data` inputs skip this step and the report says `No polymerization head/tail detected`.
- Ring search max size is 7 (edit `auto_detect.find_rings(max_size=...)` for macrocycles).

---

## 7. How `opls-pipeline` calls this skill

1. User hands a mol2 to `opls-pipeline`.
2. `opls-pipeline` runs `describe_molecule.py` first.
3. It reads:
   - `atoms` → decides whole-molecule vs. fragmented LigParGen.
   - Sidechain arm lengths → picks alkyl sp3-sp3 cut sites deep inside chains.
   - Backbone bonds → picks backbone cut sites for polymers.
   - HEAD / TAIL → knows where the next monomer attaches for trimer construction.
4. Feeds the decisions into the fragmentation / bridge-design JSON.

Standalone uses: quick structural sanity check on any molecule you receive; confirm that a monomer has the expected number of rings, sidechains, and polymerization sites; audit an already-built LAMMPS data file to see what you're looking at.
