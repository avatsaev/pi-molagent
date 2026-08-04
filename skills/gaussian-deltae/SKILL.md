---
name: gaussian-deltae
description: Build the Gaussian input files for a complex/fragment energy-difference calculation — interaction energy, binding energy, stabilization energy, complexation energy, fragmentation energy, ΔE, ΔH, ΔG of association, or a counterpoise (BSSE) corrected interaction energy. Takes one complex geometry (.xyz/.com/.gjf/.log/.out) plus fragment definitions and writes the complex job, the per-fragment jobs, a text summary, and a JSON manifest. Use when the user says "interaction energy", "binding energy", "stabilization energy", "complexation energy", "ΔE between complex and fragments", "dimer minus monomers", "BSSE", "counterpoise", or "CP correction". This skill only writes inputs; it never submits Gaussian and never computes the final energy difference — pair it with `gaussian-deltae-analysis`.
---

# gaussian-deltae

Produces, in the working directory: one Gaussian `.com` for the complex, one
`.com` per fragment (or a single `Counterpoise=N` `.com`), a workflow summary
`.txt`, and a manifest `.json` that `gaussian-deltae-analysis` consumes.

Definition implemented: `ΔE = E(complex) − Σ_i factor_i × E(fragment_i)`.

## When to use

- User asks for interaction / binding / stabilization / complexation /
  fragmentation energy, ΔE, ΔH, or ΔG between a complex and its parts.
- User asks for BSSE / counterpoise / CP-corrected interaction energy.
- Do NOT use when:
  - the system has only one molecule and no fragments → use `gaussian-sp`.
  - the Gaussian jobs have already run and the user wants the final number →
    use `gaussian-deltae-analysis`.
  - the user wants a plain optimization or frequency job → use `gaussian-freq`.
  - the user wants a torsion/PES scan → use `gaussian-scan`.
  - the input geometry has not been validated (unknown charge, broken
    connectivity, unclear number of molecules) → run `gaussian-structure-check`
    first, then come back here.

## Dependencies

This skill's script is stdlib-only and writes text files; it runs anywhere.
The environment facts below are needed for the **generated inputs** and for the
Gaussian run that happens after this skill, and must come from `molagent.json`.

| need | molagent.json key | resolved via |
|---|---|---|
| Gaussian executable (for the later run, not for this script) | `binaries.gaussian` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" gaussian` |
| scheduler + submission settings (for the later run) | `runner.mode`, `runner.slurm.{account,default_partition,qos,submitter}` | `lib/molagent_runner.py` |
| Gaussian scratch dir (`GAUSS_SCRDIR`) for the later run | `cluster.scratch_dir` | `molagent_config.scratch_dir()` |
| `%mem` / `%nprocshared` written into every generated `.com` | `skills.gaussian_deltae.mem`, `skills.gaussian_deltae.nprocshared` | read from `$MOLAGENT_EFFECTIVE_CONFIG` with the `python3 -c` command in step 8 and pass the result as `--mem` / `--nprocshared` (the script's built-in defaults are hardcoded — see Defaults) |

## Inputs / outputs

**Inputs**

| item | form |
|---|---|
| complex geometry | `--complex-output <file>.log`/`.out` (optimized complex, final geometry is used) OR `--complex-input <file>.xyz`/`.com`/`.gjf` |
| fragment definition | `--fragment "LABEL:1-40,55"` (1-based atom indices in the complex atom order, repeatable) and/or `--fragment-file "LABEL=frag.xyz"` (repeatable) |
| optional route source | `--template-input <file>.com` (route + post-coordinate blocks reused) |

No other suffix is accepted. `.xyz`, `.com`, `.gjf`, `.log`, `.out` only.

**Outputs** (in the working dir; `BASE` = `--output-prefix`, else the sanitized
stem of the complex source file)

| mode | files |
|---|---|
| all modes | `BASE_deltaE_workflow_summary.txt`, `BASE_deltaE_manifest.json` |
| `same-geometry` | `BASE_deltaE_complex_sp.com` (or `_complex_opt.com` with `--thermo`), `BASE_deltaE_<LABEL>_sp.com` per fragment |
| `complex-opt-fragment-sp` | `BASE_deltaE_complex_opt.com`, `BASE_deltaE_<LABEL>_sp.com` per fragment |
| `optimized-fragments` | `BASE_deltaE_complex_opt.com`, `BASE_deltaE_<LABEL>_opt.com` per retained fragment |
| `counterpoise` | `BASE_counterpoise.com` only (single job, no separate fragment jobs) |

## Procedure

### 1. Pick the mode from the user's words

Match the user's request against this table. The mode is a required decision;
do not default silently.

| user says | `--mode` |
|---|---|
| "interaction energy at the complex geometry", "frozen fragments", "same geometry" | `same-geometry` |
| "optimize the complex but do single points for the fragments/molecules" | `complex-opt-fragment-sp` |
| "binding energy relative to optimized/relaxed isolated molecules" | `optimized-fragments` |
| "BSSE", "counterpoise", "CP correction", "basis-set superposition error" | `counterpoise` |

CHECK: exactly one of the four mode strings has been selected.
ON FAIL: ask the user verbatim: "Which energy do you want? (a) interaction
energy with fragments frozen at the complex geometry, (b) complex optimized +
fragments single-point, (c) binding energy vs. separately optimized isolated
fragments, (d) counterpoise/BSSE-corrected interaction energy." Allowed
answers: `a`, `b`, `c`, `d`. Do not proceed without an answer.

Counterpoise is never added on your own initiative. If the user did not use one
of the BSSE words, do not select `counterpoise` and do not pass `--bsse` or
`--counterpoise`.

### 2. Choose the complex source flag

```bash
ls -l <complex_file>
```

- Complex geometry comes from a finished Gaussian optimization → use
  `--complex-output <file>.log`.
- Complex geometry is a structure file or an unrun input → use
  `--complex-input <file>.xyz|.com|.gjf`.

CHECK: the file exists and its suffix is one of `.xyz .com .gjf .log .out`.
ON FAIL (missing file): stop and ask the user for the path.
ON FAIL (other suffix): stop and tell the user to convert to `.xyz`, or run
`gaussian-structure-check` on it first. Do not convert silently.

In `complex-opt-fragment-sp` mode with `--complex-input`, the fragment SP
geometries are taken from the supplied (unoptimized) geometry. If the user
wants strict fragment SPs at the *optimized* complex geometry, run the complex
optimization first, then rerun this skill with `--complex-output`.

### 3. Fix method / basis / solvent for ALL components

Every energy in the ΔE must use the same method, basis, solvent model,
dielectric, custom basis/ECP, and tuned-ω IOPs. The script applies one route to
the complex and to every fragment — never hand-edit one generated `.com` to a
different level of theory.

- Source has no Gaussian route (any `.xyz`, or a `.log` with no usable route)
  → both `--method` and `--basis` are mandatory.
- Custom basis / ECP / SCRF Read blocks → pass `--template-input <template>.com`
  so the post-coordinate blocks are reused instead of duplicated.
- Gas phase → pass nothing (or `--solvent none`).
- Named solvent → `--solvent water --scrf-model IEFPCM`.
- Custom dielectric → `--scrf-model IEFPCM --eps 3.0` (writes `SCRF=(model,Read)`
  plus an `Eps=` post line).

CHECK: `--method` and `--basis` are either both present or both absent.
ON FAIL: the script raises `Both --method and --basis are required when
overriding method/basis.` — ask the user for the missing one. If neither is
available and the source has no route, ask: "Which functional/method and which
basis set should be used for every component?" Do not invent a level of theory.

### 4. Define the fragments

Preference order — use the first that applies:

1. User supplied separate fragment structure files AND mode is
   `optimized-fragments`:
   ```bash
   --fragment-file A=fragA.xyz --fragment-file B=fragB.xyz
   ```
2. User supplied atom ranges, or the fragments are identifiable in the complex:
   ```bash
   --fragment "A:1-40" --fragment "B:41-56,78,80-86"
   ```
   Indices are 1-based and follow the atom order of the complex file
   (for `--complex-output`, the atom order of the last geometry block).
   Non-contiguous lists are allowed and are required for interleaved numbering.
3. Nothing supplied → produce a proposal only, with `--auto-detect-fragments`
   in the dry run of step 6.

CHECK: the number of fragments is ≥ 2.
ON FAIL (1 fragment): stop. A one-fragment setup gives
`ΔE = E(complex) − E(the same complex)` = meaningless. Ask the user for
explicit atom lists, e.g. `--fragment "frag1:2-12,18" --fragment
"frag2:1,13-17,19-24"`. This applies especially to π-stacked or close-contact
complexes, where the distance rule merges the molecules into one component.

Counterpoise extra requirements (mode `counterpoise` only):
- `--fragment-file` is forbidden; atom ranges only.
- Every atom of the complex must appear in exactly one fragment — no gaps, no
  overlaps.

### 5. Set charge and multiplicity per component

Defaults are complex charge/multiplicity from the source file, and `0 1` for
every fragment. Do not assume every fragment is a neutral singlet.

```bash
--complex-charge 0 --complex-multiplicity 1 \
--fragment-charge A=0 --fragment-multiplicity A=1 \
--fragment-charge B=-1 --fragment-multiplicity B=2
```

CHECK: the sum of the fragment charges equals the complex charge.
ON FAIL: ask the user: "The fragment charges (<list>) do not sum to the complex
charge (<value>). What are the correct per-fragment charge and multiplicity?"
Allowed answers: explicit `LABEL=charge` / `LABEL=multiplicity` values. If the
fragment's chemistry is unclear, run `gaussian-structure-check` on that fragment
before continuing.

### 6. Dry run — nothing is written without `--write`

Run every command in this skill from the working directory that holds the
complex source file (`--complex-output`/`--complex-input` target) — that
directory is where all outputs land. `$MOLAGENT_PKG_ROOT` is an environment
variable already set by the runner (do not assign it yourself); the script is
invoked by its full path so cwd never has to be the skill's own directory.

Run exactly the intended command WITHOUT `--write`:

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/gaussian-deltae/scripts/deltae_workflow.py" \
  --complex-output complex_opt.log \
  --fragment "A:1-40" \
  --fragment "B:41-80" \
  --mode same-geometry \
  --method wB97XD \
  --basis "6-31G(d,p)"
```

(Auto-detection proposal variant: replace the `--fragment` lines with
`--auto-detect-fragments`.)

CHECK: the printed summary ends with `No files written because --write was not
used.`, the `Fragments` block lists ≥ 2 fragments, and every planned job's
`route:` line shows the same method/basis/SCRF.
ON FAIL (`ERROR: ...` printed): read the message and go to the Failure modes
table.
ON FAIL (routes differ between complex and fragments): stop and report — do not
patch the generated files.

### 7. Get explicit fragment confirmation from the user

Show the `Fragments` block from the dry-run summary verbatim and ask:

"These are the fragment atom ranges I will use: <block>. Confirm they are
correct?" Allowed answers: `yes` → go to step 8; `no` + corrected ranges → go
back to step 4 and rerun step 6.

CHECK: the user answered `yes` to the exact ranges shown.
ON FAIL: do not run step 8. Auto-detected ranges must never be written to
production without this confirmation.

### 8. Write the production inputs

First resolve `%mem` / `%nprocshared` from `molagent.json` (same working
directory as step 6):

```bash
MEM=$(python3 -c "import json,os;c=json.load(open(os.environ['MOLAGENT_EFFECTIVE_CONFIG']));print((c.get('skills') or {}).get('gaussian_deltae',{}).get('mem',''))")
NPROCSHARED=$(python3 -c "import json,os;c=json.load(open(os.environ['MOLAGENT_EFFECTIVE_CONFIG']));print((c.get('skills') or {}).get('gaussian_deltae',{}).get('nprocshared',''))")
```

CHECK: both `$MEM` and `$NPROCSHARED` are non-empty.
ON FAIL: ask the user for `%mem` and `%nprocshared` explicitly. Do not fall
back to the script's hardcoded `24GB` / CPU-count defaults for a job that will
actually be submitted (see Defaults).

Rerun the step-6 command with `--confirm-fragments --write` appended, plus the
resolved resource flags:

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/gaussian-deltae/scripts/deltae_workflow.py" \
  --complex-output complex_opt.log \
  --fragment "A:1-40" \
  --fragment "B:41-80" \
  --mode same-geometry \
  --method wB97XD \
  --basis "6-31G(d,p)" \
  --mem "$MEM" \
  --nprocshared "$NPROCSHARED" \
  --confirm-fragments \
  --write
```

Counterpoise variant (same flags, one output file):

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/gaussian-deltae/scripts/deltae_workflow.py" \
  --complex-output complex_opt.log \
  --fragment "A:1-40" --fragment "B:41-80" \
  --mode counterpoise \
  --method wB97XD --basis "6-31G(d,p)" \
  --mem "$MEM" --nprocshared "$NPROCSHARED" \
  --confirm-fragments --write
```

Thermochemistry variant (only when the user asked for ZPE / ΔH / ΔG / thermal
correction / 0 K corrected energy): append `--thermo gibbs` (or `zpe`,
`enthalpy`, `all`).

CHECK: stdout contains `Wrote summary:`, `Wrote manifest:`, and one
`Wrote input:` line per planned job.
ON FAIL (`Refusing to write production inputs until fragments are confirmed`):
add `--confirm-fragments`.
ON FAIL (`Refusing to overwrite existing file`): ask the user "Files from a
previous run exist (<name>). Overwrite them?" Allowed answers: `yes` → rerun
with `--force`; `no` → rerun with a different `--output-prefix`.

### 9. Verify the written files

```bash
ls -l *_deltaE_manifest.json *_deltaE_*.com *_counterpoise.com 2>/dev/null
grep -c "" *_deltaE_workflow_summary.txt
```

CHECK, in the generated `.com` files:
- every file has a `#P` route line, a blank line, a title, a blank line, and a
  charge/multiplicity line;
- the counterpoise file's charge/multiplicity line has `2 × (1 + N_fragments)`
  integers (complex first, then each fragment, e.g. `0 1 0 1 0 1` for a neutral
  singlet dimer) and every atom line carries a `Sym(Fragment=N)` label;
- if any route still contains `geom=connectivity`, a connectivity block with one
  line per atom, numbered `1..N`, is present after the coordinates.

ON FAIL on any of these: stop and report the file and the defect. Do not repair
a generated `.com` by hand — rerun the script with corrected flags.

Read the `Notes` section of the summary and relay to the user every line that
starts with `Warning:` or mentions `removed geom=connectivity` /
`removed dangling connectivity block`.

### 10. Hand the jobs off to Gaussian — this skill does not submit

Tell the user which `.com` files must be run and that all of them must complete
before analysis. Build the job script from `runner.slurm.*`, `binaries.gaussian`
and `cluster.scratch_dir` (never hardcode an account, partition, or `g16` path).

CHECK: one Gaussian `.log`/`.out` exists per generated `.com`.
ON FAIL: stop; the analysis step cannot run on a partial set.

### 11. Post-run checks, then analysis

For each completed output:

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/gaussian-parse-output/scripts/parse_output.py" <job>.log
```

CHECK: normal termination, and — for any `Opt Freq` job — no imaginary
frequency below `-20 cm^-1`.
ON FAIL (imaginary frequency present on an optimized complex or optimized
fragment): route that output through `gaussian-fix-imag`, rerun the displaced
`Opt Freq`, and re-check. Do not compute ΔG/ΔH from a structure with a
significant imaginary frequency unless the user explicitly says it is a
transition state. Fragment SP jobs extracted from the complex are not
stationary points — do not frequency-check them.

Then hand off:

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/gaussian-deltae-analysis/scripts/deltae_analysis.py" \
  --manifest BASE_deltaE_manifest.json
```

CHECK: the analysis reports a ΔE for every manifest job.
ON FAIL: report the missing job label; do not compute a partial ΔE by hand.

## Defaults

| quantity | default | override |
|---|---|---|
| mode | `same-geometry` | `--mode {optimized-fragments,same-geometry,complex-opt-fragment-sp,counterpoise}` (or `--bsse` / `--counterpoise`, both aliases of `counterpoise`) |
| thermochemistry | `none` — electronic energies only, no `Freq` | `--thermo {zpe,enthalpy,gibbs,all}` |
| fragment-only frequencies | off | `--freq-fragments-only` |
| solvent | gas phase | `--solvent <name>` / `--eps <value>` |
| SCRF model | `IEFPCM` | `--scrf-model {IEFPCM,PCM,CPCM,SMD}` |
| complex charge / multiplicity | read from the complex source file | `--complex-charge`, `--complex-multiplicity` |
| fragment charge / multiplicity | `0` / `1` | `--fragment-charge L=q`, `--fragment-multiplicity L=m` |
| `%mem` | `24GB` (hardcoded — pass the config value) | `--mem` |
| `%nprocshared` | `min(8, CPU count of the machine running the script)` (hardcoded — pass the config value) | `--nprocshared` |
| dedup of optimized fragments | ON — identical connectivity signatures collapse to one job with `factor = n` | `--no-deduplicate-identical-fragments` |
| dedup of fragment SP jobs | OFF | `--deduplicate-sp-exact` (collapses only bit-identical geometries) |
| file writing | dry run, nothing written | `--write` |
| overwriting | refused | `--force` |
| extra route keywords | none | `--extra-keyword <kw>` (repeatable) |
| output base name | sanitized stem of the complex source file | `--output-prefix` |
| summary / manifest path | `BASE_deltaE_workflow_summary.txt` / `BASE_deltaE_manifest.json` | `--summary`, `--manifest-json` |

Job type produced per mode (not overridable):

| mode | complex job | fragment job |
|---|---|---|
| `same-geometry` | `SP`, or `Opt Freq` with `--thermo` | `SP` |
| `complex-opt-fragment-sp` | `Opt`, or `Opt Freq` with `--thermo` | `SP` |
| `optimized-fragments` | `Opt`, or `Opt Freq` with `--thermo` | `Opt`, or `Opt Freq` with `--thermo` or `--freq-fragments-only` |
| `counterpoise` | one `SP Counterpoise=N` job | none |

## Limits

- **Never mix levels of theory** across complex and fragments; never hand-edit a
  generated `.com` to change method/basis/solvent.
- **Never keep `geom=connectivity` without a matching connectivity block**, and
  never copy the full-complex connectivity block into an extracted fragment
  (different atom count and numbering). The script enforces both; do not
  reintroduce them manually.
- **Do not deduplicate fragment SP jobs by connectivity.** Chemically identical
  molecules `A1, A2, A3` inside a complex have different conformations;
  same-geometry ΔE needs one SP per instance.
- **`--thermo` in `same-geometry` mode** upgrades only the complex to
  `Opt Freq`; extracted fragment frequencies are not meaningful.
  **`--thermo` in `complex-opt-fragment-sp` mode** is not a complete ΔG/ΔH
  cycle. For a true thermochemical binding free energy, use
  `--mode optimized-fragments`.
- **`--freq-fragments-only` alone is insufficient** for any Δ thermochemical
  quantity — the complex also needs frequency corrections.
- **`%mem` and `%nprocshared` defaults are hardcoded in the script** and the
  `%nprocshared` default is derived from the CPU count of whatever machine runs
  the script (a login node in most cases). Always pass `--mem` and
  `--nprocshared` from `molagent.json`.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `ERROR: Provide --complex-input or --complex-output.` | no complex source flag | add the flag chosen in step 2 |
| `ERROR: Unsupported file type for <path>. Use .xyz, .com/.gjf, .log/.out.` | wrong suffix | convert / run `gaussian-structure-check`; do not rename the file |
| `ERROR: No Gaussian route section found in <path>.` | `.com`/`.gjf` has no `#` line | supply `--method` and `--basis`, or a `--template-input` with a route |
| `ERROR: Could not find charge/multiplicity line in <path>.` | malformed Gaussian input | ask the user to fix the source file |
| `ERROR: No usable geometry found in Gaussian output <path>.` | log has no Standard/Input/Z-Matrix orientation block (job crashed early) | check the Gaussian job finished; rerun it |
| `ERROR: Unsupported or malformed atom symbol '<s>' in <path>.` | element symbol not recognized (only `X` and `Bq` are accepted as dummy/ghost) | fix the symbol in the source; never let atoms be dropped silently |
| `ERROR: No fragments were specified.` | no `--fragment`, `--fragment-file`, or `--auto-detect-fragments` | go back to step 4 |
| `ERROR: Fragment range must look like A:1-10,15 or A=1-10.` | missing label or separator | rewrite the range with a `LABEL:` prefix |
| `ERROR: Atom index <n> is outside 1..<N>.` | range refers to atoms not in the complex | recount atoms in the complex source; fix the ranges |
| `ERROR: Refusing to write production inputs until fragments are confirmed.` | `--write` without `--confirm-fragments`/`--force` | complete step 7, then add `--confirm-fragments` |
| `ERROR: Auto-detection found only one fragment; refusing to write production inputs.` | distance rule merged close-contact / π-stacked molecules | supply explicit non-contiguous `--fragment` lists; `--force` will not help |
| `ERROR: Counterpoise requires every atom in exactly one fragment. Missing atoms: <ranges>` | incomplete coverage | add the listed atoms to a fragment |
| `ERROR: Atom <n> appears in more than one fragment.` | overlapping ranges | remove the duplicate index |
| `ERROR: Counterpoise mode requires atom ranges from the complex, not separate fragment files.` | `--fragment-file` in counterpoise mode | convert the fragment files to atom ranges of the complex |
| `ERROR: Both method and basis are required when overriding method/basis.` | only one of `--method`/`--basis` given | supply both |
| `ERROR: No route/method-basis found. Provide --method and --basis...` | `.xyz` source with no route | supply both `--method` and `--basis` |
| `ERROR: Refusing to overwrite existing file <path>. Use --force to overwrite.` | previous run's files present | ask the user; then `--force` or a new `--output-prefix` |
| summary note `removed geom=connectivity ...` | route asked for connectivity but no valid block exists for that molecule | expected and correct; relay the note, change nothing |
| summary note `Warning: same-geometry fragment frequencies ...` | `--thermo` with `--mode same-geometry` | relay; if the user wants a real ΔG cycle, switch to `--mode optimized-fragments` |
| summary note `Warning: complex-opt-fragment-sp with thermochemistry ...` | incomplete thermochemical cycle | relay; switch to `--mode optimized-fragments` if a true ΔG/ΔH is wanted |
| a fragment job in the manifest has `factor: n > 1` | identical-fragment dedup collapsed `n` copies to one representative | leave it; `gaussian-deltae-analysis` multiplies by `factor` |
| imaginary frequency in an optimized complex/fragment `.log` | structure is not a minimum | `gaussian-fix-imag` → rerun `Opt Freq` → re-check with `gaussian-parse-output` |
