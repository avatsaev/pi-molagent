---
name: gaussian-structure-check
description: Pre-flight validation of a molecular structure before any Gaussian input is built. Accepts SMILES, xyz, pdb, mol, sdf, mol2, gjf/com/gau/inp, and generic text-coordinate files. Builds connectivity (RDKit -> OpenBabel -> obabel CLI fallback), counts disconnected fragments, detects atom overlaps / isolated atoms / unreasonable valence, infers charge and multiplicity, and prints a clean summary (detailed diagnostics on demand). MUST run before `gaussian-input-builder` and any 2-x workflow.
---

# 1_skill.md — Step 1: Structure, Connectivity, Fragment, and State Check

## Purpose

This step validates a molecular structure before any Gaussian input file is generated.

The script for this step is:

```bash
1_check_structure_connectivity_checked_v10.py
```

Step 1 must always run before Step 2 (`2_prepare_gaussian_input_v2.py`). Step 2 should not prepare a Gaussian input from an unchecked structure.

---

## Main responsibilities

Step 1 must:

1. Read molecular structures from common coordinate formats.
2. Accept unknown text-based extensions when Cartesian coordinates can be extracted.
3. Build or read molecular connectivity.
4. Determine the number of disconnected fragments/molecules.
5. Detect suspicious geometry problems, such as atom overlaps or isolated atoms.
6. Check chemically unreasonable coordination or valence patterns.
7. Infer or report charge and multiplicity information when possible.
8. Clearly state when charge/multiplicity must be confirmed by the user.
9. Return a clean summary by default.
10. Provide detailed diagnostics only when requested.

---

## Supported input types

The script should support at least:

```text
.com, .gjf, .gau, .inp
.xyz
.pdb, .ent
.mol, .sdf, .mol2
.dat, .txt, .coord, and other text-based coordinate files
SMILES through --smiles
```

For unknown extensions, the script should try multiple parsers rather than immediately failing.

Recommended fallback order for unknown text files:

```text
Gaussian-like parser
XYZ parser
PDB parser
Generic coordinate-table parser
MOL/SDF/MOL2 parser as needed
```

No program can truly read every `*.*` file because some formats are binary or proprietary. However, the script should accept any extension and try to extract molecular coordinates if the file is plain text.

---

## SMILES handling

SMILES input does not contain 3D coordinates. Therefore, the script must build a 3D structure before validation.

Preferred order:

```text
1. Try RDKit
2. If RDKit is unavailable or broken, try Open Babel Python bindings
3. If that fails, try the `obabel` command-line executable
4. If all fail, ask the user to provide a coordinate file such as .xyz, .sdf, .pdb, .mol2, or .com
```

Example:

```bash
python 1_check_structure_connectivity_checked_v10.py --smiles "c1ccccc1" --name benzene
```

---

## Dependency policy

Do not rely only on this skill file for dependencies. The project must also include an `environment.yml` file.

The environment should include packages needed for Step 1 and Step 2, for example:

```yaml
name: gaussian-agent
channels:
  - conda-forge
dependencies:
  - python=3.11
  - numpy
  - networkx
  - rdkit
  - openbabel
  - pandas
```

The purpose of `environment.yml` is to avoid broken mixed installations, such as RDKit compiled against NumPy 1.x while the active environment uses NumPy 2.x.

If RDKit is broken but the structure can still be read by another parser, the script should continue quietly in normal mode.

---

## Output policy

Default output should be compact and easy to read.

By default, print only the summary table:

```text
STEP 1 SUMMARY
Name
Format
Atoms
Formula
Fragments
Bonds
Connectivity source
Charge/Multiplicity
Charge source
Spin source
Parity OK
Confirm q/m?
Status
Messages
Atom-level warnings only if present
```

Do not print long tracebacks or backend diagnostic noise by default.

Use:

```bash
--details
```

to print the full report.

Use:

```bash
--verbose
```

to print backend diagnostics, parser fallbacks, and RDKit/Open Babel import issues.

Use:

```bash
--json
```

to write a machine-readable JSON report for Step 2.

---

## Status meanings

The script should return one of three statuses.

### PASS

No obvious structure, connectivity, geometry, or charge/spin consistency issue was detected.

Step 2 may proceed.

### WARNING

The structure is likely usable, but user confirmation or awareness is needed.

Common examples:

```text
charge/multiplicity not explicit
multiple disconnected fragments/molecules
minor chemically plausible valence ambiguity
```

Step 2 may proceed, but it must respect the warnings. In particular, if charge/multiplicity confirmation is required, Step 2 must ask the user or require explicit charge/multiplicity input.

### REVIEW_REQUIRED

The structure may be unsafe for Gaussian input generation.

Common examples:

```text
isolated atoms in a multi-atom molecule
suspiciously short contacts/overlapping atoms
severe overcoordination
charge/multiplicity parity conflict
user-declared state conflicts with the file
```

Step 2 must stop unless the user explicitly forces continuation.

---

## Connectivity policy

### Primary rule

Use covalent radii to build distance-based connectivity when explicit reliable connectivity is absent.

Default cutoffs:

```text
normal atoms          : 1.20 × (r_cov_i + r_cov_j)
metal-involving bonds : 1.35 × (r_cov_i + r_cov_j)
```

Avoid using a general `1.50 × (r_cov_i + r_cov_j)` cutoff because it can create false bonds, especially in packed donor–acceptor systems, π-stacked structures, and large molecular aggregates.

### Explicit connectivity

If the input has reliable explicit bonds, use them.

However, not all explicit connectivity includes reliable bond orders.

Examples:

```text
PDB CONECT records often define connectivity only, not aromatic/single/double/triple bond orders.
Gaussian Geom=Connectivity may contain useful connectivity but should still be handled carefully.
MOL/SDF/MOL2 may include bond orders, but malformed files may need fallback parsing.
```

---

## Valence and bond-order policy

Do not blindly treat every connected bond as a single bond when checking valence.

This is especially important for:

```text
aromatic rings
C=O, C=N, C≡N
alkenes/alkynes
S=O, P=O, N=O and related multiple-bond motifs
```

### Correct strategy

Use a two-stage approach:

```text
1. First build connectivity using covalent radii or explicit connectivity.
2. Run a normal coordination/valence sanity check.
3. If an atom appears under-valent or chemically inconsistent, then check whether short bonds can explain the missing valence.
4. Use possible multiple-bond inference only as a rescue/sanity step.
5. Do not use distance-based multiple-bond inference to create new connectivity or to claim exact bond orders.
```

### Multiple-bond rescue logic

If an atom appears inconsistent, inspect its bonded neighbors.

Use known short-bond motifs when available, such as:

```text
C≡N, C=N
C≡C, C=C
C=O
C=S
N≡N, N=N
N=O
O=O
P=O
S=O
S=N
```

Also use a conservative generic fallback for non-metal multiple bonds based on normalized bond length:

```text
ratio = distance / (r_cov_i + r_cov_j)
```

Approximate rescue thresholds:

```text
ratio <= 0.80  → possible triple-bond character
ratio <= 0.90  → possible double-bond character
```

This logic should only suppress false warnings when a short multiple bond plausibly explains the apparent under-valence.

It should not be used as a full bond-order assignment model.

---

## Carbon-specific caution

Carbon should not be flagged simply because it has degree 3.

Degree-3 carbon can be chemically normal in:

```text
sp2 carbon
aromatic carbon
carbonyl carbon
imine carbon
alkene carbon
cyano-adjacent systems when multiple-bond character is present
```

Degree-2 carbon may be valid if one bond has multiple-bond character, for example:

```text
C≡N
C≡C
C=O
C=N
```

Only warn for carbon when the coordination/short-bond pattern cannot explain the missing valence.

---

## Fragment policy

The script must report disconnected fragments/molecules.

For donor–acceptor complexes such as PM6:Y6, two disconnected fragments can be normal and should usually be a WARNING, not REVIEW_REQUIRED.

Example message:

```text
Detected 2 disconnected fragments/molecules.
```

This warning informs Step 2 and the user that the Gaussian input represents a molecular complex, not a single covalently connected molecule.

---

## Charge and multiplicity policy

Coordinate-only formats do not uniquely define charge and spin.

The script should use the following priority:

```text
1. Explicit charge/multiplicity from Gaussian input if present
2. Formal charge from RDKit/Open Babel molecule formats if reliable
3. User-declared state if provided
4. Neutral/electron-parity provisional guess
```

If charge and multiplicity are not both explicit, set:

```text
needs_user_confirmation = True
```

Step 2 must not silently use uncertain charge/multiplicity without giving the user a chance to confirm.

---

## User-declared state handling

The script should accept user-declared molecular states in natural language and convert them into Gaussian charge/multiplicity form.

Use the following mapping:

```text
neutral                           →  0 1
closed shell                       →  0 1
closed-shell                       →  0 1
neutral closed shell               →  0 1
neutral closed-shell               →  0 1

cation                            → +1 1
cation closed shell                → +1 1
cation closed-shell                → +1 1

anion                             → -1 1
anion closed shell                 → -1 1
anion closed-shell                 → -1 1

radical                            →  0 2
neutral radical                    →  0 2
radical neutral                    →  0 2

cation radical                     → +1 2
radical cation                     → +1 2
radical-cation                     → +1 2

anion radical                      → -1 2
radical anion                      → -1 2
radical-anion                      → -1 2

triplet                            →  0 3
neutral triplet                    →  0 3

explicit charge/multiplicity       → use exactly what the user provides, e.g. "0 1", "1 2", "-1 2"
```

Examples:

```bash
python 1_check_structure_connectivity_checked_v10.py --input molecule.com --state neutral
python 1_check_structure_connectivity_checked_v10.py --input molecule.com --state radical-cation
python 1_check_structure_connectivity_checked_v10.py --input molecule.com --state "1 2"
python 1_check_structure_connectivity_checked_v10.py --input molecule.xyz --state radical-anion --tol 1.25
```

If the user says something like:

```text
my molecule is cation radical
```

the agent should run Step 1 with one of these equivalent forms:

```bash
python 1_check_structure_connectivity_checked_v10.py --input molecule.com --state radical-cation
python 1_check_structure_connectivity_checked_v10.py --input molecule.com --state "1 2"
```

The script must check electron-count parity:

```text
singlet/triplet/quintet/etc.       → even electron count
doublet/quartet/sextet/etc.        → odd electron count
```

If the user-declared state conflicts with explicit file charge/multiplicity or electron-count parity, status should become REVIEW_REQUIRED.

If the input file has explicit charge/multiplicity and the user declares a different state, the script must report the conflict clearly.

---

## Element policy

The script should support all real elements in the periodic table.

For elements not covered by a manual valence table:

```text
use RDKit periodic-table data when available
otherwise apply loose coordination sanity ceilings
```

Metal atoms should not be checked with simple organic valence rules. For metals, only flag physically unreasonable overcoordination.

Recommended loose coordination ceilings:

```text
period 1–2 nonmetals       : 4
period 3+ nonmetals        : 6
metals through period 5    : 8
period 6+ metals/f-block   : 12
```

---

## Pseudo-atoms and isotope labels

The molecular validator is intended for real atoms.

It may normalize simple isotope labels:

```text
D, T → H
13C → C
C-13 → C
```

Gaussian pseudo-atoms such as `Bq` and `Tv` are not handled unless explicitly requested later.

---

## Parser failure policy

If a parser fails, the script should try the next parser when reasonable.

For example, if RDKit cannot read a malformed `.mol` file, the script should try a text-based MOL fallback parser before failing.

Parser warnings from failed optional backends should be hidden in normal mode and shown only with `--verbose`.

---

## Recommended commands

Normal summary:

```bash
python 1_check_structure_connectivity_checked_v10.py --input molecule.com
```

Detailed report:

```bash
python 1_check_structure_connectivity_checked_v10.py --input molecule.com --details
```

JSON for Step 2:

```bash
python 1_check_structure_connectivity_checked_v10.py --input molecule.com --json
```

SMILES:

```bash
python 1_check_structure_connectivity_checked_v10.py --smiles "c1ccccc1" --name benzene
```

Verbose backend diagnostics:

```bash
python 1_check_structure_connectivity_checked_v10.py --input molecule.mol --verbose
```

---

## Step-2 handoff rules

Step 2 should consume the Step-1 result.

If Step 1 returns:

```text
PASS
```

Step 2 may proceed normally.

If Step 1 returns:

```text
WARNING
```

Step 2 may proceed, but must respect warning messages. If charge/multiplicity requires confirmation, Step 2 must ask the user or require explicit `--charge` and `--multiplicity`.

If Step 1 returns:

```text
REVIEW_REQUIRED
```

Step 2 must stop unless the user explicitly forces continuation.

---

## Final accepted Step-1 script

Current accepted Step-1 script:

```text
1_check_structure_connectivity_checked_v10.py
```

This version includes:

```text
- compact summary output by default
- --details and --verbose modes
- broad text-coordinate input support
- SMILES through RDKit/Open Babel fallback
- cleaner optional-backend diagnostics
- Gaussian/PDB/MOL/MOL2/SDF/generic fallback parsing
- covalent-radii connectivity
- conservative multiple-bond rescue logic
- charge/multiplicity parity checking
- Step-2-safe status reporting
```
