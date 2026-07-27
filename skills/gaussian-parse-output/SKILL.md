---
name: gaussian-parse-output
description: Read a finished or crashed Gaussian .log/.out and report termination status, route/job type, SCF electronic energy, optimization convergence, final geometry, harmonic frequencies and imaginary modes, thermochemistry (ZPE, H, G, E(Thermal), Cv, S), HOMO/LUMO and HOMO-n/LUMO+m gaps, dipole, polarizability, and Mulliken/Hirshfeld/CM5 charges. Optionally writes a summary txt, a JSON dump, the final geometry as .com or .xyz, the SCF energy trace, and a charges file. Use when the user says "did the calculation finish", "parse this log", "what is the final energy", "is the optimization converged", "any imaginary frequency", "what is the free energy G", "give me the HOMO-LUMO gap", "extract the Mulliken/Hirshfeld/CM5 charges", or "save the optimized geometry as an input file".
---

# gaussian-parse-output

Parses one Gaussian `.log`/`.out` into a text summary (plus optional JSON, geometry,
SCF-energy trace, and charges files) and answers status/energy/frequency/thermochemistry/
orbital/charge questions from the parsed values only. The source log is never modified.

## When to use

- User asks whether a Gaussian job finished, failed, or is still running.
- User asks for the final electronic energy, the SCF/optimization energy trace, or the
  optimization convergence table.
- User asks for imaginary frequencies, thermochemistry (ZPE, H, G, E(Thermal), Cv, S),
  HOMO/LUMO or HOMO-n/LUMO+m gaps, dipole, polarizability, or atomic charges.
- User asks to save the last geometry as a Gaussian `.com`/`.gjf` or `.xyz`.
- Do NOT use to displace along an imaginary mode or write a corrected `Opt Freq` input →
  use `gaussian-fix-imag`.
- Do NOT use to build a new Gaussian input from a structure → use `gaussian-input-builder`,
  `gaussian-sp`, `gaussian-freq`, `gaussian-scan`, or `gaussian-tddft`.
- Do NOT use to plot or broaden an IR/Raman spectrum → use `gaussian-ir-raman`.
- Do NOT use for excited-state/oscillator-strength analysis → use `gaussian-tddft-analysis`.
- Do NOT use for reaction/conformer energy differences across several logs → use
  `gaussian-deltae-analysis`.
- Do NOT use for relaxed/rigid scan profiles → use `gaussian-scan-analysis`.
- Do NOT use to validate a structure before any Gaussian input exists → use
  `gaussian-structure-check`.

## Dependencies

None — pure local analysis; reads no config. `scripts/parse_output.py` is Python 3
standard library only (`argparse`, `json`, `math`, `re`, `sys`, `pathlib`). It runs no
Gaussian binary, loads no module, and submits no job.

## Inputs / outputs

Input:

| item | required | notes |
|---|---|---|
| `<job>.log` or `<job>.out` | yes | Gaussian text output. May be complete, error-terminated, or truncated/still-running. |

Outputs. Default files are written **next to the input log** (same directory as `<job>.log`),
named from the log stem. An explicit `--*-output` path is resolved against the current
working directory instead.

| artifact | default name | written when |
|---|---|---|
| text summary | `<stem>_summary.txt` | always, unless `--no-summary-file` |
| JSON dump | (no default) | `--json-output <file>` |
| final geometry | `<stem>_final_geometry.com` | `--write-geometry` |
| final geometry (xyz) | `<stem>_final_geometry.xyz` | `--write-geometry --geometry-format xyz` |
| SCF energy trace | `<stem>_optimizationEnergy.txt` | `--write-scf-energies` |
| charges | `<stem>_Charges.txt` | `--write-charges` |

Never rename these to generic names (`summary.txt`, `geometry.com`, `charges.txt`) unless
the user explicitly asks for that exact name.

## Procedure

### 1. Set up

```bash
cd <directory that holds the Gaussian log>
PARSE="$MOLAGENT_PKG_ROOT/skills/gaussian-parse-output/scripts/parse_output.py"
LOG=<job>.log
ls -l "$PARSE" "$LOG"
```

CHECK: both paths listed and `$LOG` size > 0.
ON FAIL: if `$PARSE` is missing, ask the user for the molagent skills root and set
`MOLAGENT_PKG_ROOT`. If `$LOG` is missing or 0 bytes, ask the user for the Gaussian output
path. Do not continue.

### 2. Baseline parse (never skip this)

```bash
python3 "$PARSE" "$LOG"
```

CHECK: stdout contains `Wrote summary: <stem>_summary.txt` and the header line
`Gaussian Output Summary`.
ON FAIL: match the `SystemExit:` message in **Failure modes**. Do not read the log by hand
and do not quote numbers that the script did not print.

### 3. Branch on the `Termination` row

| `Termination` value | meaning | action |
|---|---|---|
| `normal_termination` | last termination line in the file is a normal one | go to step 4 |
| `error_termination` | an `Error termination` appears after the last normal termination | report every line of the `Warnings / Flags` block verbatim, then go to step 4 and label all values as coming from a failed job |
| `incomplete_or_still_running` | no termination line at all | tell the user the job is running or the file is truncated; all values below are partial and may change; go to step 4 |

Never repair, resubmit, or restart the job from this skill.

### 4. Report the core block

Read these rows straight from the summary and report them without recomputing:
`Calculation Type`, `Route`, `Calculation Method`, `Basis Set`, `Formula`, `Charge`, `Spin`,
`Solvation`, `E(electronic)`, `Point Group`, `Final Geometry`.

`Calculation Type` is one of `optfreq`, `tddft`, `nmr`, `irc`, `scan`, `ts_opt`, `freq`,
`opt`, `sp`, `unknown`.

Rules:
- Quote `E(electronic)` with the full printed precision. A rounded value may appear in
  conversational text only if the full value is given in the same message.
- If `E(electronic)` is `N/A`, say the log contains no `SCF Done:` line. Do not substitute
  any other energy.

CHECK: `Final Geometry` reads `<N> atoms from last_standard_orientation` or
`<N> atoms from last_input_orientation`.
ON FAIL (`N/A`): the log has no orientation table; do not request `--write-geometry` in
step 7 — it will exit.

### 5. Optimization gate

Applies when `Calculation Type` is `opt`, `optfreq`, `ts_opt`, `irc`, or `scan`.

| `Optimization Completed` | action |
|---|---|
| `yes` | the last geometry may be called the optimized geometry |
| `no` | state explicitly that the optimization did NOT complete. Call the coordinates "the last geometry", never "the optimized geometry", in every later sentence and in every file description. |

Report `RMS Gradient Norm` when present. Its per-row values, thresholds, and YES/NO flags
live in the JSON field `optimization.final_convergence` (step 8).

### 6. Frequency and imaginary-mode gate

Applies when `Total frequencies` > 0 in the `Frequency Summary` block.

Let `N` = `Imaginary frequencies`, `F` = `Most Negative Freq` (cm^-1).

| condition | action |
|---|---|
| `N == 0` | report "no imaginary frequencies"; thermochemistry in step 7 is usable |
| `N >= 1` and `F > -20` | report a small imaginary / soft-mode warning with the value of `F` |
| `N >= 1` and `F <= -20` | report a significant imaginary frequency with the value of `F` |

In both `N >= 1` cases, state that thermochemistry from this log is not that of a true
minimum, and offer the `gaussian-fix-imag` skill. This skill never displaces geometries and
never writes a corrected input.

### 7. Request only the extra artifacts the user asked for

Run one combined command with the flags matching the request, then report each file the
script printed:

```bash
python3 "$PARSE" "$LOG" \
  --write-geometry \
  --write-scf-energies \
  --write-charges \
  --json-output "<stem>_parsed.json"
```

Flag selection:

| user asks for | add |
|---|---|
| optimized/last geometry as a Gaussian input | `--write-geometry` (format `com`, the default) |
| geometry as XYZ | `--write-geometry --geometry-format xyz` |
| SCF / optimization energy trace, energy vs. step | `--write-scf-energies` |
| Mulliken, Hirshfeld, or CM5 charges saved to a file | `--write-charges` |
| machine-readable data for another script | `--json-output <stem>_parsed.json` |
| HOMO-n / LUMO+m values or gaps | `--orbital-window <N>` (HOMO..HOMO-N and LUMO..LUMO+N) or `--homo-offsets 0,1,2` / `--lumo-offsets 0,1,2` |
| scaled harmonic frequencies | `--frequency-scale <s>` |

CHECK: stdout prints one `Wrote ...` line per requested file, and the summary's
`Saved Files` block lists exactly those paths.
ON FAIL: a `SystemExit:` line means that artifact was not produced even though it is listed
in `Saved Files` — files are written in the order summary, JSON, geometry, SCF energies,
charges, and the list is built before writing. Verify with `ls -l` and re-run without the
failing flag. Match the message in **Failure modes**.

Report every written path to the user by name.

### 8. Answer orbital questions

Default output is `HOMO`, `LUMO`, `HOMO-LUMO Gap`, each in Hartree and eV, using
`1 Hartree = 27.211386245988 eV`. Values come from the LAST complete occupied+virtual
eigenvalue block in the file, not from all eigenvalue lines combined.

- Closed-shell/restricted log: the alpha channel alone is the answer.
- Unrestricted log: the `Frontier Orbital Details` block lists `alpha` and `beta`
  separately; report both channels. The top-level `HOMO`/`LUMO` rows are the highest
  occupied over all spins and the lowest virtual over all spins.
- The `Frontier Orbital Details` block only appears when more than one HOMO or more than
  one LUMO was requested, i.e. `--orbital-window >= 1` or an offsets list with >= 2 entries.
- If a requested offset is absent from the block, say it was not found. Never extrapolate an
  orbital energy.

CHECK: `HOMO` and `LUMO` rows are not `N/A`.
ON FAIL: the log printed no eigenvalue block. Tell the user the job must be rerun with a
`#P` route (or `Pop=Full`) to print orbital eigenvalues. Do not estimate the gap.

### 9. Answer thermochemistry questions

Use only values in the `Thermochemistry` block; all Hartree unless the row says otherwise.
`E(Thermal)` is kcal/mol, `Heat Capacity Cv` and `Entropy S` are cal/mol-K.

- Gibbs free energy `G`: report `EE + Thermal Free Energy` (Gaussian's
  `Sum of electronic and thermal Free Energies`) when it is not `N/A`. Only if it is `N/A`
  compute `G = E(electronic) + Thermal correction to Free Energy` and say it was computed.
- Enthalpy `H`: `EE + Thermal Enthalpy`. ZPE-corrected energy: `EE + ZPE`.
- Always report the `Temperature` and `Pressure` rows alongside any G/H/S value.
- Always attach this caution to any G or S value: Gaussian's thermochemistry is
  harmonic / rigid-rotor; low-frequency modes strongly affect S and G, and this skill
  extracts raw Gaussian values without QRRHO/Shermo-style corrections.
- If the user asks for a QRRHO/Shermo correction: state that this skill does not apply it.
  Do not implement one.

CHECK: the `Thermochemistry` block exists.
ON FAIL: the log has no frequency job. Report that no thermochemistry was printed and hand
off to `gaussian-freq` if the user needs it.

### 10. Answer charge questions

`<stem>_Charges.txt` always contains the three sections in this fixed order:
`[Hirshfeld charges]`, `[CM5 charges]`, `[Mulliken charges]`. A section not present in the
log prints `# Not found in this Gaussian output.`

```bash
grep -c "^ *[0-9]" "<stem>_Charges.txt"
grep -n "Not found" "<stem>_Charges.txt"
```

CHECK: the number of numeric rows in each present section equals the atom count `N` from
step 4.
ON FAIL (rows > `N`): the log contains more than one Hirshfeld block and the rows of all of
them were concatenated. Use only the last `N` rows of that section, and cross-check against
`charges.hirshfeld_cm5_raw_block` in the JSON before reporting any number.

Hirshfeld/CM5 column caveat, always verify before quoting CM5: the Hirshfeld value is taken
as the FIRST numeric column of each row and the CM5 value as the LAST. If a row has a single
numeric column, both sections print the same number and the CM5 values are not real CM5
charges. Compare the two sections; if they are identical, report only Hirshfeld.

If the requested charge type prints `Not found`, tell the user the previous Gaussian job did
not request that population analysis, and that a new single-point job with `Pop=Hirshfeld`
(via `gaussian-sp`) is required to obtain Hirshfeld/CM5 charges.

### 11. Verify a written geometry file (only if step 7 wrote one)

```bash
GEO=<name printed in step 7>
head -5 "$GEO"; tail -c 2 "$GEO" | od -An -c
```

CHECK, for a `.com`: line 1 is `%chk=<GEO stem>.chk`, a `#` route line is present, and `od`
prints `\n  \n` (a real final blank line; Gaussian may refuse to start without it).
ON FAIL: delete the file and re-run step 7. Never patch the file by hand.

Warn the user of two facts about the generated `.com`: the route is copied verbatim from the
source log (an `Opt Freq` log yields an `Opt Freq` input, not a single point), and the
`%chk` is renamed to the new file's stem so the original checkpoint is not overwritten. To
change the route or the job type, hand off to `gaussian-input-builder` or `gaussian-sp`.

### 12. Hand back

Report, in one message: termination status, calculation type, `E(electronic)` at full
precision, optimization status (step 5 wording), imaginary-frequency verdict (step 6), any
requested orbital/thermo/charge values with their units, every path from `Saved Files`, and
every entry of the `Warnings / Flags` block.

## Defaults

| quantity | default | override flag |
|---|---|---|
| input file | positional argument | `--input` / `--log` / `--out` (aliases of one option) |
| text summary file | written to `<log dir>/<stem>_summary.txt` | `--summary-output <file>`; suppress with `--no-summary-file` |
| summary printed to stdout | on | `--quiet` |
| JSON | not written | `--json-output <file>` to write; `--json` to print JSON to stdout instead of the text summary (prints even with `--quiet`) |
| geometry file | not written | `--write-geometry`; name via `--geometry-output <file>` |
| geometry format | `com` | `--geometry-format xyz` (`gjf` is accepted but still writes a `.com` extension by default) |
| geometry source | last `Standard orientation:` block; falls back to last `Input orientation:` | none |
| SCF energy trace | not written | `--write-scf-energies` (alias `--write-optimization-energy`); name via `--energy-output <file>` |
| charges file | not written | `--write-charges`; name via `--charges-output <file>` |
| frequency scale factor | `1.0` | `--frequency-scale <s>` |
| orbital window | `0` (HOMO, LUMO, gap only) | `--orbital-window <N>` |
| orbital offsets | derived from the window | `--homo-offsets 0,1,2` / `--lumo-offsets 0,1,2` (non-negative integers only) |
| eV conversion | `1 Hartree = 27.211386245988 eV` | none |

`--frequency-scale` scales only the reported frequency list. Gaussian's printed
thermochemistry corrections are extracted raw and are NOT rescaled, so a scaled summary
still shows unscaled ZPE/H/G; say so whenever `--frequency-scale` is not `1.0`.

## Limits

- Never submit, run, restart, or resubmit a Gaussian job, and never load a Gaussian module.
- Never modify, rewrite, or delete the source `.log`/`.out`.
- Never change coordinates or route keywords. The only file this skill creates from log
  content is the extracted final-geometry `.com`/`.xyz`.
- Never report a value the script printed as `N/A` or `Not found` as if it were measured,
  and never estimate a missing polarizability, orbital energy, or charge.
- More than one Gaussian job concatenated in a single file: split into one job per file
  before parsing. Route, termination, and orbital selection are taken from the last
  occurrence and mixing jobs silently corrupts them.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `SystemExit: Please provide a Gaussian .log/.out file.` | no positional argument and no `--input` | re-run with the log path |
| `SystemExit: File not found: <path>` | wrong path or wrong working directory | `ls -l` the directory, ask the user for the correct path |
| `SystemExit: No final geometry was found; cannot write XYZ file.` / `... cannot write Gaussian .com file.` | log has no `Standard orientation:` or `Input orientation:` table | drop `--write-geometry`; the job never printed coordinates |
| `SystemExit: Charge/multiplicity was not found; cannot write Gaussian .com safely.` | no `Charge = q Multiplicity = m` line in the log | write `--geometry-format xyz` instead, or ask the user for charge/multiplicity and build the input with `gaussian-input-builder` |
| `SystemExit: Unsupported geometry output format '<x>'. Use com or xyz.` | bad `--geometry-format` | use `com` or `xyz` |
| `ValueError: Orbital offsets must be non-negative integers.` | negative value in `--homo-offsets` / `--lumo-offsets` | offsets count backwards from HOMO and forwards from LUMO; pass `0,1,2` |
| `Termination: normal_termination` but `E(electronic): N/A` | no `SCF Done:` line (job type without an SCF step) | report that no SCF energy was printed; do not substitute another energy |
| `HOMO`/`LUMO` rows are `N/A` | eigenvalues never printed | rerun the job with a `#P` route or `Pop=Full`; do not estimate |
| `Polarizability (alpha): N/A` | no `Polar` in the route | report not found; do not invent a value |
| Charges file has more numeric rows than atoms | rows from several Hirshfeld blocks concatenated | use the last `N` rows and cross-check `charges.hirshfeld_cm5_raw_block` in the JSON |
| `[CM5 charges]` identical to `[Hirshfeld charges]` | only one numeric column per row in the log | report Hirshfeld only; state that CM5 was not separately printed |
| `Saved Files` lists a file that does not exist on disk | the list is built before writing, and a later write raised `SystemExit` | `ls -l` every listed path, report only the files that exist, re-run without the failing flag |
| Generated `.com` re-runs an optimization when a single point was wanted | route is copied verbatim from the log | build the new input with `gaussian-sp` / `gaussian-input-builder` |
| Gaussian refuses to start on the generated `.com` | missing final blank line | regenerate with step 7; never patch by hand |
| Files appeared next to the log instead of the working directory | default output names are derived from the log path | pass an explicit `--summary-output` / `--geometry-output` / `--energy-output` / `--charges-output` path |
| `Warnings / Flags` lists `Thermochemistry ignored imaginary frequencies` | Gaussian dropped imaginary modes from the partition function | the reported G/S are not those of a minimum; go to step 6 and offer `gaussian-fix-imag` |
