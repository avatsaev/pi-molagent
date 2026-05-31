---
name: gaussian-freq
description: Frequency / thermochemistry Gaussian input builder (Step 2-1). Writes `Freq` jobs (optionally combined with `Opt`) with user method/basis, plus temperature/pressure/anharmonic options. Used to obtain IR/Raman intensities, ZPE, enthalpies, and free energies. Pair with `gaussian-fix-imag` if the resulting log has imaginary modes, and with `gaussian-ir-raman` for spectrum post-processing.
---

# Skill: Step 2-1 Gaussian Frequency Workflow Check and Builder

## Active script

Use this script:

```bash
2-1_freq_workflow_v7.py
```

This skill sits **after** the general Gaussian input builder:

```bash
2_prepare_gaussian_input_v10.py
```

Its main purpose is to double-check frequency-related Gaussian inputs and, when safe, build a frequency input from an optimized geometry or checkpoint.

---

## Purpose

Use `2-1_freq_workflow_v7.py` when the user asks for any frequency-related Gaussian calculation, for example:

- `freq`
- `frequency`
- `vibrational frequency`
- `vibrational frequency calculation`
- `opt freq`
- `opt+freq`
- `optimization and frequency`
- `optimization then frequency`
- `Raman frequency`
- `VCD`
- `ROA`
- `anharmonic frequency`
- `hindered rotor frequency`
- `frequency from optimized structure`
- `frequency from checkpoint`
- `check whether the prepared Gaussian frequency input is correct`

This script has two roles:

1. **Double-check mode**: read a `.com/.gjf/.inp` file prepared by `2_prepare_gaussian_input_v10.py` and verify whether the route and molecule/checkpoint sections match the user request.
2. **Frequency-input builder mode**: if a completed optimization `.log/.out` file or a usable checkpoint exists, build a new Gaussian frequency input from the final optimized geometry or from `%OldChk`.

---

## Important boundary

This script does **not** run Gaussian.
It does **not** monitor a job.
It does **not** parse the final frequency result to decide whether imaginary frequencies exist.
It only checks/builds Gaussian input files.

For fixing imaginary frequencies, use the separate script:

```bash
2-2_fix_imaginary_frequency.py
```

For job submission and monitoring, a later Step 3 script is needed.
For frequency-output interpretation, a later Step 4 parser is needed.

---

## Default agent behavior

When the user gives a prepared Gaussian input file and asks for a frequency-related job, first run double-check mode:

```bash
python 2-1_freq_workflow_v7.py \
  --input-com input.com \
  --request "<user request>"
```

If the user also wants the script to create the best follow-up frequency input, add `--write`:

```bash
python 2-1_freq_workflow_v7.py \
  --input-com input.com \
  --request "<user request>" \
  --write
```

With `--input-com --write`, the script should be allowed to choose the safest source of geometry:

1. Search for a related `.log/.out` file with the same or related stem.
2. If a related output exists, read the final optimized geometry from the output.
3. If the output contains `%chk` and the actual checkpoint file exists, prefer checkpoint mode using `%OldChk`.
4. If no checkpoint exists, use the final coordinates from the last Gaussian orientation table.
5. If no related output/checkpoint exists, only validate the prepared input. Do **not** pretend the starting coordinates are optimized.

Only use the starting coordinates from the prepared `.com` file if the user explicitly asks for testing or gives permission. In that case add:

```bash
--allow-initial-coordinates
```

---

## User-language mapping

Interpret user wording as follows.

| User wording | Expected meaning | Script request |
|---|---|---|
| `freq`, `frequency`, `vibrational frequency` | Frequency job | `--request "freq"` |
| `opt freq`, `opt+freq`, `optimization and frequency` | Combined optimization plus frequency | `--request "opt freq"` |
| `optimization then frequency`, `frequency after optimization` | Use optimized geometry/checkpoint if available | `--request "optimization then frequency"` |
| `Raman`, `Raman frequency` | Frequency with Raman intensities | add `--raman` or request contains Raman |
| `no Raman` | Frequency without Raman | add `--no-raman` |
| `VCD` | Vibrational circular dichroism | add `--vcd` |
| `ROA` | Raman optical activity | add `--roa` |
| `anharmonic` | Anharmonic frequency | add `--anharmonic` |
| `hindered rotor` | Hindered rotor correction | add `--hindered` |
| `wavefunction stability` | Add Gaussian wavefunction stability check | add `--stable-check` |

Do not automatically add `--stable-check` when the user only says “stable structure.”
For “stable structure,” the usual meaning is geometry stability: no imaginary frequencies after a frequency job. That requires running Gaussian and parsing the frequency output later.

---

## Check a prepared input from Step 2

Use this when the user has already generated a Gaussian input with `2_prepare_gaussian_input_v10.py`.

```bash
python 2-1_freq_workflow_v7.py \
  --input-com molecule.com \
  --request "opt freq"
```

This prints a report with:

- detected job type: `freq`, `optfreq`, `freq_from_checkpoint`, `opt`, or `other`
- route section
- `%Chk`
- `%OldChk`
- number of coordinate lines
- number of post-molecule blocks
- warnings and suggestions

If the route does not contain `Freq`, the script reports `REVIEW_REQUIRED`.

---

## Build the best frequency input from a prepared input

Use this when the user gives the prepared input and wants the agent to create the correct frequency input automatically:

```bash
python 2-1_freq_workflow_v7.py \
  --input-com molecule_opt.com \
  --request "freq" \
  --write
```

The script will search for related output files such as:

```text
molecule_opt.log
molecule_opt.out
molecule.log
molecule.out
```

If a related optimization output exists and the checkpoint exists, it writes a checkpoint-based frequency input.
If the checkpoint does not exist, it reads the final coordinates from the output and writes them explicitly.

---

## Build from a Gaussian optimization output/log

Use this when the user has a completed optimization `.log/.out` file.

```bash
python 2-1_freq_workflow_v7.py \
  --optimized-output molecule_opt.log \
  --write
```

Optional template input:

```bash
python 2-1_freq_workflow_v7.py \
  --optimized-output molecule_opt.log \
  --template-input molecule_opt.com \
  --write
```

A template is especially important when the original input used:

- `Gen`
- `GenECP`
- custom basis blocks
- custom ECP blocks
- `SCRF=(...,Read)` with `Eps=...`
- extra route keywords that should be preserved

If no template is provided, the script tries to read the route and Link0 lines directly from the Gaussian output.

---

## How final coordinates are chosen from `.log/.out`

When reading an optimized Gaussian output, the script does this:

1. Read all `Standard orientation:` coordinate tables.
2. Use the **last** `Standard orientation` block as the final geometry.
3. If no `Standard orientation` block exists, use the **last** `Input orientation` block.
4. Convert Gaussian atomic numbers to element symbols.
5. Write Cartesian coordinates in Gaussian input format.

The script also checks whether the output contains:

```text
Optimization completed
Normal termination of Gaussian
```

If either is missing, the script warns the user.

Note: `Standard orientation` may be rotated/translated relative to the original input frame, but the internal molecular geometry is the same. For a normal frequency calculation this is acceptable.

---

## Build from old checkpoint

Use this when the optimized checkpoint is available:

```bash
python 2-1_freq_workflow_v7.py \
  --oldchk molecule_opt.chk \
  --template-input molecule_opt.com \
  --write
```

This writes a checkpoint-based frequency input using:

```text
%OldChk=molecule_opt.chk
%chk=molecule_freq.chk
#P method/basis Freq Geom=Check Guess=Read
```

The script does **not** read the binary `.chk` file itself.
It only writes `%OldChk=...` into the new Gaussian input. Gaussian reads the checkpoint when the job runs.

If the checkpoint file is not in the same directory where Gaussian will run, use the correct path:

```bash
python 2-1_freq_workflow_v7.py \
  --oldchk /path/to/molecule_opt.chk \
  --template-input molecule_opt.com \
  --write
```

---

## Checkpoint geometry modes

Default mode:

```bash
--geom-mode check
```

This writes:

```text
Geom=Check Guess=Read
```

and includes title and charge/multiplicity in the input, but no coordinates:

```text
%OldChk=molecule_opt.chk
%chk=molecule_freq.chk
%mem=24GB
%nprocshared=64
#P method/basis Freq Geom=Check Guess=Read

molecule frequency

0 1

```

Alternative mode:

```bash
--geom-mode allcheck
```

This writes:

```text
Geom=AllCheck Guess=Read
```

and does **not** write title, charge, multiplicity, or coordinates, because Gaussian reads all of them from the checkpoint.

Use `Geom=Check` by default because it is clearer and makes charge/multiplicity explicit.

---

## Basis handling in checkpoint mode

If the template input uses `Gen` or `GenECP`, the checkpoint frequency route should use `ChkBasis`.

Example:

Original optimization route:

```text
#P M062X/GenECP Opt SCRF=(PCM,Read)
```

Checkpoint frequency route should become:

```text
#P M062X/ChkBasis Freq Geom=Check Guess=Read SCRF=(PCM,Read)
```

`ChkBasis` means Gaussian reads the basis set from the checkpoint. This avoids repeating long `Gen`/`GenECP` basis and ECP blocks.

Only use `ChkBasis` if the checkpoint was created from the correct original job and contains the correct basis information.

---

## SCRF Read / dielectric handling

If the template contains:

```text
SCRF=(PCM,Read)
```

or

```text
SCRF=(IEFPCM,Read)
```

and the post-molecule section contains lines such as:

```text
Eps=3.0
```

then the script should copy the SCRF Read block into the generated frequency input.

For coordinate-based frequency inputs, the order must be:

```text
coordinates
blank line
basis block if Gen/GenECP
blank line
ECP block if present
blank line
SCRF Read block, e.g. Eps=3.0
blank line
```

For checkpoint-based frequency inputs with `ChkBasis`, the route reads the basis from the checkpoint. SCRF Read lines such as `Eps=...` still need to be present after charge/multiplicity unless Gaussian can read all required solvent settings from the checkpoint.

---

## Frequency options

The script supports these common frequency variants:

```bash
--raman
--no-raman
--vcd
--roa
--anharmonic
--hindered
--projected
--readfc
--read-isotopes
--hpmodes
--freq-option <extra Gaussian Freq option>
```

Examples:

Raman:

```bash
python 2-1_freq_workflow_v7.py \
  --input-com molecule_opt.com \
  --request "Raman frequency" \
  --raman \
  --write
```

VCD:

```bash
python 2-1_freq_workflow_v7.py \
  --optimized-output molecule_opt.log \
  --vcd \
  --write
```

Raman + VCD:

```bash
python 2-1_freq_workflow_v7.py \
  --optimized-output molecule_opt.log \
  --raman \
  --vcd \
  --write
```

This generates:

```text
Freq=(Raman,VCD)
```

Do not combine contradictory options such as `--raman` and `--no-raman`.

---

## Wavefunction stability

If the user explicitly asks to check HF/DFT wavefunction stability, add:

```bash
--stable-check
```

This adds:

```text
Stable=Opt
```

to the route.

Do not confuse this with geometry stability. Geometry stability means no imaginary frequencies and can only be decided after running the frequency job and parsing the output.

---

## Route prefix

Generated Gaussian inputs should use:

```text
#P
```

not plain `#`.

`#P` does not change the calculation. It requests more detailed Gaussian output, which is useful for later parsing/debugging.

Example:

```text
#P B3LYP/6-31G(d,p) Freq
```

---

## Final blank line rule

Every generated Gaussian input must end with a real empty final line.

In the actual file, this means the file must end with two newline characters:

```text
\n\n
```

not only one newline.

Gaussian may fail or wait for more input if the final blank line is missing.

The script uses `ensure_gaussian_final_blank()` to enforce this. Do not remove this behavior.

---

## Common safe commands

### 1. Double-check a prepared Opt Freq input

```bash
python 2-1_freq_workflow_v7.py \
  --input-com molecule_optfreq.com \
  --request "opt freq"
```

### 2. Build frequency input from prepared file if related output/checkpoint exists

```bash
python 2-1_freq_workflow_v7.py \
  --input-com molecule_opt.com \
  --request "freq" \
  --write
```

### 3. Build frequency input from final geometry in Gaussian log

```bash
python 2-1_freq_workflow_v7.py \
  --optimized-output molecule_opt.log \
  --template-input molecule_opt.com \
  --write
```

### 4. Build frequency input from checkpoint

```bash
python 2-1_freq_workflow_v7.py \
  --oldchk molecule_opt.chk \
  --template-input molecule_opt.com \
  --write
```

### 5. Force checkpoint name from prepared input even if local file is missing

Use only when the checkpoint will exist in the run directory on the machine where Gaussian runs:

```bash
python 2-1_freq_workflow_v7.py \
  --input-com molecule_opt.com \
  --request "freq" \
  --force-oldchk-from-input \
  --write
```

### 6. Disable automatic related-output search

```bash
python 2-1_freq_workflow_v7.py \
  --input-com molecule_opt.com \
  --request "freq" \
  --no-related-output
```

---

## What the agent should not do

Do not use starting coordinates from a newly prepared `.com` as if they are optimized coordinates unless the user explicitly requests this for testing.

Do not claim that the frequency calculation has no imaginary frequencies before Gaussian has actually been run and the frequency output has been parsed.

Do not use `Geom=AllCheck` by default. Use `Geom=Check` by default because it makes title and charge/multiplicity explicit.

Do not remove the final blank line from generated Gaussian input files.

Do not silently drop `SCRF=(...,Read)` data blocks such as `Eps=...`.

Do not repeat long `Gen/GenECP` basis blocks in checkpoint mode if `ChkBasis` is appropriate and the checkpoint is reliable.

---

## Recommended decision logic for the final agent

When the user asks for a frequency-related calculation:

1. Use `2_prepare_gaussian_input_v10.py` to prepare the initial Gaussian input if no input exists yet.
2. Use this script to double-check the prepared input:

```bash
python 2-1_freq_workflow_v7.py --input-com input.com --request "<user request>"
```

3. If the user wants frequency after an already completed optimization, look for a related `.log/.out` or `.chk`.
4. If a valid checkpoint exists, generate checkpoint-based frequency input using `%OldChk`, `Geom=Check`, and `Guess=Read`.
5. If no checkpoint exists but the optimization output exists, read the last `Standard orientation` geometry and write explicit coordinates.
6. If neither optimized output nor checkpoint exists, tell the user that the optimization must be run first, or generate an `Opt Freq` input if that matches the user request.
7. After Gaussian runs, use later output-parsing/fixing scripts to check imaginary frequencies and, if needed, displace along the imaginary mode.

