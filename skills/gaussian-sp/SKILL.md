---
name: gaussian-sp
description: Validate and build Gaussian single-point (SP) inputs. Use when the user says single point, single-point energy, SP, energy calculation, electronic energy refinement, "run SP from the optimized geometry", "single point in solvent", "single point in water/chlorobenzene", custom dielectric, SCRF Read, "higher-level energy after a small-basis optimization", CM5 charges, Hirshfeld charges, Mulliken charges, ESP / Merz-Kollman charges, partial charges, atomic charges, charge analysis, population analysis, or "check whether my Gaussian single-point input is correct". Reads a prepared .com/.gjf, a completed optimization .log/.out, or an old .chk, and writes a new SP .com using the final optimized geometry or %OldChk. Never runs Gaussian.
---

# gaussian-sp

Produces one Gaussian single-point input file (`*_sp.com`) plus a validation
report for an existing SP input. Pure stdlib Python, writes text files only; it
never launches Gaussian and never reports an energy.

## When to use

- User asks for a single-point job: `single point`, `single-point`, `SP`,
  `energy calculation`, `single-point energy`, `electronic energy refinement`,
  `run SP from optimized geometry`, `single point in solvent`.
- User asks for charges or population analysis from an optimized structure:
  `CM5 charges`, `Hirshfeld charges`, `Mulliken charges`, `ESP charges`,
  `Merz-Kollman`, `partial charges`, `atomic charges`, `charge analysis`,
  `population analysis`.
- User asks to check that a prepared Gaussian input really is a correct SP job,
  or to convert an `Opt` / `Opt Freq` route into an SP route.
- User has a finished optimization (`.log`/`.out`/`.chk`) and wants the
  follow-up energy / solvent / higher-level SP input.

Do NOT use when:
- No Gaussian input exists yet and no method/basis has been chosen → use
  `gaussian-input-builder` first (`gaussian-structure-check` before that).
- The user wants a geometry optimization or an `Opt Freq` job →
  `gaussian-input-builder`.
- The user wants a frequency / thermochemistry job → `gaussian-freq`.
- A finished frequency job has imaginary modes → `gaussian-fix-imag`.
- The SP job already ran and the user wants the energy, the HOMO/LUMO gap or the
  parsed charge table → `gaussian-parse-output`.
- The goal is to push DFT CM5 charges into an OPLS force field → `dft-charges-v2`.
- The user wants excited states → `gaussian-tddft`; a torsion scan →
  `gaussian-scan`; a reaction/binding energy workflow → `gaussian-deltae`.
- The user wants the job submitted or monitored → this skill does not submit.

## Dependencies

| need | molagent.json key | resolved via |
|---|---|---|
| Python 3 (stdlib only) | `binaries.python` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python` |
| `%nprocshared` written into the input | `runner.local.ntasks` (local) / SLURM `--ntasks` of the job that will run it | passed by the agent as `--nprocshared` |
| `%mem` written into the input | SLURM `--mem` of the job that will run it | passed by the agent as `--mem` |

The script itself reads no config file and never executes Gaussian. Its
built-in resource defaults are guessed from `SLURM_CPUS_PER_TASK` /
`SLURM_CPUS_ON_NODE` / `NSLOTS` or the visible core count and do not know the
actual job request — set `--mem`/`--nprocshared` explicitly whenever the
target job's resources are already known (step 8).

## Inputs / outputs

Inputs (exactly one source flag per invocation):
- `.com` / `.gjf` / `.gau` / `.inp` — a prepared Gaussian input (validate, and
  optionally build from a related output/checkpoint).
- `.log` / `.out` — a completed Gaussian optimization or opt+freq job.
- `.chk` — an old checkpoint from a completed optimization (path only; the
  binary file is never opened or parsed).

Outputs (written only with `--write`):
- `<stem>_sp.com` next to the source file, or the path given by `--output`.
- A validation report on stdout (`Detected job`, `Status`, `Route`,
  `Charge/multiplicity`, `Coordinate lines`, `Messages`, `Warnings`,
  `Suggestions`).

Without `--write`: `--input-com` prints only the check report; the other three
source modes print the generated file to stdout as a preview and write nothing.

## Procedure

### 1. Map the user's wording to flags

Always pass `--request "<user request text>"`.

| user wording | flags to add |
|---|---|
| `single point`, `SP`, `energy calculation`, `single-point energy` | `--request "single point"` |
| `single point from the optimized geometry` | `--request "single point from optimized geometry"` |
| `single point in <solvent>` | `--scrf-model IEFPCM --solvent <solvent>` |
| user names `SMD` / `PCM` / `IEFPCM` | `--scrf-model SMD` / `PCM` / `IEFPCM` (+ `--solvent`) |
| `dielectric constant 3.0`, `custom dielectric`, `eps = 3.0` | `--scrf-model IEFPCM --eps 3.0` |
| extra SCRF Read parameters | `--scrf-read-line "key=value"` (repeatable, requires `--eps` or an SCRF Read route) |
| `gas phase single point` when the previous route had a solvent | `--remove-scrf` |
| `CM5 charges`, `Hirshfeld charges` | `--population cm5` (or `--population hirshfeld`) → writes `Pop=Hirshfeld` |
| `Mulliken charges`, `full population analysis` | `--population mulliken` → writes `Pop=Full` |
| `ESP charges`, `Merz-Kollman`, `MK` | `--population mk` → writes `Pop=MK` |
| no population analysis wanted | `--population none` **and** `--no-auto-pop-from-request` |
| user dictates the exact Gaussian keyword | `--pop-keyword "Pop=Hirshfeld"` (overrides `--population`) |
| `SP at M062X/def2SVP`, `higher-level energy` | `--method M062X --basis def2SVP` |
| keep the previous level of theory | pass neither `--method` nor `--basis` |
| any other route keyword | `--extra-keyword <Keyword>` (repeatable) |
| `do not write the SP keyword` | `--no-explicit-sp` |

Fixed decision rules — apply mechanically:
- If the user wants charges of any kind, ALWAYS pass an explicit `--population`
  value. Do not rely on the script inferring it from `--request` text.
- If the user wants NO population analysis, pass both `--population none` and
  `--no-auto-pop-from-request`, otherwise request text containing `cm5`,
  `hirshfeld`, `charge analysis`, `partial charges`, `atomic charges` or
  `population analysis` silently adds `Pop=Hirshfeld`.
- If `--method` or `--basis` is given AND the build will use checkpoint mode
  (steps 5/6), ALSO pass `--no-guess-read`. Old orbitals from a different
  method/basis are not a valid `Guess=Read` source.
- If both `--eps` and `--solvent` are given, `--eps` wins and the route becomes
  `SCRF=(<model>,Read)`; `--solvent` is discarded. Pass only one.

CHECK: the flag set contains at most one of `--population` / `--pop-keyword`,
at most one of `--eps` / `--solvent`, and `--remove-scrf` is not combined with
`--scrf-model` / `--solvent` / `--eps`.
ON FAIL: ask the user exactly: "Single point in solvent or in gas phase?" —
allowed answers: `gas` (use `--remove-scrf`) or a solvent name (use
`--scrf-model IEFPCM --solvent <name>`).

### 2. Set up the working directory, then pick the source mode from what exists on disk

```bash
SKILL_DIR="$MOLAGENT_PKG_ROOT/skills/gaussian-sp"
WORKDIR=<absolute path to the directory containing the user's Gaussian files>
cd "$WORKDIR"
ls -1 *.com *.gjf *.gau *.inp *.log *.out *.chk 2>/dev/null
```

All `python3 scripts/sp_workflow.py` commands in steps 3-9 run from this
`$WORKDIR` and invoke the script as `python3 "$SKILL_DIR/scripts/sp_workflow.py"`
so relative input/output filenames resolve against the user's files, not the
skill package.

Apply the first matching rule against the listing above, then assign the
shell variable that mode's step uses, replacing `<...>` with the exact
filename printed by `ls` (if more than one file matches a rule, stop and ask
the user which one to use):

1. A completed optimization `.log`/`.out` exists → **mode C** (step 5).
   `OPT_LOG=<exact .log or .out filename>`
2. Else a `.chk` from a completed optimization exists → **mode D** (step 6).
   `OPT_CHK=<exact .chk filename>`
3. Else the user explicitly states that an existing `.com`/`.gjf`/`.gau`/`.inp`
   already contains the final optimized coordinates (not merely a prepared
   input) → **mode B** (step 7). `OPTIMIZED_COM=<exact filename>`
4. Else a prepared `.com`/`.gjf`/`.gau`/`.inp` exists → **mode A** (step 3, then
   step 4). `PREPARED_COM=<exact filename>`
5. Else nothing usable exists → STOP. Tell the user: "No Gaussian input or output
   found. Build one with `gaussian-input-builder` first."

Whenever a step below also uses `$OUT_COM` or `$OPT_COM`, assign it
immediately before running that step's command:
`OUT_COM=<new filename, must differ from every existing file in the listing
above>`; `OPT_COM=<exact filename of the matching original optimization
.com/.gjf from the listing above, used as --template-input>`.

CHECK: exactly one mode selected, its file variable is assigned to a filename
that appears in the `ls` output above, and (for modes needing it) `$OUT_COM` is
assigned to a name that does NOT appear in that listing.
ON FAIL: stop and ask the user for the absolute path of the file to use, or for
a distinct output filename.

### 3. Mode A — validate a prepared input (always run this before writing anything)

```bash
python3 "$SKILL_DIR/scripts/sp_workflow.py" \
  --input-com "$PREPARED_COM" \
  --request "<user request text>"
```

`Detected job` is one of `sp`, `sp_from_checkpoint`, `opt`, `freq`, `optfreq`,
`td`, `nmr`, `irc`, `force`.

CHECK: exit code is `0` and `Status` is `PASS` or `WARNING`.
ON FAIL:
- Exit code `2` with `Status: REVIEW_REQUIRED` and message
  `Route appears to be '<job>', not a single-point job.` → the prepared input is
  an Opt/Freq/TD/NMR/IRC/Force job. Continue to step 4 to convert it to SP, or
  rebuild with `gaussian-input-builder`.
- Exit code `1` → read the `ERROR:` line and use the Failure modes table.

Report every line of the `Warnings` block to the user verbatim.

### 4. Mode A — build the SP input from the prepared input

Only if the user asked for a new input file (not just a check):

```bash
python3 "$SKILL_DIR/scripts/sp_workflow.py" \
  --input-com "$PREPARED_COM" \
  --request "<user request text>" \
  --output "$OUT_COM" \
  --write
```

`--output` is MANDATORY here. The default output name strips a trailing `_sp`
from the stem and re-adds `_sp.com`, so `molecule_sp.com` would be overwritten
in place.

The script searches the same directory for a related optimization `.log`/`.out`
by stem, then prefers that output's `%OldChk` if the checkpoint file exists,
else its final coordinates; this search cannot be steered except by
`--no-related-output` (see Defaults). Read the ON FAIL notes below to act on
what it found.

CHECK: stdout contains `Wrote Gaussian input: <path>` and that file exists.
Exit code 2 together with `Wrote Gaussian input:` means an Opt/Freq route was
converted to SP and written — verify the printed `Route` before handing it over.
ON FAIL, match the printed note:
- `No related optimized .log/.out file was found. Double-check completed only; no new SP input was generated.`
  → no optimized geometry exists. Ask the user exactly: "No optimized geometry
  was found. Build the SP from the un-optimized starting coordinates anyway
  (testing only)?" Allowed answers: `yes` → re-run adding
  `--allow-input-coordinates` and label the output "testing only"; `no` → stop
  and tell the user to run the optimization first, or supply `--optimized-output
  <opt.log>` / `--oldchk <opt.chk>`.
- `WARNING: related output does not contain 'Optimization completed'.` or
  `WARNING: related output does not contain normal Gaussian termination.`
  → STOP. The geometry is not a converged stationary point; do not hand the file
  over as production-ready.
- `Checkpoint name was found (...), but the file was not found next to the log/current directory. Falling back to final coordinates from the log.`
  → acceptable; the coordinates were used. Re-run with
  `--force-oldchk-from-output` ONLY if the user confirms the `.chk` will exist
  where Gaussian runs.
- To use the prepared input's `%Chk` as `%OldChk` when no related output exists,
  re-run with `--force-oldchk-from-input` (only after the same user confirmation).
- To ignore a stale related output, re-run with `--no-related-output`.

### 5. Mode C — build from a completed optimization log

```bash
python3 "$SKILL_DIR/scripts/sp_workflow.py" \
  --optimized-output "$OPT_LOG" \
  --template-input "$OPT_COM" \
  --request "<user request text>" \
  --output "$OUT_COM" \
  --write
```

`--template-input` is MANDATORY when the original optimization used `Gen`,
`GenECP`, a custom basis or ECP block, `SCRF=(...,Read)` with `Eps=`, or extra
route keywords that must survive. Without it, only the route printed in the log
is reused and every post-coordinate block is lost; if no route can be parsed
from the log, `--method` is required.

The script prefers `%OldChk` automatically: it takes `%Chk` from the log (else
from the template) and uses checkpoint mode if that file exists. Add
`--no-auto-oldchk` to force explicit coordinates from the last
`Standard orientation` block (falling back to the last `Input orientation`
block). Use `--no-auto-oldchk` whenever `--method` or `--basis` changes the level
of theory and the old orbitals must not be reused.

CHECK: stdout contains `Wrote Gaussian input: <path>` and does NOT contain
`WARNING: output does not contain 'Optimization completed'.` or
`WARNING: output does not contain normal Gaussian termination.`
ON FAIL:
- Either warning present → the geometry is not a converged stationary point.
  STOP and tell the user the optimization must finish first.
- `ERROR: Could not find a Standard orientation or Input orientation coordinate table`
  → use mode D (`--oldchk`) or supply an optimized `.com` (mode B).
- `ERROR: Could not determine charge/multiplicity from optimized output` → re-run
  adding both `--charge <int> --multiplicity <int>`, or add `--template-input`.

### 6. Mode D — build from an old checkpoint

```bash
python3 "$SKILL_DIR/scripts/sp_workflow.py" \
  --oldchk "$OPT_CHK" \
  --template-input "$OPT_COM" \
  --request "<user request text>" \
  --output "$OUT_COM" \
  --write
```

Without `--template-input`, `--method` is required and the basis defaults to
`ChkBasis` (override with `--basis`).

The generated route is `#P <method>/<basis> SP Geom=Check Guess=Read`, with
`%OldChk=<old>` and a new `%Chk=<stem>_sp.chk`. If the template route uses
`Gen`/`GenECP` AND neither `--method` nor `--basis` was given, the basis token is
replaced by `ChkBasis` so the basis is read from the checkpoint — valid ONLY if
that checkpoint came from the same molecule at the same method/basis. If it did
not, stop and use mode C with an explicit basis block.

Keep the default `--geom-mode check` (title + charge/multiplicity written
explicitly, geometry from the checkpoint). Use `--geom-mode allcheck` only when
the user explicitly asks for `Geom=AllCheck`.

Pass the checkpoint path that will be valid in the directory where Gaussian runs.

CHECK: stdout contains `Wrote Gaussian input: <path>`.
ON FAIL:
- `ERROR: --method is required when no template route is available.` → add
  `--template-input` or `--method <functional> [--basis <basis>]`.
- `ERROR: Geom=Check checkpoint input needs charge/multiplicity.` → add both
  `--charge <int> --multiplicity <int>`, or `--template-input`, or
  `--geom-mode allcheck`.

### 7. Mode B — build from an already-optimized Gaussian input

```bash
python3 "$SKILL_DIR/scripts/sp_workflow.py" \
  --optimized-input "$OPTIMIZED_COM" \
  --request "<user request text>" \
  --output "$OUT_COM" \
  --write
```

Use only when the user states that the coordinates in that `.com` are the final
optimized coordinates. Never assume a freshly prepared `.com` contains optimized
coordinates.

CHECK: stdout contains `Wrote Gaussian input: <path>`.
ON FAIL:
- `ERROR: Optimized input has no coordinates. Use --oldchk mode instead.` → use
  mode D.
- `ERROR: Could not determine charge/multiplicity from optimized input.` → add
  both `--charge <int> --multiplicity <int>`.

### 8. Set the resource lines to match the job that will run

The script writes `%mem` and `%nprocshared` from the template/input, else from
built-in defaults that have no knowledge of the scheduler. Before asking the
user anything, check whether the target job's resources are already known
from this conversation (e.g. a SLURM `--ntasks`/`--mem` the agent is about to
submit with, or a value the user already stated). If known, assign:

```bash
NTASKS=<known --ntasks value>
MEM_GB=<known --mem value in GB>
python3 "$SKILL_DIR/scripts/sp_workflow.py" --input-com "$OUT_COM" \
  --request "single point" --mem "${MEM_GB}GB" --nprocshared "$NTASKS" \
  --output "$OUT_COM" --write
```

CHECK: in the generated file, `%nprocshared` equals `$NTASKS` and `%mem` is
less than or equal to `${MEM_GB}GB`.
ON FAIL: re-run the same command from step 4/5/6/7 (whichever mode produced
`$OUT_COM`) adding `--mem` and `--nprocshared`. Only if the resources are not
known from context, ask the user: "How many cores and how much memory will
this Gaussian job get?" — allowed answer: two integers (cores, GB).

### 9. Self-check the generated file

```bash
python3 "$SKILL_DIR/scripts/sp_workflow.py" --input-com "$OUT_COM" --request "single point"
tail -c 2 "$OUT_COM" | od -c
```

CHECK, all of:
- `Status` is `PASS` or `WARNING` (never `REVIEW_REQUIRED`).
- `Detected job` is `sp` or `sp_from_checkpoint`.
- `Route` starts with `#P` and contains no `Opt`, `Freq`, `TD`, `NMR`, `IRC` or
  `Force` keyword.
- `od -c` shows the file ends with `\n \n` (a real empty final line — Gaussian
  hangs or fails without it).
- If the route contains `SCRF=(...,Read)`, the report does NOT warn that the
  `Eps=` data block is missing.
- If the route contains `Geom=Check`, the report does NOT warn that
  charge/multiplicity are missing.
- If the route contains `Gen` or `GenECP` in coordinate mode, the report does NOT
  warn that the basis block is missing.
- If charges were requested, the route contains exactly the expected population
  keyword (`Pop=Hirshfeld` for CM5/Hirshfeld, `Pop=Full` for Mulliken, `Pop=MK`
  for ESP/Merz-Kollman).

ON FAIL: report the exact warning to the user and rebuild with the missing piece
(`--template-input` for basis/SCRF blocks, `--charge`/`--multiplicity` for
charge/multiplicity, `--eps` for an SCRF Read block). Never hand-edit the
generated file to add them.

### 10. Report and hand off

Tell the user: the output path, the final route line, the geometry source
(checkpoint vs. last `Standard orientation` / `Input orientation` block), and
every warning printed. State explicitly that this skill did not run Gaussian and
that no energy or charge value exists until the job runs. Then point to
`gaussian-parse-output` to read the energy / HOMO-LUMO gap / charge table once
the job finishes, and `dft-charges-v2` to push CM5 charges into an OPLS force field.

CHECK: `$OUT_COM` exists on disk and step 9's checks all passed.
ON FAIL: do not report a path that was never written; go back to step 9 and
resolve every failing check before telling the user anything is ready.

## Defaults

| item | default | override |
|---|---|---|
| action | validate/preview only, no file written | `--write` |
| explicit `SP` keyword in the route | added | `--no-explicit-sp` |
| geometry source, mode A | related `.log`/`.out` → its `%Chk` if the file exists → refuse | `--no-related-output`, `--force-oldchk-from-input`, `--allow-input-coordinates` |
| `%OldChk` inference from a log | on, used only if the checkpoint file exists | `--no-auto-oldchk`, `--force-oldchk-from-output` |
| checkpoint geometry mode | `check` → `Geom=Check Guess=Read` | `--geom-mode allcheck` |
| `Guess=Read` in checkpoint mode | added | `--no-guess-read` |
| method / basis | copied from template/input/log route | `--method`, `--basis` |
| basis, checkpoint mode without template | `ChkBasis` | `--basis` |
| basis, coordinate mode without template route | `6-31G(d,p)` | `--basis` |
| basis when template used `Gen`/`GenECP` in checkpoint mode and level not overridden | `ChkBasis` | `--method` / `--basis` |
| SCRF model when `--solvent` or `--eps` is given without `--scrf-model` | `IEFPCM` | `--scrf-model` |
| SCRF from template | copied unchanged unless an SCRF flag is given | `--scrf-model` / `--solvent` / `--eps` / `--remove-scrf` |
| population analysis | none, unless inferred from `--request` text | `--population`, `--pop-keyword`, `--no-auto-pop-from-request` |
| route prefix | `#P` | none |
| new checkpoint | `<stem minus _opt/_freq/_optfreq/_opt_freq/_sp/_singlepoint/_single_point>_sp.chk` | `--chk` |
| output file | `<same stripped stem>_sp.com`, next to the source | `--output` / `-o` |
| `%mem` | template/input/log `%mem`, else `24GB` | `--mem` |
| `%nprocshared` | template/input/log `%nprocshared`, else `SLURM_CPUS_PER_TASK` / `SLURM_CPUS_ON_NODE` / `NSLOTS`, else visible cores capped at 64 | `--nprocshared` |
| title | template/input title + " single point"; from a log, `<log stem> single point from final optimized geometry` | `--title` |

## Limits

- This skill NEVER runs Gaussian, never submits a job, never monitors one, and
  never reports an energy, an orbital, or a charge value. Any numeric claim about
  the SP result before the job has run is forbidden.
- Never write `Pop=CM5`. Gaussian has no such keyword — CM5 charges come out of
  `Pop=Hirshfeld`. `--population cm5` and `--population hirshfeld` both produce
  `Pop=Hirshfeld`.
- `Eps=<value>` is a dielectric override only. Never describe it as a complete
  custom SMD solvent definition.
- Never present starting coordinates from a freshly prepared `.com` as optimized.
  `--allow-input-coordinates` requires an explicit user `yes` and the output must
  be labelled "testing only".
- Never default to `--geom-mode allcheck`.
- `Guess=Read` and `ChkBasis` validity conditions are enforced at step 1 and
  step 6 respectively — do not skip those checks by editing the generated file.
- Setting `--basis Gen` or `--basis GenECP` writes no basis block — the resulting
  input is incomplete. Supply the basis block via `--template-input` in
  coordinate mode instead.
- `--scrf-read-line` is written only when the route already contains
  `SCRF=(...,Read)`; without `--eps` or such a template route it is silently
  dropped.
- `--charge` and `--multiplicity` must be given together or not at all.
- In `--oldchk` mode no basis or Gen block from the template is carried over;
  only `SCRF` Read blocks are. Long basis blocks must be re-supplied in mode C.
- The `.chk` file is never opened. Its existence is only tested on disk; the path
  written into the input must be valid where Gaussian runs.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `ERROR: Use one of --input-com, --optimized-input, --optimized-output, or --oldchk.` | no source flag given | redo step 2 and pass exactly one source flag |
| `Status: REVIEW_REQUIRED`, `Route appears to be '<job>', not a single-point job.`, exit 2 | prepared input is Opt/Freq/TD/NMR/IRC/Force | add `--write` to convert it to SP (step 4), or rebuild via `gaussian-input-builder` |
| `ERROR: Could not find Gaussian route section in <file>` | file is not a Gaussian input | check the path/extension; a `.log` belongs on `--optimized-output` |
| `NOTE: --optimized-output expects a .log/.out file. The supplied file looks like a Gaussian input, so it is being treated as --input-com.` | a `.com`/`.gjf`/`.gau`/`.inp` was passed to `--optimized-output` | harmless; the script switched to `--input-com`. Pass the correct flag next time |
| `ERROR: Do not provide both --input-com and a Gaussian input file to --optimized-output.` | two source flags | pass exactly one |
| `ERROR: Could not find a Standard orientation or Input orientation coordinate table in <file>.` | log truncated, or not a geometry job | use `--oldchk` (mode D) or `--optimized-input` with an optimized `.com` (mode B) |
| `ERROR: Could not determine charge/multiplicity from optimized output.` | not present in log or template | add both `--charge` and `--multiplicity`, or add `--template-input` |
| `ERROR: Could not determine charge/multiplicity from optimized input.` | no `charge multiplicity` line in the `.com` | add both `--charge` and `--multiplicity` |
| `ERROR: Provide both --charge and --multiplicity, or neither.` | only one supplied | supply both |
| `ERROR: Geom=Check checkpoint input needs charge/multiplicity.` | no template, no charge flags | add `--charge`/`--multiplicity`, `--template-input`, or `--geom-mode allcheck` |
| `ERROR: --method is required when no template route is available.` | `--oldchk` or a log with no parsable route, no template | add `--template-input`, or `--method` (+ optional `--basis`) |
| `ERROR: --basis was given but no method/basis token was found in the template route. Provide --method too.` | template route has no `method/basis` token | add `--method` as well |
| `ERROR: Unknown --population value: <x>` | unsupported population name | use one of `cm5`, `hirshfeld`, `mulliken`, `full`, `mk`, `esp`, `none`, or `--pop-keyword` |
| `ERROR: Optimized input has no coordinates. Use --oldchk mode instead.` | `Geom=AllCheck` input given to `--optimized-input` | switch to `--oldchk` |
| `ERROR: Atomic number <N> from Gaussian output is not recognized.` | element beyond the built-in table | build in `--oldchk` mode, or supply coordinates via `--optimized-input` |
| `WARNING: output does not contain 'Optimization completed'.` | optimization did not converge | do not use the geometry; rerun the optimization |
| `WARNING: output does not contain normal Gaussian termination.` | job crashed or is still running | inspect the log; do not build a production input from it |
| `WARNING: using %OldChk=..., but the checkpoint file was not found at ...` | `--force-oldchk-*` or explicit `--oldchk` with a missing file | confirm with the user that the `.chk` exists where Gaussian runs, otherwise rebuild with `--no-auto-oldchk` |
| `Checkpoint name was found (...), but the file was not found next to the log/current directory. Falling back to final coordinates from the log.` | `%Chk` from the log does not exist locally | acceptable; coordinates were used. Add `--force-oldchk-from-output` only if the `.chk` will exist at run time |
| `No related optimized .log/.out file was found. Double-check completed only; no new SP input was generated.` | mode A with no optimization on disk | supply `--optimized-output` / `--oldchk`, or get user consent for `--allow-input-coordinates` |
| `SP input has no coordinate block and no Geom=Check/AllCheck.` | molecule specification missing | rebuild from a log or checkpoint |
| `Checkpoint geometry is requested, but neither %OldChk nor %Chk was found.` | Link0 lines missing | rebuild with `--oldchk <path>` |
| `%OldChk is present but %Chk is missing. Add a new %Chk for the SP job.` | no new checkpoint declared | rebuild with `--chk <new>.chk` |
| `Checkpoint-based SP jobs commonly include Guess=Read when continuing at the same level.` | hand-written input | rebuild with this script instead of editing |
| `Route has SCRF=(...,Read), but no SCRF Read data such as Eps=... was found after the molecule/basis sections.` | `Eps=` block lost | rebuild with `--eps <value>`, or with `--template-input` in coordinate mode |
| `Route uses Gen/GenECP, but no obvious basis block was found after coordinates.` | basis block lost | rebuild with `--template-input`, or use `--oldchk` mode so `ChkBasis` applies |
| output file overwrote the source, e.g. `x_sp.com` → `x_sp.com` | default output name strips then re-adds `_sp` | always pass `--output` with a distinct name |
| generated route silently contains `Pop=Hirshfeld` when no charges were wanted | request text matched the auto-population regex | re-run with `--population none --no-auto-pop-from-request` |
| `--solvent` was ignored and the route shows `SCRF=(<model>,Read)` | `--eps` was given together with `--solvent`; `--eps` wins | drop one of the two flags |
| file does not end with an empty line | edited by hand after generation | regenerate with the script; never hand-edit |
