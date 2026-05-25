# share_molagent — Documentation

This repository bundles a Claude Code configuration and a collection of agent
skills that together form an end-to-end **scientific molecular analysis
toolchain** for the Brédas group at the University of Arizona. The focus is on:

- OPLS-AA force-field parameterization of organic molecules (small solvents,
  large non-fullerene acceptors, polymer monomers).
- Polymer chain construction and bulk packing.
- LAMMPS molecular-dynamics input preparation (topology merge, wrapping,
  extraction).
- DFT (Gaussian) torsion-scan and charge workflows feeding back into the
  classical force field.
- Disciplined plotting and HPC submission on the UArizona Puma / Ocelote
  clusters.

The skills are designed to be composed: most "real" tasks chain three to six
skills together (e.g. *monomer → structure-analyze → polymer-builder →
opls-pipeline → solvent-pack → merge-data → LAMMPS*). The
[workflows guide](workflows.md) walks through each of those compositions.

---

## How to read this documentation

| Document | Audience | Read it when |
|---|---|---|
| [`claude_config.md`](claude_config.md) | anyone using Claude Code with this repo | first — describes the global rules, knowledge, lessons, and team protocol that apply to *every* invocation |
| [`workflows.md`](workflows.md) | scientist running a real study | you have a molecule and want to know which skills to chain to reach a LAMMPS production run |
| [`skills/<name>.md`](skills/) | scientist or developer extending a skill | you need the full reference for a single skill — inputs, outputs, CLI, internals, gotchas, integration |
| [`glossary.md`](glossary.md) | newcomer | unfamiliar with terms like `nharmonic`, `CM5`, `mol2`, `LigParGen`, OPLS-AA, χ |

---

## Skill catalog

The skills fall into five functional layers:

```mermaid
graph TD
  A[Layer 1: Structural Analysis] --> B[Layer 2: Build & Parameterize]
  B --> C[Layer 3: Pack & Merge]
  C --> D[Layer 4: Simulate / Analyze]
  D --> E[Layer 5: Tune & Refit]

  A -. structure-analyze .-> A
  B -. polymer-builder, ligpargen-from-mol, opls-pipeline .-> B
  C -. solvent-pack, merge-data, wrap-unwrap, extract-molecules .-> C
  D -. LAMMPS (external) + plot-standards .-> D
  E -. dft-charges, dihedral-fit-pipeline .-> E
```

| # | Skill | One-line purpose | Layer |
|---|---|---|---|
| 1 | [`structure-analyze`](skills/structure-analyze.md) | Rings, sidechains, junctions, polymer head/tail from `.mol2` / `.data` | 1 |
| 2 | [`polymer-builder`](skills/polymer-builder.md) | Build N-mer × M-chain polymer geometry from a monomer | 2 |
| 3 | [`ligpargen-from-mol`](skills/ligpargen-from-mol.md) | OPLS-AA parameterization of a small molecule via LigParGen + BOSS | 2 |
| 4 | [`opls-pipeline`](skills/opls-pipeline.md) | Whole or fragmented OPLS-AA force-field generator for any organic molecule | 2 |
| 5 | [`solvent-pack`](skills/solvent-pack.md) | Pack copies of a single molecule into an orthorhombic box | 3 |
| 6 | [`merge-data`](skills/merge-data.md) | Python-native merge of two LAMMPS data files (polymer + solvent) | 3 |
| 7 | [`wrap-unwrap`](skills/wrap-unwrap.md) | PBC wrap/unwrap across `.data`, `.mol2`, `.xyz`, `.pdb` | 3 |
| 8 | [`extract-molecules`](skills/extract-molecules.md) | Extract specific mol IDs from a LAMMPS data file with full renumbering | 3 |
| 9 | [`dft-charges`](skills/dft-charges.md) | Replace LigParGen CM1A-LBCC charges with Gaussian-derived CM5 | 5 |
| 10 | [`dihedral-fit-pipeline`](skills/dihedral-fit-pipeline.md) | Fit `nharmonic` dihedrals to DFT torsion scans, six gated stages | 5 |
| 11 | [`plot-standards`](skills/plot-standards.md) | THE canonical figure pipeline (every project uses this) | 4 |
| 12 | [`find-skills`](skills/find-skills.md) | Discover and install skills via `npx skills` | meta |
| 13 | [`context7-mcp`](skills/context7-mcp.md) | Fetch up-to-date library docs via Context7 MCP | meta |

---

## End-to-end pipelines (preview)

See [`workflows.md`](workflows.md) for full diagrams. Three canonical examples:

1. **Small solvent → OPLS-AA → packed box → MD.** Six skills, mostly
   automatable.
2. **Conjugated polymer → trimer → fragmented OPLS-AA → multi-chain bulk →
   solvated → MD.** Ten-step pipeline, several human-gated decisions.
3. **Refine a polymer's torsion potential from DFT.** Six gated stages,
   strictly human-in-the-loop.

---

## Conventions used throughout

- **HPC**: UArizona Puma (94 cores/node, AMD EPYC) and Ocelote (28 cores/node,
  Intel Xeon, P100 GPU). Primary account `jlbredas`, partition `high_priority`.
  See [`claude_config.md`](claude_config.md) for the SLURM templates and limits.
- **Login-node policy**: pure-stdlib Python only. Anything importing `numpy`,
  `rdkit`, `openbabel`, etc. goes through SLURM. The skills enforce this.
- **Force field**: OPLS-AA with `pair_style lj/cut/coul/long 12.0`,
  `kspace_style pppm 1.0e-4`, `dihedral_style nharmonic`,
  `special_bonds lj/coul 0.0 0.0 0.5`, `mix geometric`. These are baked into
  the skill outputs.
- **Atomicity**: every long-running skill stages outputs (writes `final.dft.*`
  / `<output>_N.data` first, then atomic `mv` after verification passes).
- **Human gates**: skills that consume real allocation hours (Gaussian DFT,
  SLURM LAMMPS sweeps) pause at every stage and report a `REPORT.md` + plot
  folder before continuing.

---

## File layout of this repository

```
share_molagent/
├── claude_config/          ← global Claude Code config (CLAUDE.md, rules, knowledge, lessons)
├── skills/                 ← all skills (SKILL.md + scripts/ + examples/)
├── vmd-1.9.4a55/           ← VMD distribution (NOT documented here)
└── docs/                   ← this documentation
    ├── README.md           ← you are here
    ├── claude_config.md    ← global config walkthrough
    ├── workflows.md        ← end-to-end pipelines
    ├── glossary.md         ← term cheat-sheet
    └── skills/             ← per-skill reference
```
