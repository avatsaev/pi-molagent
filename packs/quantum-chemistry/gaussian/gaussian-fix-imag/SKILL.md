---
name: gaussian-fix-imag
description: Repair a Gaussian frequency log that has imaginary (negative) frequencies - report the imaginary modes, move the last geometry along the chosen mode (+, - or both, the full printed vector or a set largest displacement) and write a new Opt Freq input; run, re-check, repeat until every frequency is real. Use when the user says there is an imaginary frequency, remove or fix the negative frequency, displace along the imaginary mode and rerun, check the imaginary frequencies, or make a corrected Opt Freq input.
---

# gaussian-fix-imag

Reports the imaginary modes of a frequency log and writes `<log stem>_imag<f>_<plus|minus>_optfreq.com` in the working folder; it never changes the log and never runs Gaussian. The log is read by gaussian-parse-output (the geometry in the frame of the normal modes), a template by gaussian-input-builder, the input is written by its `gaussian_input.py` (`references/fix.md`).

## Inputs

| input | from | default |
|---|---|---|
| `<log>`: a Gaussian frequency `.log`/`.out` with its normal modes | file | — |
| `<com>`: the original input, for a Gen/GenECP, ECP or Read route | file | — |
| the direction: +1, −1, both | user | +1 |
| `<cores>`, `<gb>`: `%nprocshared` and `%mem` | user | the template's or the log's |

## Steps

1. In the folder of `<log>`, check only, nothing written:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-fix-imag/scripts/fix_imaginary.py --freq-output <log>
   ```

   Check `Normal modes     :` and `Imaginary modes  :`; report the `Imag frequencies` list. By stdout: `No imaginary frequency found.` → STOP, no fix needed; `Only small imaginary frequency/frequencies were found` → step 2; `Selected mode    : mode M, F cm^-1` → step 3.
2. All imaginary modes above −20 cm⁻¹: ask "All imaginary frequencies are weaker than the -20 cm^-1 threshold (most negative = <F> cm^-1). Fix anyway? Reply yes, no, or threshold <value>." and wait. yes → `--fix-small` in every later command (it takes the most negative mode); no → STOP, nothing written; threshold → `--threshold <value>` and step 1 again.
3. A template is needed when the route reads data the log does not hold:

   ```bash
   grep -inE "^ *#.*(/gen|genecp|pseudo=read|extrabasis| gen( |$)|scrf=\(.*read)" <log> | head -3
   ```

   A match: ask "The route uses <keyword>, so the basis/ECP or Read block is not in the log. The path of the original Gaussian input, or stop?" and wait; a path → `--template-input <com>` in every later command; stop → STOP.
4. Write; cores and memory the user named go in at once (`--nprocshared <cores> --mem <gb>GB`):

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-fix-imag/scripts/fix_imaginary.py --freq-output <log> --write --details <flags of steps 2-3>
   ```

   Check `Generated displaced Opt Freq input file(s):` and one `- <file>.com`; report each line under `Notes:` (`Left out …`, `IOp words in the route: …`). `ERROR: %mem/%nprocshared: give …`: ask "How many cores (%nprocshared) and how much memory for Gaussian (%mem, below what the batch job asks for) should this Gaussian job use? Reply as `<cores> <GB>`." and wait; then step 4 with them.
5. Check the file: `grep "^#P " <file>` gives one route with `Opt` and `Freq`, or with IOp words two: the Opt step's with `Opt`, then after `--Link1--` the Freq step's with `Freq`, the same IOps and `Geom=AllCheck Guess=Read` (Gaussian passes no route IOp to the Freq step of Opt Freq); `grep -c "^%chk=" <file>` is the number of routes, one name; `tail -c 2 <file> | od -An -c` prints `\n  \n`. A wrong file: step 4 again; it is only ever rewritten by step 4 (the first step has no Geom=Check, %OldChk, Guess=Read or ChkBasis: the geometry is new).
6. Report: the mode and its frequency, the direction, the file; next the user runs this Opt Freq job and brings back the new log.
7. The new log, `<n>` = the displaced inputs made so far for this molecule: step 1 on the new log. No imaginary mode → done. Still imaginary and `<n>` 1 → step 4 on the original log with `--direction=-1` (a mode's sign is arbitrary). `<n>` 2 → ask "Both +1 and -1 still leave an imaginary mode of <F> cm^-1. Reply smaller (--max-displacement 0.20), next-mode (--imag-index 2, only with 2 or more significant modes), or stop." and wait; step 4 with that flag. `<n>` 5 → STOP; report every frequency tried. `--direction both` only when the user asks for both at once.

## Results

| printed | next action |
|---|---|
| `No imaginary frequency found. No displaced input is needed.` (exit 0) | report: no fix needed |
| `Only small imaginary frequency/frequencies were found; …` (exit 0) | step 2 |
| `Selected mode    : mode M, F cm^-1` and `Use --write …` (exit 0) | step 3, then step 4 |
| `Generated displaced Opt Freq input file(s):` (exit 0) | step 5 |
| `ERROR: %mem/%nprocshared: give --mem and --nprocshared …` (exit 1) | step 4, the question |
| `ERROR: The route appears to use Gen/GenECP/Read-style external data. …` (exit 1) | step 3 |
| `ERROR: The route keeps <word>, which needs each atom's Fragment= number, …` (exit 1) | ask "The route has <word> (counterpoise or fragment guess), which this skill cannot write for a displaced geometry. Rerun without it (a plain Opt Freq), or stop?" and wait; without → `--route "<route without the word>"` |
| `ERROR: Could not determine charge/multiplicity. …` (exit 1) | ask "Charge and multiplicity? Reply as two integers." and wait; `--charge --multiplicity` |
| `ERROR: --imag-index K is out of range; found N significant imaginary mode(s).` (exit 1) | an index up to N |
| `ERROR: Could not parse any Gaussian frequency normal modes from the output.` (exit 1) | the log has no frequency job: gaussian-freq |
| any other `ERROR: <text>` (exit 1) | `references/fix.md`, Errors |

## Options

| option | default | meaning |
|---|---|---|
| `--freq-output <log>` | — | the frequency log (required) |
| `--threshold`, `--fix-small`, `--imag-index` | −20 cm⁻¹, off, 1 | which mode: the K-th below the threshold; the most negative small one |
| `--direction +1`, `-1`, `both` | +1 | the sign of the displacement |
| `--amplitude`, `--max-displacement` | 1.0, off | new = old ± amplitude × the printed vector; or scaled so the largest atom moves this many Å |
| `--template-input`, `--route`, `--charge`, `--multiplicity` | the log's | the route, its blocks and the state |
| `--mem`, `--nprocshared` | the template's, then the log's | required when neither has them |
| `--output`, `--chk` | `<log stem>_imag<f>_<plus|minus>_optfreq.com`, its `.chk` | names (one direction only for `--output`) |
| `--write`, `--details` | a check only | write the inputs; add the notes |

## Outputs

| file | content |
|---|---|
| `<log stem>_imag<f>_<plus|minus>_optfreq.com` (`<f>` with `p` for the point: `_imag86p0_`) | `%chk=<file stem>.chk`, the template's other Link 0 lines, `%mem`, `%nprocshared`; the route as `#P … Opt Freq`; title, charge and multiplicity; the displaced geometry in the frame of the normal modes; the template's blocks (no connectivity table); an empty last line. With IOp words: the Opt step, then `--Link1--` and the Freq step on the same `%chk` (`references/fix.md`) |

## Limits

| cannot do | use instead |
|---|---|
| run or submit Gaussian; change the log | the user's batch job |
| a first Freq or Opt Freq input from a structure; a Freq-only or SP job | gaussian-freq; gaussian-sp |
| energies, thermochemistry, orbitals | gaussian-parse-output |
| find or refine a transition state (`Opt=TS`) | — |
| several jobs or molecules in one log | one job per log |
