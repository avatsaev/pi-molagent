---
name: gaussian-fix-imag
description: Repair a Gaussian frequency log that contains imaginary (negative) normal modes. Reads the log, takes its last geometry, displaces it along a selected imaginary mode, and writes a fresh `Opt Freq` Gaussian input (.com). Iterative — run, resubmit, re-check until every frequency is real. Use when the user says "there is an imaginary frequency", "remove/fix the negative frequency", "displace along the imaginary mode and rerun", "check the imaginary frequencies", or "make a corrected Opt Freq input".
---

# gaussian-fix-imag

Reads a Gaussian frequency `.log`/`.out`, reports its imaginary modes, and writes a new
Gaussian `#P ... Opt Freq` input whose geometry is the log's last geometry displaced along
one imaginary normal mode.

## When to use

- User asks to fix / remove / repair an imaginary or negative frequency.
- User asks to displace a geometry along the imaginary mode and rerun.
- User asks only "does this log have imaginary frequencies?" → run step 2 and stop there.
- Do NOT use to build a first `Freq` or `Opt Freq` job from a structure → use `gaussian-freq`.
- Do NOT use to read energies, thermochemistry, orbitals or charges → use `gaussian-parse-output`.
- Do NOT use to validate a structure before any Gaussian input exists → use `gaussian-structure-check`.
- Do NOT use to locate or refine a transition state. This skill removes imaginary modes; it
  never writes `Opt=TS`.

## Dependencies

None — pure local analysis; reads no config.

## Inputs / outputs

Inputs:

| item | required | notes |
|---|---|---|
| `<job>.log` or `<job>.out` | yes | Gaussian frequency output. Must contain a `Standard orientation:` or `Input orientation:` block, `Frequencies --` lines, and the `Atom AN X Y Z` normal-mode displacement table. |
| `<job>.com` / `.gjf` | only for Gen/GenECP/Read routes | Original Gaussian input, passed as `--template-input`, to copy post-molecule basis/ECP/Read blocks. |

Outputs (written to the **current working directory**, not next to the log):

| artifact | when |
|---|---|
| `<log-stem>_imag<freq>_plus_optfreq.com` | `--write`, direction `+1` (default) |
| `<log-stem>_imag<freq>_minus_optfreq.com` | `--write`, direction `-1` |
| both files above | `--write --direction both` |

The frequency tag replaces `.` with `p`: an 86.0 cm^-1 imaginary mode gives `_imag86p0_`.
Each file carries a `%chk=` equal to its own name with a `.chk` suffix.

## Procedure

### 1. Set up

```bash
cd <directory that holds the frequency log>
FIX="$MOLAGENT_PKG_ROOT/skills/gaussian-fix-imag/scripts/fix_imaginary.py"
LOG=<job>.log
ls -l "$FIX" "$LOG"
```

CHECK: both paths listed, `$LOG` size > 0.
ON FAIL: if `$FIX` is missing, ask the user for the molagent skills root and set
`MOLAGENT_PKG_ROOT`. If `$LOG` is missing, ask the user for the frequency log path. Do not
continue.

### 2. Check-only run (never skip this)

```bash
python3 "$FIX" --freq-output "$LOG"
```

CHECK: stdout contains the lines `Normal modes     :` and `Imaginary modes  :`.
ON FAIL: read the traceback and match it in **Failure modes**; do not edit the log.

Now branch on stdout, exactly:

| stdout contains | meaning | action |
|---|---|---|
| `No imaginary frequency found.` | 0 modes with freq < 0 | STOP. Report "no fix needed". Write nothing. |
| `Only small imaginary frequency/frequencies were found` | every imaginary mode is between 0 and -20 cm^-1 | go to step 3 |
| `Selected mode    : mode M, F cm^-1` | ≥ 1 mode with freq ≤ -20 cm^-1 | go to step 4 |

Report to the user the `Imaginary modes` count and the full `Imag frequencies` list before
continuing.

### 3. Small-imaginary decision (only if step 2 said "Only small")

Ask the user verbatim:

> All imaginary frequencies are weaker than the -20 cm^-1 threshold (most negative =
> `<F>` cm^-1). Fix anyway? Answer: `yes` / `no` / `threshold <value>`

- `yes` → add `--fix-small` to every later command. This displaces the **most negative**
  imaginary mode; `--imag-index` is ignored in this path.
- `no` → STOP. Report the small imaginary frequencies and that no input was written.
- `threshold <value>` → add `--threshold <value>` (a negative number, e.g. `-10`) and
  re-run step 2 before continuing.

CHECK: the user's reply matches exactly one of `yes`, `no`, `threshold <value>`.
ON FAIL: re-ask the question verbatim; do not guess the answer or proceed.

### 4. Decide whether a template input is needed

```bash
grep -inE "^ *#.*(genecp|pseudo=read|extrabasis|(^| )gen( |$))" "$LOG" | head -3
```

CHECK: no matching line → no template needed, go to step 5 with no `--template-input`.
ON FAIL (one or more matches): the basis/ECP block exists only in the original input, not
in the log. Ask the user verbatim:

> The route uses `<matched keyword>`, so the custom basis/ECP block is not in the log.
> Give me the path of the original Gaussian input (.com/.gjf), or answer `stop`.

- path given → add `--template-input <path>` to every later command.
- `stop` → STOP. Do not write a Gaussian file with a missing basis block.

Additional rule the script does **not** auto-detect: if the route contains `SCRF=(...,Read)`
or any other `Read` keyword with post-molecule data, pass `--template-input` as well.

### 5. Write the displaced Opt Freq input (plus direction)

```bash
python3 "$FIX" --freq-output "$LOG" --write --details
# append, only when steps 3/4 said so:  --fix-small   --threshold <v>   --template-input <file>
```

CHECK: stdout contains `Generated displaced Opt Freq input file(s):` followed by one `- <name>.com` line.
ON FAIL: match the `SystemExit:` message in **Failure modes**. Never hand-write the .com.

### 6. Verify the written file

```bash
NEW=<name printed in step 5>
grep -m1 "^#P " "$NEW"; grep -c "^%chk=" "$NEW"; tail -c 2 "$NEW" | od -An -c
```

CHECK, all three:
1. the `#P` line contains both `Opt` and `Freq`;
2. `%chk=` count is exactly 1;
3. `od` prints `\n  \n` — the file ends with a real final blank line (Gaussian may refuse
   to start without it).

ON FAIL: delete the file and re-run step 5. Do not repair the file by hand and do not add
`Geom=Check`, `%OldChk`, `Guess=Read` or `ChkBasis` — the geometry is new, so checkpoint
geometry/wavefunction reuse is invalid.

### 7. Hand back to the user

Report: the selected mode number and frequency, the direction used, the output `.com` path.
Then state the next action: run this `Opt Freq` job with Gaussian and bring back the new
log. This skill does not submit or run Gaussian.

### 8. Iterate on the new log

Set `ATTEMPT` = number of displaced inputs already produced from this molecule (1 after step 5).
Run step 2 on the **new** log, then:

| condition | action |
|---|---|
| new log has 0 imaginary modes | DONE. Report success and stop. |
| still imaginary and `ATTEMPT == 1` | re-run step 5 on the **original** log with `--direction=-1` (the sign of a normal mode is arbitrary, so `-1` is a genuinely different structure). |
| still imaginary and `ATTEMPT == 2` | go to step 9 (ask the user). |
| `ATTEMPT >= 5` | STOP. Report every frequency tried and that the workflow did not converge. |

CHECK: `ATTEMPT` equals the count of `_optfreq.com` files produced so far from this molecule.
ON FAIL: recount the produced files before applying the table above.

### 9. Stalled-fix decision (only at ATTEMPT == 2)

Ask the user verbatim:

> Both `+1` and `-1` displacements still leave an imaginary mode of `<F>` cm^-1.
> Answer: `smaller` (retry with `--max-displacement 0.20`) / `next-mode` (retry with
> `--imag-index 2`, valid only if step 2 listed ≥ 2 significant imaginary modes) / `stop`

Then re-run step 5 with the chosen flag, or STOP.

CHECK: the user's reply matches exactly one of `smaller`, `next-mode`, `stop`.
ON FAIL: re-ask the question verbatim; do not guess the answer or proceed.

Only on an explicit user request for both directions at once:

```bash
python3 "$FIX" --freq-output "$LOG" --direction both --write
```

Do not pass `--output` together with `--direction both`.

## Defaults

| quantity | default | override flag |
|---|---|---|
| significant-imaginary threshold | `-20.0` cm^-1 | `--threshold <negative number>` |
| fix modes weaker than the threshold | off | `--fix-small` |
| imaginary mode selected | 1st significant mode, ordered by appearance | `--imag-index <K>`, `1 ≤ K ≤ N_significant` |
| direction | `+1` | `--direction=-1`, `--direction both` |
| amplitude | `1.0` × the printed Gaussian mode vector (`new = old + sign × vector`) | `--amplitude <A>` |
| displacement normalization | off (raw amplitude) | `--max-displacement 0.20` (scales the mode so the largest atom movement is 0.20 Å) |
| route | read from the log, then normalized to `#P <method/basis ...> Opt Freq` | `--route "<route>"` |
| charge / multiplicity | read from `Charge = q Multiplicity = m` in the log | `--charge <q>` / `--multiplicity <m>` |
| `%mem`, `%nprocshared` | copied from the log's Link0 lines | `--mem 24GB` / `--nprocshared <n>` |
| `%chk` | derived from the output file name; any `%OldChk` is dropped | `--chk <name>.chk` |
| output file name | `<log-stem>_imag<f>_<plus\|minus>_optfreq.com` in the cwd | `--output <name>.com` (single direction only) |
| write files | off — without `--write` the script only reports | `--write` |
| geometry source | the LAST `Standard orientation:` / `Input orientation:` block in the log, written as explicit Cartesians | none |

Route normalization always strips `SP`, `Geom=*`, `Guess=Read`, `ChkBas`, `ChkBasis` and
appends `Opt` and/or `Freq` if absent. Method, basis, `SCRF`, `Pop`, `Integral` and all
other keywords are preserved.

## Limits

- Never modify, rewrite or delete the source `.log` / `.out`.
- Never produce a Freq-only or SP job from this skill; the generated route is always `Opt Freq`.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `ValueError: Could not find Standard orientation or Input orientation` | log truncated, crashed, or not a Gaussian output | confirm the job completed; regenerate the frequency log via `gaussian-freq` |
| `ValueError: Found orientation headers, but could not parse any coordinate table.` | orientation block cut off mid-file | same as above |
| `ValueError: Could not parse any Gaussian frequency normal modes` | no `Freq` in the route, or mode vectors not printed | re-run the job with a `Freq` route |
| `ValueError: Atom count mismatch: N coordinates but M mode vectors` | log contains several concatenated jobs / different molecules | split the file so one job per log, re-run |
| `ValueError: --imag-index K is out of range; found N significant imaginary mode(s).` | `K > N` | re-run with `--imag-index` ≤ N (N is printed in step 2) |
| `SystemExit: The route appears to use Gen/GenECP/Read-style external data.` | custom basis/ECP lives only in the original input | add `--template-input <original>.com` |
| `SystemExit: Could not determine the route section from the output.` | route not echoed in the log | add `--route "<route>"` or `--template-input <file>` |
| `SystemExit: Could not determine charge/multiplicity.` | `Charge = ... Multiplicity = ...` absent from the log | add `--charge <q> --multiplicity <m>` |
| `SystemExit: --output cannot be used with --direction both.` | both flags passed | drop `--output` |
| `.com` appeared in the wrong folder | default output name is relative to the cwd | `cd` to the target folder first, or pass `--output <abs path>` |
| Gaussian refuses to start on the new file / stops at the end of the Z-matrix | missing final blank line | regenerate with step 5; never patch by hand |
| New log has the same imaginary frequency as before | mode sign arbitrary, or displacement too large/small | step 8 loop: try `--direction=-1`, then `--max-displacement 0.20` |
| New log has a *different* imaginary mode | a second imaginary mode was already present | re-run step 2 on the new log and treat it as a fresh fix (count it in `ATTEMPT`) |
