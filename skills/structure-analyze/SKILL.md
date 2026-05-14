---
name: structure-analyze
description: Analyze the structural features of an organic molecule (mol2 or LAMMPS .data/.lmp). Reports rings (aromatic vs. non, 5/6/etc-membered), fused ring systems, backbone bonds between ring systems, junction atoms where side chains attach, sidechain arm lengths and branching, and polymerization head/tail sites. Stand-alone skill — used directly for structural assays, and called by downstream parameterization / fragmentation tools (e.g. opls-pipeline).
---

# structure-analyze

## What it does

Given a molecule in `.mol2` or LAMMPS `.data`/`.lmp`, produce a structural summary:

- **Rings:** count, aromatic vs. non-aromatic, ring sizes
- **Ring systems:** how rings cluster into fused units
- **Backbone bonds:** single bonds between different ring systems (polymer linkers)
- **Junction atoms:** sp3 C atoms that bridge a ring to a side chain
- **Sidechain arms:** each branch's heavy-atom length and the branching tree
- **Polymerization head/tail:** aromatic C–H sites where the monomer would bond to a neighbor

One command. Machine-readable JSON or human-readable markdown.

## Use cases

1. **Quick structural audit** of any molecule
2. **Input to parameterization** — opls-pipeline uses this to identify cut candidates for fragmentation and polymer heads/tails for trimer construction
3. **Polymer building** — given a monomer, head/tail tells you which atoms to use for the next monomer's attachment
4. **Sanity-check** — does the molecule have the expected number of rings / side chains / backbone bonds?

## One-line invocation

```bash
python3 scripts/describe_molecule.py path/to/molecule.mol2
# or
python3 scripts/describe_molecule.py path/to/molecule.data
```

Add `--json` for machine-readable output, `--raw` to also see the full auto_detect dump.

## Scripts

All in `scripts/`:

| script | what it does |
|---|---|
| `describe_molecule.py` | one-stop wrapper: runs auto_detect + head/tail, emits unified report |
| `auto_detect.py` | core structural analyzer (rings, ring systems, backbone, junctions, sidechains) — student's script, kept verbatim |
| `detect_head_tail.py` | polymer head/tail detection (aromatic C-H at molecular termini) |

## Preferred input format: `mol2`

Mol2 files carry explicit bond orders (single, aromatic `ar`, double) and are the authoritative source of connectivity. Head/tail detection requires mol2.

When given a mol2, `describe_molecule.py` parses it **directly in Python** (no VMD) — atoms + the `@<TRIPOS>BOND` section feed straight into auto_detect's ring/aromaticity/sidechain logic. VMD is avoided because `topo retypebonds` and distance-based bond guessing can add spurious bonds that break sp2-detection.

When given LAMMPS `.data` / `.lmp`, the file is parsed as-is with auto_detect's built-in parser.

## Example outputs

**Y6 monomer (187 atoms, NFA):**
```
Total rings: 12  (aromatic: 12, non-aromatic: 0)
Ring sizes: 9×5-mem, 3×6-mem
Ring systems (fused clusters): 3  → sizes [27, 9, 9]
  1 fused multi-ring system(s); 2 standalone ring(s)
Junction atoms: 4
Sidechain arms: 6  → heavy-atom lengths [10, 5, 3, 10, 5, 3]
Backbone dihedrals: 0
No polymerization head/tail detected (NFA, not a polymer)
```

**PM6 monomer (158 atoms, polymer repeat unit):**
```
Total rings: 10  (aromatic: 10, non-aromatic: 0)
Ring systems: 6 → sizes [12, 12, 5, 5, 5, 5]
  2 fused multi-ring system(s) (BDT + BDD), 4 standalone (flanker thiophenes)
Junction atoms: 4
Sidechain arms: 8  → heavy-atom lengths [5, 3, 5, 3, 5, 3, 5, 3]
Polymerization HEAD atom: 98
Polymerization TAIL atom: 2
HEAD↔TAIL graph distance: 19
```

## Head/tail detection algorithm (brief)

1. Find every aromatic C atom with:
   - exactly 1 hydrogen substituent
   - exactly 2 aromatic-ring neighbors
2. Compute pairwise graph distances between all such candidates
3. The pair at maximum graph distance is the head/tail pair

For a symmetric monomer, head/tail are chemically equivalent. For asymmetric ones, graph topology gives the most terminal pair.

## How opls-pipeline uses this skill

1. User provides a molecule mol2.
2. `opls-pipeline` calls `structure-analyze/describe_molecule.py` first.
3. Uses the output to decide:
   - molecule size ≤ 200 → proceed to LigParGen whole
   - molecule size > 200 → identify candidate cut bonds (alkyl sp3-sp3 far from rings, or backbone bonds for polymers) + bridge locations at each cut
   - polymer (backbone dihedrals > 0) → special handling for head/tail atoms
4. For polymer monomers that need trimer construction: opls-pipeline reads head/tail from this skill and builds the trimer mol2 programmatically.

## Limitations / edge cases

- **Non-standard SYBYL types** in mol2 (e.g., `PM6_C1` instead of `C.ar`) may confuse ring-order detection. The scripts handle the most common cases; complex inputs may need manual SYBYL cleanup.
- **Ring closure perception** is graph-based; molecules with very strained or non-Kekulized aromatic systems may misclassify 6- vs. 5-member rings.
- **Head/tail requires mol2** (needs explicit bond orders). LAMMPS `.data` inputs skip this step.
- **Fused ring identification** uses connected-component on ring-sharing-edge graph. Works for benzo-fused, thieno-fused, pyrrolo-fused systems.

## Tuning knobs (for future work)

- `auto_detect.py` ring search max size (currently 7) — change for macrocycles
- head/tail: could add stereochemistry / regiochemistry filters (e.g., prefer α-thiophene position)
- could add symmetry detection (C₂, Ci, etc.) for monomer → trimer builder
