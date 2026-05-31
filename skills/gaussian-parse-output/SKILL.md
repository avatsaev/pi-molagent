---
name: gaussian-parse-output
description: Generic Gaussian .log / .out parser (Step 4-0). Answers questions about calculation status, energies, optimised geometry, frequencies, thermochemistry, HOMO/LUMO and frontier orbitals, and atomic charges. For richer analysis use the specialised skills (`gaussian-ir-raman`, `gaussian-tddft-analysis`, `gaussian-deltae-analysis`, `gaussian-scan-analysis`).
---

# Step 4-0 Skill: Gaussian Output Parsing and Summary

This skill describes how the Gaussian agent should use `4-0_parse_gaussian_output_v3.py` to read Gaussian `.log` / `.out` files and answer user questions about calculation status, energies, optimized geometry, frequencies, thermochemistry, frontier orbitals, and charges.

## Accepted production file for this stage

Use the current accepted Gaussian-output parser:

```bash
python 4-0_parse_gaussian_output_v3.py
```

This script is an output parser only. It does **not** submit Gaussian jobs, restart failed jobs, or modify structures. It reads a completed or partially completed Gaussian output file and extracts the available information.

## Main purpose

The parser converts a Gaussian output file into:

1. a human-readable summary file,
2. optional JSON data,
3. optional final-geometry file,
4. optional SCF/optimization-energy trace,
5. optional charge-analysis file.

The summary should allow the agent to answer questions such as:

```text
Did the calculation finish normally?
What is the final electronic energy?
Was the optimization completed?
Is there any imaginary frequency?
What is the free energy G?
What does Thermal correction to Free Energy mean?
What is E(Thermal)?
What are the HOMO and LUMO energies?
Can you give HOMO-1 to LUMO+1 gaps?
Can you extract Mulliken/Hirshfeld/CM5 charges?
Can you save the optimized geometry as a Gaussian input file?
```

## Default command

Basic parsing:

```bash
python 4-0_parse_gaussian_output_v3.py test1_opt_02.log
```

By default, the parser writes a summary file named from the input file stem:

```text
test1_opt_02.log -> test1_opt_02_summary.txt
```

The parser also prints the text summary to the terminal unless `--quiet` or JSON-only behavior is requested.

## Important output file naming policy

Use the Gaussian output file stem for all saved files.

For:

```text
test1_opt_02.log
```

write default output files as:

```text
test1_opt_02_summary.txt
test1_opt_02_final_geometry.com
test1_opt_02_optimizationEnergy.txt
test1_opt_02_Charges.txt
test1_opt_02_parsed.json, if requested
```

Do not use generic names such as `summary.txt`, `geometry.com`, or `charges.txt` unless the user explicitly requests them.

## Summary file policy

The summary file must include a `Saved Files` section. Every file written by the parser must be listed there.

Example:

```text
Saved Files
------------------------------------------------------------------------
- summary: test1_opt_02_summary.txt
- final geometry: test1_opt_02_final_geometry.com
- SCF/optimization energies: test1_opt_02_optimizationEnergy.txt
- charges: test1_opt_02_Charges.txt
- json: test1_opt_02_parsed.json
```

If a file was not requested or not written, do not list it as saved.

## Final geometry extraction

When `--write-geometry` is requested, the default geometry output format is Gaussian `.com`:

```bash
python 4-0_parse_gaussian_output_v3.py test1_opt_02.log --write-geometry
```

Default output:

```text
test1_opt_02_final_geometry.com
```

The `.com` file should include:

```text
%chk=...
%mem=...
%nprocshared=...
# route section from the Gaussian output

Title

charge multiplicity
final coordinates

```

The route and Link0 lines should be taken from the original Gaussian output when available. The point is to create a reusable Gaussian input file that starts from the final geometry.

The final coordinate source should be:

1. last `Standard orientation` block, if available;
2. otherwise last `Input orientation` block.

The summary should report which source was used.

The generated `.com` / `.gjf` file must end with a real final empty line. In file text, this means the file ends with `\n\n` after the last coordinate or final block.

If the user wants another format:

```bash
python 4-0_parse_gaussian_output_v3.py test1_opt_02.log --write-geometry --geometry-format xyz
```

Default output:

```text
test1_opt_02_final_geometry.xyz
```

For other formats not directly supported by this script, the future agent may use Step 1 / conversion tools later, but should not pretend this parser writes unsupported formats.

## Termination and job-status extraction

Extract and report:

```text
Normal termination of Gaussian
Error termination
Incomplete/still-running output
```

Use status labels such as:

```text
NORMAL_TERMINATION
ERROR_TERMINATION
INCOMPLETE_OR_STILL_RUNNING
```

For optimization jobs, also extract:

```text
Optimization completed
Stationary point found
Final convergence table
Maximum Force
RMS Force
Maximum Displacement
RMS Displacement
RMS gradient norm, if available
```

If optimization did not complete, say this clearly. Do not call the final geometry an optimized geometry unless Gaussian reports optimization completion.

## Route, method, basis, and SCRF extraction

Extract from the output:

```text
route section
job type
method/functional
basis set
SCRF/solvent model if present
%chk
%mem
%nprocshared
```

Approximate job types:

```text
SP
Opt
Freq
Opt Freq
TDDFT
NMR
IRC
TS
Scan
Custom/Unknown
```

When a user asks what calculation was run, answer from this extracted route/job-type information.

## Electronic energy extraction

Extract all SCF energies from lines like:

```text
SCF Done:  E(RB3LYP) =  -463.318605864     A.U.
```

The final electronic energy should be the value from the **last** SCF Done line, preserving the full printed precision.

Example:

```text
E(electronic): -463.318605864 Hartree
```

Do not round the main reported energy unnecessarily. It is okay to show a shorter rounded value in conversational text only if the full value is also available.

The parser should not write all SCF energies by default. If requested:

```bash
python 4-0_parse_gaussian_output_v3.py test1_opt_02.log --write-scf-energies
```

save:

```text
test1_opt_02_optimizationEnergy.txt
```

This file should contain SCF energies in output order and can be used to inspect the optimization/SCF energy trace.

## Frontier orbital extraction

Extract occupied and virtual eigenvalues from Gaussian orbital sections such as:

```text
Alpha  occ. eigenvalues -- ...
Alpha virt. eigenvalues -- ...
Beta  occ. eigenvalues -- ...
Beta virt. eigenvalues -- ...
```

Important rule:

```text
Use the last complete orbital-eigenvalue block associated with the final SCF, not all orbital lines combined across the whole file.
```

Gaussian optimization/frequency outputs may contain multiple SCF cycles and therefore multiple sets of occupied/virtual orbital eigenvalues. The parser must select the last complete set containing occupied and virtual values.

For a closed-shell/restricted calculation, the alpha channel is sufficient. For unrestricted calculations, report alpha and beta channels separately when present.

Default frontier orbital report:

```text
HOMO
LUMO
HOMO-LUMO gap
```

Report energies in both Hartree and eV.

Use the conversion:

```text
1 Hartree = 27.211386245988 eV
```

Example:

```text
HOMO: -0.21768 Hartree  -5.923375 eV
LUMO: -0.03380 Hartree  -0.919743 eV
Gap :  0.18388 Hartree   5.003632 eV
```

If the user asks for HOMO-n or LUMO+m values, use:

```bash
--orbital-window N
```

or explicit offsets:

```bash
--homo-offsets 0,1,2
--lumo-offsets 0,1,2
```

The parser should then report all requested orbital energies and all selected gaps, for example:

```text
HOMO -> LUMO
HOMO -> LUMO+1
HOMO-1 -> LUMO
HOMO-1 -> LUMO+1
```

If an offset is unavailable, report that it was not found rather than guessing.

## Frequency extraction

Extract all harmonic frequencies from lines like:

```text
Frequencies --  -85.9505   22.3456   45.1234
```

Report:

```text
number of frequencies
number of imaginary frequencies
imaginary frequencies list
most negative frequency
lowest positive frequency
frequency scale factor used in summary/JSON
```

By default:

```text
frequency scale factor = 1.0
```

If user provides a scale factor:

```bash
--frequency-scale 0.98
```

the summary/JSON may include scaled values, but it should still be clear that the values came from harmonic Gaussian frequencies and were scaled for reporting.

Practical imaginary-frequency interpretation:

```text
0 to -20 cm^-1      small imaginary / soft-mode warning
< -20 cm^-1         significant imaginary frequency
```

Do not automatically fix imaginary frequencies in this parser. Use `2-2_fix_imaginary_frequency_v4.py` for displaced `Opt Freq` input generation.

## Thermochemistry extraction

For Gaussian frequency jobs, extract the printed thermochemistry values directly, including:

```text
Temperature
Pressure
Zero-point correction
Thermal correction to Energy
Thermal correction to Enthalpy
Thermal correction to Gibbs Free Energy
Sum of electronic and zero-point Energies
Sum of electronic and thermal Energies
Sum of electronic and thermal Enthalpies
Sum of electronic and thermal Free Energies
```

Also extract the thermochemistry table values when available:

```text
E(Thermal)
CV
S
Total
Electronic
Translational
Rotational
Vibrational
```

Gaussian commonly reports `E(Thermal)` in kcal/mol, `CV` in cal/mol-K, and `S` in cal/mol-K in the thermochemistry table. The parser should preserve units in the summary.

## How the agent should explain thermochemistry terms

When a user asks:

```text
What is Thermal correction to Free Energy?
```

explain:

```text
Thermal correction to Gibbs Free Energy is the correction that Gaussian adds to the electronic energy to estimate the Gibbs free energy at the reported temperature and pressure. It includes zero-point, thermal, enthalpic, and entropic contributions according to Gaussian's rigid-rotor/harmonic-oscillator thermochemistry model.
```

When a user asks:

```text
What is the free energy G for this system?
```

answer using:

```text
G = E(electronic) + Thermal correction to Gibbs Free Energy
```

or directly from Gaussian if printed:

```text
Sum of electronic and thermal Free Energies
```

Example:

```text
E(electronic) = -463.318605864 Hartree
Thermal correction to Gibbs Free Energy = 0.148379 Hartree
G = -463.170226864 Hartree
```

If Gaussian prints a more precise `Sum of electronic and thermal Free Energies`, prefer that printed value over recalculating from rounded values.

When a user asks:

```text
What does E(Thermal) mean?
```

explain:

```text
E(Thermal) is the thermal energy contribution printed in Gaussian's thermochemistry table, usually in kcal/mol. It is not the total electronic energy. The Total E(Thermal) corresponds to the thermal correction to Energy expressed in kcal/mol, while the table can also decompose it into electronic, translational, rotational, and vibrational parts.
```

For example, if:

```text
Thermal correction to Energy = 0.189670 Hartree
```

then:

```text
0.189670 Hartree × 627.5095 kcal/mol/Hartree ≈ 119.0 kcal/mol
```

which explains why `E(Thermal)` may appear around `119.0` in the Gaussian thermochemistry table.

Important scientific caution:

```text
Gaussian's default thermochemistry is harmonic/rigid-rotor based. Low-frequency modes can strongly affect entropy and Gibbs free energy. This parser extracts raw Gaussian values only; it does not apply Shermo/QRRHO-style corrections.
```

If a user asks for Shermo-like/QRRHO corrections, say that this belongs to a later thermochemistry-analysis module, not this raw parser.

## Dipole and polarizability extraction

Extract if present:

```text
Dipole moment X, Y, Z, Total, in Debye
Polarizability, if printed
```

If not present, report as not found. Do not invent polarizability values.

## Charge analysis extraction

The parser should support charge extraction when requested.

Command:

```bash
python 4-0_parse_gaussian_output_v3.py test1_opt_02.log --write-charges
```

Default output:

```text
test1_opt_02_Charges.txt
```

The charges file should include requested/available charge sections in this order:

```text
Hirshfeld
CM5
Mulliken
```

If Hirshfeld or CM5 charges are not present, say not found. If Mulliken charges are present, extract them.

The agent should be able to answer:

```text
Give me the Mulliken charges.
Give me the Hirshfeld charges.
Give me the CM5 charges.
Save the charges in a file.
```

If the requested charge type was not printed in the Gaussian output, explain that the previous Gaussian job did not request/print that charge analysis. For Hirshfeld/CM5, the single-point workflow can generate a new input with:

```text
Pop=Hirshfeld
```

## JSON output

To save full parsed data:

```bash
python 4-0_parse_gaussian_output_v3.py test1_opt_02.log --json-output test1_opt_02_parsed.json
```

The JSON should include structured fields for downstream scripts. It may contain more detail than the human summary.

Use JSON for later automation, not as the main user-facing output unless the user requests machine-readable output.

## Error and warning detection

The parser should detect common Gaussian problems when present, including:

```text
Error termination
SCF convergence failure
Optimization stopped / maximum cycles exceeded
Convergence failure
Erroneous write
FileIO error
No such file
Basis set error
Charge/multiplicity inconsistency
```

First version should report these issues only. Do not automatically repair them in `4-0_parse_gaussian_output_v3.py`.

Later recovery scripts can use this parser output.

## What this script must not do

Do not submit Gaussian jobs.

Do not restart Gaussian jobs.

Do not automatically fix imaginary frequencies.

Do not automatically change coordinates or route keywords except when writing the extracted final geometry `.com` file.

Do not perform Shermo/QRRHO corrections.

Do not claim a thermochemistry value is rigorous for floppy systems or very low-frequency modes without additional correction.

## Backend examples

Basic summary:

```bash
python 4-0_parse_gaussian_output_v3.py test1_opt_02.log
```

Write summary, final geometry, SCF energies, charges, and JSON:

```bash
python 4-0_parse_gaussian_output_v3.py test1_opt_02.log \
  --write-geometry \
  --write-scf-energies \
  --write-charges \
  --json-output test1_opt_02_parsed.json
```

Write final geometry as XYZ:

```bash
python 4-0_parse_gaussian_output_v3.py test1_opt_02.log \
  --write-geometry \
  --geometry-format xyz
```

Report HOMO through HOMO-2 and LUMO through LUMO+2:

```bash
python 4-0_parse_gaussian_output_v3.py test1_opt_02.log \
  --orbital-window 2
```

Report specific orbital offsets:

```bash
python 4-0_parse_gaussian_output_v3.py test1_opt_02.log \
  --homo-offsets 0,1,3 \
  --lumo-offsets 0,2
```

Use a frequency scale factor for reporting:

```bash
python 4-0_parse_gaussian_output_v3.py test1_opt_02.log \
  --frequency-scale 0.98
```

## Relationship to other finalized scripts

Use this parser after Gaussian calculations generated by:

```text
2_prepare_gaussian_input_v13.py
2-0_single_point_workflow_v2.py
2-1_freq_workflow_v7.py
2-2_fix_imaginary_frequency_v4.py
```

This parser becomes the foundation for later scripts such as:

```text
4-1_thermochemistry_analysis.py
4-2_extract_charges.py
4-3_recover_failed_optimization.py
3_submit_gaussian_job.py
```

