---
name: gaussian-deltae
description: DeltaE / interaction-energy / binding-energy / stabilisation-energy / counterpoise (BSSE) input builder for Gaussian (Step 2-5). Generates the complex job plus per-fragment subjob inputs. Explicit fragment specification is preferred; auto-detected fragments are only proposals; one-fragment auto-detection is unsafe. Pair with `gaussian-deltae-analysis` to assemble final energies.
---

# Step 2-5 Skill: Complex/Fragment ΔE, Interaction Energy, Binding Energy, Stabilization Energy, and Counterpoise Workflow

This skill describes how the Gaussian agent should use:

```bash
python 2-5_deltaE_workflow_v6.py
```

to prepare Gaussian inputs for complex/fragment energy-difference workflows.

## Accepted production file for this stage

Use:

```text
2-5_deltaE_workflow_v6.py
```

This script prepares Gaussian input files plus a workflow summary and JSON manifest. It does **not** submit jobs and does **not** compute the final ΔE from completed Gaussian outputs. A later Step 4 analysis script should read the completed outputs and the manifest to compute the final energy differences.

## Purpose

This workflow is for calculations such as:

```text
complex = A-B-C-...
ΔE = E(complex) - [E(A) + E(B) + E(C) + ...]
```

Depending on the user’s wording, this may mean:

```text
binding energy
interaction energy
stabilization energy
complexation energy
fragmentation energy
```

The agent must distinguish the intended meaning before preparing inputs.

## Supported modes

### 1. Same-geometry interaction energy

Use fragments extracted from the complex geometry and run single-point calculations on those frozen fragment geometries:

```text
ΔE_int = E(complex at complex geometry) - Σ E(fragment_i at complex geometry)
```

Use this when the user asks for interaction energy at the complex geometry.

Command:

```bash
python 2-5_deltaE_workflow_v6.py \
  --complex-output complex_opt.log \
  --fragment "A:1-40" \
  --fragment "B:41-80" \
  --mode same-geometry \
  --method wB97XD \
  --basis "6-31G(d,p)" \
  --confirm-fragments \
  --write
```

### 2. Optimized-fragment ΔE

Use separately optimized complex and separately optimized isolated fragments:

```text
ΔE_opt = E(complex optimized) - Σ E(fragment_i optimized)
```

Use this when the user asks for binding energy relative to relaxed isolated molecules.

Command:

```bash
python 2-5_deltaE_workflow_v6.py \
  --complex-input complex.xyz \
  --fragment-file A=fragA.xyz \
  --fragment-file B=fragB.xyz \
  --mode optimized-fragments \
  --method M062X \
  --basis "6-31G(d,p)" \
  --confirm-fragments \
  --write
```

### 3. Complex optimization with fragment single-points

Optimize the complex but run single-point calculations for the individual fragments:

```text
ΔE = E(complex optimized) - Σ E(fragment_i single point at selected complex geometry)
```

Use this when the user explicitly says:

```text
optimize the complex, but do single-point calculations for the individual molecules/fragments
```

Command:

```bash
python 2-5_deltaE_workflow_v6.py \
  --complex-output complex_opt.log \
  --fragment "A:1-40" \
  --fragment "B:41-80" \
  --mode complex-opt-fragment-sp \
  --method wB97XD \
  --basis "6-31G(d,p)" \
  --confirm-fragments \
  --write
```

If `--complex-input` is used instead of `--complex-output`, the script warns that fragment SP inputs are based on the supplied geometry, not necessarily the optimized complex geometry. For strict same-geometry fragment SP after optimization, run the complex optimization first and rerun the workflow with `--complex-output`.

### 4. Counterpoise / BSSE-corrected interaction energy

Use Gaussian `Counterpoise=N`:

```text
#P method/basis SP Counterpoise=N
```

Use this only when the user asks for:

```text
BSSE
counterpoise
CP correction
basis-set superposition error
```

Command:

```bash
python 2-5_deltaE_workflow_v6.py \
  --complex-output complex_opt.log \
  --fragment "A:1-40" \
  --fragment "B:41-80" \
  --mode counterpoise \
  --method wB97XD \
  --basis "6-31G(d,p)" \
  --confirm-fragments \
  --write
```

or:

```bash
python 2-5_deltaE_workflow_v6.py \
  --complex-input complex.com \
  --fragment "A:1-40" \
  --fragment "B:41-80" \
  --bsse \
  --method wB97XD \
  --basis "6-31G(d,p)" \
  --confirm-fragments \
  --write
```

For counterpoise, every atom in the complex must belong to exactly one fragment. The generated charge/multiplicity line must include the complex followed by each fragment, e.g. `0 1 0 1 0 1` for a neutral singlet dimer. The generated atom lines must use Gaussian labels such as:

```text
C(Fragment=1)   x   y   z
H(Fragment=2)   x   y   z
```

## `geom=connectivity` policy

This is a mandatory v4/v5/v6 safety rule.

### Main answer

If the Gaussian input route contains:

```text
geom=connectivity
```

and a valid Gaussian connectivity block is actually present after the coordinates, the workflow may keep `geom=connectivity` and must also keep the corresponding connectivity block.

If the route contains:

```text
geom=connectivity
```

but the connectivity block is missing or not compatible with the molecule being written, the workflow must remove `geom=connectivity` from the generated route and must not write a dangling connectivity block.

### Why this matters

A route like:

```text
#P HF/3-21G geom=connectivity SP Counterpoise=2
```

is unsafe if the file ends after the coordinate section and does not contain the connectivity table. In that case, generate:

```text
#P HF/3-21G SP Counterpoise=2
```

For ordinary SP, fragment SP, and counterpoise jobs, connectivity is normally unnecessary. Counterpoise requires correct `Fragment=N` labels; it does not require a Gaussian connectivity table.

### Important implementation rule

Do not blindly remove `geom=connectivity` in every case.

Use this rule instead:

```text
keep geom=connectivity only when a valid post-coordinate connectivity block is present and is compatible with the molecule being written;
otherwise remove geom=connectivity.
```

For extracted fragments, do not reuse the full-complex connectivity block. The fragment has fewer atoms and a different atom numbering, so the full-complex connectivity block is not compatible.

The Step 2-5 script must check this itself. Do not assume Step 1 or Step 2 already fixed it.

## Fragment identification policy

### Best case: separate fragment files

If the user gives individual molecule files, use:

```bash
--fragment-file A=fragA.xyz
--fragment-file B=fragB.xyz
```

This is the safest option for optimized-fragment workflows.

### Atom ranges from the complex

If the user gives only the full complex, use atom ranges:

```bash
--fragment "A:1-40"
--fragment "B:41-56,78,80-86"
```

Atom indices are 1-based and follow the atom order in the complex file.

Non-contiguous fragment lists are allowed and are often required for reordered or mixed atom numbering:

```bash
--fragment "frag1:2-12,18"
--fragment "frag2:1,13-17,19-24"
```

### Auto-detected fragments

If the user does not provide fragment ranges or separate fragment files, the script can propose fragments:

```bash
--auto-detect-fragments
```

This uses a simple distance/connectivity-based detection. The result is only a proposal. The agent must show the proposed atom ranges and require confirmation before production use.

Do not write production Gaussian inputs from unconfirmed fragments unless the user uses:

```bash
--confirm-fragments
```

or explicitly forces unconfirmed explicit fragments with:

```bash
--force
```

### One-fragment auto-detection failure

If `--auto-detect-fragments` gives only one fragment for a ΔE, interaction-energy, binding-energy, or counterpoise workflow, production writing must stop.

This usually means the molecules are close in space, for example π-stacked dimers or close-contact complexes, and the distance rule merged different molecules into one connected component.

In that case, require explicit fragment definitions:

```bash
--fragment "frag1:2-12,18"
--fragment "frag2:1,13-17,19-24"
```

Do not accept a one-fragment auto-detection result as a real interaction-energy setup, because it would lead to:

```text
ΔE = E(complex) - E(the same whole complex)
```

which is meaningless.

## Fragment-spec merging

The script safely merges repeated fragment specifications. For example:

```bash
--fragment "A:1-40" --fragment-file A=fragA.xyz
```

and:

```bash
--fragment-file A=fragA.xyz --fragment "A:1-40"
```

should not lose information.

## Charge and multiplicity policy

The complex and each fragment may have different charge/multiplicity.

Use:

```bash
--complex-charge 0
--complex-multiplicity 1
--fragment-charge A=0
--fragment-multiplicity A=1
--fragment-charge B=-1
--fragment-multiplicity B=2
```

If fragment charge/multiplicity is chemically unclear, ask the user or run Step 1 validation for the individual fragment.

Do not assume every fragment is neutral singlet.

## Method, basis, solvent, and route consistency

All energy components must use the same level of theory:

```text
same functional/method
same basis set
same solvent/SCRF model
same dielectric/Eps settings
same custom basis/ECP when relevant
same tuned-omega IOPs if tuned omega is used
```

Do not compare complex and fragment energies computed at different levels unless the user explicitly asks for a diagnostic comparison.

For named solvent:

```bash
--solvent water
--scrf-model IEFPCM
```

For custom dielectric:

```bash
--scrf-model IEFPCM --eps 3.0
```

For template-based route/post-section reuse:

```bash
--template-input template.com
```

The workflow avoids duplicating post-geometry blocks when no template is used. This is important for `Gen`, `GenECP`, ECP blocks, SCRF Read lines, and ModRedundant sections. In v6, `geom=connectivity` and dangling connectivity sections are checked against the combined post-coordinate block from both the molecule and any template/SCRF post text.


## Missing method/basis policy

If the source is an `.xyz` file or any structure without a Gaussian route section, the agent must provide both:

```bash
--method METHOD
--basis BASIS
```

The script must not write invalid route lines such as:

```text
#P SP
```

If no route/method-basis is available, stop and ask for method and basis.

## Frequency and thermochemistry policy

Default:

```text
No frequency calculation.
Use electronic energies only.
```

If the user asks only for:

```text
ΔE
binding energy
interaction energy
stabilization energy
complexation energy
```

prepare only `Opt` or `SP` jobs according to the selected mode.

If the user asks for:

```text
ZPE correction
ΔH
enthalpy
ΔG
Gibbs free energy
thermal correction
0 K corrected energy
```

then frequency calculations are required consistently for the stationary species in the thermochemical cycle.

For thermochemical quantities:

```text
ΔG = G(complex) - Σ factor_i × G(fragment_i)
ΔH = H(complex) - Σ factor_i × H(fragment_i)
ΔZPE = ZPE(complex) - Σ factor_i × ZPE(fragment_i)
```

### Thermochemistry in same-geometry mode

In same-geometry mode, fragment single-point geometries extracted from the complex are generally not stationary points. Their frequencies are usually not physically meaningful.

The script upgrades the complex job to `Opt Freq` when thermochemistry is requested, but warns that same-geometry fragment frequencies are not meaningful.

### Thermochemistry in complex-opt-fragment-sp mode

If `--thermo` is requested with:

```bash
--mode complex-opt-fragment-sp
```

the complex can be upgraded to `Opt Freq`, but fragment jobs remain `SP`. The script warns that this is not a complete ΔG/ΔH cycle for isolated fragments.

Use `optimized-fragments` mode if the user truly wants thermochemical binding free energy relative to isolated optimized fragments.

## Imaginary-frequency policy for ΔE / ΔG workflows

`2-5_deltaE_workflow_v6.py` only prepares Gaussian inputs. It does not remove imaginary frequencies by itself.

The agent must handle imaginary frequencies through the connected workflow:

```text
2-5 prepares Opt / Opt Freq / SP inputs
→ Gaussian jobs run
→ 4-0_parse_gaussian_output_v3.py checks each completed output
→ if imaginary frequencies are present:
      report the imaginary frequency/frequencies
      do not treat that structure as a confirmed minimum
      route the output through 2-2_fix_imaginary_frequency_v4.py
      generate displaced Opt Freq input
      rerun optimization/frequency
      check again with 4-0
```

For plain electronic ΔE from optimized structures, imaginary frequencies are still a warning that the optimized structure may not be a true minimum.

For thermochemical quantities:

```text
ΔG
ΔH
ZPE-corrected ΔE
```

all required stationary structures must be frequency-checked. Do not compute final ΔG/ΔH from a structure with significant imaginary frequencies unless the user explicitly says it is intended, for example a transition state.

For same-geometry fragment single-point jobs, fragment frequency checks are normally not meaningful because extracted fragments are not stationary points. The imaginary-frequency rule mainly applies to optimized complex/fragment structures and any structure used for thermochemistry.

## Identical-fragment deduplication

For an `A-A-A-...` complex with `n` identical molecules:

```text
ΔE = E(complex) - n × E(A)
```

For optimized isolated fragments, the script may optimize only one representative `A` fragment and set:

```text
factor = n
```

The later analysis must multiply that representative fragment energy by `n`.

The script uses an approximate topology-sensitive connectivity signature:

```text
same charge
same multiplicity
same formula
same approximate bond/connectivity pattern
```

Connectivity is inferred from distances:

```text
bond if distance <= 1.25 × (covalent_radius_i + covalent_radius_j)
```

This is a practical approximation using a distance-built graph and neighborhood-refinement signature. It is stronger than simple formula/bond-type counts, but it is still not a full RDKit graph-isomorphism engine.

### Important rule for single-point fragments

For fragment single-point calculations extracted from the complex, do **not** deduplicate by connectivity by default.

Reason:

```text
A1, A2, A3 may be chemically identical but have different conformations/geometries inside the complex.
```

So for same-geometry interaction energy:

```text
ΔE = E(complex) - [E(A1 at complex geometry) + E(A2 at complex geometry) + E(A3 at complex geometry) + ...]
```

If the user explicitly wants to deduplicate fragment SP jobs only when the internal geometries are exactly the same, use:

```bash
--deduplicate-sp-exact
```

To disable optimized-fragment deduplication:

```bash
--no-deduplicate-identical-fragments
```

## Ghost/dummy atom policy

The script recognizes Gaussian dummy/ghost symbols:

```text
X
Bq
```

This prevents silent geometry truncation. If an unsupported symbol is found, the script should raise a clear error rather than silently dropping atoms.

## Gaussian route cleanup

The workflow removes old job keywords before adding the requested job type, including forms such as:

```text
Opt=Loose
Opt=CalcFC
Freq=Raman
Freq=NoRaman
Opt=(...)
Freq=(...)
OptFreq
Counterpoise=...
```

This prevents bad mixed routes such as:

```text
Opt=Loose SP
```

or:

```text
Freq=Raman Opt
```

## Overwrite policy

The script protects existing files.

If a generated file already exists, the script should refuse to overwrite it unless the user uses:

```bash
--force
```

This applies to Gaussian input files, the summary file, and the manifest JSON.

## Output files

For a base name such as:

```text
complex_opt.log
```

the script writes files such as:

```text
complex_opt_deltaE_workflow_summary.txt
complex_opt_deltaE_manifest.json
complex_opt_deltaE_complex_sp.com
complex_opt_deltaE_A_sp.com
complex_opt_deltaE_B_sp.com
```

Exact names depend on the selected mode and job type.

The manifest contains:

```text
workflow
definition
complex source
mode
thermo request
counterpoise flag
job list
fragment factors
notes
next steps
```

The later analysis script should use this manifest.

## Final energy analysis

This script does not compute final ΔE.

A later Step 4 script should read the completed Gaussian outputs and manifest, then compute:

```text
ΔE = E_complex - Σ factor_i × E_fragment_i
```

For thermochemistry:

```text
ΔG = G_complex - Σ factor_i × G_fragment_i
ΔH = H_complex - Σ factor_i × H_fragment_i
ΔZPE = ZPE_complex - Σ factor_i × ZPE_fragment_i
```

For counterpoise:

```text
Use Gaussian counterpoise-corrected interaction/BSSE output.
```

The likely next analysis script should be:

```text
4-3_deltaE_analysis.py
```

## Relation to other scripts

This script connects to:

```text
1_check_structure_connectivity_checked_v10.py
```

for structure/connectivity and fragment confirmation.

```text
2_prepare_gaussian_input_v13.py
```

for general Gaussian input policy, method/basis/solvent consistency, and formatting rules.

```text
4-0_parse_gaussian_output_v3.py
```

for general energy and thermochemistry extraction after jobs finish.

A future script should be added:

```text
4-3_deltaE_analysis.py
```

to compute ΔE, ΔH, ΔG, and counterpoise-corrected interaction energies.

## User-facing behavior

The final agent should translate natural language into modes.

If user says:

```text
Calculate the interaction energy at the optimized complex geometry.
```

use:

```bash
--mode same-geometry
```

If user says:

```text
Optimize the complex but do single points for the fragments.
```

use:

```bash
--mode complex-opt-fragment-sp
```

If user says:

```text
Calculate binding energy relative to optimized isolated molecules.
```

use:

```bash
--mode optimized-fragments
```

If user says:

```text
Include BSSE correction.
```

use:

```bash
--mode counterpoise
```

If user says:

```text
Calculate ΔG.
```

use:

```bash
--thermo gibbs
```

and explain that frequency calculations are required consistently for the thermochemical cycle.

## What not to do

Do not assume fragment definitions without user confirmation.

Do not silently compare energies from different methods, basis sets, solvents, or tuned-omega IOPs.

Do not deduplicate single-point fragments by connectivity.

Do not compute ΔG or ΔH unless frequency data exist consistently for the intended thermochemical cycle.

Do not duplicate Gen/GenECP, ECP, SCRF Read, ModRedundant blocks, or dangling connectivity sections.

Do not keep `geom=connectivity` when the generated file does not contain a valid matching connectivity block.

Do not overwrite existing files unless `--force` is used.

Do not submit Gaussian jobs from this script.

## Current accepted file

```text
2-5_deltaE_workflow_v6.py
```
