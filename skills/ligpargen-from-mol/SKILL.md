---
name: ligpargen-from-mol
description: Parameterize a small organic molecule (up to ~200 heavy atoms) with OPLS-AA using LigParGen 2.1 + BOSS 5.1. Input is a SMILES string or a structure file (xyz/pdb/mol/mol2/sdf); output is a LAMMPS data file by default (GROMACS/OpenMM/CHARMM/Tinker/Q/Desmond/XPLOR/PQR also available). The molecule identity is cross-checked with RDKit and OpenBabel before anything is submitted.
---

# ligpargen-from-mol

Parameterize ONE small organic molecule with OPLS-AA. Use when the user asks to
"parameterize", "get OPLS", "make a force field", or "ligpargen this" for a
solvent, small drug, or monomer-sized molecule.

## Dependencies  (resolved from molagent.json — this skill hardcodes nothing)

| need              | molagent.json key(s)                                   | resolved via                     |
|-------------------|--------------------------------------------------------|----------------------------------|
| scheduler         | `runner.mode`, `runner.slurm.*`                        | `lib/molagent_runner.py`         |
| container runtime | `binaries.apptainer`                                   | `lib/resolve_binary.sh apptainer`|
| BOSS + LigParGen  | `ligpargen.container` / `boss_dir` / `src_dir` / `conda_python` | `lib/resolve_ligpargen.sh` |
| RDKit + OpenBabel | on PATH, else `ligpargen.conda_profile` / `conda_env`  | `scripts/mol_to_smiles.sh`       |

If a required key is unset, the resolver prints exactly what to add to
`molagent.json` and to run `/molagent:doctor`. This skill never hardcodes a
path, account, or partition, and never picks a partition from live load.

## Inputs / outputs

- **Input:** `smiles:<SMILES>` or an absolute structure-file path.
- **Output:** `<outdir>/<name>.lammps.lmp` (default). Other formats on request.

## Procedure — follow in order

### 1. Identify the molecule (never guess)
`bash scripts/mol_to_smiles.sh <input>`   (input = file path or `smiles:<SMILES>`)

Two independent identifiers are compared on their **InChI**:
- OpenBabel: input → SMILES + InChI.
- RDKit: input → SMILES + InChI, then an InChI round-trip → a clean SMILES
  (`USE_SMILES`) with no explicit-H / valence brackets. `USE_SMILES` is what
  LigParGen receives (LigParGen re-parses with RDKit, whose strict valence check
  rejects bracketed aromatic forms — the failure mode on conjugated rings).

- InChIs **agree** → report canonical SMILES + formula, proceed.
- InChIs **disagree** → STOP, show both. Usual cause: ambiguous bond orders in
  the input (mislabeled `am`/aromatic bonds, missing ring closures). Ask the
  user to fix the file or supply a SMILES directly. Do not auto-fix.

### 2. Confirm output format(s)
Default is **LAMMPS**. One LigParGen run emits every format; we copy the ones
requested. Also available: GROMACS, OpenMM, CHARMM, Tinker, Q, Desmond, XPLOR,
PQR, and the raw BOSS intermediates.

### 3. Submit and collect
`bash scripts/parameterize.sh --smiles "<USE_SMILES>" --molname <name> \
     --resname <3-letter> --formats <list> --outdir <abs dir>`

The driver resolves BOSS/LigParGen paths and the container from `molagent.json`,
builds the job from `runner.slurm` (account / partition / qos), submits per
`runner.mode` (slurm / local / dry-run), copies the requested outputs into
`<outdir>`, and prints `OK <name>` or the path to the failure log. No partition
is chosen here — it comes from config.

## Defaults  (override only on request)

- Charge model **CM1A-LBCC** (`ligpargen.charge_model`), single point (`-o 0`).
- Job resources: 1 CPU, 4 GB, 30 min.
- Resname: the user's 3-letter code, else the first 3 letters of the molname
  (uppercase, padded to 3 with `X`).

## Size limit — hard

BOSS silently fails above **~200 heavy atoms**. Check the heavy-atom count from
step 1 first. If > 200: do NOT submit — hand off to the `opls-pipeline` skill
(fragment → parameterize → stitch). Tell the user before starting, not after a
confusing failure.

## Failure modes

- InChI mismatch → ask the user to clarify the molecule (step 1).
- Mislabeled bond orders (Materials Studio writes `am` on conjugated bonds, or
  Kekulé orders on `.ar` atoms) → ask for a SMILES; do not auto-fix.
- LigParGen/BOSS exits non-zero or writes a 0-byte output → read
  `<outdir>/.slurm/<name>.{log,err}` and report the real error; a 0-byte output
  is the size limit — escalate to fragmentation, do not retry.
- Container not runnable on the assigned node → surface it; do not retry blindly.
