# End-to-end workflows

This document shows how the skills are composed into the real scientific
pipelines used in the Brédas group. Each pipeline references the per-skill
docs in [`skills/`](skills/).

> **Convention**: all "compute" steps run through SLURM on Puma /
> Ocelote. Only `*.py` calls listed as "(login, stdlib)" actually run on
> the login node — see [`claude_config.md`](claude_config.md) RULE #0.

---

## 1. Small solvent → OPLS-AA → packed box → MD

A new solvent enters the workflow as a SMILES string (or a hand-drawn
mol2). The goal is a 500-molecule equilibrated bulk at target density,
ready for χ calculations or polymer solvation.

```mermaid
flowchart TD
    A["SMILES or solvent.mol2"] --> B["ligpargen-from-mol<br/>dual-tool SMILES check<br/>InChI cross-validate"]
    B --> C["SLURM: LigParGen + BOSS<br/>OPLS-AA .lmp output"]
    C --> D["opls-pipeline<br/>compress + VMD + apply FF<br/>fix masses + improper centers"]
    D -. "(optional, conjugated)" .-> E["dft-charges<br/>M06-2X/6-31G** CM5"]
    D --> F["final.lmp / final.mol2<br/>(CM1A-LBCC charges)"]
    E --> F
    F --> G["solvent-pack<br/>count-density mode<br/>conformer harvest ON"]
    G --> H["SLURM: NVT vacuum conformer + packing"]
    H --> I["packed.data<br/>500 mols @ 0.87 g/cc"]
    I --> J["LAMMPS NPT equilibration<br/>(external)"]
```

### Step-by-step

1. **Identify** (`ligpargen-from-mol/scripts/mol_to_smiles.sh`): canonical
   SMILES from both OpenBabel and RDKit, plus InChI round-trip to produce
   `USE_SMILES`. STOP if RDKit and OpenBabel disagree on InChI.
2. **Parameterize** (`ligpargen-from-mol/scripts/parameterize.sh`):
   SLURM-submit LigParGen + BOSS inside apptainer container; copy `.lmp`
   (and any other requested formats) to outdir.
3. **(Optional)** for small molecules ≤ 200 atoms, the same call can be
   wrapped by `opls-pipeline` if you also want VMD-derived topology and
   the canonical improper-center fix.
4. **(Optional, for conjugated systems)** upgrade charges to DFT CM5 with
   [`dft-charges`](skills/dft-charges.md).
5. **Pack** (`solvent-pack/scripts/pack.py`): `count-density` mode, with
   conformer harvest ON (small flexible solvents). Submit to SLURM.
6. **Equilibrate** in LAMMPS (NPT 300 K, 1 atm, ~5 ns) — outside the
   skill scope; uses the canonical SLURM template in
   `knowledge/hpc.md`.

### Decision points

- **Heavy atoms > 200** → cannot use `ligpargen-from-mol` standalone;
  jump to workflow 2 (fragmented OPLS-AA).
- **Charges**: CM1A-LBCC is fine for hydrocarbons / simple solvents; for
  conjugated systems (donor-acceptor monomers, NFAs) → DFT CM5.
- **`conformer_temp`**: heavy-atom-aware cap `min(500, 200 + 50·√n_heavy)`
  — confirm with the user.

---

## 2. Conjugated polymer → trimer → fragmented OPLS-AA → multi-chain bulk → solvated → MD

The full ONR-2026-class pipeline: from a polymer monomer mol2 to a
production-ready polymer + solvent system for χ calculations.

```mermaid
flowchart TD
    M["monomer.mol2"] --> SA["structure-analyze<br/>rings, sidechains, HEAD/TAIL"]
    SA --> PB["polymer-builder<br/>trimer or N-mer<br/>iso/syn/atac, regio"]
    PB --> OP1["opls-pipeline (single chain)<br/>fragmented (>200 atoms)<br/>auto_design → carve → SLURM per fragment"]
    OP1 -. "(optional)" .-> DC["dft-charges<br/>CM5 from Gaussian log"]
    OP1 --> POL["polymer.lmp<br/>single chain, OPLS-AA"]
    DC --> POL
    POL --> SP1["solvent-pack (polymer-only box)<br/>box-count, conformers OFF"]
    SP1 --> POLBOX["polymer_NN.data<br/>M chains, ~200 Å box"]
    SOL["solvent.lmp from workflow 1"] --> SP2["solvent-pack (solvent box)<br/>count-density"]
    SP2 --> SOLBOX["solvent_KKK.data<br/>matched target density"]
    POLBOX --> MD["merge-data<br/>auto-swap, replicate, overlap cutoff 3 Å"]
    SOLBOX --> MD
    MD --> SYS["merged.data"]
    SYS --> EQ["LAMMPS NPT equilibration<br/>(external; see knowledge/lammps.md)"]
    EQ -. "diverged?" .-> DF["dihedral-fit-pipeline<br/>(refit torsions from DFT)"]
    DF --> POL
```

### Step-by-step

1. **Audit** with [`structure-analyze`](skills/structure-analyze.md):
   confirm rings, side-chain arm lengths, identify HEAD/TAIL atom IDs.
2. **Build chain** with [`polymer-builder`](skills/polymer-builder.md):
   N-mer × 1 chain, isotactic (start clean — anneal with MD later).
   Output: `polymer.mol2` + `polymer.data` (geometry only).
3. **Parameterize** with [`opls-pipeline`](skills/opls-pipeline.md): the
   polymer is > 200 atoms → automatic fragmentation. Phase A submits one
   SLURM job per fragment; Phase B compresses, VMD-stitches, and writes
   `final.lmp` + `final.mol2`. *Trimer-construction sub-step* fires if
   `backbone_dihedrals > 0` (uses HEAD/TAIL from structure-analyze).
4. **(Optional)** charge upgrade via [`dft-charges`](skills/dft-charges.md).
5. **Pack polymer** with [`solvent-pack`](skills/solvent-pack.md): `box-count`
   mode (you fix box + chain count); **conformers OFF** for long polymer
   chains (vacuum collapses them to globules).
6. **Pack solvent** with `solvent-pack`: `count-density` mode at target
   density.
7. **Merge** with [`merge-data`](skills/merge-data.md): auto-swaps (polymer
   becomes A), replicates solvent box to cover polymer box, deletes
   overlapping solvent (3 Å cutoff).
8. **Equilibrate** in LAMMPS using the canonical OPLS-AA setup
   (`pair_style lj/cut/coul/long 12.0`, `kspace_style pppm 1.0e-4`,
   `dihedral_style nharmonic`, `special_bonds 0.0 0.0 0.5`).
9. **(Iterate)** if torsions disagree with DFT, refit with
   [`dihedral-fit-pipeline`](skills/dihedral-fit-pipeline.md) and replace
   the dihedral coeffs in `polymer.lmp`.

### Critical gotchas (from `lessons/lammps-gotchas.md`)

- **`reset_atoms id` in merge** — never. Scatters polymer atoms across
  the merged-system ID range and silently breaks `Colvars
  atomNumbersRange`. `reset_atoms mol solvent` is fine.
- **Inverted `group polymer type`** — verify against atom-type counts in
  the data file *before* every production. (18 productions corrupted in
  2026-05 from this.)
- **Vacuum slab from solvent box smaller than polymer box** — `merge-data`
  prints a box-fit summary; never skip it.

---

## 3. Refine a polymer's torsion potential from DFT

When NPT equilibration shows the polymer adopting unphysical
conformations (or χ values diverge across runs), the dihedral potentials
in the OPLS-AA file need re-fitting against gas-phase DFT torsion scans.

```mermaid
flowchart TD
    POL["molecule.data (OPLS-AA polymer/monomer)"] --> S0["Stage 0: 00_topology.py<br/>parse data, ingest DFT csvs"]
    DFT_CSV["dft_scans_raw/*.csv (or run stage 0b for fresh)"] --> S0
    S0 --> G0["pause for user 'next'"]
    G0 --> S1["Stage 1: 01_dft_outlier_audit.py<br/>curvature MAD + drift cross-link<br/>writes dft_scans_repaired/"]
    S1 --> G1["REPORT.md + plots/<br/>user reviews"]
    G1 --> S2["Stage 2: 02_lammps_initial_scan.py<br/>SLURM T x K sweep, key dih zeroed<br/>4 x 5 = 20 jobs / path"]
    S2 --> G2["best_choices.json + plots<br/>user reviews"]
    G2 --> S3["Stage 3: 03_fit.py<br/>ΔE = DFT − LAMMPS_zero<br/>nharmonic per family, N elbow, half-range winner"]
    S3 --> G3["coefficients.json (candidates) + plots"]
    G3 --> S4["Stage 4: 04_verification.py<br/>LAMMPS replay 3-phase:<br/>1) each terminal cand<br/>2) top-1 terminal + each internal<br/>3) top-1 terminal + top internal, RESCAN terminal"]
    S4 --> G4["coefficients.json (verified) + plots"]
    G4 --> S5["Stage 5: 05_ordering_test.py<br/>cross-path ordering gate<br/>hard-fail on non-top-2 swap"]
    S5 --> OUT["FINAL coefficients<br/>drop into polymer.lmp Dihedral Coeffs"]
```

### Why six stages?

The pipeline is **strictly human-in-the-loop**:

- Every stage produces a `REPORT.md` + `plots/` folder.
- The agent prints both paths to chat and **stops**.
- The user types "next" / "ok" / "go" to advance.

The autopilot guard (`gates.py`) refuses to run unless an env var is set
manually — see [the rule in the skill doc](skills/dihedral-fit-pipeline.md#critical-rules-for-the-assistant).

### What each stage produces

| Stage | Output | Verifies |
|---|---|---|
| 0 | `00_inputs/topology.json`, `00_inputs/dft_scans/` | DFT consistency, topology parse |
| 0b (optional) | submitted Gaussian scans | Gaussian template + paths_meta |
| 1 | `dft_scans_repaired/`, `diagnosis_*.md` | DFT smoothness + xyz drift |
| 2 | `sweep_results.csv`, `best_choices.json` | LAMMPS scan quality per (T, K) |
| 3 | `Fitting/coefficients.json`, `candidates.csv` | per-family fit + N selection |
| 4 | `04_verification/iter_*`, `coefficients.json` | full LAMMPS replay, terminal + internal |
| 5 | `ordering_check.json` | cross-path energetic ordering matches DFT |

### Honest limits

- 1-D `nharmonic` cannot fit OCCO × COCC coupling (gauche-effect
  inversion in DME); residual ceiling ~4.3 kcal/mol max RMSE.
- Outlier detection is local-smoothness MAD — pathological multi-basin
  DFT jumps need manual cleanup.
- Ordering gate is a hard requirement; override only via
  `--ignore-ordering` (logged in REPORT).

---

## 4. Subset extraction & re-merging

Less common but routine: extract specific chains from an existing bulk
to build a smaller test system (e.g. 5 chains from a 10-chain
equilibrated system) and re-solvate.

```mermaid
flowchart LR
    BULK["bulk_10ch.data<br/>(equilibrated)"] --> WU["wrap-unwrap: validate_box.py<br/>then unwrap.py to fix image flags"]
    WU --> EX["extract-molecules<br/>-m 2,3,6,7,10"]
    EX --> SUB["polymer_5ch.data<br/>(chain-grouped, mol 1..5)"]
    SUB --> MG["merge-data<br/>with fresh solvent box"]
    SOL["solvent_2500.data"] --> MG
    MG --> NEW["new_5ch_system.data"]
```

### Verification protocol (mandatory)

Before using the extracted file in production:

1. Eyeball atom / bond / angle counts (`per_mol × K`).
2. Run two LAMMPS SPs and compare:
   - SP on `--keep-original-ids` output (filtered, NOT renumbered).
   - SP on default output (filtered + chain-grouped renumbered).
   - **Energies MUST be bit-identical.** Mismatch = topology-remap bug.
3. Optionally: unwrap the extracted file and verify per-chain Rg matches
   the source-file Rg for the selected chains.

---

## 5. Plotting any results

Every result CSV produced by any of the workflows above feeds into
[`plot-standards`](skills/plot-standards.md). The agent:

1. Adds a `build_<name>()` function to `figures_standard/rebuild_all.py`.
2. Drops a universal template into `_templates/<name>.py`.
3. Registers in `BUILDERS` + `DESCRIPTIONS`.
4. Runs `python rebuild_all.py <name>`.

The skill enforces:

- ALL knobs in one block at the top of the script.
- Each subfolder self-contained (single script + data.csv + info.txt +
  PNG).
- No overlap between data and decorations.
- Audience-friendly names in any paper/slide figure.
- Pair plots share sort rule, y-range, colors, legend, figure size.

The narrow plotting exception (matplotlib + small pandas, < 60 s, single-
threaded) allows the rebuild to run on the **login node**; ML-heavy
rebuilds (`rebuild_ml.sh`) go through SLURM.

---

## Putting it all together: a real ONR-2026 study

```mermaid
flowchart TD
    subgraph Inputs
      M1["13 polymer monomers .mol2"]
      M2["10 solvent SMILES"]
    end

    M1 --> SA["structure-analyze (per polymer)"]
    SA --> PB["polymer-builder (each polymer N-mer x M chain)"]
    PB --> OP["opls-pipeline (fragmented)"]
    OP --> DC["dft-charges (CM5 upgrade)"]
    DC --> POLS["13 polymer.lmp"]

    M2 --> LP["ligpargen-from-mol (per solvent)"]
    LP --> SOLS["10 solvent.lmp"]

    POLS --> SP1["solvent-pack: polymer-only"]
    SOLS --> SP2["solvent-pack: solvent box"]

    SP1 --> MG["merge-data (130 combinations)"]
    SP2 --> MG

    MG --> EQ["LAMMPS NPT (parallel SLURM)"]
    EQ --> ANA["analysis: chi, Rg, MSD, density"]
    ANA --> PS["plot-standards: figures_standard/"]

    EQ -. "torsion mismatch?" .-> DF["dihedral-fit-pipeline (per polymer)"]
    DF --> POLS
```

13 polymers × 10 solvents = 130 systems, each ~50–100 k atoms, ~66 ns
production runs each.

**This is what the skills are for.** Without the toolchain, each cell of
that grid would be ~2 hours of human work; with the toolchain, it is a
handful of orchestration sessions per polymer family.
