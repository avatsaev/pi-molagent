---
name: gaussian-freq
description: Validate and build Gaussian frequency / thermochemistry inputs. Use when the user says freq, frequency, vibrational frequency, opt freq, opt+freq, optimization then frequency, frequency from an optimized structure, frequency from a checkpoint, Raman frequency, VCD, ROA, anharmonic frequency, hindered rotor, ReadIsotopes / HPModes, ZPE, enthalpy, Gibbs free energy, thermochemistry, or "check whether my Gaussian frequency input is correct". Reads a prepared .com/.gjf, a completed optimization .log/.out, or an old .chk, and writes a new frequency .com using the final optimized geometry or %OldChk. Never runs Gaussian.
---

# gaussian-freq

Produces one Gaussian frequency input file (`*_freq.com`) plus a validation
report for an existing frequency input. Pure stdlib Python, writes text files
only; it never launches Gaussian and never interprets frequency results.

## When to use

- User asks for any frequency/thermochemistry job: `freq`, `frequency`,
  `vibrational frequency`, `opt freq`, `opt+freq`, `optimization then frequency`,
  `Raman frequency`, `VCD`, `ROA`, `anharmonic`, `hindered rotor`, `ZPE`,
  `enthalpy`, `Gibbs`, `thermochemistry`.
- User asks to check that a prepared Gaussian input really is a correct
  frequency job.
- User has a finished optimization (`.log`/`.out`/`.chk`) and wants the
  follow-up frequency input.

Do NOT use when:
- No Gaussian input exists yet and no method/basis has been chosen → use
  `gaussian-input-builder` first (`gaussian-structure-check` before that).
- The frequency job already ran and has imaginary modes → use `gaussian-fix-imag`.
- The frequency job already ran and the user wants numbers/spectra → use
  `gaussian-parse-output` (status, ZPE, thermochemistry) or `gaussian-ir-raman`
  (scaled IR/Raman spectra).
- The user wants the job submitted or monitored → this skill does not submit.

## Dependencies

| need | molagent.json key | resolved via |
|---|---|---|
| Python 3 (stdlib only) | `binaries.python` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python` |
| `%nprocshared` written into the input | `runner.local.ntasks` (local mode) | resolved from `$MOLAGENT_EFFECTIVE_CONFIG` if set, else passed by the agent as `--nprocshared` (step 8) |
| `%mem` written into the input | SLURM `--mem` of the job that will run it | passed by the agent as `--mem` (step 8) |

The script itself reads no config file. Its built-in resource defaults do not
know the SLURM request (see step 8).

## Inputs / outputs

Inputs (exactly one source per invocation):
- `.com` / `.gjf` / `.gau` / `.inp` — a prepared Gaussian input (validate, and
  optionally build from a related output/checkpoint).
- `.log` / `.out` — a completed Gaussian optimization.
- `.chk` — an old checkpoint from a completed optimization (path only; the
  binary file is never read).

Outputs (written only with `--write`; otherwise printed as a preview):
- `<stem>_freq.com` next to the source file, or the path given by `--output`.
- A validation report on stdout (`Detected job`, `Status`, `Route`, `%Chk`,
  `%OldChk`, coordinate-line count, post-block count, messages, warnings).

## Procedure

### 1. Map the user's wording to flags

| user wording | flags to add |
|---|---|
| `freq`, `frequency`, `vibrational frequency` | `--request "freq"` |
| `opt freq`, `opt+freq`, `optimization and frequency` | `--request "opt freq"` |
| `optimization then frequency`, `frequency after optimization` | `--request "optimization then frequency"` |
| `Raman` | `--raman` |
| `no Raman` | `--no-raman` |
| `VCD` | `--vcd` |
| `ROA` | `--roa` |
| `anharmonic` | `--anharmonic` |
| `hindered rotor` | `--hindered` |
| `projected frequencies` | `--projected` |
| `reuse force constants` | `--readfc` |
| `isotopes`, `custom temperature/pressure` | `--read-isotopes` (+ `--temperature`, `--pressure`, `--scale`, `--isotope-line`) |
| `high precision normal modes` | `--hpmodes` |
| `wavefunction stability` | `--stable-check` |
| any other Gaussian Freq option | `--freq-option <Option>` (repeatable) |

`--stable-check` is ONLY for the words "wavefunction stability". The phrase
"stable structure" means "no imaginary frequencies" — that is decided after the
job runs, by `gaussian-fix-imag`; do not add `--stable-check` for it.

CHECK: the chosen flag set contains no contradiction (`--raman` and `--no-raman`
are never both present).
ON FAIL: ask the user "Raman intensities: yes or no?" — allowed answers: `yes`
(use `--raman`) or `no` (use `--no-raman`).

### 2. Pick the source mode from what exists on disk

```bash
ls -1 *.com *.gjf *.gau *.inp *.log *.out *.chk 2>/dev/null
```

Apply the first matching rule:

1. A completed optimization `.log`/`.out` exists → **mode C** (step 5). Assign:
   `OPT_LOG=<absolute path of the matched .log/.out from the ls output>`
2. Else a `.chk` from a completed optimization exists → **mode D** (step 6, note it uses `--oldchk`). Assign:
   `OPT_CHK=<absolute path of the matched .chk from the ls output>`
3. Else a prepared `.com`/`.gjf`/`.gau`/`.inp` exists → **mode A** (step 3, then step 4). Assign:
   `PREPARED_COM=<absolute path of the matched .com/.gjf/.gau/.inp from the ls output>`
4. Else a `.com` whose coordinates are already optimized and the user says so → **mode B** (step 7). Assign:
   `OPTIMIZED_COM=<absolute path of that .com from the ls output>`
5. Else nothing usable exists → STOP. Tell the user: "No Gaussian input or output
   found. Build one with `gaussian-input-builder` first."

Whichever mode is selected, also assign the output path used by every later step:
`OUT_COM=<absolute path for the new frequency .com — use the naming default from
the Defaults table unless the user requests a different name>`

CHECK: exactly one mode selected, its file path exists, and both the mode
variable (`$OPT_LOG`/`$OPT_CHK`/`$PREPARED_COM`/`$OPTIMIZED_COM`) and `$OUT_COM`
are assigned.
ON FAIL: stop and ask the user for the absolute path of the file to use.

### 3. Mode A — validate a prepared input (always run this before writing anything)

```bash
python3 scripts/freq_workflow.py \
  --input-com "$PREPARED_COM" \
  --request "<user request text>"
```

CHECK: exit code is `0` and the report line `Status` is `PASS` or `WARNING`.
ON FAIL:
- Exit code `2` with `Status : REVIEW_REQUIRED` and message
  `Route section does not contain Freq.` → the prepared input is not a frequency
  job. Either continue to step 4 (build a frequency input from a completed
  optimization) or rebuild the input with `gaussian-input-builder` using
  `--job freq` / `--job optfreq`.
- Exit code `1` → read the `ERROR:` line and use the Failure modes table.

Report every line of the `Warnings` block to the user verbatim. Do not suppress
the warning "Frequency-only job assumes the provided coordinates are already
optimized at the same method/basis level."

### 4. Mode A — build the follow-up frequency input

Only if the user asked for a new input file (not just a check):

```bash
python3 scripts/freq_workflow.py \
  --input-com "$PREPARED_COM" \
  --request "<user request text>" \
  --output "$OUT_COM" \
  --write
```

The script picks the geometry source in this fixed order: related `.log`/`.out`
with the same stem (or stem minus `_freq`/`_optfreq`/`_sp`/`_from_final_geom`) →
`%Chk` of the prepared input if that file exists → refuse.

CHECK: stdout contains `Wrote frequency input: <path>` and that file exists.
- If stdout printed `Related Gaussian output found: <path>`, run
  `grep -c "Optimization completed" <path>` and
  `grep -c "Normal termination of Gaussian" <path>`; both counts must be >= 1.
  ON FAIL: STOP — the optimization is not converged.
ON FAIL, match the printed note:
- `No related completed output/checkpoint was found. ...only validation was performed.`
  → nothing to build; the prepared input is already a frequency workflow. Report that.
- `Prepared input is Opt-only and no related completed .log/.out or checkpoint was found.`
  → if the user asked for `opt freq` / `opt+freq`, rebuild the combined job with
  `gaussian-input-builder --job optfreq`; otherwise tell the user the optimization
  must run first and stop.
- `No safe source of final optimized geometry was available.` → if the user asked
  for `opt freq` / `opt+freq`, do NOT offer initial coordinates: rebuild with
  `gaussian-input-builder --job optfreq`. Otherwise ask the user exactly: "No
  optimized geometry was found. Use the un-optimized starting coordinates anyway
  (testing only)?" Allowed answers: `yes` → re-run adding
  `--allow-initial-coordinates`; `no` → stop.
- `Checkpoint name was found (...), but the file was not found` → re-run adding
  `--force-oldchk-from-input` ONLY if the user confirms the checkpoint will exist
  in the directory where Gaussian runs.
- To ignore a stale related output, re-run with `--no-related-output`.

### 5. Mode C — build from a completed optimization log

Assign the template (the original optimization `.com`/`.gjf` that launched the
job in `$OPT_LOG`, if one exists next to it): `OPT_COM=<absolute path of that
file, or omit --template-input below if none exists>`.

```bash
python3 scripts/freq_workflow.py \
  --optimized-output "$OPT_LOG" \
  --template-input "$OPT_COM" \
  --request "<user request text>" \
  --output "$OUT_COM" \
  --write
```

`--template-input` is MANDATORY when the original optimization used `Gen`,
`GenECP`, a custom basis or ECP block, `SCRF=(...,Read)` with `Eps=`, or extra
route keywords that must survive. Without it the script copies the route printed
in the log; if no route can be parsed it requires `--method` AND `--basis`.

The script prefers `%OldChk` automatically: it takes `%Chk` from the log (else
from the template) and uses checkpoint mode if that file exists. Add
`--no-auto-oldchk` to force explicit coordinates from the last
`Standard orientation` block (falling back to the last `Input orientation`).

Also gate on the log itself, because in checkpoint mode the script prints no
convergence warning:

```bash
grep -c "Optimization completed" "$OPT_LOG"; grep -c "Normal termination of Gaussian" "$OPT_LOG"
```

CHECK, all of: stdout contains `Wrote frequency input: <path>`; stdout does NOT
contain `WARNING: 'Optimization completed' was not found` or
`WARNING: 'Normal termination of Gaussian' was not found`; both `grep -c`
counts are >= 1.
ON FAIL:
- Either warning present, or either grep count is 0 → the geometry is not a
  converged stationary point. STOP and tell the user the optimization must
  finish before a frequency job; do not hand over the generated file as
  production-ready.
- `ERROR: Could not find a Standard orientation or Input orientation coordinate
  table` → use mode D (`--oldchk`) or supply an optimized `.com` (mode B).
- `ERROR: Could not determine charge/multiplicity from optimized output` → re-run
  adding both `--charge <int> --multiplicity <int>`, or add `--template-input`.

### 6. Mode D — build from an old checkpoint

If `$OPT_COM` was not already assigned in step 5, assign it now (the original
optimization `.com`/`.gjf` that produced `$OPT_CHK`, if one exists):
`OPT_COM=<absolute path of that file, or omit --template-input below if none exists>`.

```bash
python3 scripts/freq_workflow.py \
  --oldchk "$OPT_CHK" \
  --template-input "$OPT_COM" \
  --request "<user request text>" \
  --output "$OUT_COM" \
  --write
```

Without `--template-input`, `--method` is required and the basis defaults to
`ChkBasis` (override with `--basis`).

The generated route is `#P <method>/<basis> Freq[=(...)] Geom=Check Guess=Read`,
with `%OldChk=<old>` and a new `%Chk=<stem>_freq.chk`. If the template route uses
`Gen`/`GenECP`, the basis token is replaced by `ChkBasis` so the basis is read
from the checkpoint — valid ONLY if that checkpoint came from the same job at the
same method/basis. If it did not, stop and use mode C with an explicit basis block.

Keep the default `--geom-mode check` (title + charge/multiplicity written
explicitly, geometry from the checkpoint). Use `--geom-mode allcheck` only when
the user explicitly asks for `Geom=AllCheck`.

If the checkpoint path is not in the directory where Gaussian will run, pass the
path that will be valid there.

CHECK: stdout contains `Wrote frequency input: <path>`.
ON FAIL:
- `ERROR: --method is required when building from --oldchk without --template-input`
  → add `--template-input` or `--method <functional> [--basis <basis>]`.
- `ERROR: Checkpoint mode with Geom=Check needs charge/multiplicity` → add both
  `--charge <int> --multiplicity <int>`, or `--template-input`, or
  `--geom-mode allcheck`.

### 7. Mode B — build from an already-optimized Gaussian input

```bash
python3 scripts/freq_workflow.py \
  --optimized-input "$OPTIMIZED_COM" \
  --request "<user request text>" \
  --output "$OUT_COM" \
  --write
```

Use only when the user states that the coordinates in that `.com` are the final
optimized coordinates.

CHECK: stdout contains `Wrote frequency input: <path>`.
ON FAIL: `ERROR: Optimized input has no coordinates` → use mode D (`--oldchk`).

### 8. Set the resource lines to match the job that will run

The script writes `%mem` and `%nprocshared` from the template/input, else from
built-in defaults that have no knowledge of the scheduler. Resolve real values
in this order, then re-run the same command from step 4/5/6/7 with them:

```bash
NTASKS=$(python3 -c 'import json,os;c=json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"]));print(c.get("runner",{}).get("local",{}).get("ntasks",""))' 2>/dev/null)
```

1. If the job that will run this input is local and `$NTASKS` is non-empty, use
   it for `--nprocshared`.
2. Else if the user, an existing sbatch script, or earlier context already
   states the `--ntasks`/`--mem` for the SLURM job that will run this input,
   use those values directly — do not re-ask.
3. Only if neither source has a value, ask the user: "How many cores and how
   much memory will this Gaussian job get?" — allowed answer: two integers
   (cores, GB).

```bash
python3 scripts/freq_workflow.py ... --mem "<resolved --mem value>GB" --nprocshared <resolved --ntasks value> --write
```

CHECK: in the generated file, `%nprocshared` equals the `--ntasks` that will be
requested, and `%mem` is less than or equal to the `--mem` that will be requested.
ON FAIL: re-run step 4/5/6/7 with `--mem` and `--nprocshared` and repeat the
resolution above.

### 9. Self-check the generated file

```bash
python3 scripts/freq_workflow.py --input-com "$OUT_COM" --request "<user request text>"
tail -c 2 "$OUT_COM" | od -c
```

CHECK, all of:
- `Status` is `PASS` or `WARNING` (never `REVIEW_REQUIRED`).
- `Route` starts with `#P` and contains `Freq`.
- `od -c` shows the file ends with `\n \n` (a real empty final line — Gaussian
  hangs or fails without it).
- If the route contains `SCRF=(...,Read)`, the report does NOT warn that the
  `Eps=` data block is missing.
- If the route contains `Geom=Check`, the report does NOT warn that
  charge/multiplicity are missing.

ON FAIL: report the exact warning to the user and rebuild with the missing piece
(`--template-input` for basis/SCRF blocks, `--charge`/`--multiplicity` for
charge/multiplicity). Never hand-edit the generated file to add them.

### 10. Report and hand off

Tell the user: the output path, the final route line, the geometry source
(checkpoint vs. last `Standard orientation` block), and every warning printed.
State explicitly that this skill did not run Gaussian and that the presence of
imaginary frequencies is unknown until the job runs. Then:
`gaussian-fix-imag` if imaginary modes appear, `gaussian-ir-raman` for spectra,
`gaussian-parse-output` for thermochemistry.

## Defaults

| item | default | override |
|---|---|---|
| action | validate/preview only, no file written | `--write` |
| geometry source, mode A | related `.log`/`.out` → input `%Chk` → refuse | `--no-related-output`, `--force-oldchk-from-input`, `--allow-initial-coordinates` |
| `%OldChk` inference from a log | on, used only if the file exists | `--no-auto-oldchk`, `--force-oldchk-from-output` |
| checkpoint geometry mode | `check` → `Geom=Check Guess=Read` | `--geom-mode allcheck` |
| route prefix | `#P` | none |
| basis, `--oldchk` without template | `ChkBasis` | `--basis` |
| new checkpoint | `<stem minus _opt/_sp/_freq/_optfreq>_freq.chk` | `--chk` |
| output file | `<stem minus _opt/_sp/_freq/_optfreq>_freq.com`, next to the source | `--output` / `-o` |
| `%mem` | template/input `%mem`, else `24GB` | `--mem` |
| `%nprocshared` | template/input `%nprocshared`, else 75 % of visible cores | `--nprocshared` |
| title | template title + " frequency" | `--title` |
| ReadIsotopes temperature | `298.15` K | `--temperature` (needs `--read-isotopes`) |
| ReadIsotopes pressure | `1.0` atm | `--pressure` (needs `--read-isotopes`) |
| frequency scale factor | none | `--scale` (needs `--read-isotopes`) |

## Limits

- This skill NEVER runs Gaussian, never submits a job, never monitors one, and
  never parses frequency results. Any claim about imaginary frequencies before
  the job has run is forbidden.
- Never present starting coordinates from a freshly prepared `.com` as optimized.
  `--allow-initial-coordinates` requires an explicit user `yes` and the output
  must be labelled "testing only".
- Never default to `--geom-mode allcheck`.
- Never delete an `SCRF=(...,Read)` data block such as `Eps=`. For coordinate-
  based builds those blocks are copied only from the input/template — `--eps` and
  `--scrf-read-line` apply to `--oldchk` mode only.
- `--temperature`, `--pressure` and `--scale` are written only when
  `--read-isotopes` is present; without it they are silently ignored.
- `--anharmonic` costs far more than a harmonic run — add it only when the user
  explicitly asks for anharmonic frequencies.
- `ChkBasis` is valid only when the checkpoint came from the same molecule at the
  same method/basis. If that is not certain, use mode C with an explicit basis block.
- ≥ 1 imaginary frequency in a finished job → hand off to `gaussian-fix-imag`.
- Spectra, scaling factors, IR/Raman activities → `gaussian-ir-raman`.
- Choosing functional/basis/solvent for a brand-new input → `gaussian-input-builder`.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `ERROR: Use one of --input-com, --optimized-input, --optimized-output, or --oldchk.` | no source flag given | redo step 2 and pass one source flag |
| `Status : REVIEW_REQUIRED`, `Route section does not contain Freq.`, exit 2 | prepared input is not a frequency job | build here from a completed optimization, or rebuild via `gaussian-input-builder --job freq`/`--job optfreq` |
| `ERROR: Could not find Gaussian route section in <file>` | file is not a Gaussian input | check the path/extension; a `.log` belongs on `--optimized-output` |
| `NOTE: --optimized-output expects a .log/.out file...` | a `.com` was passed to `--optimized-output` | harmless; the script switched to `--input-com`. Pass the correct flag next time |
| `ERROR: Do not provide both --input-com and a Gaussian input file to --optimized-output.` | two source flags | pass exactly one |
| `ERROR: Could not find a Standard orientation or Input orientation coordinate table` | log truncated, or not a geometry job | use `--oldchk` mode, or `--optimized-input` with an optimized `.com` |
| `ERROR: Could not determine charge/multiplicity ...` | not present in log/template | add both `--charge` and `--multiplicity`, or add `--template-input` |
| `ERROR: Provide both --charge and --multiplicity, or neither.` | only one supplied | supply both |
| `ERROR: Checkpoint mode with Geom=Check needs charge/multiplicity.` | no template, no charge flags | add `--charge`/`--multiplicity`, `--template-input`, or `--geom-mode allcheck` |
| `ERROR: --method is required when building from --oldchk without --template-input` | no template | add `--template-input`, or `--method` (+ optional `--basis`) |
| `ERROR: --method and --basis are required with --optimized-output when --template-input is not provided.` | no route printed in the log | add `--template-input <opt .com>` |
| `ERROR: Do not request both --raman and --no-raman.` | contradictory flags | drop one (step 1) |
| `ERROR: Invalid frequency option '<x>'` | unparsable `--freq-option` value | pass a bare Gaussian keyword, e.g. `--freq-option Numer` |
| `ERROR: Optimized input has no coordinates. Use --oldchk mode instead.` | `Geom=AllCheck` input given to `--optimized-input` | switch to `--oldchk` |
| `WARNING: 'Optimization completed' was not found in the output.` | optimization did not converge | do not use the geometry; rerun the optimization |
| `WARNING: 'Normal termination of Gaussian' was not found in the output.` | job crashed or is still running | inspect the log; do not build a production input from it |
| `WARNING: using %OldChk=..., but the checkpoint file was not found at ...` | `--force-oldchk-*` used with a missing file | confirm with the user that the `.chk` exists where Gaussian runs, otherwise rebuild with `--no-auto-oldchk` |
| `Checkpoint geometry is requested, but neither %OldChk nor %Chk was found.` | Link0 lines missing | rebuild with `--oldchk <path>` |
| `%OldChk is present but %Chk is missing.` | no new checkpoint declared | rebuild with `--chk <new>.chk` |
| `Checkpoint-based frequency job usually should include Guess=Read.` | hand-written input | rebuild it with this script instead of editing |
| `Checkpoint frequency job uses Gen/GenECP in the route. Prefer ChkBasis...` | long basis blocks repeated | rebuild in `--oldchk` mode with `--template-input` |
| `Route has SCRF=(...,Read), but no SCRF Read data such as Eps=... was found` | `Eps=` block lost | rebuild with `--template-input` (coordinate mode) or `--eps <value>` (`--oldchk` mode) |
| `Route uses Gen/GenECP, but no obvious basis block was found after coordinates.` | basis block lost | rebuild with `--template-input` |
| output file overwrote the source, e.g. `x_freq.com` → `x_freq.com` | default output name strips then re-adds `_freq` | always pass `--output` with a distinct name |
| file does not end with an empty line | edited by hand after generation | regenerate with the script; never hand-edit |
