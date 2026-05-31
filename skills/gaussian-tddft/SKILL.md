---
name: gaussian-tddft
description: TDDFT / TDA excited-state Gaussian input builder (Step 2-4). Configures number of states, singlet / triplet / spin-flip, root following, and (optionally) state-specific solvation. Validates structure via `gaussian-structure-check`. Pair with `gaussian-tddft-analysis` to post-process the resulting .log.
---

# Step 2-4 Skill: Excited-State TDDFT/TDA Gaussian Workflow Builder

## Active script

Use this script:

```bash
python 2-4_excited_state_calculation_v3.py
```

This is the accepted Step 2-4 excited-state workflow script.

It sits **after** the general Gaussian input builder and the ground-state geometry workflow:

```text
2_prepare_gaussian_input_v13.py
    General Gaussian input builder.

2-1_freq_workflow_v7.py
    Ground-state or excited-state frequency input builder/checker.

2-2_fix_imaginary_frequency_v4.py
    Imaginary-frequency displacement/fix workflow.

2-4_excited_state_calculation_v3.py
    TDDFT/TDA excited-state input builder/checker.

2-3_tuned_omega_workflow_v4.py
    Tuned-omega controller. Used only when tuned omega is requested.
```

`2-4_excited_state_calculation_v3.py` does **not** run Gaussian, submit jobs, monitor jobs, or perform omega tuning. It prepares/checks Gaussian input files for excited-state calculations.

---

## Purpose

Use `2-4_excited_state_calculation_v3.py` when the user asks for any TDDFT/TDA excited-state calculation, for example:

```text
TDDFT
TDA
UV spectrum
UV-Vis spectrum
excited states
singlet excited states
triplet excited states
both singlet and triplet states
optimize S1
optimize S2 and S3
optimize T1
S1 frequency
T1 opt freq
excited-state optimization
excited-state frequency
vertical excitation energy
```

The script can prepare Gaussian inputs for:

1. Vertical TDDFT/TDA excited-state calculations.
2. UV/Vis vertical spectra.
3. Singlet-only excited states.
4. Triplet-only excited states.
5. Both singlet and triplet vertical calculations using `50-50`.
6. Excited-state optimizations such as S1, S2, S3, T1, T5.
7. Excited-state `Opt Freq` jobs.
8. Excited-state `Freq` jobs from an optimized excited-state geometry/checkpoint.

---

## User-facing behavior

The final Gaussian agent should not ask ordinary users to run long backend commands. The user may simply say:

```text
Run TDDFT for UV-Vis.
```

or:

```text
Optimize S1 and S2 from this optimized structure.
```

or:

```text
Use TDA and calculate 20 triplet states.
```

The agent should translate the request internally into the correct `2-4` command.

The command examples in this skill are for backend testing and development only.

---

## Important boundaries

This script does **not** do the following:

```text
- It does not run Gaussian.
- It does not submit jobs.
- It does not tune omega.
- It does not fix imaginary frequencies by itself.
- It does not parse final TDDFT spectra/results.
```

Use other scripts for those tasks:

```text
Job submission/running:
    later Step 3 script

Ground-state frequency preparation:
    2-1_freq_workflow_v7.py

Imaginary-frequency correction:
    2-2_fix_imaginary_frequency_v4.py

Tuned omega:
    2-3_tuned_omega_workflow_v4.py

TDDFT/UV-Vis output parsing:
    later Step 4 UV/Vis parser
```

---

## Core scientific/workflow rules

### 1. Prefer optimized and frequency-checked structures

For production TDDFT/TDA, do not use an arbitrary raw geometry if an optimized geometry is available.

Preferred ground-state workflow before vertical TDDFT:

```text
raw structure
→ ground-state Opt
→ ground-state Freq check
→ if imaginary frequency: fix and recheck
→ TDDFT/TDA
```

If the user gives only raw coordinates and asks directly for TDDFT, the agent should warn briefly:

```text
For production TDDFT it is better to first optimize the ground-state geometry and check that there are no imaginary frequencies. I can still prepare vertical TDDFT on this structure if you want to proceed.
```

Do not make the summary file verbose with general reminders. Keep only actionable warnings, such as imaginary frequencies or B3LYP for CT states.

### 2. All generated TD/TDA inputs must contain `NoSymm`

Every TDDFT/TDA route written by this script must include:

```text
NoSymm
```

This avoids symmetry/root-label complications in excited-state calculations.

### 3. Excited-state optimization jobs need robust SCF/grid settings

For excited-state `Opt` or `Opt Freq`, include:

```text
Integral(Grid=UltraFine) SCF=XQC
```

Example:

```text
#P wB97XD/6-31G(d,p) TD=(Singlets,NStates=4,Root=1) Opt NoSymm Integral(Grid=UltraFine) SCF=XQC
```

For vertical TDDFT, do not add these automatically unless requested with:

```bash
--add-ultrafine
--add-xqc
```

### 4. Warn if B3LYP is used for charge-transfer excited states

If the route or user-selected method is B3LYP/RB3LYP/UB3LYP, allow the job but warn:

```text
Warning: B3LYP is usually not recommended for long-range charge-transfer excited states; consider wB97XD, CAM-B3LYP, LC-wPBE, or another range-separated functional.
```

Do not hard-stop. Some users may intentionally want B3LYP.

### 5. wB97XD default omega vs tuned omega

If the user selects wB97XD without tuned omega, it means default Gaussian wB97XD omega.

If the user asks for tuned omega, do **not** invent IOP values. Use the tuned-omega workflow first:

```text
2-3_tuned_omega_workflow_v4.py
```

`2-4_excited_state_calculation_v3.py` only preserves existing tuned-omega IOPs if they are already present in the template route:

```text
IOP(3/107=...)
IOP(3/108=...)
```

---

## Source selection

The script accepts three main source modes.

### 1. Prepared Gaussian input from Step 2

Use when the user gives a `.com/.gjf` file prepared by `2_prepare_gaussian_input_v13.py`:

```bash
python 2-4_excited_state_calculation_v3.py \
  --input-com molecule.com \
  --request "UV spectrum"
```

With `--write`:

```bash
python 2-4_excited_state_calculation_v3.py \
  --input-com molecule.com \
  --request "UV spectrum" \
  --write
```

By default, the script looks for related `.log/.out` files and uses final geometry if available.

### 2. Optimized Gaussian output/log

Use when ground-state optimization or opt+freq has already completed:

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --request "UV spectrum" \
  --write
```

If the original input had Gen/GenECP, custom basis, custom SCRF Read blocks, or tuned omega IOPs, also provide the template input:

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --template-input molecule_optfreq.com \
  --request "UV spectrum" \
  --write
```

### 3. Checkpoint source

Use checkpoint mode when a valid checkpoint exists and the user wants `Geom=Check Guess=Read`:

```bash
python 2-4_excited_state_calculation_v3.py \
  --oldchk molecule_opt.chk \
  --template-input molecule_opt.com \
  --request "UV spectrum" \
  --write
```

This writes a new TDDFT/TDA input using `%OldChk`, `Geom=Check`, and `Guess=Read`.

---

## User-language mapping

| User wording | Meaning | Script behavior |
|---|---|---|
| `UV spectrum`, `UV-Vis`, `absorption spectrum` | Vertical singlet TDDFT | `TD=(Singlets,NStates=30)` |
| `TDDFT singlets`, `singlet excited states` | Vertical singlets | `TD=(Singlets,NStates=N)` |
| `triplet excited states` | Vertical triplets | `TD=(Triplets,NStates=N)` |
| `both singlet and triplet` | Vertical both | `TD=(50-50,NStates=N)` |
| `TDA` | Use TDA instead of TD | `TDA=(...)` |
| `optimize S1` | S1 excited-state optimization | `TD=(Singlets,NStates=4,Root=1) Opt` |
| `optimize S3` | S3 excited-state optimization | `TD=(Singlets,NStates=6,Root=3) Opt` |
| `optimize T1` | T1 excited-state optimization | `TD=(Triplets,NStates=4,Root=1) Opt` |
| `S1 frequency` | Excited-state S1 frequency | `TD=(Singlets,NStates=4,Root=1) Freq` |
| `S1 opt freq` | S1 optimization plus frequency | `TD=(Singlets,NStates=4,Root=1) Opt Freq` |

---

## Default TD/TDA choices

### UV/Vis default

If the user says only:

```text
UV spectrum
```

or:

```text
calculate UV-Vis
```

and does not specify states, use:

```text
TD=(Singlets,NStates=30)
```

Backend command:

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --request "UV spectrum" \
  --write
```

### Singlet states

If the user asks for singlet states and gives `N`:

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --request "singlet excited states" \
  --manifold singlets \
  --nstates 10 \
  --write
```

Generated route part:

```text
TD=(Singlets,NStates=10)
```

### Triplet states

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --request "triplet excited states" \
  --manifold triplets \
  --nstates 10 \
  --write
```

Generated route part:

```text
TD=(Triplets,NStates=10)
```

Important: do not change ground-state charge/multiplicity just because the user asks for triplet TDDFT. For a closed-shell neutral molecule, triplet TDDFT is usually still from a `0 1` reference.

### Both singlet and triplet vertical TDDFT

For vertical calculations only:

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --request "both singlet and triplet states" \
  --manifold both \
  --nstates 10 \
  --write
```

Generated route part:

```text
TD=(50-50,NStates=10)
```

For `50-50`, the Gaussian output can mix singlet/triplet ordering. Do not use mixed `50-50` blindly for root optimization.

---

## Root and NStates rules

### One requested root

If the user asks for one state and does not specify `NStates`, use:

```text
NStates = Root + 3
```

Examples:

```text
S1 → TD=(Singlets,NStates=4,Root=1)
S2 → TD=(Singlets,NStates=5,Root=2)
S3 → TD=(Singlets,NStates=6,Root=3)
T1 → TD=(Triplets,NStates=4,Root=1)
T5 → TD=(Triplets,NStates=8,Root=5)
```

### Multiple roots of the same family

If the user asks for multiple states of the same family from the same structure, use common `NStates`:

```text
NStates = max(Roots) + 3
```

Example user request:

```text
Optimize S1, S2, and S3
```

Generate three jobs:

```text
S1 → TD=(Singlets,NStates=6,Root=1) Opt
S2 → TD=(Singlets,NStates=6,Root=2) Opt
S3 → TD=(Singlets,NStates=6,Root=3) Opt
```

Example backend command:

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --request "optimize S1 S2 S3" \
  --write
```

For triplets:

```text
T1 → TD=(Triplets,NStates=6,Root=1) Opt
T2 → TD=(Triplets,NStates=6,Root=2) Opt
T3 → TD=(Triplets,NStates=6,Root=3) Opt
```

### Both singlet and triplet roots

If the user asks:

```text
--manifold both --roots 1,2
```

or the natural-language equivalent for rooted jobs, do **not** use `50-50,Root=N`. Generate separate singlet and triplet jobs:

```text
S1 → TD=(Singlets,NStates=4,Root=1)
T1 → TD=(Triplets,NStates=4,Root=1)
S2 → TD=(Singlets,NStates=5,Root=2)
T2 → TD=(Triplets,NStates=5,Root=2)
```

The reason is that `50-50` has combined Gaussian excited-state numbering. For example, S1 may be overall `Excited State 5` if several triplets are lower. For optimization, the user should specify S1/S2/T1/T2 explicitly.

---

## TD vs TDA

Default is TDDFT:

```text
TD=(...)
```

If the user explicitly asks for TDA, use:

```text
TDA=(...)
```

Examples:

```text
TDA=(Singlets,NStates=4,Root=1) Opt
TDA=(Triplets,NStates=10)
TDA=(50-50,NStates=10)
```

Brief user explanation when asked:

```text
TDDFT includes the full linear-response coupling between excitation and de-excitation terms. TDA neglects the de-excitation block, which can make calculations more stable and sometimes avoids triplet-instability problems, but it is an approximation.
```

---

## Excited-state optimization examples

### Optimize S1

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --request "optimize S1" \
  --method wB97XD \
  --basis "6-31G(d,p)" \
  --write
```

Expected route:

```text
#P wB97XD/6-31G(d,p) TD=(Singlets,NStates=4,Root=1) Opt NoSymm Integral(Grid=UltraFine) SCF=XQC
```

### Optimize S1, S2, S3 together

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --request "optimize S1 S2 S3" \
  --method wB97XD \
  --basis "6-31G(d,p)" \
  --write
```

Expected routes:

```text
S1: TD=(Singlets,NStates=6,Root=1) Opt
S2: TD=(Singlets,NStates=6,Root=2) Opt
S3: TD=(Singlets,NStates=6,Root=3) Opt
```

### Optimize T1

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --request "optimize T1" \
  --method wB97XD \
  --basis "6-31G(d,p)" \
  --write
```

Expected route:

```text
#P wB97XD/6-31G(d,p) TD=(Triplets,NStates=4,Root=1) Opt NoSymm Integral(Grid=UltraFine) SCF=XQC
```

---

## Excited-state frequency jobs

If the user asks for frequency on an excited state, use the same root-specific TD/TDA route and add `Freq`.

Example S1 frequency:

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_S1_opt.log \
  --template-input molecule_S1_opt.com \
  --request "S1 frequency" \
  --job freq \
  --write
```

Expected route part:

```text
TD=(Singlets,NStates=4,Root=1) Freq NoSymm
```

If checkpoint is available, use checkpoint mode through `--oldchk` or `--use-checkpoint-if-available`.

For tuned omega excited-state frequency, use the tuned template route from `2-4` and preserve exact tuned IOPs. Do not invent IOP values.

---

## Imaginary-frequency handling

If the source output contains imaginary frequencies, `2-4` stops by default and tells the agent/user to fix the geometry first.

Correct behavior:

```text
If source frequency output has imaginary frequencies:
    do not prepare production TDDFT by default
    route through 2-2_fix_imaginary_frequency_v4.py
    reoptimize/recheck
    then run 2-4 again
```

Only use:

```bash
--allow-imaginary-source
```

when the user intentionally wants to proceed despite the imaginary frequency, for example for testing.

Do not clutter user-facing summaries with general reminders. The user only needs the actionable warning, for example:

```text
Warning: frequency output contains imaginary frequencies.
```

---

## Tuned-omega workflow connection

`2-4_excited_state_calculation_v3.py` does not tune omega.

If the user asks for tuned omega, use:

```text
2-3_tuned_omega_workflow_v4.py
```

before `2-4`.

Correct tuned-omega flow:

```text
normal GS Opt
→ 2-3 prepare omega-tuning input
→ run xtune externally/later job system
→ 2-3 read *-tuned.gjf
→ tuned GS Opt with IOP(3/107=...) IOP(3/108=...)
→ tuned GS Freq with same IOPs
→ if imaginary freq: fix and repeat tuned Opt/Freq with same IOPs
→ 2-4 TDDFT/TDA using tuned template/input route
```

After `2-3` produces a tuned optimized template, call `2-4` like this:

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_tuned_opt.log \
  --template-input molecule_tuned_opt.com \
  --request "UV spectrum" \
  --tuned-omega \
  --write
```

The template must already contain:

```text
IOP(3/107=...)
IOP(3/108=...)
```

`2-4` must preserve those IOPs in vertical TDDFT, S1 optimization, T1 optimization, excited-state frequency, etc.

---

## Solvent/SCRF handling

If the original/template input contains solvent, preserve it.

If the user asks to override the solvent, use one of:

```bash
--solvent water --scrf-model IEFPCM
```

or:

```bash
--eps 3.0 --scrf-model IEFPCM
```

or raw SCRF:

```bash
--scrf "SCRF=(SMD,Solvent=water)"
```

For `SCRF=(...,Read)` / `Eps=...`, the script writes the `Eps` block after the molecule/basis blocks.

If the system uses Gen/GenECP/custom basis/SCRF Read blocks, strongly prefer using `--template-input` from `2_prepare_gaussian_input_v13.py` so the post-molecule sections are preserved.

---

## Method and basis handling

Default method/basis if nothing is found:

```text
wB97XD/6-31G(d,p)
```

However, the agent should normally preserve method/basis from the prepared template unless the user requests a change.

Use overrides only when requested:

```bash
--method wB97XD --basis "6-31G(d,p)"
```

For complicated basis cases:

```text
Gen
GenECP
custom basis
custom ECP
heavy atoms
mixed basis
```

use a prepared template from `2_prepare_gaussian_input_v13.py`. Do not let `2-4` invent custom basis blocks.

---

## Output behavior

Without `--write`, the script only prints planned routes.

With `--write`, the script writes Gaussian `.com` input files and a compact summary.

For one job, a custom output filename can be used:

```bash
--output molecule_S1_opt.com
```

For multiple jobs, use:

```bash
--output-prefix molecule
```

If `--output` is provided but multiple jobs are generated, the script ignores `--output` and warns.

Optional JSON report:

```bash
--json-output molecule_excited_state_plan.json
```

Generated Gaussian inputs must end with a real final blank line.

---

## Summary-file policy

The summary file should be compact and user-facing.

Include:

```text
- source file/type
- charge/multiplicity
- imaginary frequencies if present
- generated/planned jobs
- output filenames
- route sections
- important warnings only
```

Do not include long workflow reminders such as:

```text
- For vertical UV/Vis with no details...
- For one requested root...
- Tuned omega requires...
```

Those belong in this skill file, not in the user's job summary.

Important warnings to keep:

```text
- imaginary frequencies
- B3LYP for charge-transfer excited states
- missing coordinates/checkpoint
- tuned omega requested but no IOPs present
- checkpoint mode notes
```

---

## Common backend command templates

### UV/Vis singlet TDDFT from optimized output

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --request "UV spectrum" \
  --write
```

### UV/Vis with template preservation

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --template-input molecule_optfreq.com \
  --request "UV spectrum" \
  --write
```

### Triplet states

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --request "triplet excited states" \
  --manifold triplets \
  --nstates 10 \
  --write
```

### Both singlet/triplet vertical states

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --request "both singlet and triplet states" \
  --manifold both \
  --nstates 10 \
  --write
```

### S1 optimization

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --request "optimize S1" \
  --write
```

### S1/S2/S3 optimization

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --request "optimize S1 S2 S3" \
  --write
```

### TDA S1 optimization

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_optfreq.log \
  --request "optimize S1" \
  --tda \
  --write
```

### Tuned-omega TDDFT after 2-3

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_tuned_opt.log \
  --template-input molecule_tuned_opt.com \
  --request "UV spectrum" \
  --tuned-omega \
  --write
```

### Allow testing from a geometry with imaginary frequency

Use only when intentional:

```bash
python 2-4_excited_state_calculation_v3.py \
  --optimized-output molecule_freq_with_imag.log \
  --request "UV spectrum" \
  --allow-imaginary-source \
  --write
```

---

## Final agent decision tree

```text
If user asks for tuned omega:
    use 2-3 first
    after tuned GS Opt/Freq is ready, use 2-4 with --template-input containing tuned IOPs

Else if user asks for TDDFT/TDA/UV/excited-state opt/freq:
    if optimized/frequency-checked output exists:
        use --optimized-output, and --template-input if needed
    elif checkpoint exists:
        use --oldchk with template input
    elif only prepared .com exists:
        use --input-com, warn if not optimized/frequency checked
    else:
        first prepare ground-state optimization with 2_prepare_gaussian_input_v13.py

If source has imaginary frequency:
    stop by default and route through 2-2
    proceed only if user explicitly allows testing/proceeding

If B3LYP is selected:
    warn for CT states but allow

If user says only UV/Vis:
    TD=(Singlets,NStates=30)

If user says Sn or Tn optimization:
    use Root=n and NStates=n+3 unless multiple roots of same family are requested

If user requests multiple roots of same family:
    use common NStates=max(root)+3
```
