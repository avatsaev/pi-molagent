---
name: gaussian-structure-check
description: Check one structure before a Gaussian input is written - a Gaussian input, xyz, pdb, mol, sdf or mol2 file, or a SMILES - for connectivity, fragments, overlapping and isolated atoms, coordination and valence, charge, multiplicity and parity, with a PASS, WARNING or REVIEW_REQUIRED status. Use when the user says check this structure, validate my geometry, is this molecule OK for Gaussian, how many fragments, check charge and multiplicity, check connectivity, does my xyz look right, or before gaussian-input-builder and any Gaussian workflow. Not for rings and side chains (use structure-analyze).
metadata:
  optional: rdkit
---

# gaussian-structure-check

Prints a `STEP 1 SUMMARY` with the status `PASS`, `WARNING` or `REVIEW_REQUIRED` of one structure, and with `--json` writes `<prefix>_step1_structure_check.json`; it writes no Gaussian input.

## Inputs

| input | from | default |
|---|---|---|
| `<structure>`: a `.com` `.gjf` `.gau` `.inp` `.xyz` `.pdb` `.ent` `.mol` `.sdf` `.mol2` file, or a SMILES | user | — |
| `<state>`: the charge and multiplicity the user states | user | none: a provisional guess |
| `<workdir>`: where the JSON report goes | user | the working directory |

## Steps

1. A file → `--input <structure>`; a SMILES → `--smiles "<smiles>" --name <name>`. Neither: ask "Give me either the path to a structure file (.com/.gjf/.xyz/.pdb/.mol/.sdf/.mol2) or a SMILES string." and wait.
2. Translate a stated charge or spin into `--state`: neutral, closed shell → `neutral`; cation → `cation`; anion → `anion`; radical → `radical`; radical cation → `radical-cation`; radical anion → `radical-anion`; triplet → `triplet`; any other state, or "charge X multiplicity Y" → `--state "X Y"` (charge signed, multiplicity a positive integer). Nothing stated: no `--state`.
3. Run the check in `<workdir>`; check `exit=0` or `exit=2` and a `Status` row:

   ```bash
   cd <workdir> && python3 $MOLAGENT_SKILLS/gaussian-structure-check/scripts/check_structure.py --input <structure> --state "<state>" --json; echo "exit=$?"
   ```

   SMILES: `--smiles "<smiles>" --name <name>` in place of `--input`.
4. `Status : PASS` (exit 0): report the summary; the Gaussian skills may go on. `Status : WARNING` (exit 0): report every line of `Messages`, then go on; with `Confirm q/m? : True` step 5 first. `Status : REVIEW_REQUIRED` (exit 2): no Gaussian skill gets the structure; step 6. A `... N more` line: run step 3 again with `--details` for the full text.
5. `Confirm q/m? : True`: only a Gaussian input carries both charge and multiplicity. Ask "The file does not define charge and multiplicity. What is the state? Reply with one of: neutral, cation, anion, radical, radical-cation, radical-anion, triplet, or two integers `charge multiplicity`." and wait; step 3 with that `--state`. `Parity OK : False` after it: the electron count in `Messages` contradicts the multiplicity; ask the user to correct the charge or the multiplicity and wait; the user's answer is the state.
6. REVIEW_REQUIRED: step 3 with `--details`, then by the issue:
   - `Suspicious short contacts`: STOP; report the pairs and ask "Atoms N and M are N.NN Å apart — the geometry is overlapping. Send a corrected/re-optimized structure, or reply `force` to proceed anyway." and wait.
   - `isolated_atom`, `too_many_neighbors`, `metal_overcoordination`: the one rerun of `references/check.md` (`--tol 1.25`, `--tol 1.10`, `--metal-tol 1.20`; never above 1.35); still flagged: report it and ask the user as the table says.
   - `User-declared state ... is not consistent with multiplicity`: step 5.
   After a permitted rerun the status is PASS or WARNING; otherwise STOP and report; the structure is never edited here.
7. Report the name, format, atom count, formula, fragment count, bond count, connectivity source, charge and multiplicity with their sources, parity, status, every message and the JSON path. More than 1 fragment: say the structure is a complex of several molecules (a WARNING, normal for a donor-acceptor pair).

## Results

| printed | next action |
|---|---|
| `Status : PASS` (exit 0) | step 4 |
| `Status : WARNING` (exit 0) | step 4; `Confirm q/m? : True` → step 5 |
| `Status : REVIEW_REQUIRED` (exit 2) | step 6 |
| `Parity OK : False` | step 5, the parity question |
| `- Reader note: …` | tell the user (a connectivity table without `geom=connectivity`, which Gaussian does not read) |
| `possible_missing_hydrogen_or_bond_order`, `unusual_valence`, `unusual_coordination` (WARNING) | report them: a missing H, an intended radical centre, or a bond order the file does not carry; ask the user which |
| `JSON report written to: <file>` | report the path |
| `ERROR: Could not parse input file '<p>' as any supported coordinate format …` (exit 1) | ask for the structure as `.xyz`, `.pdb`, `.mol`, `.sdf` or `.com` (structure-convert converts other formats) |
| `ERROR: Could not generate a 3D structure from SMILES with RDKit: …` (exit 1) | ask the user for a 3D coordinate file |
| `ERROR: Could not understand --state '<text>'` (exit 1) | step 2 |
| `ERROR: … Could not find a valid Gaussian charge/multiplicity line followed by coordinates`, `… geom=check …` (exit 1) | ask the user to fix the Gaussian input or to give the geometry as `.xyz` |
| `ERROR: … Unknown element '<label>'` (exit 1) | a ghost or dummy atom (`Bq`, `X`) or a typo: ask the user to remove it |
| `ERROR: Provide either --input or --smiles` (exit 1) | step 1 |

## Options

| option | default | meaning |
|---|---|---|
| `--state <value>` | none | the user's charge and multiplicity (step 2) |
| `--tol <f>`, `--metal-tol <f>` | `1.20`, `1.35` | distance-bond cutoffs in sums of covalent radii (`references/check.md`) |
| `--force-distance` | the file's bonds | bonds from distances only |
| `--details` | the summary, 12 entries per block | the full report |
| `--json`, `--out-prefix <p>` | no JSON; the molecule name | write `<p>_step1_structure_check.json` |
| `--name <n>` | the file stem, `smiles_structure` | the molecule name |

## Outputs

| file | content |
|---|---|
| stdout | the `STEP 1 SUMMARY` (or the full report with `--details`) |
| `<prefix>_step1_structure_check.json` | the report: atoms, formula, fragments, bonds, contacts, atom issues, declared and inferred state, status, messages |

## Limits

| cannot do | use instead |
|---|---|
| decide the charge or the multiplicity, assign bond orders, repair a geometry | the user; a corrected structure from the user |
| ghost or dummy atoms (`Bq`, `Tv`, `X`); a plain coordinate table without the xyz header | real atoms only; an `.xyz` file |
| organic valence rules for metals (only a coordination ceiling) | the user's judgement of the complex |
| write a Gaussian input; read a Gaussian log | gaussian-input-builder; gaussian-parse-output |
| rings, backbone, side chains; a force field | structure-analyze; forcefield-opls |
