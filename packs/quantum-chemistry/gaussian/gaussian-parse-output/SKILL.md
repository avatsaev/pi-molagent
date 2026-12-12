---
name: gaussian-parse-output
description: Read a finished or crashed Gaussian log and report termination, job type, SCF energy, optimization convergence, final geometry, frequencies, imaginary modes, thermochemistry, HOMO/LUMO, dipole, polarizability and Mulliken/Hirshfeld/CM5 charges; optionally write a summary, JSON, the geometry as .com or XYZ, SCF energies, charges. Use when the user says did the calculation finish, parse this log, final energy, is the optimization converged, any imaginary frequency, free energy G, HOMO-LUMO gap, the CM5 charges, or save the optimized geometry. Not for scan profiles (use gaussian-scan-analysis).
---

# gaussian-parse-output

Prints a `Gaussian Output Summary` of one log and writes `<stem>_summary.txt` next to it, plus the files the options ask for; it never runs Gaussian and never changes the log. Other skills read logs with its functions (`references/values.md`).

## Inputs

| input | from | default |
|---|---|---|
| `<log>`: a Gaussian `.log` or `.out`, finished, crashed or still running | user | — |
| the values or files the user wants | user | the summary |

## Steps

1. Check that `<log>` exists and is not empty; otherwise ask the user for the Gaussian output path and wait.
2. Parse; check `Wrote summary:` and `Gaussian Output Summary`:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-parse-output/scripts/parse_output.py <log>
   ```
3. By `Termination`: `normal_termination` → step 4; `error_termination` → report every `Warnings / Flags` line, then step 4 with every value called a failed job's; `incomplete_or_still_running` → the job runs or the file is cut; every value is partial; step 4.
4. Report as printed, never recomputed: `Calculation Type`, `Route`, `Calculation Method`, `Basis Set`, `Formula`, `Charge`, `Spin`, `Solvation`, `E(electronic)` (full precision), `Point Group`, `Final Geometry`; a counterpoise log also `Counterpoise corrected energy` and `BSSE energy`. `E(electronic)` `N/A`: the log has no `SCF Done:` line; no other energy stands in for it.
5. `Calculation Type` opt, optfreq, ts_opt, irc or scan: `Optimization Completed` `yes` → "the optimized geometry"; `no` → say the optimization did not complete and call it "the last geometry" everywhere. Report `RMS Gradient Norm`.
6. `Total frequencies` above 0, `N` = `Imaginary frequencies`, `F` = `Most Negative Freq`: `N` 0 → no imaginary frequencies; `N` 1 or more and `F` above -20 → a small imaginary (soft) mode, give `F`; `F` -20 or below → a significant imaginary frequency. With `N` 1 or more: the thermochemistry is not that of a minimum; offer gaussian-fix-imag.
7. Only the files the user asks for, in one command; report each `Wrote …` path:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-parse-output/scripts/parse_output.py <log> --write-geometry --write-scf-energies --write-charges --json-output <stem>_parsed.json
   ```

   A geometry as xyz: `--geometry-format xyz`; HOMO-n / LUMO+m: `--orbital-window <n>` or `--homo-offsets 0,1,2 --lumo-offsets 0,1,2`; scaled frequencies: `--frequency-scale <s>` (the thermochemistry stays unscaled: say so).
8. Orbitals: the HOMO, LUMO and gap rows (Hartree and eV); unrestricted logs: alpha and beta from `Frontier Orbital Details`. `N/A`: the job printed no eigenvalues (a `#P` route or `Pop=Full` prints them); a missing offset is reported missing.
9. Thermochemistry: G, H, ZPE-corrected energy as `references/values.md` says, with `Temperature` and `Pressure`, and the note that the values are harmonic and rigid-rotor without QRRHO/Shermo correction (this skill applies none). No `Thermochemistry` block: the log has no frequency job; gaussian-freq.
10. Charges: `<stem>_Charges.txt` holds `[Hirshfeld charges]`, `[CM5 charges]`, `[Mulliken charges]`, the last full block of each, one row per atom. `# Not found in this Gaussian output.`: the job did not ask for it; Hirshfeld and CM5 need a new single point with `Pop=Hirshfeld` (gaussian-sp).
11. A written `.com`: `head -5 <file>` shows `%chk=<file stem>.chk` and a `#` route, and `tail -c 2 <file> | od -An -c` prints `\n  \n`. Tell the user the route is the log's (an `Opt Freq` log gives an `Opt Freq` input), less every item the summary lists under `Final Geometry .com` (ModRedundant, Geom=Connectivity, Geom=Check, AllCheck or Step, Guess=Read or TCheck: a log carries no such lines, table or orbitals for a new input with coordinates), and `%chk` is the new name; another job type comes from gaussian-input-builder or gaussian-sp.
12. Report in one message: termination, calculation type, `E(electronic)`, the optimization status of step 5, the frequency verdict of step 6, the values asked for with their units, every path of `Saved Files`, every `Warnings / Flags` line.

## Results

| printed | next action |
|---|---|
| `Wrote summary: <file>` and `Gaussian Output Summary` (exit 0) | step 3 |
| `Wrote JSON:`, `Wrote final geometry:`, `Wrote SCF/optimization energies:`, `Wrote charges:` (exit 0) | report the paths |
| `Please provide a Gaussian .log/.out file.` (exit 1) | step 1 |
| `File not found: <path>` (exit 1) | ask the user for the path |
| `No final geometry was found; cannot write …` (exit 1) | the log has no orientation block: no geometry file |
| `Charge/multiplicity was not found; cannot write Gaussian .com safely.` (exit 1) | `--geometry-format xyz`, or the charge and multiplicity from the user |
| `The log is periodic (PBC): its <n> translation vectors would not be written; cannot write its Gaussian .com.` (exit 1) | `--geometry-format xyz` for the atoms; the periodic input comes from the user |
| `Unsupported geometry output format '<x>'. Use com or xyz.` (exit 1) | `com` or `xyz` |
| `ValueError: Orbital offsets must be non-negative integers.` (exit 1) | offsets count back from HOMO and on from LUMO: `0,1,2` |
| `Thermochemistry ignored imaginary frequencies` in `Warnings / Flags` | the G and S are not those of a minimum: step 6 |
| exit 130 | stopped by Ctrl-C: run step 2 again |

## Options

| option | default | meaning |
|---|---|---|
| `<log>`, `--input`, `--log`, `--out` | — | the log (the three options are one) |
| `--summary-output <f>`, `--no-summary-file`, `--quiet` | `<stem>_summary.txt`, printed | the summary file; none; nothing on stdout |
| `--json-output <f>`, `--json` | — | the JSON file; JSON on stdout instead of the summary |
| `--write-geometry`, `--geometry-format com|xyz`, `--geometry-output <f>` | `com`, `<stem>_final_geometry.<ext>` | the final geometry |
| `--write-scf-energies` (also `--write-optimization-energy`), `--energy-output <f>` | `<stem>_optimizationEnergy.txt` | every SCF energy |
| `--write-charges`, `--charges-output <f>` | `<stem>_Charges.txt` | the charges |
| `--frequency-scale <s>` | 1.0 | scale of the reported frequencies |
| `--orbital-window <n>`, `--homo-offsets`, `--lumo-offsets` | 0 | HOMO..HOMO-n and LUMO..LUMO+n |

## Outputs

| file | content |
|---|---|
| `<stem>_summary.txt` | the summary; `Saved Files` lists the files written |
| `<json>`, `<stem>_final_geometry.com` or `.xyz`, `<stem>_optimizationEnergy.txt`, `<stem>_Charges.txt` | `references/values.md`, Files |

The default names sit next to the log; an explicit `--*-output` path is taken from the working directory.

## Limits

| cannot do | use instead |
|---|---|
| run, restart or resubmit Gaussian; change the log, its coordinates or its route | the user's batch job |
| displace along an imaginary mode, a corrected input | gaussian-fix-imag |
| an IR/Raman spectrum; excited states; ΔE between logs; scan profiles | gaussian-ir-raman; gaussian-tddft-analysis; gaussian-deltae-analysis; gaussian-scan-analysis |
| a summary per job of a log of several jobs (its route is the first job's, termination and geometry the last job's, frequencies the last complete table's, every other value the file's last) | one job per file |
| the job's own energy of a numerical-derivative, ONIOM, CASSCF, post-HF or TD job (`E(electronic)` is an SCF energy: `references/values.md`) | that energy's line in the log |
| a value the log does not print (`N/A`, `Not found`) | none: report it missing |
| thermochemistry beyond Gaussian's harmonic, rigid-rotor, 1 atm gas-phase values: quasi-harmonic or 1 M standard-state corrections (`references/values.md`) | none: tell the user the values carry neither |
| a verdict on a failed or doubtful job and its next step | gaussian-diagnose |
