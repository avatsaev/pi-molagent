# `structure-analyze` — Molecular structural audit

> Analyze the structural features of an organic molecule (`.mol2` or LAMMPS
> `.data`/`.lmp`). Reports rings (aromatic vs. non, sizes), fused ring
> systems, inter-ring backbone bonds, junction atoms, side-chain arm
> lengths/branching, and polymerization head/tail sites.

**Layer**: 1 — Structural Analysis (entry point for most workflows).

**Inputs**: `.mol2` (preferred) or `.data`/`.lmp` (one molecule).

**Outputs**: human-readable markdown or JSON.

**Dependencies**: Python 3 standard library only. No numpy / RDKit / VMD.

---

## When to use

1. **Quick structural audit** before doing anything else with a molecule.
2. **Input to parameterization** — `opls-pipeline` calls this as Step 0 to
   decide whole vs. fragmented LigParGen.
3. **Polymer building** — `polymer-builder` uses HEAD/TAIL atom IDs from
   here to know which atoms attach to the next monomer.
4. **Sanity check** — does the molecule have the expected number of rings,
   side chains, backbone bonds?

---

## CLI

```bash
python3 structure-analyze/scripts/describe_molecule.py molecule.mol2
# Add --json for machine-readable output, --raw for the full auto_detect dump.
```

Example human-readable output (Y6, non-fullerene acceptor):

```
# describe_molecule.py — molecule.mol2
# atoms=187  bonds=198
# ---- ring system ----
Total rings: 12  (aromatic: 12, non-aromatic: 0)
Ring sizes: 9×5-mem, 3×6-mem
Ring systems (fused clusters): 3 → sizes [27, 9, 9]
# ---- side chains ----
Junction atoms (sp3 C: ring → sidechain): 4
Sidechain arms: 6  → heavy-atom lengths [10, 5, 3, 10, 5, 3]
# ---- polymer / backbone ----
Backbone bonds (inter-ring-system): 0
Backbone dihedrals: 0
No polymerization head/tail detected (NFA, not a polymer)
```

---

## What it reports

| Feature                       | Example (Y6)             | Why it matters                                         |
| ----------------------------- | ------------------------ | ------------------------------------------------------ |
| Atom count                    | 187                      | Drives ≤ 200 / > 200 size decision for OPLS-pipeline   |
| Rings (aromatic vs. not)      | 12 (all aromatic)        | Sanity check vs. expected structure                    |
| Ring sizes                    | 9 × 5-mem, 3 × 6-mem     | Identifies thiophenes / benzenes / pyrimidines         |
| Ring systems (fused clusters) | 3 → [27, 9, 9] atoms     | Fused cores CANNOT be cut through during fragmentation |
| Junction atoms                | 4                        | sp3 C branching points where side chains attach        |
| Side-chain arms               | 6 → [10, 5, 3, 10, 5, 3] | Candidate alkyl cut sites for fragmentation            |
| Backbone bonds                | 0                        | Inter-ring-system single bonds (polymer linkers)       |
| HEAD / TAIL                   | 31 / 82 (d=21)           | Polymer attachment sites for neighbour monomers        |

---

## Architecture

```
scripts/
├── describe_molecule.py    ← one-stop wrapper (use this)
├── auto_detect.py          ← core ring / sidechain / junction detector
└── detect_head_tail.py     ← polymer head/tail detection (mol2 only)
```

### `describe_molecule.py`

1. If input is `.mol2`: parses it **directly in Python** (atoms + bond
   section). Builds an in-memory data dict matching `auto_detect`'s parser
   output. **No VMD** — `topo retypebonds` and distance-based bond guessing
   can add spurious bonds that break sp2/aromaticity detection.
2. If input is `.data`/`.lmp`: uses `auto_detect`'s built-in LAMMPS parser.
3. Calls `auto_detect.detect_all()` in-process.
4. If mol2, also subprocess-calls `detect_head_tail.py` (it needs explicit
   bond orders).
5. Summarizes into a clean report (markdown or JSON).

### `auto_detect.py` — kept verbatim from the student's original

- **Bond graph**: adjacency dict from the bond list.
- **Ring detection**: DFS cycle-finding for sizes 3–7, with composite-ring
  filters (edge-set symmetric difference + atom-subset envelope) to catch
  perimeter rings over fused pairs.
- **Aromaticity classification**: per-ring, all-atoms-must-be-sp2:
  - C with 3 bonds
  - S with 2 bonds (thiophene)
  - N with 2 or 3 bonds (pyridine / pyrrole)
  - O with 2 bonds **AND** adjacent ring-Cs are sp2 (furan)
  - anything else → non-aromatic.
- **Ring systems**: connected components over rings-sharing-atoms.
- **Backbone bonds**: inter-ring-system single bonds not inside any ring.
- **Junctions**: sp3 C (4 bonds) bonded to at least one ring atom and at
  least one non-ring atom.
- **Side-chain arms**: DFS from each junction outward along non-ring heavy-
  atom bonds; branch points split into separate arms sharing the common
  prefix.

### `detect_head_tail.py`

Algorithm:

1. Find every aromatic C with exactly 1 hydrogen substituent and exactly 2
   aromatic ring neighbours.
2. Compute pairwise BFS graph distances among all such candidates.
3. The pair at maximum graph distance is HEAD/TAIL.

For a symmetric monomer, head and tail are chemically equivalent. For
asymmetric monomers, graph topology picks the most terminal pair.

---

## Validated outputs

| Molecule              | Atoms | Rings               | Ring systems                     | Junctions | Side chains       | Head/Tail             |
| --------------------- | ----- | ------------------- | -------------------------------- | --------- | ----------------- | --------------------- |
| Y6 (NFA)              | 187   | 12 arom (9×5, 3×6)  | 3 fused [27, 9, 9]               | 4         | 6 [10,5,3,10,5,3] | 31 / 82 (d=21)        |
| BO (NFA)              | 208   | 12 arom (10×5, 2×6) | 3 fused [27, 8, 9]               | 4         | 6 [10,5,7,10,5,7] | — (not polymerizable) |
| PM6 (polymer monomer) | 158   | 10 arom (8×5, 2×6)  | 2 fused (BDT/BDD) + 4 thiophenes | 4         | 8 × [5,3]         | 4 / 90 (d=14)         |

---

## Integration: how `opls-pipeline` uses this

1. User hands `opls-pipeline` a mol2.
2. `opls-pipeline` runs `describe_molecule.py` first.
3. It reads:
   - `atoms` → whole-molecule vs. fragmented LigParGen.
   - Side-chain arm lengths → picks alkyl sp3–sp3 cut sites deep inside
     chains.
   - Backbone bonds → picks backbone cut sites for polymers.
   - HEAD / TAIL → trimer construction for polymer monomers.
4. Feeds the decisions into the fragmentation / bridge-design JSON.

---

## Limitations

- **Non-standard SYBYL types** (e.g. `PM6_C1` instead of `C.ar`) may confuse
  element inference. Fall-back uses the first letter of the atom name.
- Very strained or non-Kekulized aromatic systems may misclassify 6- vs.
  5-membered rings.
- **HEAD/TAIL detection requires mol2** (needs explicit bond orders);
  LAMMPS `.data` inputs skip this step and the report says "No
  polymerization head/tail detected".
- **Ring search max size is 7** (edit `auto_detect.find_rings(max_size=...)`
  for macrocycles).
- Head/tail does not currently apply stereochemistry / α-thiophene
  filters — relies purely on graph distance.

---

## Related skills

- [`opls-pipeline`](opls-pipeline.md) — uses this for cut-site selection
  and trimer construction.
- [`polymer-builder`](polymer-builder.md) — uses HEAD/TAIL from here as
  inputs.
