---
name: gaussian-structure-check
description: Pre-flight validator for a molecular structure before any Gaussian input is written. Reads .com/.gjf/.gau/.inp, .xyz, .pdb/.ent, .mol/.sdf/.mol2, any text coordinate table, or a SMILES string; builds connectivity, counts disconnected fragments, flags overlapping atoms, isolated atoms and bad valence/coordination, infers charge and multiplicity, checks electron-count parity, and returns PASS / WARNING / REVIEW_REQUIRED. Use when the user says "check this structure", "validate my geometry", "is this molecule OK for Gaussian", "how many fragments", "check charge and multiplicity", "check connectivity", "does my xyz look right", or before running gaussian-input-builder and any downstream Gaussian workflow.
---

# gaussian-structure-check

Runs one validator script on one structure and prints a STEP 1 SUMMARY with a
status of `PASS`, `WARNING` or `REVIEW_REQUIRED`, optionally as a JSON report.
Writes no Gaussian input and runs no quantum-chemistry program.

## When to use

- The user asks to validate, check, sanity-check or inspect a structure /
  geometry / connectivity / fragment count / charge / multiplicity.
- Mandatory first step before `gaussian-input-builder` and before every
  downstream Gaussian skill (`gaussian-sp`, `gaussian-freq`, `gaussian-scan`,
  `gaussian-tddft`, `gaussian-deltae`, `gaussian-fix-imag`,
  `gaussian-tuned-omega`). Never let those consume an unchecked structure.
- Do NOT use to write a `.com` / `.gjf` → `gaussian-input-builder` (it calls
  this validator internally; running it separately first is still allowed).
- Do NOT use to read a Gaussian `.log` → `gaussian-parse-output`.
- Do NOT use for rings / side chains / polymer head-tail topology →
  `structure-analyze`.
- Do NOT use for force-field parameterization → `ligpargen-from-mol` or
  `opls-pipeline`.

## Dependencies

| need | molagent.json key | resolved via |
|---|---|---|
| python interpreter (must import `numpy` and `networkx`) | `binaries.python` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python` |
| RDKit and/or OpenBabel python bindings — required ONLY for `--smiles` | — | must be importable by the interpreter above |
| `obabel` CLI — SMILES fallback #3 ONLY | `binaries.obabel` (not yet wired; see Limits) | the script does a bare `PATH` lookup |

No scheduler, no account, no partition, no qos, no container: this skill reads a
file and prints a report. A missing RDKit / OpenBabel is not fatal for
coordinate files — every non-SMILES format has a pure-python parser.

## Inputs / outputs

Inputs — exactly one of:
- `--input <file>`: `.com` `.gjf` `.gau` `.inp` (Gaussian), `.xyz`,
  `.pdb` `.ent`, `.mol` `.sdf` `.mol2`, or any other text file containing a
  Cartesian coordinate table (`.dat`, `.txt`, `.coord`, `.geom`, unknown
  extensions).
- `--smiles "<SMILES>"`: 3D coordinates are generated (RDKit → OpenBabel python
  → `obabel` CLI, in that order).

Outputs, in the current working directory:
- stdout: `STEP 1 SUMMARY` table (or the long report with `--details`).
- `<prefix>_step1_structure_check.json` — only with `--json`. `<prefix>` is
  `--out-prefix` if given, else the molecule name (input file stem, or `--name`,
  or `smiles_structure`).
- Exit code: `0` = PASS or WARNING, `2` = REVIEW_REQUIRED, `1` = script error.

## Procedure

Set these once:

```bash
SKILL_DIR="$MOLAGENT_PKG_ROOT/skills/gaussian-structure-check"
PY="$("$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python)"
WORKDIR=<absolute path where the JSON report may be written>
STRUCT=<absolute path to the structure file>     # leave unset if using SMILES
cd "$WORKDIR"
```

CHECK: `"$PY" -c "import numpy, networkx"` exits 0.
ON FAIL: stop and tell the user that `binaries.python` in `molagent.json` points
to an interpreter without `numpy`/`networkx`, and to run `/molagent:doctor`.

### 1. Establish the input mode

- User gave a file path → use `--input "$STRUCT"`.
- User gave a SMILES string → use `--smiles "<SMILES>" --name <molname>`.
- User gave neither → ask verbatim: "Give me either the path to a structure file
  (.com/.gjf/.xyz/.pdb/.mol/.sdf/.mol2 or a text coordinate table) or a SMILES
  string." Allowed answers: an absolute file path, or a SMILES string.

CHECK: exactly one of `--input` / `--smiles` will be passed.
ON FAIL: passing neither exits 1 with `ERROR: Provide either --input or --smiles`.

### 2. Translate the user's stated charge/spin into `--state`

Pass `--state` only if the user stated a state. If the user said nothing about
charge or spin, pass no `--state` and let the script report a provisional guess.

| user wording | `--state` value |
|---|---|
| neutral, closed shell, neutral closed-shell | `neutral` |
| cation, closed-shell cation | `cation` |
| anion, closed-shell anion | `anion` |
| radical, neutral radical | `radical` |
| radical cation, cation radical | `radical-cation` |
| radical anion, anion radical | `radical-anion` |
| triplet, neutral triplet | `triplet` |
| any other state (quartet, dication, dianion, quintet, …) | the two integers, e.g. `--state "2 1"`, `--state "-2 1"`, `--state "0 4"` |
| explicit "charge X multiplicity Y" | `--state "X Y"` |

Numeric form is `"<charge> <multiplicity>"`, charge may be signed,
multiplicity must be a positive integer.

CHECK: the value is one of the alias strings above or matches
`^[+-]?[0-9]+ [1-9][0-9]*$`.
ON FAIL: any other string exits 1 with
`ERROR: Could not understand --state '<text>'`. Re-ask the user for either an
alias from the table or two integers.

### 3. Run the check

```bash
"$PY" "$SKILL_DIR/scripts/check_structure.py" \
    --input "$STRUCT" \
    [--state "<value from step 2>"] \
    --json
echo "exit=$?"
```

SMILES variant:

```bash
"$PY" "$SKILL_DIR/scripts/check_structure.py" \
    --smiles "<SMILES>" --name <molname> \
    [--state "<value from step 2>"] \
    --json
echo "exit=$?"
```

CHECK: `exit=0` or `exit=2`, and stdout contains a `STEP 1 SUMMARY` block with a
`Status` row.
ON FAIL (`exit=1`): read the `ERROR:` line on stderr and go to step 7.

### 4. Read the status row and gate

Read the `Status` row of `STEP 1 SUMMARY`.

- `Status : PASS` (exit 0) → report the summary; downstream Gaussian skills may
  proceed.
- `Status : WARNING` (exit 0) → report every line in the `Messages` block to the
  user, then proceed. If the row `Confirm q/m? : True` is present, go to step 5
  before proceeding.
- `Status : REVIEW_REQUIRED` (exit 2) → do NOT hand the structure to any
  downstream skill. Go to step 6.

The summary truncates warnings, contacts and messages at 12 entries each. If any
`... N more` line appears, rerun the exact same command with `--details` added to
get the full text before reporting.

### 5. Charge/multiplicity confirmation gate

`Confirm q/m? : True` means the input format did not carry BOTH an explicit
charge and an explicit multiplicity (only Gaussian `.com/.gjf/.gau/.inp` files
do). Geometry alone cannot determine total charge or spin.

Ask the user verbatim: "The file does not define charge and multiplicity. What
is the state? Reply with one of: neutral, cation, anion, radical,
radical-cation, radical-anion, triplet, or two integers `charge multiplicity`."
Allowed answers: those alias strings, or two integers.

Rerun step 3 with the resulting `--state`.

CHECK: the rerun prints `Parity OK : True`.
ON FAIL (`Parity OK : False`): the electron count contradicts the declared
multiplicity (singlet/triplet/quintet need an even electron count;
doublet/quartet/sextet need an odd one). Report the electron count from the
`Messages` block and ask the user to correct the charge or the multiplicity.
Never silently change either value yourself.

### 6. Diagnose REVIEW_REQUIRED

Rerun with `--details` to get full text:

```bash
"$PY" "$SKILL_DIR/scripts/check_structure.py" --input "$STRUCT" [--state ...] --details
```

Match the reported issue and take exactly the listed action:

| reported issue | action |
|---|---|
| `Suspicious short contacts` (any pair with d < 0.40 × (r_i + r_j)) | STOP. Report the atom pairs and distances. Ask the user: "Atoms N and M are N.NN Å apart — the geometry is overlapping. Send a corrected/re-optimized structure, or reply `force` to proceed anyway." Allowed answers: a new file path, or `force`. Never raise `--tol` to hide this. |
| `isolated_atom` — atom has no detected bonds | Rerun once with `--tol 1.25`. If the atom bonds, report the new status. If it stays isolated, ask the user whether that atom is an intended separate species (counter-ion, solvent molecule) or a coordinate error. |
| `too_many_neighbors` — degree above the loose ceiling | Distance connectivity over-bonded the atom. Rerun once with `--tol 1.10`. If the count stays too high, the geometry is corrupted — STOP and report. |
| `metal_overcoordination` | Rerun once with `--metal-tol 1.20`. If still flagged, report the coordination number and ask the user to confirm it is chemically intended. |
| `User-declared state ... is not consistent with multiplicity` | Go to step 5 and re-ask for charge/multiplicity. |

Never raise `--tol` above `1.35`, and never use `1.50`: a 1.50 cutoff invents
false bonds in packed donor–acceptor systems, π-stacked structures and molecular
aggregates.

CHECK: after a permitted rerun, the `Status` row is `PASS` or `WARNING`.
ON FAIL: STOP and report to the user; do not edit the structure yourself and do
not proceed to a downstream Gaussian skill.

### 7. Handle exit code 1

| stderr `ERROR:` text | action |
|---|---|
| `Could not parse input file '<p>' as any supported coordinate format` | The file is binary/proprietary or has no recognizable coordinate table. Ask the user to convert it to `.xyz`, `.pdb`, `.mol`, `.sdf` or `.com` first. |
| `Could not generate a 3D structure from SMILES` | All three builders failed. Ask the user for a 3D coordinate file (`.xyz`/`.sdf`/`.pdb`/`.com`) instead of a SMILES. |
| `Could not understand --state '<text>'` | Go back to step 2. |
| `Could not find a valid Gaussian charge/multiplicity line followed by coordinates` | The `.com` has no `charge mult` line directly above the coordinate block. Ask the user to fix the Gaussian input or supply the geometry as `.xyz`. |
| `Unknown element '<tok>'` | A pseudo-atom (`Bq`, `Tv`) or a typo. This validator handles real elements only. Ask the user to remove ghost/dummy atoms. |

### 8. Report and hand off

Report to the user: name, format, atom count, formula, fragment count, bond
count, connectivity source, charge/multiplicity with their sources, parity,
status, and every message. State the JSON report path if `--json` was used.

If the fragment count is > 1, say so explicitly: the structure is a molecular
complex, not one covalently connected molecule. Two disconnected fragments in a
donor–acceptor complex is normal and is a `WARNING`, not a failure.

## Defaults

| default | value | override flag |
|---|---|---|
| distance cutoff, normal atoms | `1.20 × (r_cov_i + r_cov_j)` | `--tol <float>` |
| distance cutoff, metal-involving pairs | `1.35 × (r_cov_i + r_cov_j)` | `--metal-tol <float>` |
| overlap / short-contact threshold | `0.40 × (r_cov_i + r_cov_j)` | none (fixed) |
| H–H pairs in distance connectivity | never bonded | none (fixed) |
| connectivity source | explicit bonds from the file when present, else distance-based | `--force-distance` rebuilds from distances and ignores file bonds |
| report verbosity | compact summary, 12 entries per block | `--details` (full report), `--verbose` (RDKit/OpenBabel import diagnostics on stderr) |
| JSON report | not written | `--json`, name prefix via `--out-prefix <str>` |
| molecule name | input file stem, or `smiles_structure` | `--name <str>` |
| declared state | none (provisional inference) | `--state <value>` |

Charge is taken in this priority order: explicit charge from the file → sum of
formal charges from a molecule format → `--state` → `0` as a provisional
candidate. Multiplicity: explicit multiplicity from a Gaussian file → `--state`
→ `1` if the electron count is even else `2`.

## Limits

- Handles real elements only (Z = 1–118). Gaussian pseudo-atoms `Bq` and `Tv`
  are rejected. Isotope labels are normalized: `D`/`T` → `H`, `13C`/`C-13` → `C`.
- Reports charge and multiplicity; it does NOT decide them. For any format other
  than a Gaussian input, `Confirm q/m?` is `True` and the user must confirm.
- Does not assign bond orders. The short-distance multiple-bond logic only
  suppresses false under-valence warnings; it never creates connectivity and
  never claims an exact bond order. Do not report inferred bond orders as fact.
- PDB `CONECT` records give connectivity but not reliable bond orders, and a PDB
  never defines the total molecular charge.
- Metals get only a loose overcoordination ceiling (8 through period 5, 12 for
  period 6+); organic valence rules are deliberately not applied to them.
- Does not read or write Gaussian route lines, does not submit jobs, does not
  optimize geometries. Geometry problems are reported, never repaired — hand a
  broken geometry back to the user.
- `obabel` is looked up on `PATH` by the script, not through
  `binaries.obabel`. If the SMILES path fails on a node without `obabel` on
  `PATH`, report it; do not modify the script.

## Failure modes

| symptom | cause | action |
|---|---|---|
| exit 1, any `ERROR:` line | script-level error (bad flags, unparsable file, failed SMILES build) | look up the exact `ERROR:` text in the table in step 7 |
| exit 2, `Status : REVIEW_REQUIRED` | a reported issue (short contacts, isolated atom, over-coordination, or state/parity mismatch) | look up the reported issue in the table in step 6 |
| `Declared charge X conflicts with explicit file charge Y` at WARNING level | `.mol`/`.sdf`/`.mol2` fallback parsers set the file charge to 0, so `--state anion`/`cation` is overridden and the reported charge stays 0 | report the conflict, and give the charge explicitly to the downstream skill instead of relying on this reported value |
| `possible_missing_hydrogen_or_bond_order` on carbon | a carbon has < 3 neighbors in a structure that already has explicit H, and no short bond explains it | report it; likely a missing H, an intended radical centre, or a bond order the format cannot encode. Ask the user which |
| `Fragments` > 1 unexpectedly | genuine complex, or a too-tight `--tol` broke one molecule apart | check the per-fragment formulas with `--details` before deciding |
| RDKit import noise / ABI errors | RDKit built against a different NumPy | harmless for coordinate files — the pure-python parsers are used. Only blocks `--smiles`. Surface with `--verbose` |
