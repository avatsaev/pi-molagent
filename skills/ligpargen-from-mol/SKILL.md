---
name: ligpargen-from-mol
description: Parameterize a small organic molecule with OPLS-AA. Accepts SMILES string OR a structure file (xyz/pdb/mol/mol2/sdf). Cross-validates the molecule with both RDKit and OpenBabel via InChI fingerprint, runs LigParGen v2.1 + BOSS 5.1 inside the apptainer 32-bit container, submits via SLURM with auto partition selection, and copies the user-chosen force-field output(s) to the requested directory.
---

# ligpargen-from-mol

Use this skill whenever the user asks to "parameterize", "get OPLS",
"make a force field", "ligpargen this", or similar, for a small organic
molecule (solvent, small drug, monomer fragment).

## When to invoke

- Input may be a SMILES (in conversation) or any structure file
  (xyz, pdb, mol, mol2, sdf — all readable by OpenBabel).
- User typically wants LAMMPS output but may want others.
- Always submit through SLURM (no Python on login per global CLAUDE.md).

## Workflow — strictly follow these steps in order

### Step 1 — Identify the molecule unambiguously

Run the dual-tool SMILES check:
```bash
bash ~/.claude/skills/ligpargen-from-mol/scripts/mol_to_smiles.sh <input>
```
where `<input>` is either an absolute file path or the literal string
`smiles:<SMILES>` (e.g. `smiles:CCCCCC`).

This script runs **two independent paths** and prints both:

- Path A — OpenBabel direct: input → canonical SMILES + InChI
- Path B — RDKit (direct mol2 read where possible, else OpenBabel→SDF→RDKit)
  → canonical SMILES + InChI
- Additionally, the script **round-trips through InChI** (`InChI → Mol →
  canonical SMILES` in RDKit) to produce a **CLEAN SMILES** with no
  `[H]` brackets and no `[C]`/`[N]` valence-forcing brackets. This is
  the `USE_SMILES` line it emits, and **this is the SMILES that gets
  passed to LigParGen**, not the Path A or Path B raw SMILES.
  Reason: LigParGen internally parses the SMILES with RDKit again, and
  RDKit's strict valence check rejects explicit-H / bracketed forms on
  conjugated aromatic rings (observed failure mode on every NFA-class
  molecule we tried). The InChI roundtrip strips those markers without
  changing the molecule.

Both libraries must agree on the **InChI** (the unique molecular
identifier). If they agree → checkpoint passed; report the canonical
SMILES + `USE_SMILES` + molecular formula to the user and proceed.

If they **disagree** → STOP. Report both InChIs and SMILES side by side.
Most common cause: the input file has ambiguous bond orders (e.g.,
mol2 from Materials Studio without aromaticity perception, or mislabeled
bond types like `am` on a non-amide bond, or missing ring-closing bonds,
or PDB with incomplete CONECT records). Ask the user to fix the input
file or provide a SMILES directly (`smiles:<...>`). Do not guess.

### Step 2 — Confirm output format(s) with the user

Default is **LAMMPS**. Always show the user the full menu and ask if they
want anything in addition to LAMMPS:

```
Available LigParGen output formats (LigParGen produces all of them in
one run; we copy whichever you want):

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

User answers with a comma-separated list; if no answer or "default",
use lammps only.

### Step 3 — Pick the SLURM partition based on live load

```bash
bash ~/.claude/skills/ligpargen-from-mol/scripts/pick_partition.sh
```

This script queries `va` and `job-limits jlbredas` (Puma + Ocelote),
prints current load, and recommends the best partition for a tiny
1-CPU / 4-GB / 30-min job. Preference order:
1. **Puma high_priority** (jlbredas) — fastest queue start, default.
2. **Puma standard** (jlbredas) — if high_priority CPU/job limit hit.
3. **Ocelote standard** (jlbredas) — if Puma is overloaded.
4. **Windfall** (Puma) — if everything else is at limit, or if the
   user explicitly wants no allocation usage.

Show the recommendation to the user; proceed unless they redirect.

### Step 4 — Submit and monitor

```bash
bash ~/.claude/skills/ligpargen-from-mol/scripts/parameterize.sh \
     --smiles "<canonical SMILES from step 1>" \
     --molname "<mol name>" \
     --resname "<3-letter residue>" \
     --formats "<comma-separated formats from step 2>" \
     --outdir "<absolute output dir>" \
     --partition "<from step 3>"
```

The driver will:
1. Generate the per-job SLURM script in `--outdir/.slurm/`.
2. `sbatch` it on the chosen cluster (auto-runs `slurm-selector.sh`).
3. Wait for completion (the job is short, typically <30 s).
4. Copy the requested output files into `--outdir`.
5. Print `OK <molname>` or report the failure log path.

## Defaults (always used unless the user overrides)

- Charge model: **CM1A-LBCC** (`-cgen CM1A-LBCC`)
- Optimization: `-o 0` (no QM optimization, single-point)
- Container: `/home/u20/ssaiev/boss_runtime.sif`
- Conda env: `ligpargen` (Python 3.7, RDKit 2020.09.1, OpenBabel 3.1.1)
- BOSSdir: `/home/u20/ssaiev/boss` (BOSS 5.1, oplsaa.par 2023-12-09)
- SLURM resources: 1 CPU, 4 GB, 30 min walltime

## Resname convention

If the user does not provide a 3-letter resname, derive one from the
molname (uppercase, first 3 letters, hyphen/underscore stripped). If the
molname is shorter than 3 chars, pad with X.

## Known size limit — BOSS silently dies above ~200 heavy atoms

Empirical from 2026-04-19 testing:
- **187 heavy atoms (Y6-class NFA): works**, BOSS z-matrix stage runs ~40 s.
- **208 heavy atoms (Y6-4Cl / bo-class NFA): BOSS silently dies** —
  produces 0-byte `out`, `bo.z`, `bo.pdb` files. No error message.
  The LigParGen log shows "Running BOSS" then "Parsing BOSS molecule
  outputs" and the next step crashes because there's nothing to parse.

Before submitting any molecule, check the atom count of the clean SMILES
via RDKit: `Chem.MolFromSmiles(s).GetNumHeavyAtoms()`. Or take the
`Atoms (incl H)` line from mol_to_smiles.sh output and subtract the H
count — heavy-atom count is the relevant limit.

- **≤ 150**: safe, proceed.
- **150–200**: usually works but may silently fail; if it fails, do not
  retry — fall through to the options below.
- **> 200**: refuse to submit directly. Offer the user one of:
  1. Fragment-based parameterization + stitching (split at single bonds
     between core/bridge/terminal/side-chain; run LigParGen on each
     fragment; merge `.lmp` by hand). Standard for NFA-class monomers.
  2. GAFF via `antechamber` (AmberTools) — different force field, but
     handles 500+ atoms routinely.
  3. Lift published OPLS-AA parameters from the literature.
  4. Shrink side chains (C11 → methyl) for methodology development,
     then patch side-chain params back in.

Make this limitation visible to the user before starting the job, not
after a confusing failure.

## Other failure modes to watch for

- InChI mismatch between RDKit and OpenBabel → ask user to clarify the molecule
- Input file has mis-labeled bond orders (e.g. Materials Studio puts `am`
  on conjugated C–C or C–N bonds, or writes Kekulé `1`/`2` alternation
  on atoms tagged `.ar`, giving valence ≥ 5) → do not try to auto-fix;
  ask user to supply a SMILES directly or edit the offending bonds
- Apptainer not loadable on the assigned node → fall back to other cluster
- LigParGen exits non-zero → read `<outdir>/.slurm/<molname>.log` and
  the matching `.err` and report the actual Python traceback / BOSS
  error to the user, do not retry blindly
- BOSS writes 0-byte `out`/`*.z` → this is the size limit above; do NOT
  keep retrying, escalate to user with fragmentation options
- SMILES with unusual valence (radicals, charged species) → CM1A may
  fail; surface this clearly

## Provenance to record on success

After every successful run, append a one-line record to
`<outdir>/parameterized.log`:

```
2026-04-19  cyclohexane  CHX  C1CCCCC1  lammps  job=21822401  ok
```

This makes the directory self-documenting for future reference.
