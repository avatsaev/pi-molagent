# `ligpargen-from-mol` — OPLS-AA parameterization via LigParGen + BOSS

> Parameterize a small organic molecule with OPLS-AA. Accepts SMILES string
> OR a structure file (xyz/pdb/mol/mol2/sdf). Cross-validates with both
> RDKit and OpenBabel via InChI fingerprint, runs **LigParGen v2.1 + BOSS
> 5.1** inside an apptainer 32-bit container, submits via SLURM with auto
> partition selection, and copies the user-chosen force-field output(s) to
> the requested directory.

**Layer**: 2 — Build & Parameterize. Low-level building block called by
[`opls-pipeline`](opls-pipeline.md) for every fragment.

**Inputs**: SMILES string (`smiles:CCO`) OR file (`.xyz`/`.pdb`/`.mol`/
`.mol2`/`.sdf`).

**Outputs**: LAMMPS `.lmp` (default) + any other formats the user requests.

**Dependencies**: apptainer (`/usr/bin/apptainer`), BOSS-runtime container
(`/home/u20/ssaiev/boss_runtime.sif`), `ligpargen` conda env (Python 3.7,
RDKit 2020.09.1, OpenBabel 3.1.1), SLURM.

---

## Strict 4-step protocol

The skill enforces a 4-step protocol; **do not skip**.

### Step 1 — Identify the molecule unambiguously

```bash
bash ligpargen-from-mol/scripts/mol_to_smiles.sh <input>
```

Where `<input>` is an absolute file path **or** the literal string
`smiles:<SMILES>` (e.g. `smiles:CCCCCC`).

The script runs two independent paths:

- **Path A — OpenBabel direct**: input → canonical SMILES + InChI.
- **Path B — RDKit**: direct mol2 read where possible, else
  OpenBabel→SDF→RDKit → canonical SMILES + InChI.

It then **round-trips through InChI**: `InChI → Mol → canonical SMILES` in
RDKit to produce a **CLEAN SMILES** with no `[H]` brackets and no
`[C]`/`[N]` valence-forcing brackets. This is the `USE_SMILES` line it
emits, and **that is the SMILES passed to LigParGen**.

_Why the round trip?_ LigParGen internally parses the SMILES with RDKit
again, and RDKit's strict valence check rejects explicit-H / bracketed
forms on conjugated aromatic rings. Observed failure mode on every NFA-
class molecule.

**Both libraries must agree on the InChI** (the unique molecular
identifier). If they agree → checkpoint passed; report canonical SMILES +
`USE_SMILES` + molecular formula and proceed. If they **disagree** → STOP.
Most common cause: ambiguous bond orders in the input (mol2 from Materials
Studio without aromaticity perception, or mislabelled bond types like
`am` on a non-amide bond, missing ring-closing bonds, or PDB with
incomplete CONECT records). Ask the user to fix the input or provide a
SMILES directly.

### Step 2 — Confirm output format(s)

Default: LAMMPS only. The full LigParGen menu is shown to the user:

```
lammps    → <name>.lammps.lmp                          [default]
gromacs   → <name>.gmx.itp + .gmx.gro
openmm    → <name>.openmm.xml + .openmm.pdb
charmm    → <name>.charmm.prm + .charmm.rtf + .charmm.pdb
tinker    → <name>.tinker.xyz + .tinker.key
q         → <name>.q.prm + .q.lib + .q.pdb
desmond   → <name>.desmond.cms
xplor     → <name>.xplor.top + .xplor.param
pqr       → <name>.pqr
boss      → all BOSS intermediate files (z-matrix, .out)
```

LigParGen produces all formats in one run; the skill copies the
user-requested ones.

### Step 3 — Pick the SLURM partition based on live load

```bash
bash ligpargen-from-mol/scripts/pick_partition.sh
```

Queries `va` and `job-limits jlbredas` on Puma + Ocelote, prints current
load, and recommends the best partition for a tiny 1-CPU / 4-GB / 30-min
job. Preference order:

1. **Puma `high_priority`** (`jlbredas`) — fastest queue start, default.
2. **Puma `standard`** (`jlbredas`) — if `high_priority` CPU/job limit is
   hit.
3. **Ocelote `standard`** (`jlbredas`) — if Puma is overloaded.
4. **`windfall`** (Puma) — if everything else is at limit, or user wants
   no allocation usage.

### Step 4 — Submit and monitor

```bash
bash ligpargen-from-mol/scripts/parameterize.sh \
     --smiles "<canonical SMILES from step 1>" \
     --molname "<mol name>" \
     --resname "<3-letter residue>" \
     --formats "<comma-separated formats>" \
     --outdir "<absolute output dir>" \
     --partition "<from step 3>"
```

The driver:

1. Generates the per-job SLURM script in `<outdir>/.slurm/`.
2. `sbatch`'s it on the chosen cluster (auto-runs `slurm-selector.sh`).
3. Waits for completion (typically < 30 s).
4. Copies the requested output files into `<outdir>`.
5. Prints `OK <molname>` or the failure log path.

---

## Defaults

| Setting      | Default                                                   |
| ------------ | --------------------------------------------------------- |
| Charge model | `CM1A-LBCC` (`-cgen CM1A-LBCC`)                           |
| Optimization | `-o 0` (no QM optimization, single-point)                 |
| Container    | `/home/u20/ssaiev/boss_runtime.sif`                       |
| Conda env    | `ligpargen` (Python 3.7)                                  |
| BOSSdir      | `/home/u20/ssaiev/boss` (BOSS 5.1, oplsaa.par 2023-12-09) |
| SLURM        | 1 CPU, 4 GB, 30 min                                       |

If no resname is provided: uppercase first 3 letters of the molname,
hyphens/underscores stripped, padded with `X` to 3 chars.

---

## Hard size limit — BOSS dies above ~200 heavy atoms

Empirical from 2026-04-19 testing:

- **187 heavy atoms** (Y6-class NFA): works, BOSS z-matrix ~40 s.
- **208 heavy atoms** (Y6-4Cl / bo-class NFA): **BOSS silently dies** —
  produces 0-byte `out`, `bo.z`, `bo.pdb`. No error message. LigParGen log
  shows "Running BOSS" then "Parsing BOSS molecule outputs" and crashes
  because there is nothing to parse.

Before submitting, check the atom count of the clean SMILES via RDKit
(`Chem.MolFromSmiles(s).GetNumHeavyAtoms()`) or subtract H count from the
`Atoms (incl H)` line in `mol_to_smiles.sh` output:

- **≤ 150**: safe.
- **150–200**: usually works but may silently fail; if it does, do NOT
  retry — fall through to the options below.
- **> 200**: skill refuses to submit. Offer one of:
  1. **Fragment-based parameterization + stitching** (split at single
     bonds between core/bridge/terminal/side-chain; run LigParGen on each
     fragment; merge `.lmp`). This is what `opls-pipeline` does
     automatically.
  2. **GAFF** via `antechamber` (different force field, handles 500+
     routinely).
  3. **Lift published OPLS-AA parameters from the literature.**
  4. **Shrink side chains** (C11 → methyl) for methodology development,
     then patch back.

---

## Other failure modes

- **InChI mismatch** between RDKit and OpenBabel → ask user to clarify.
- **Mis-labelled bond orders** (Materials Studio puts `am` on conjugated
  C–C, or writes Kekulé `1`/`2` on `.ar` atoms giving valence ≥ 5) → do
  not auto-fix; ask user to supply a SMILES directly.
- **Apptainer not loadable on the assigned node** → fall back to other
  cluster.
- **LigParGen exits non-zero** → read `<outdir>/.slurm/<molname>.log` and
  the matching `.err` and report the actual Python traceback / BOSS error;
  do not retry blindly.
- **BOSS writes 0-byte `out`/`*.z`** → size limit above; escalate, don't
  retry.
- **SMILES with unusual valence** (radicals, charged species) → CM1A may
  fail; surface clearly.

---

## Provenance log

After every successful run, append one line to
`<outdir>/parameterized.log`:

```
2026-04-19  cyclohexane  CHX  C1CCCCC1  lammps  job=21822401  ok
```

This makes the directory self-documenting.

---

## Related skills

- [`opls-pipeline`](opls-pipeline.md) — calls this for every fragment.
- [`structure-analyze`](structure-analyze.md) — heavy-atom count check
  before invocation.
