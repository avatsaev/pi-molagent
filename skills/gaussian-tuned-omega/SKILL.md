---
name: gaussian-tuned-omega
description: 'Prepare every Gaussian input file of an optimally-tuned-omega workflow for a range-separated functional (wB97XD, LC-wPBE, LC-BLYP, CAM-B3LYP): the omega-tuning single-point input for an external xtune program, then the tuned ground-state Opt input, the separate tuned ground-state Freq input, a displaced tuned Opt input when the tuned frequency job has an imaginary mode, and finally the ready-to-run gaussian-tddft command that carries the tuned IOPs forward. Use when the user says "tuned omega", "optimally tuned", "omega tuning", "gap tuning", "non-empirical tuning", "IOP(3/107)", "IOP(3/108)", "tune wB97XD", "tuned range-separated functional", or "xtune". This skill only writes inputs; it never runs Gaussian, never runs xtune, never submits jobs, and never invents an omega value.'
---

# gaussian-tuned-omega

Produces, in the working directory: one omega-tuning `.com` (single point) plus
the exact `xtune` command line to run on it; then a tuned GS `Opt` `.com`, a
separate tuned GS `Freq` `.com`, optional displaced tuned `Opt` `.com` files, a
per-stage `.txt` summary, and an optional `.json` manifest. Nothing is written
without `--write`.

Script: `scripts/tuned_omega.py` (Python 3 stdlib only).

## When to use

- User asks for a tuned / optimally-tuned / non-empirically-tuned omega, gap
  tuning, or IP-tuning for a range-separated functional.
- User has an `xtune` `*-tuned.gjf` and needs the tuned GS `Opt` / `Freq` inputs
  built from it.
- User wants tuned-omega TDDFT: run this skill to completion FIRST, then hand
  off to `gaussian-tddft`.
- Do NOT use when:
  - the user wants excited states and the tuned IOPs already exist in a template
    route → `gaussian-tddft`.
  - the user wants a plain (default-omega) `wB97XD` job — default `wB97XD` needs
    no tuning → `gaussian-input-builder` / `gaussian-freq`.
  - the user wants a ground-state Opt/Freq with no tuning → `gaussian-freq`.
  - the geometry was never validated (unknown charge/multiplicity, broken
    connectivity, unclear molecule count) → `gaussian-structure-check` first.
  - a NON-tuned frequency job has imaginary modes → `gaussian-fix-imag`
    (this skill's `fix-imag` stage is only for tuned-omega frequency outputs).
  - the user wants the finished spectrum or excitation energies →
    `gaussian-tddft-analysis`.

## Dependencies

`scripts/tuned_omega.py` is stdlib-only and writes text files; it runs anywhere,
including a login node. The environment facts below are needed for the programs
that run BETWEEN the stages of this skill, and must come from `molagent.json`.

| need | molagent.json key | resolved via |
|---|---|---|
| `xtune` omega-tuning program (passed to `--xtune-script`) | `binaries.xtune` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" xtune` |
| Gaussian executable (for the runs between stages, not for this script) | `binaries.gaussian` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" gaussian` |
| `module load` line for Gaussian in the job script | `binaries.gaussian_module` | `lib/molagent_runner.py` |
| scheduler + submission settings for those runs | `runner.mode`, `runner.slurm.{account,default_partition,qos,submitter}` | `lib/molagent_runner.py` |
| Gaussian scratch dir (`GAUSS_SCRDIR`) | `cluster.scratch_dir` | `molagent_config.scratch_dir()` |
| python interpreter written into the printed xtune / TDDFT commands | `binaries.python` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python` |
| `%mem` / `%nprocshared` in every generated `.com` | `skills.gaussian_tuned_omega.mem`, `skills.gaussian_tuned_omega.nprocshared` | default: neither flag is passed, so the value is inherited from the source `.com` Link0 lines. Override only if the user asks, resolved via `MEM=$(python3 -c 'import json,os;print(((json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("skills") or {}).get("gaussian_tuned_omega") or {}).get("mem",""))')` (same pattern with `.get("nprocshared","")` for `NPROCSHARED`) |
| sibling TDDFT builder (passed to `--excited-script`) | — (repo path) | `../gaussian-tddft/scripts/excited_state.py` |

The script's built-in `--xtune-script` and `--excited-script` defaults are
hardcoded names — always pass both explicitly.

## Inputs / outputs

**Inputs** — which flags are required depends on the stage (see Procedure).

| item | flag | form |
|---|---|---|
| converged normal (untuned) GS optimization | `--source` | `.log` / `.out`; geometry = LAST `Standard orientation` block (fallback `Input orientation`, then `Z-Matrix orientation`). A `.com`/`.gjf`/`.gau`/`.inp` is parsed as an input file instead. |
| xtune result carrying the tuned IOPs | `--tuned-gjf` | `*-tuned.gjf`; MUST contain both `IOP(3/107=` and `IOP(3/108=` |
| tuned GS Opt output | `--tuned-opt-output` | `.log` / `.out` (always parsed as a Gaussian OUTPUT, whatever the suffix) |
| tuned GS Freq output | `--tuned-freq-output` | `.log` / `.out` |
| tuned route donor (IOPs + method/basis/solvent/Gen blocks) | `--template-input` | `.com` / `.gjf`, normally the tuned GS Opt input |
| explicit checkpoint | `--oldchk` | `.chk` |

**Outputs** (working dir; `BASE` = `--output-prefix` when given)

| file | stage | default name |
|---|---|---|
| omega-tuning single-point input | `prepare-tuning-input` | `<source stem>_wt.com` (`--output` / `--output-prefix` override) |
| tuned GS Opt input | `prepare-tuned-opt` | `<tuned-gjf stem>_tuned_opt.com` |
| tuned GS Freq input | `prepare-tuned-freq` | `<tuned-opt-log stem>_tuned_freq.com` |
| displaced tuned Opt input(s) | `fix-imag` | `<freq-log stem>_imag<abs freq, 1 decimal>_plus_tuned_opt.com` (and `_minus_` with `--direction both`) |
| stage summary | every stage, with `--write` | `<stage>_tuned_omega_summary.txt` (`--summary` overrides) |
| JSON manifest | every stage, only with `--write` + `--manifest-json` | `--manifest-json <path>` |

`prepare-tuning-input` and `tddft-command` write **no Gaussian input for the
next program** — they print a command line for the user to run.

## Procedure

Run every command below from the working directory that holds this molecule's
Gaussian files (where `<molecule>_opt.log` lives); outputs are written there
too. Run the stages in the order 1 → 8. Two rules apply:

- **Always pass `--stage` explicitly.** Never rely on `--stage auto`; its
  dispatch is decided by which flags happen to be set (see Limits) and it will
  silently pick a different stage than intended.
- **Steps 2, 4, 5 and 7 write a Gaussian `.com` file and must be run twice**:
  first exactly as shown in the "dry run" block (nothing is written), then,
  once the CHECK on the dry run passes, the matching "write" block (identical
  command with `--write` appended). Without `--write` the script prints
  `Dry run only. Add --write to write files.` and writes nothing — do not
  treat a passing dry-run CHECK as the stage being done. Step 8 writes no
  Gaussian input (it only prints a command and verifies IOPs), so it is run
  once, without `--write`, unless the user also wants `--manifest-json`.

### 1. Resolve the script path, locate the molecule, verify the untuned geometry

```bash
SCRIPT="$MOLAGENT_PKG_ROOT/skills/gaussian-tuned-omega/scripts/tuned_omega.py"
ls -l "$SCRIPT"

OPT_LOG=$(ls *_opt.log 2>/dev/null)
ls *_opt.log 2>/dev/null | wc -l
MOLECULE=$(basename "$OPT_LOG" _opt.log)
echo "$MOLECULE"

grep -c "Normal termination" "$OPT_LOG"
grep -E "Optimization completed|Stationary point found" "$OPT_LOG"
grep -i "IOP(3/10[78]" "$OPT_LOG"
```

CHECK: `ls -l "$SCRIPT"` shows a regular file; the `wc -l` on `*_opt.log`
prints exactly `1` (so `$OPT_LOG`/`$MOLECULE` are unambiguous); `Normal
termination` count ≥ 1, one of `Optimization completed` / `Stationary point
found` is present, and the third grep prints NOTHING (the starting point must
be an ordinary untuned optimization).
ON FAIL (`ls -l "$SCRIPT"` fails): `$MOLAGENT_PKG_ROOT` is unset or wrong —
stop and ask the user for the skill package's install root, then re-set
`SCRIPT` and retry.
ON FAIL (`wc -l` is `0` or `> 1`): zero or more than one `*_opt.log` file in
this directory — stop and ask the user for the exact path to the converged
untuned GS optimization log; set `OPT_LOG="<that path>"` and
`MOLECULE=$(basename "$OPT_LOG" _opt.log)` by hand and re-run the greps.
ON FAIL (not converged / not terminated): stop and tell the user the GS
optimization must finish first; hand off to `gaussian-freq` /
`gaussian-input-builder`.
ON FAIL (the log already contains IOP(3/107)/IOP(3/108)): this molecule is
already tuned. Ask the user verbatim: "This geometry was already computed with
tuned IOPs. Do you want (a) reuse the existing omega and skip to the tuned GS
Opt/Freq stage, or (b) re-tune omega from scratch?" Allowed answers: `a` → go to
step 4 using that `.com` as `--template-input`; `b` → continue at step 2.

Every command below uses `"$SCRIPT"` and `$MOLECULE` as assigned in this step.
If the user asks for a `--mem` / `--nprocshared` override (default: omit both,
inherited from the source `.com` Link0 lines), resolve them once, here, and
reuse in every stage command below:

```bash
MEM=$(python3 -c 'import json,os;print(((json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("skills") or {}).get("gaussian_tuned_omega") or {}).get("mem",""))')
NPROCSHARED=$(python3 -c 'import json,os;print(((json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("skills") or {}).get("gaussian_tuned_omega") or {}).get("nprocshared",""))')
echo "$MEM $NPROCSHARED"
```

CHECK: both `$MEM` and `$NPROCSHARED` are non-empty.
ON FAIL (either is empty, or `MOLAGENT_EFFECTIVE_CONFIG` raises `KeyError`):
`molagent.json` has no `skills.gaussian_tuned_omega.mem`/`.nprocshared` entry —
ask the user for the literal values and pass them as `--mem <value>
--nprocshared <N>` instead of `"$MEM"`/`"$NPROCSHARED"`.

### 2. Write the omega-tuning single-point input

```bash
XTUNE=$("$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" xtune)

# dry run
python3 "$SCRIPT" \
  --stage prepare-tuning-input \
  --source "$OPT_LOG" \
  --xtune-script "$XTUNE" \
  --criterion Jn2 \
  --omega-bound 0.0,0.3

# once the dry-run CHECK below passes, write the file
python3 "$SCRIPT" \
  --stage prepare-tuning-input \
  --source "$OPT_LOG" \
  --xtune-script "$XTUNE" \
  --criterion Jn2 \
  --omega-bound 0.0,0.3 \
  --write
```

Only add `--mem "$MEM" --nprocshared "$NPROCSHARED"` (both variants of the
command above) if step 1 resolved an explicit override — otherwise the values
are inherited from `$OPT_LOG`'s Link0 lines.

The stage strips every job keyword (`SP`, `Opt`, `Freq`, `OptFreq`, `TD`, `TDA`,
`IRC`, `NMR`) from the source route and appends `SP`. Only the neutral
single-point input is written here; the N±1 calculations required by the tuning
criterion are the `xtune` program's job — never hand-build ion inputs in this
stage and never change `--charge` / `--multiplicity` to make them.

Pass `--method wB97XD --basis "6-31G(d,p)"` ONLY if the user asks to change the
level of theory; otherwise the source route's method/basis is preserved.

CHECK on the printed output:
- `Stage: prepare-tuning-input`;
- the printed `Commands / next-step commands` line is
  `python <xtune> -c Jn2 -b 0.0,0.3 ${MOLECULE}_opt_wt.com`;
- after `--write`, `${MOLECULE}_opt_wt.com` exists, its route starts with `#P`,
  contains `SP`, and contains no `Opt` / `Freq` / `TD` / `TDA` token;
- its charge/multiplicity line holds the ground-state values from the source.

ON FAIL (`ERROR: --source is required for stage prepare-tuning-input.`): supply
`--source`.
ON FAIL (`ERROR: Could not read coordinates from source. ...`): the source log
has no orientation block — supply a source that contains coordinates.
ON FAIL (`ERROR: Could not find a route in the source. Provide --method and
--basis.`): add `--method` and `--basis` (both are required together).
ON FAIL (`ERROR: Charge/multiplicity could not be read. Provide --charge and
--multiplicity.`): add `--charge` and `--multiplicity`.

### 3. User runs xtune — this skill does not run it

Give the user the printed xtune command verbatim and the note that job
submission is out of scope. Build any job script from `runner.slurm.*`,
`binaries.gaussian`, `binaries.gaussian_module`, `cluster.scratch_dir` — never
hardcode an account, a partition, or a `g16` path.

```bash
TUNED_GJF="${MOLECULE}_opt_wt-tuned.gjf"
ls -l "$TUNED_GJF"
grep -io "IOP(3/10[78][^)]*)" "$TUNED_GJF"
```

CHECK: the `*-tuned.gjf` exists and the grep prints BOTH a `3/107=` and a
`3/108=` value.
ON FAIL (file missing): stop — xtune has not finished. Do not proceed and do not
write an omega value yourself.
ON FAIL (only one of the two IOPs, or none): stop and report that the xtune run
did not converge to a tuned omega. Never invent, round, or copy an IOP value
from another molecule.
If the `3/107` and `3/108` values differ, ask the user verbatim: "xtune wrote
different values for IOP(3/107) and IOP(3/108). Use them as written?" Allowed
answers: `yes` → continue; `no` → stop and have the user re-run xtune.

### 4. Write the tuned GS Opt input

```bash
# dry run
python3 "$SCRIPT" \
  --stage prepare-tuned-opt \
  --tuned-gjf "$TUNED_GJF" \
  --source "$OPT_LOG" \
  --output-prefix "${MOLECULE}_tuned_opt"

# once the dry-run CHECK below passes, write the file
python3 "$SCRIPT" \
  --stage prepare-tuned-opt \
  --tuned-gjf "$TUNED_GJF" \
  --source "$OPT_LOG" \
  --output-prefix "${MOLECULE}_tuned_opt" \
  --write
```

Add `--mem "$MEM" --nprocshared "$NPROCSHARED"` (both variants) only if step 1
resolved an explicit override.

`--source` is optional; when given, its coordinates replace the ones in the
`*-tuned.gjf`. The stage strips job and `Geom=` keywords and appends `Opt`,
keeping the IOPs, method/basis, SCRF and Gen/GenECP blocks untouched.

CHECK on the printed output:
- `Stage: prepare-tuned-opt`;
- after `--write`, `${MOLECULE}_tuned_opt.com` exists;
- its route contains `Opt`, both `IOP(3/107=` and `IOP(3/108=` with the exact
  values from step 3, and no `Freq` token;
- if the warning `Removed Guess=Read because no matching checkpoint/--oldchk was
  available.` appears, that is expected when no `.chk` sits beside the
  `*-tuned.gjf`; relay it and continue. To keep `Guess=Read`, rerun with
  `--oldchk <file>.chk`.

ON FAIL (`ERROR: No complete tuned-omega IOP pair found. Need both
IOP(3/107=...) and IOP(3/108=...).`): the `*-tuned.gjf` is not a finished xtune
result — return to step 3.
ON FAIL (`ERROR: --tuned-gjf is required for stage prepare-tuned-opt.`): supply
`--tuned-gjf`.
ON FAIL (`ERROR: No coordinates available for tuned GS Opt input.`): add
`--source <converged opt>.log`.

Hand `${MOLECULE}_tuned_opt.com` to the user to run. Do NOT add `Freq` to it —
the tuned frequency is a separate job built in step 5.

### 5. Write the tuned GS Freq input — a SEPARATE job

Run only after the tuned GS Opt job has finished.

```bash
TUNED_OPT_LOG="${MOLECULE}_tuned_opt.log"
TUNED_OPT_COM="${MOLECULE}_tuned_opt.com"
grep -c "Normal termination" "$TUNED_OPT_LOG"

# dry run
python3 "$SCRIPT" \
  --stage prepare-tuned-freq \
  --tuned-opt-output "$TUNED_OPT_LOG" \
  --template-input "$TUNED_OPT_COM"

# once the dry-run CHECK below passes, write the file
python3 "$SCRIPT" \
  --stage prepare-tuned-freq \
  --tuned-opt-output "$TUNED_OPT_LOG" \
  --template-input "$TUNED_OPT_COM" \
  --write
```

Add `--mem "$MEM" --nprocshared "$NPROCSHARED"` (both variants) only if step 1
resolved an explicit override.

CHECK on the `grep -c` line: count ≥ 1.
ON FAIL: the tuned GS Opt job has not finished — stop and wait for it before
running the stage command.

`--template-input` is mandatory here — it is the only carrier of the tuned IOPs,
solvent and custom-basis blocks.

CHECK on the printed output:
- `Stage: prepare-tuned-freq`;
- exactly one of these notes: `Prepared checkpoint-based tuned GS Freq input with
  Geom=Check and Guess=Read.` (a `.chk` was found → the `.com` has no coordinate
  lines and its route carries `Geom=Check` + `Guess=Read`) or
  `Prepared explicit-coordinate tuned GS Freq input because no checkpoint was
  found.` (the `.com` carries one coordinate line per atom);
- the route contains `Freq`, both `IOP(3/107=` and `IOP(3/108=` identical to
  step 3, and no `Opt` token.

ON FAIL (`ERROR: --tuned-opt-output is required for stage prepare-tuned-freq.` /
`ERROR: --template-input is required so tuned IOPs/solvent/basis are
preserved.`): add the missing flag.
ON FAIL (`ERROR: No complete tuned-omega IOP pair found. ...`): the
`--template-input` is not the tuned `.com` — pass the file written in step 4.
ON FAIL (`ERROR: No tuned optimization checkpoint and no final geometry found;
cannot prepare tuned freq input.`): the Opt log has no orientation block and no
`.chk` — pass `--oldchk <file>.chk`, or rerun the tuned Opt.
ON FAIL (`ERROR: Charge/multiplicity could not be read. ...`): add `--charge`
and `--multiplicity`.

### 6. Check the tuned frequency result

Run only after the tuned GS Freq job has finished.

```bash
TUNED_FREQ_LOG="${MOLECULE}_tuned_freq.log"
grep -A1 "Frequencies --" "$TUNED_FREQ_LOG" | head -20
```

CHECK: read every value on the `Frequencies --` lines printed.
- If NONE is below `-20.0` cm⁻¹: the tuned geometry is a minimum → go to step 8.
- If ANY is below `-20.0` cm⁻¹: go to step 7.
ON FAIL (no `Frequencies --` line printed): the Freq job did not finish or
crashed — stop and wait for / rerun the tuned GS Freq job before re-checking.

Frequencies between `-20.0` and `0.0` cm⁻¹ are below this skill's significance
threshold; report them to the user but do not displace along them unless the
user lowers `--imag-threshold`.

### 7. Displace along the imaginary mode, then loop back

```bash
# dry run
python3 "$SCRIPT" \
  --stage fix-imag \
  --tuned-freq-output "$TUNED_FREQ_LOG" \
  --template-input "$TUNED_OPT_COM" \
  --imag-threshold -20.0 \
  --imag-index 1 \
  --direction +1 \
  --scale 1.0 \
  --output-prefix "$MOLECULE"

# once the dry-run CHECK below passes, write the file
python3 "$SCRIPT" \
  --stage fix-imag \
  --tuned-freq-output "$TUNED_FREQ_LOG" \
  --template-input "$TUNED_OPT_COM" \
  --imag-threshold -20.0 \
  --imag-index 1 \
  --direction +1 \
  --scale 1.0 \
  --output-prefix "$MOLECULE" \
  --write
```

Add `--mem "$MEM" --nprocshared "$NPROCSHARED"` (both variants) only if step 1
resolved an explicit override.

This writes a displaced tuned **Opt** input only — never `Opt Freq`. The
displaced geometry is explicit, so `%OldChk`, `Geom=` and `Guess=` are stripped
from its route by design; do not add them back.

CHECK on the printed output:
- `Stage: fix-imag`;
- after `--write`, `${MOLECULE}_imag<value>_plus_tuned_opt.com` exists (list
  the working directory with `ls ${MOLECULE}_imag*_plus_tuned_opt.com` to find
  the exact `<value>` the script computed), its route contains `Opt`, no
  `Freq`, and both tuned IOPs;
- the warning `For tuned omega, the imaginary-frequency fix generated tuned Opt
  input only. After running it, prepare a separate tuned Freq input again.` is
  printed — relay it.

ON FAIL (note `No significant imaginary frequency found; no displaced tuned Opt
input was generated.`): nothing was written; return to step 6 — the mode was
above `--imag-threshold`.
ON FAIL (`ERROR: Requested imaginary mode index N, but only K significant
imaginary mode(s) found.`): lower `--imag-index` to at most K.
ON FAIL (`ERROR: Could not read final geometry from tuned frequency output.`):
the freq log has no orientation block — rerun the tuned Freq job.
ON FAIL (`ERROR: Number of atoms does not match number of normal-mode
vectors.`): the freq log and the geometry disagree — the log is truncated or
from a different molecule; do not proceed.

If the first displacement re-converges to the same saddle point, ask the user
verbatim: "The +1 displacement returned to the same imaginary mode. Try the
opposite direction as well?" Allowed answers: `yes` → rerun this step with
`--direction both`; `no` → stop and report.

After the displaced tuned Opt job finishes, return to **step 5** and build a
fresh tuned GS Freq input from the new Opt output — using the SAME
`--template-input`, so the omega never changes. Repeat 5 → 6 → 7 until step 6
reports no frequency below `-20.0` cm⁻¹.

### 8. Emit the tuned-omega TDDFT command

```bash
python3 "$SCRIPT" \
  --stage tddft-command \
  --tuned-freq-output "$TUNED_FREQ_LOG" \
  --template-input "$TUNED_OPT_COM" \
  --excited-script ../gaussian-tddft/scripts/excited_state.py \
  --tddft-request "UV spectrum"
```

This stage writes no Gaussian input — it prints the `gaussian-tddft` command and
re-verifies that the template still carries both IOPs.

CHECK: `Stage: tddft-command`; the printed command contains
`--template-input ${MOLECULE}_tuned_opt.com`, `--tuned-omega` and `--write`; the
manifest's `tuned_iops` lists both IOP tokens with the step-3 values.
ON FAIL (`ERROR: --template-input is required so 2-4 can preserve tuned IOPs.`):
add `--template-input`.
ON FAIL (`ERROR: Provide --tuned-freq-output, --tuned-opt-output, or --source for
the optimized/frequency-checked tuned geometry.`): add one of those three flags.
ON FAIL (`ERROR: No complete tuned-omega IOP pair found. ...`): pass the tuned
`.com` from step 4 as `--template-input`.

Run the printed command from the `gaussian-tddft` skill directory, then continue
in that skill. Every downstream job must keep the same IOP pair; if any generated
route loses it, stop and report rather than retyping the omega.

## Defaults

| quantity | default | override |
|---|---|---|
| stage | `auto` (flag-dependent dispatch) | `--stage {prepare-tuning-input,prepare-tuned-opt,prepare-tuned-freq,fix-imag,tddft-command}` — always pass it |
| file writing | dry run, nothing written | `--write` |
| xtune criterion | `Jn2` | `--criterion` |
| xtune omega bound | `0.0,0.3` | `--omega-bound` |
| xtune program name | `xtune_g16_python3.py` (hardcoded — pass the resolved path) | `--xtune-script` |
| TDDFT builder path | `2-4_excited_state_calculation_v3.py` (hardcoded, stale — pass the real path) | `--excited-script` |
| TDDFT request string | `UV spectrum` | `--tddft-request` |
| GS symmetry policy | `none` — explicit `NoSymm` / `Symmetry=...` tokens are REMOVED so Gaussian uses its default symmetry handling | `--symmetry {preserve,nosymm,follow,loose}` or `--symmetry-keyword "Symmetry=(PG=D6h,Follow)"` |
| method / basis | inherited from the source or template route | `--method` + `--basis` (both together, tuning stage only) |
| charge / multiplicity | read from the source, then the template | `--charge`, `--multiplicity` |
| title | `Omega tuning input from <file>` / `Tuned-omega GS optimization from <file>` / `Tuned-omega GS frequency from <file>` | `--title` |
| `%chk` | `<output stem>.chk` | not overridable |
| `%oldchk` | `--oldchk`, else a `.chk` found beside the input or in the CWD, else omitted | `--oldchk` |
| `Guess=Read` in the tuned Opt route | kept only when `--oldchk` or a matching `.chk` exists; otherwise removed with a warning | `--oldchk <file>.chk` |
| significant imaginary threshold | `-20.0` cm⁻¹ | `--imag-threshold` |
| imaginary mode picked | `1` = most negative | `--imag-index` |
| displacement direction | `+1` | `--direction {-1,both}` |
| displacement scale | `1.0` × the Gaussian normal-mode vector | `--scale` |
| summary file | `<stage>_tuned_omega_summary.txt`, written only with `--write` | `--summary` |
| JSON manifest | not written | `--manifest-json <path>` (needs `--write`) |
| traceback on error | off (one-line `ERROR:`, exit code 2) | `--verbose` |

## Limits

- **Never invents, guesses, rounds, or transfers an omega / IOP value.** The only
  legal sources are an xtune `*-tuned.gjf` (`--tuned-gjf`) and a tuned
  `--template-input`. Both `IOP(3/107=)` and `IOP(3/108=)` must be present or the
  stage aborts.
- **Never runs xtune, never runs Gaussian, never submits, never monitors.** The
  user runs every job between the stages.
- **Never combines `Opt` and `Freq` in a tuned-omega job.** The tuned frequency
  is always a separate input built from the finished tuned Opt output.
- **The imaginary-frequency fix produces a tuned `Opt` input only**, never
  `Opt Freq`; a fresh tuned `Freq` input must be built afterwards (step 5).
- **Does not force `NoSymm` on ground-state tuned inputs.** The default
  `--symmetry none` removes explicit symmetry keywords. Do not add `NoSymm` by
  hand; use `--symmetry nosymm` if the user requires it.
- **Only imaginary frequencies below `-20.0` cm⁻¹ are treated as significant.**
  Anything in `(-20.0, 0.0)` produces no displaced input.
- **`--stage auto` dispatch is flag-order dependent** — it resolves, in this
  order, to `fix-imag` (with `--tuned-freq-output` + `--fix-imag`),
  `tddft-command` (with `--tuned-freq-output`, or with `--template-input` +
  `--tuned-opt-output`/`--source` + `--tddft-request`), `prepare-tuned-freq`
  (with `--tuned-opt-output`), `prepare-tuned-opt` (with `--tuned-gjf`), else
  `prepare-tuning-input`. Passing `--tuned-opt-output` together with a
  `--tddft-request` therefore SKIPS the frequency stage. Always pass `--stage`.
- **`--output` is ignored by the `fix-imag` stage**; its filenames are built from
  `--output-prefix` (or the freq-log stem) plus the mode frequency and direction.
- **`--manifest-json` is ignored without `--write`** (a dry-run warning is
  printed).
- **The script overwrites existing files of the same name without asking.**
  There is no `--force` and no overwrite guard. Before rerunning in a directory
  that already holds generated `.com` files, ask the user: "Files from a previous
  run exist (<names>). Overwrite them?" Allowed answers: `yes` → rerun; `no` →
  rerun with a different `--output-prefix`.
- **`--tuned-opt-output` and `--tuned-freq-output` are always parsed as Gaussian
  OUTPUT files**, whatever their suffix. Do not pass a `.com` to them.
- **Method/basis override requires both `--method` and `--basis`**, and applies
  only to the tuning-input stage. (For excited states / non-tuned imaginary
  frequencies, see "When to use" for the hand-off skill.)

## Failure modes

| symptom | cause | action |
|---|---|---|
| `ERROR: --source is required for stage prepare-tuning-input.` | no source flag | step 2 |
| `ERROR: Could not read coordinates from source. Provide an optimized Gaussian output or input with coordinates.` | source log has no orientation block | supply a source with coordinates; do not substitute another geometry |
| `ERROR: Could not find a route in the source. Provide --method and --basis.` | source has no `#` route line | pass `--method` AND `--basis` |
| `ERROR: Charge/multiplicity could not be read. Provide --charge and --multiplicity.` | charge/mult line unreadable in source and template | pass `--charge` and `--multiplicity` |
| `ERROR: --tuned-gjf is required for stage prepare-tuned-opt.` | missing xtune result | wait for xtune (step 3) |
| `ERROR: No complete tuned-omega IOP pair found. Need both IOP(3/107=...) and IOP(3/108=...).` | xtune did not converge, or the wrong file was passed as `--tuned-gjf` / `--template-input` | pass the real `*-tuned.gjf` or the tuned `.com`; never write an IOP value by hand |
| `ERROR: No coordinates available for tuned GS Opt input.` | `*-tuned.gjf` has no geometry and no `--source` | add `--source <converged opt>.log` |
| warning `Removed Guess=Read because no matching checkpoint/--oldchk was available.` | xtune wrote `Guess=Read` but no `.chk` exists | expected; relay it. Pass `--oldchk <file>.chk` to keep the guess |
| `ERROR: --tuned-opt-output is required for stage prepare-tuned-freq.` | missing tuned Opt log | run the tuned Opt job first |
| `ERROR: --template-input is required so tuned IOPs/solvent/basis are preserved.` | freq / fix-imag stage without a route donor | add `--template-input <tuned opt>.com` |
| `ERROR: No tuned optimization checkpoint and no final geometry found; cannot prepare tuned freq input.` | Opt log has no orientation block and no `.chk` found | pass `--oldchk <file>.chk`, or rerun the tuned Opt |
| `ERROR: Could not read final geometry from tuned frequency output.` | freq log truncated / crashed | rerun the tuned Freq job |
| `ERROR: Requested imaginary mode index N, but only K significant imaginary mode(s) found.` | `--imag-index` too large | set `--imag-index` ≤ K |
| `ERROR: Number of atoms does not match number of normal-mode vectors.` | freq log and geometry are from different systems, or the log is truncated | stop; do not displace |
| note `No significant imaginary frequency found; no displaced tuned Opt input was generated.` | all modes above `--imag-threshold` | geometry is acceptable → step 8 |
| `ERROR: --template-input is required so 2-4 can preserve tuned IOPs.` | `tddft-command` without a template | add `--template-input <tuned opt>.com` |
| `ERROR: Provide --tuned-freq-output, --tuned-opt-output, or --source for the optimized/frequency-checked tuned geometry.` | `tddft-command` with no geometry source | add one of the three flags |
| `ERROR: No Gaussian route section found in <path>` | the `.com`/`.gjf` has no `#` line | supply a valid prepared input from `gaussian-input-builder` |
| `ERROR: No coordinates available for explicit-coordinate Gaussian input.` | write-time geometry loss in non-checkpoint mode | supply a source with coordinates, or use `--oldchk` |
| `--manifest-json was not written because this is a dry run. Add --write to write files.` | manifest requested during the dry run | rerun with `--write` |
| a generated route lost `IOP(3/107=)` / `IOP(3/108=)` | wrong `--template-input` | stop and report; do not retype the omega value |
