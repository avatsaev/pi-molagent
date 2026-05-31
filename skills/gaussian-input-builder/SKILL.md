---
name: gaussian-input-builder
description: Generic Gaussian input (.gjf) writer. Picks and validates functional, basis set, SCRF solvent model, and dispersion against local databases in `data/` (functionals.txt, basis_sets.txt, solvents.txt). Loads the `gaussian-structure-check` module to enforce charge/multiplicity parity. Used directly for custom routes, or called by the higher-level workflow skills (`gaussian-sp`, `gaussian-freq`, `gaussian-tddft`, `gaussian-tuned-omega`, `gaussian-deltae`, `gaussian-scan`).
---

# Step 2 Skill v5: Gaussian Input Preparation

This skill describes how the Gaussian agent should prepare a Gaussian input file after Step 1 structure/connectivity validation.

## Accepted production files for this stage

Use the current accepted Step-2 builder:

```bash
python 2_prepare_gaussian_input_v13.py
```

Use the current accepted Step-1 checker:

```bash
1_check_structure_connectivity_checked_v10.py
```

Use the local database files:

```text
Gaussian_basisSets.txt
Gaussian_Functional.txt
solvent_properties.txt
```

The Step-1 script path may be supplied with:

```bash
--step1-script /path/to/1_check_structure_connectivity_checked_v10.py
```

or through:

```bash
export GAUSSIAN_STEP1_SCRIPT=/path/to/1_check_structure_connectivity_checked_v10.py
```

The basis/function/solvent database paths may be supplied with:

```bash
--basis-db /path/to/Gaussian_basisSets.txt
--functional-db /path/to/Gaussian_Functional.txt
--solvent-db /path/to/solvent_properties.txt
```

or through:

```bash
export GAUSSIAN_BASIS_DB=/path/to/Gaussian_basisSets.txt
export GAUSSIAN_FUNCTIONAL_DB=/path/to/Gaussian_Functional.txt
export GAUSSIAN_SOLVENT_DB=/path/to/solvent_properties.txt
```

## User-facing behavior

The final Gaussian agent should not ask ordinary users to run long command-line options manually. The user may say things like:

```text
Optimize this molecule in Gaussian. It is a neutral radical. Use M06-2X in water.
```

or:

```text
Use 30% chloroform and 70% chlorobenzene as an approximate mixed solvent.
```

The agent should translate this request internally into Step-1 and Step-2 script arguments.

Command-line examples in this file are for backend testing and development only.

## Purpose

Step 2 converts a validated molecular structure into a Gaussian `.com` or `.gjf` input file. It must not replace Step 1. It must run after Step 1 or call Step 1 internally.

The workflow is:

1. Run Step 1 structure validation.
2. Stop if Step 1 returns `REVIEW_REQUIRED`, unless the user explicitly forces continuation.
3. Confirm or validate charge/multiplicity.
4. Interpret calculation type.
5. Validate functional/method using `Gaussian_Functional.txt` when available.
6. Validate basis-set availability using `Gaussian_basisSets.txt` when available.
7. Build Gen/GenECP sections when custom or mixed basis/ECP is needed.
8. Interpret gas phase, named solvent, PCM/IEFPCM/SMD, custom dielectric constant, local solvent database lookup, and mixed-solvent dielectric requests.
9. Choose `%chk`, `%mem`, and `%nprocshared` safely.
10. Write the Gaussian input with correct blank-line structure and a real final empty line.

## Step 1 status policy

Step 2 must inspect the Step 1 result before writing a Gaussian input.

- `PASS`: proceed.
- `WARNING`: proceed, but report only important warnings/action-needed messages.
- `REVIEW_REQUIRED`: stop unless the user explicitly uses `--force`.

If Step 1 reports that charge/multiplicity need user confirmation, Step 2 must confirm or validate them before writing the Gaussian input.

## Charge and multiplicity policy

Priority:

1. Use explicit user-provided `--charge` and `--multiplicity`, if both are provided.
2. If only one of charge or multiplicity is provided, combine it with Step 1's provisional/default value and validate the pair.
3. If Step 1 contains explicit file charge/multiplicity, use those.
4. Otherwise, ask the user in interactive mode or use the Step 1 provisional value with a warning.

Every selected charge/multiplicity pair must be checked for electron-count parity.

Examples:

| State | Gaussian charge/multiplicity |
|---|---|
| neutral closed shell | `0 1` |
| cation closed shell | `1 1` |
| anion closed shell | `-1 1` |
| neutral radical | `0 2` |
| radical cation | `1 2` |
| radical anion | `-1 2` |
| neutral triplet | `0 3` |

Do not use contradictory settings. For example, `--state neutral` means `0 1`; if the user wants neutral doublet, use `--state radical` or `--charge 0 --multiplicity 2`.

## Calculation type interpretation

`2_prepare_gaussian_input_v13.py` is the common Gaussian input builder. It may keep simple/basic route handlers for several job types:

| User language | Gaussian route keyword |
|---|---|
| single point, single-point, energy, SP | `SP` |
| optimize, optimization, geometry optimization | `Opt` |
| frequency, frequencies, vibrational frequency | `Freq` |
| opt+freq, opt freq, opt and freq, optimization then frequency | `Opt Freq` |
| TDDFT, TD-DFT, excited states, absorption | `TD(NStates=n)` |
| NMR | `NMR NoSymm` |
| transition state, TS | `Opt=(TS,CalcFC,NoEigenTest)` |
| IRC | `IRC` |
| scan, relaxed scan | `Opt=ModRedundant` |
| custom | use user-provided route text exactly |

If the calculation type is unclear, ask the user. If the user says they do not know, use `Opt` as the first default.

For TDDFT, ask for the number of excited states in interactive mode. If not provided, use `TD(NStates=10)`. The number of states must be a positive integer.

For IRC, include a note that IRC usually requires force constants from the transition-state calculation or a suitable checkpoint file.

For custom route mode, do not prepend `CUSTOM/CUSTOM`. Write the custom route exactly, and report that no automatic basis availability check is performed in custom mode unless the route is parsed separately.

## Basic route handlers vs workflow modules

The built-in TDDFT, NMR, TS, IRC, scan, and related options in `2_prepare_gaussian_input_v13.py` are **basic route builders only**.

Do not remove them from the main Step-2 builder now. They are useful for simple jobs and testing.

Detailed scientific workflows should be handled by dedicated workflow scripts, for example:

```text
2-0_single_point_workflow_v2.py
2-1_freq_workflow_v7.py
2-2_fix_imaginary_frequency_v4.py
```

The main builder should keep common logic in one place:

```text
charge/multiplicity
functional validation
basis validation
Gen/GenECP formatting
SCRF/PCM/SMD/Eps handling
solvent database lookup
mixed-solvent dielectric handling
resources
final Gaussian blank-line handling
```

Future advanced property modules should add property-specific logic without duplicating the common builder.

## Functional / method policy

Priority:

1. Use user-specified functional if provided and recognized.
2. Validate against `Gaussian_Functional.txt` when available.
3. If the user is unsure, use `B3LYP`.
4. If the user chooses `wB97XD`, ask whether they want default omega or tuned omega in interactive mode.

Common alias mapping examples:

```text
m062x, M06-2X  -> M062X
pbe0           -> PBE1PBE
wb97xd         -> wB97XD
cam-b3lyp      -> CAM-B3LYP
```

Default rules:

- `B3LYP` -> add `EmpiricalDispersion=GD3BJ` unless the user disables dispersion.
- `M062X` -> do not add extra dispersion by default.
- `wB97XD` -> do not add extra dispersion by default because dispersion is already built in.
- Tuned omega is not a one-line route change. It requires a separate multi-calculation workflow.

Uncertainty phrases such as `do not know`, `not sure`, `unknown`, `you decide`, or blank input must not be copied into the Gaussian route section.

Routine notes such as “functional recognized in Gaussian_Functional.txt” should be hidden in normal output and shown only with `--verbose` or JSON/debug output.

## Dispersion policy

Use `EmpiricalDispersion=GD3BJ` automatically only for `B3LYP`, unless the user disables dispersion.

Do not add an extra empirical dispersion keyword for `wB97XD` by default. If the user explicitly requests a dispersion keyword anyway, warn that this may double-count dispersion.

If the user types:

```text
none
no
no dispersion
off
```

then do not write an empirical dispersion keyword.

## Basis-set policy

Priority:

1. Use user-specified basis if available and appropriate for all elements.
2. Validate against `Gaussian_basisSets.txt` when available.
3. If the user is unsure, choose an automatic default.
4. If the selected basis is unavailable or questionable for any element, warn the user and ask for a correction.

Automatic optimization defaults:

- `< 100 atoms` -> `6-31G(d,p)`
- `>= 100 atoms` -> `6-31G(d)`

For single-point jobs, the same basis rule can be used unless the user specifies otherwise.

Routine notes such as “basis maps to 6-31G with applicability H-Kr” should be hidden in normal output and shown only with `--verbose` or JSON/debug output. Actual warnings must still be shown.

## Basis database policy

`Gaussian_basisSets.txt` is the local offline database for Gaussian built-in basis-set availability. It should be generated from the Gaussian basis-set documentation and maintained separately from the Python code so the code does not become unnecessarily long.

The code should use this database to check whether a requested basis is available for each detected element.

If the database is missing or a basis is unknown:

- Use conservative fallback rules.
- Warn for heavy atoms, metals, and actinides.
- Do not silently apply light-atom basis sets to unsupported elements.

If internet is available, the future agent may verify or update the database from:

```text
https://gaussian.com/basissets/
```

For external/custom basis sets, direct the user to:

```text
https://www.basissetexchange.org/
```

Never invent custom basis/ECP blocks.

## LANL2DZ, heavy atoms, and actinides

`LANL2DZ` may be suggested for supported elements only. It must not be applied silently to elements outside its Gaussian-supported range.

Policy:

- For Pb and similar elements covered by LANL2DZ, a mixed GenECP option may be used when requested or when `--auto-lanl2dz-for-unsupported` is allowed.
- For Cm and other actinides not covered by LANL2DZ, do not suggest LANL2DZ as the default.
- For Cm, require a supported built-in basis such as one listed in the basis database, or user-provided basis/ECP data through Gen/GenECP.

If a user requests a basis such as `6-31G(d,p)` or `def2-svp` for an unsupported heavy atom, stop and say that the requested basis is not available or appropriate for that element. Ask the user to choose a valid built-in basis, use Gen/GenECP, provide element-specific basis/ECP files, or explicitly force the calculation.

## Element-specific basis/ECP files

Do not hard-code element-specific basis data inside the Python script.

If the user provides a special basis for one element, the code should build the mixed basis section automatically.

Example:

```bash
--basis "6-31G(d,p)" --element-basis Cm=CM_basis.txt
```

This means:

```text
C H 0
6-31G(d,p)
****
Cm 0
<cleaned Cm basis from CM_basis.txt>
****
```

If the user also provides an ECP:

```bash
--element-basis Pb=Pb_basis.txt --element-ecp Pb=Pb_ecp.txt
```

then the route should switch to `GenECP` and write both the basis and ECP sections.

Basis files downloaded from Basis Set Exchange may contain header/comment lines. These should be removed/ignored before insertion into Gaussian input. Preserve the actual Gaussian basis/ECP block content.

## Gen and GenECP formatting

Use `Gen` when the user provides a custom basis block without ECP.

Use `GenECP` when the user provides basis plus ECP, or when mixed light-atom basis + ECP heavy-atom basis is requested.

For `Gen`:

```text
%chk=job.chk
%mem=...
%nprocshared=...
# B3LYP/Gen Opt EmpiricalDispersion=GD3BJ

Title

0 1
coordinates

C H O N 0
<custom basis text>
****

```

For `GenECP`:

```text
%chk=job.chk
%mem=...
%nprocshared=...
# B3LYP/GenECP Opt EmpiricalDispersion=GD3BJ

Title

0 1
coordinates

C H N O 0
6-31G(d,p)
****
Pt 0
LANL2DZ
****

Pt 0
LANL2DZ

```

For ECP sections, do not add `****` after the final ECP block. The ECP block ends at the following blank line.

## Solvent / SCRF policy

Default is gas phase.

Interpret these as gas phase:

- blank input
- gas
- gas phase
- vacuum
- none
- no solvent
- no SCRF
- without solvent

Gas phase means: do not write any `SCRF` keyword.

If the user gives an actual solvent name and does not request dielectric-Read mode, write:

```text
SCRF=(IEFPCM,Solvent=<solvent>)
```

unless the user requests SMD or another SCRF model:

```text
SCRF=(SMD,Solvent=<solvent>)
```

If the user only says `solvent`, `with solvent`, `SCRF`, or `PCM`, ask which solvent. Never write `Solvent=solvent`.

## Local solvent database policy

`solvent_properties.txt` is the local offline solvent-property database. It is needed because the final agent may not have internet access, and it allows the code to look up dielectric constants for SCRF Read and mixed-solvent estimates.

The default file name is:

```text
solvent_properties.txt
```

The path can be changed with:

```bash
--solvent-db /path/to/solvent_properties.txt
```

or:

```bash
export GAUSSIAN_SOLVENT_DB=/path/to/solvent_properties.txt
```

The preferred compact format is:

```text
[solvent_properties]
# canonical_name | eps | aliases

chloroform | 4.7113 | trichloromethane
chlorobenzene | 5.6968 | chloro benzene, phcl
toluene | 2.3741 | methylbenzene
```

Only these fields are needed for normal dielectric lookup and volume-fraction mixed-solvent estimates:

```text
canonical solvent name
dielectric constant / eps
optional aliases
```

Do **not** repeat source/provenance columns on every line. Put the source once in the file header as a comment if needed.

The parser in `2_prepare_gaussian_input_v13.py` is backward compatible with the older long format:

```text
canonical_name | gaussian_name | aliases | eps | mw_g_mol | density_g_ml | source | notes
```

However, the compact format above should be the active/default format.

## Solvent database lookup

If the user asks for a dielectric value from the database, use:

```bash
--eps-from-solvent-db
```

Example backend command:

```bash
python 2_prepare_gaussian_input_v13.py   --input molecule.xyz   --step1-script ./1_check_structure_connectivity_checked_v10.py   --charge 0   --multiplicity 1   --job sp   --method M062X   --basis "6-31G(d,p)"   --scrf-model IEFPCM   --solvent chloroform   --eps-from-solvent-db   --write
```

This should write a dielectric-Read route:

```text
SCRF=(IEFPCM,Read)
```

and then after the molecule/basis/ECP section:

```text
Eps=4.7113
```

Aliases should also work. For example, if `tribromomethane` is listed as an alias for `bromoform`, the user can request either name.

## SCRF Read / custom dielectric constant

Support Read-style dielectric input for PCM-like models:

```text
SCRF=(PCM,Read)
SCRF=(IEFPCM,Read)
SCRF=(CPCM,Read)
```

When the user provides a dielectric constant, write:

```text
Eps=<value>
```

after the molecule and after any Gen/GenECP basis/ECP blocks.

Example:

```text
# M062X/GenECP Opt SCRF=(IEFPCM,Read)

Title

0 2
coordinates

basis blocks

ECP block

Eps=3.0

```

If the user provides extra SCRF Read lines, append them after `Eps=<value>` using:

```bash
--scrf-read-line "EpsInf=2.0"
```

Multiple `--scrf-read-line` arguments may be used.

## SMD policy

For built-in named SMD solvents, use:

```text
SCRF=(SMD,Solvent=<solvent>)
```

Do not silently treat `Eps=<value>` alone as a complete custom SMD solvent definition. If the user requests SMD with only `Eps`, warn that `Eps` alone is not a full SMD solvent description. Offer to use PCM/IEFPCM with `Eps`, or ask the user to provide all required SMD solvent descriptors through SCRF Read lines.

For mixed solvents, use PCM/IEFPCM/CPCM with `Eps=<estimated_value>` unless the user provides a scientifically complete SMD custom-solvent definition.

## Mixed-solvent dielectric policy

If the user requests a mixed solvent:

1. Prefer an experimental dielectric constant for the exact mixture if available.
2. If no experimental value is available, estimate an approximate dielectric constant using volume fractions.
3. Clearly warn that this is an approximation.
4. Support mixtures of two or more solvents.

Preferred backend argument for volume-percent or volume-fraction mixtures:

```bash
--mixed-solvent-volume-component "chloroform:phi=0.30"
--mixed-solvent-volume-component "chlorobenzene:phi=0.70"
```

Equivalent accepted forms include:

```bash
--mixed-solvent-volume-component "chloroform:percent=30"
--mixed-solvent-volume-component "chlorobenzene:percent=70"

--mixed-solvent-volume-component "chloroform=0.30"
--mixed-solvent-volume-component "chlorobenzene=0.70"

--mixed-solvent-volume-component "chloroform:30%"
--mixed-solvent-volume-component "chlorobenzene:70%"
```

The dielectric constant for each solvent is read from `solvent_properties.txt` unless `eps=` is supplied explicitly inside the component.

Example:

```bash
python 2_prepare_gaussian_input_v13.py   --input molecule.xyz   --step1-script ./1_check_structure_connectivity_checked_v10.py   --charge 0   --multiplicity 1   --job sp   --method M062X   --basis "6-31G(d,p)"   --scrf-model IEFPCM   --mixed-solvent-volume-component "chloroform:phi=0.30"   --mixed-solvent-volume-component "chlorobenzene:phi=0.70"   --write
```

The code should write:

```text
SCRF=(IEFPCM,Read)
```

and then after the molecule/basis/ECP section:

```text
Eps=<estimated_mixture_eps>
```

The approximate mixing rule is:

```text
eps_mix = sum(volume_fraction_i * eps_i)
```

The code normalizes the fractions internally if their sum is not exactly 1.0.

For any number of solvents, repeat `--mixed-solvent-volume-component`:

```bash
--mixed-solvent-volume-component "chloroform:phi=0.20" --mixed-solvent-volume-component "chlorobenzene:phi=0.50" --mixed-solvent-volume-component "toluene:phi=0.30"
```

## Mole/amount-based mixed-solvent estimates

For mole/amount-based mixture estimates, use:

```bash
--mixed-solvent-component "chloroform:amount=1,MW=119.378,density=1.489,eps=4.7113"
--mixed-solvent-component "chlorobenzene:amount=1,MW=112.559,density=1.106,eps=5.6968"
```

The approximate conversion is:

```text
V_i = n_i * MW_i / density_i
phi_i = V_i / sum(V_i)
eps_mix = sum(phi_i * eps_i)
```

If `MW`, `density`, or `eps` are missing, `2_prepare_gaussian_input_v13.py` tries to read them from `solvent_properties.txt`. This requires the older long format or extended compact lines containing MW/density. The compact three-column solvent file is enough for volume-fraction mixtures but not for mole/amount-based mixtures unless the missing properties are supplied on the command line.

## Experimental mixed-solvent dielectric

If the experimental dielectric constant of the exact mixture is known, use it directly:

```bash
--mixed-solvent-experimental-eps 5.38
```

This has priority over estimated values.

## Symmetry / point-group policy

The Step-2 builder supports Gaussian symmetry-control keywords, but it must not pretend to symmetrize coordinates by itself.

Supported backend options:

```bash
--symmetry auto
--symmetry follow
--symmetry loose
--symmetry highest
--symmetry nosymm
--point-group C2v
--point-group D6h
--point-group Td
--point-group Oh
--symmetry-axis Z
```

Point groups are **not limited to D groups**. The user may request any simple Gaussian point-group label, for example:

```text
C1, Cs, Ci, C2, C2v, C3v, D3, D6h, Td, Oh, Ih
```

Route behavior:

| User/backend request | Gaussian route keyword |
|---|---|
| `--symmetry auto` | no explicit keyword; let Gaussian detect normal symmetry |
| `--symmetry follow` | `Symmetry=Follow` |
| `--symmetry loose` or `--symmetry highest` | `Symmetry=Loose` |
| `--symmetry nosymm` | `NoSymm` |
| `--point-group D6h` | `Symmetry=(PG=D6h,Follow)` |
| `--point-group C2v --symmetry-axis Z` | `Symmetry=(PG=C2v,Axis=Z,Follow)` |
| `--point-group Oh --symmetry highest` | `Symmetry=(PG=Oh,Loose,Follow)` |

Important scientific limitation:

```text
Adding a Symmetry keyword does not convert a distorted C1 coordinate set into a true high-symmetry molecule.
```

The input geometry must already be close to the requested symmetry. Gaussian can detect, follow, or restrict symmetry during the calculation, but it should not be treated as a general coordinate-symmetrization tool.

If the user asks to make the molecule higher symmetry from a C1/distorted structure, the agent should first suggest using a symmetrized coordinate file. A practical GaussView instruction is:

```text
Open the molecule in GaussView.
Go to Tools.
Select Point Group.
Check Enable Point Group Symmetry.
Try different tolerance values to find the approximate higher-order point group.
When the desired point group is found, click Symmetrize.
Then go to File in the main GaussView tab and save the molecule with a new file name.
Give that new file name to the agent.
```

After the user provides the new symmetrized file, proceed with Step 1 and Step 2 using that file as the input structure.

If the user only wants Gaussian to use or follow symmetry, without changing the coordinates, add the appropriate route keyword with `--symmetry`, `--point-group`, and/or `--symmetry-axis`.

Do not automatically force a high point group onto a structure that is not already close to that symmetry. If the requested point group is chemically or geometrically questionable, warn the user and ask for a symmetrized input file.

## Link 0 policy

Always write:

```text
%chk=<unique checkpoint name>
%mem=<safe memory>GB
%nprocshared=<safe core count>
```

`%chk`:

- Use molecule name + job type.
- If the file already exists, append `_01`, `_02`, etc.

`%mem`:

- Use user override if provided.
- Otherwise choose a safe value from atom count, job type, and available RAM.
- Use scheduler variables when available.
- For SLURM, if `SLURM_MEM_PER_CPU` is used, prefer `SLURM_CPUS_ON_NODE` for estimating total memory.
- If psutil is unavailable, read `/proc/meminfo` when possible.
- Do not use all available memory.

`%nprocshared`:

- Use user override if provided.
- Otherwise use a safe fraction of available or scheduler-allocated cores.
- Use local CPU count or SLURM allocation variables when available.

Routine resource notes such as detected CPU/RAM should be hidden in normal output and shown only with `--verbose` or JSON/debug output.

## Memory defaults

Use conservative memory estimates unless the user overrides them.

Suggested default behavior:

- Single-point jobs: lighter memory, e.g. 8 GB for small systems, more for larger systems.
- Frequency, Opt+Freq, and TDDFT jobs: higher memory than simple SP/Opt.
- Very large molecular systems: cap memory to a safe fraction of the available memory.

## Output note policy

Normal output should be clean and should not show routine informational notes that may confuse the user.

Show in normal output only:

- output file path
- final route line
- key warnings
- action-needed messages
- force/override warnings
- missing basis/functional problems
- missing solvent database entries
- custom SMD/Eps warnings
- mixed-solvent approximation warnings

Hide routine details unless `--verbose` is used, such as:

- detected CPU count
- detected/heuristic memory
- functional database recognition
- basis database mapping when successful
- solvent database lookup when successful
- internal fallback decisions that do not require user action

JSON output may contain all notes for reproducibility.

## Required Gaussian blank-line format

Every Gaussian input must use this structure:

```text
%chk=...
%mem=...
%nprocshared=...
# route section

Title

charge multiplicity
coordinates

```

If Gen or GenECP blocks are present, write them after the coordinate blank line.

If SCRF Read lines such as `Eps=3.0` are present, write them after coordinates and after any Gen/GenECP sections.

The file must always end with a real final empty line. This is a hard rule. In the actual text file, this means the file ends with two newline characters:

```text
\n\n
```

Do not write a Gaussian input that ends immediately after the last coordinate or last SCRF Read line.

When building the text programmatically, use a helper like:

```python
def ensure_gaussian_final_blank(text: str) -> str:
    return text.rstrip("\n") + "\n\n"
```

## Coordinate formatting

Write Cartesian coordinates in fixed-width Gaussian-friendly format:

```text
C        0.00000000       1.23456789      -0.12345678
```

Recommended Python format:

```python
f"{atom.symbol:<3} {atom.x:>16.8f} {atom.y:>16.8f} {atom.z:>16.8f}"
```

## Error handling

If Step 2 raises `SystemExit` with a string message, print the message and return exit code 2. Do not try to convert the string to an integer.

If a Python dependency is missing, the future agent should:

1. Read the missing module name from the traceback.
2. Install it in the active environment if allowed.
3. Retry the command.
4. If installation fails, explain the fix.

Expected packages should be provided through `environment.yml`, not only through this skill file.

Expected packages include:

- python
- numpy
- networkx
- rdkit
- openbabel
- pandas
- psutil optional

RDKit/Open Babel are best installed from conda-forge.

## Example backend commands

These are backend/developer examples. The final agent should translate natural language into these calls internally.

Interactive mode:

```bash
python 2_prepare_gaussian_input_v13.py --input molecule.xyz --interactive --write
```

Direct optimization:

```bash
python 2_prepare_gaussian_input_v13.py --input molecule.xyz --job opt --method B3LYP --write
```

Opt with custom dielectric:

```bash
python 2_prepare_gaussian_input_v13.py   --input molecule.xyz   --job opt   --method M062X   --scrf-model IEFPCM   --eps 3.0   --write
```

TDDFT basic route:

```bash
python 2_prepare_gaussian_input_v13.py   --input molecule.xyz   --job tddft   --method wB97XD   --td-states 10   --write
```

Mixed basis with element-specific Cm basis:

```bash
python 2_prepare_gaussian_input_v13.py   --input test3.mol   --step1-script ./1_check_structure_connectivity_checked_v10.py   --charge 0   --multiplicity 2   --job opt   --method m062x   --basis "6-31G(d,p)"   --element-basis Cm=CM_basis.txt   --solvent water   --write
```

Pb with automatic LANL2DZ mixed GenECP and custom dielectric:

```bash
python 2_prepare_gaussian_input_v13.py   --input test6.mol   --step1-script ./1_check_structure_connectivity_checked_v10.py   --charge 0   --multiplicity 2   --job opt   --method m062x   --basis "6-31G(d,p)"   --auto-lanl2dz-for-unsupported   --scrf-model IEFPCM   --eps 3.0   --write
```

Approximate 30/70 volume-fraction mixed solvent:

```bash
python 2_prepare_gaussian_input_v13.py   --input molecule.xyz   --step1-script ./1_check_structure_connectivity_checked_v10.py   --charge 0   --multiplicity 1   --job sp   --method M062X   --basis "6-31G(d,p)"   --scrf-model IEFPCM   --mixed-solvent-volume-component "chloroform:phi=0.30"   --mixed-solvent-volume-component "chlorobenzene:phi=0.70"   --write
```

Single solvent dielectric lookup from `solvent_properties.txt`:

```bash
python 2_prepare_gaussian_input_v13.py   --input molecule.xyz   --step1-script ./1_check_structure_connectivity_checked_v10.py   --charge 0   --multiplicity 1   --job sp   --method M062X   --basis "6-31G(d,p)"   --scrf-model IEFPCM   --solvent chloroform   --eps-from-solvent-db   --write
```

## Current accepted files

For this development stage, the accepted files are:

```text
1_check_structure_connectivity_checked_v10.py
2_prepare_gaussian_input_v13.py
Gaussian_basisSets.txt
Gaussian_Functional.txt
solvent_properties.txt
1_skill_v2.md
2_skill_v5.md
2-0_single_point_workflow_v2.py
2-1_freq_workflow_v7.py
2-2_fix_imaginary_frequency_v4.py
2-0_skill.md
2-1_skill.md
2-2_skill.md
environment.yml
```

Later, merge the step skill files into a single master `SKILL.md`.
