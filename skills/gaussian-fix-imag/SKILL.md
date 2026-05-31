---
name: gaussian-fix-imag
description: Repair workflow for Gaussian frequency outputs that contain one or more imaginary normal modes (Step 2-2). Reads the prior .log, displaces the geometry along each imaginary mode, and writes a fresh `Opt+Freq` input. Iterative -- re-run until all frequencies are real.
---

# Skill: 2-2 Fix Imaginary Frequency Workflow

## Script

Use:

```bash
2-2_fix_imaginary_frequency_v4.py
```

This script is the Step 2-2 Gaussian workflow for handling imaginary frequencies after a Gaussian frequency or Opt Freq calculation.

It does **not** edit the Gaussian output file. It reads the Gaussian frequency output, displaces the final geometry along the selected imaginary normal mode, and writes a new Gaussian `.com` input for a fresh `Opt Freq` calculation.

---

## When to use this skill

Use this script when the user says things like:

- “There is an imaginary frequency; fix it.”
- “Remove the imaginary frequency.”
- “Displace along the imaginary mode and rerun.”
- “Make a new input to remove the negative frequency.”
- “Use the final geometry and move along the imaginary frequency mode.”
- “Check the imaginary frequency and prepare a corrected Opt Freq input.”

The agent should interpret “remove the imaginary frequency” as:

```text
read the frequency output
find the imaginary normal mode
displace the final geometry along that mode
write a new Opt Freq Gaussian input
```

Do **not** modify the old output file. Do **not** create a frequency-only input. The generated job must be `Opt Freq`.

---

## Required input

The script requires a Gaussian frequency output file:

```bash
--freq-output job.log
```

or:

```bash
--freq-output job.out
```

The output file must contain:

1. A final coordinate table, usually `Standard orientation:` or `Input orientation:`.
2. Frequency values printed as `Frequencies -- ...`.
3. Normal-mode displacement vectors printed in Gaussian’s frequency table.

If the file does not contain frequency normal-mode displacement vectors, the script cannot generate the displaced geometry.

---

## Default command

For the normal case, use only:

```bash
python 2-2_fix_imaginary_frequency_v4.py \
  --freq-output job.log \
  --write
```

The agent should avoid asking the user to manually provide route, charge, multiplicity, memory, processor count, or checkpoint name unless the script cannot read them.

---

## What the script reads automatically

From the Gaussian output/log file, the script automatically tries to read:

```text
%chk
%mem
%nprocshared
route section
charge and multiplicity
final geometry
frequencies
normal-mode displacement vectors
```

The generated file will use a new checkpoint file derived from the output name.

Example input log:

```text
%chk=test1_opt.chk
%mem=24GB
%nprocshared=64
# B3LYP/6-31G(d,p) Opt Freq
```

The generated fix input should become similar to:

```text
%chk=test1_opt_02_imag86p0_plus_optfreq.chk
%mem=24GB
%nprocshared=64
#P B3LYP/6-31G(d,p) Opt Freq
```

---

## Route behavior

The generated Gaussian input must always be an `Opt Freq` job.

If the original route was:

```text
# B3LYP/6-31G(d,p) Freq
```

or:

```text
# B3LYP/6-31G(d,p) Opt
```

or:

```text
# B3LYP/6-31G(d,p) Opt Freq
```

then the new route should be normalized to:

```text
#P B3LYP/6-31G(d,p) Opt Freq
```

Use `#P` by default so Gaussian prints enough detail for later parsing and debugging.

Do not generate a frequency-only route for this workflow.

---

## Geometry selection

The script chooses the geometry using this order:

```text
1. Read all Standard orientation and Input orientation blocks.
2. Use the last available orientation block.
3. Convert atomic numbers to element symbols.
4. Write explicit Cartesian coordinates into the new Gaussian input.
```

The new displaced input uses explicit coordinates. It should not use `Geom=Check` or `%OldChk` because the geometry is being changed along the imaginary normal mode.

---

## Imaginary-frequency threshold

Default threshold:

```text
-20 cm^-1
```

Behavior:

```text
No imaginary frequencies:
    report that no fix is needed.

Only small imaginary frequencies between 0 and -20 cm^-1:
    report them, but do not generate a displaced input unless --fix-small is used.

Significant imaginary frequencies <= -20 cm^-1:
    select the first significant imaginary mode by default and generate a displaced Opt Freq input if --write is used.
```

The default threshold is practical, not a strict physical law. The user can override it:

```bash
--threshold -10
```

or:

```bash
--threshold -30
```

To force fixing a small imaginary frequency:

```bash
--fix-small
```

---

## Displacement direction

The default direction is:

```text
+1
```

The sign of a normal mode is arbitrary. Therefore, `+1` and `-1` are opposite directions along the same mode.

Default command:

```bash
python 2-2_fix_imaginary_frequency_v4.py \
  --freq-output job.log \
  --write
```

Minus direction:

```bash
python 2-2_fix_imaginary_frequency_v4.py \
  --freq-output job.log \
  --direction=-1 \
  --write
```

Both directions only when explicitly requested:

```bash
python 2-2_fix_imaginary_frequency_v4.py \
  --freq-output job.log \
  --direction both \
  --write
```

Do not generate both directions by default.

---

## Displacement amplitude

Default displacement:

```text
new_coordinate = old_coordinate + 1.0 × Gaussian_printed_mode_vector
```

For minus direction:

```text
new_coordinate = old_coordinate - 1.0 × Gaussian_printed_mode_vector
```

This corresponds to a full `+1` or `-1` displacement along the printed normal-mode vector.

Do not use `--max-displacement 0.20` by default.

The optional `--max-displacement` flag is only for the older normalized-displacement style:

```bash
--max-displacement 0.20
```

Use it only if the user explicitly asks for a smaller normalized displacement.

---

## Multiple imaginary frequencies

If more than one significant imaginary frequency is present, the script selects the first significant imaginary mode by default.

To choose another significant imaginary mode:

```bash
--imag-index 2
```

The agent should report how many imaginary modes were found and which one was selected.

---

## Gen / GenECP / Read-style external blocks

If the route contains external post-molecule data, such as:

```text
Gen
GenECP
Pseudo=Read
ExtraBasis
SCRF=(...,Read)
```

then the Gaussian output alone may not contain the required basis/ECP/SCRF Read blocks.

In this case, the agent should provide the original Gaussian input as a template:

```bash
python 2-2_fix_imaginary_frequency_v4.py \
  --freq-output job.log \
  --template-input job.com \
  --write
```

The template is used to preserve post-coordinate blocks such as custom basis sets, ECPs, and SCRF Read lines.

If no template is supplied and the route requires external data, the script should stop and ask for the template input rather than writing an incomplete Gaussian file.

---

## Output file naming

Default output name format:

```text
<input_stem>_imag<abs_frequency>_<plus/minus>_optfreq.com
```

Example:

```text
test1_opt_02_imag86p0_plus_optfreq.com
```

The checkpoint name is derived from the output file:

```text
test1_opt_02_imag86p0_plus_optfreq.chk
```

To set a specific output name:

```bash
--output fixed_plus.com
```

Do not use `--output` with:

```bash
--direction both
```

because two output files are needed.

---

## Gaussian final blank line rule

Every Gaussian `.com` / `.gjf` file written by this script must end with a real final empty line.

The file must end as:

```text
last coordinate or post-block line
blank line
```

Internally this means the text file must end with:

```text
\n\n
```

not only:

```text
\n
```

This is mandatory because Gaussian may fail to start if the final blank line is missing.

---

## Check-only mode

Without `--write`, the script only reports the imaginary-frequency status:

```bash
python 2-2_fix_imaginary_frequency_v4.py \
  --freq-output job.log
```

Use this when the user only asks:

```text
Does this frequency output have imaginary frequencies?
```

or:

```text
Check the imaginary frequencies first.
```

---

## Recommended normal commands

### Default plus-direction fix

```bash
python 2-2_fix_imaginary_frequency_v4.py \
  --freq-output job.log \
  --write
```

### Minus-direction fix

```bash
python 2-2_fix_imaginary_frequency_v4.py \
  --freq-output job.log \
  --direction=-1 \
  --write
```

### Both directions, only on explicit request

```bash
python 2-2_fix_imaginary_frequency_v4.py \
  --freq-output job.log \
  --direction both \
  --write
```

### Gen/GenECP/custom-basis case

```bash
python 2-2_fix_imaginary_frequency_v4.py \
  --freq-output job.log \
  --template-input job.com \
  --write
```

### Force fixing a small imaginary frequency

```bash
python 2-2_fix_imaginary_frequency_v4.py \
  --freq-output job.log \
  --fix-small \
  --write
```

---

## What the agent should not do

Do not:

- Generate a frequency-only input for this fix workflow.
- Remove or edit frequencies in the old `.log` / `.out` file.
- Automatically generate both `+1` and `-1` directions unless the user asks.
- Use `%OldChk` or `Geom=Check` for the displaced structure.
- Ignore the final blank line rule.
- Silently proceed if the route needs Gen/GenECP/SCRF Read post-blocks but no template input is available.
- Make unnecessary transition-state discussion unless the user explicitly asks about transition states.

---

## Expected success message

After writing, the script should print something like:

```text
Generated displaced Opt Freq input file(s):
- job_imag85p9_plus_optfreq.com
```

The agent should then tell the user that the next step is to run this new `Opt Freq` Gaussian input and then check the new output again for imaginary frequencies.
