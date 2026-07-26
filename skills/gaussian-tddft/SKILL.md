---
name: gaussian-tddft
description: Build Gaussian TDDFT / TDA excited-state input files from an optimized Gaussian log, a prepared .com, or a checkpoint. Covers vertical UV-Vis absorption spectra, singlet-only / triplet-only / 50-50 vertical states, excited-state optimizations (S1, S2, T1, Tn), excited-state Freq and Opt Freq, and adiabatic excitation energies (with a matching ground-state Opt reference). Use when the user says "TDDFT", "TD-DFT", "TDA", "UV spectrum", "UV-Vis", "absorption spectrum", "excited states", "singlet excited states", "triplet excited states", "vertical excitation energy", "optimize S1", "optimize T1", "S1 frequency", "S1 opt freq", "excited-state optimization", or "adiabatic excitation energy". This skill only writes inputs; it never runs Gaussian, never submits jobs, never tunes omega, and never parses spectra — pair it with `gaussian-tddft-analysis`.
---

# gaussian-tddft

Produces, in the working directory: one Gaussian `.com` per requested excited
state / job, optionally one ground-state `Opt` `.com` for adiabatic reference, a
compact `.txt` summary, and an optional `.json` plan. Nothing is written without
`--write`.

Script: `scripts/excited_state.py` (Python 3 stdlib only). Run every command in
this file with cwd = the `gaussian-tddft/` skill directory; sibling-skill
scripts (`gaussian-fix-imag`, `gaussian-parse-output`, `gaussian-tddft-analysis`)
are invoked with `../<that-skill>/scripts/<file>.py` from that same cwd.

## When to use

- User asks for TDDFT / TD-DFT / TDA, a UV-Vis or absorption spectrum, vertical
  excitation energies, singlet or triplet excited states, or `50-50`.
- User asks to optimize or run a frequency on an excited state (`S1`, `S2`,
  `T1`, `Tn`), or asks for an adiabatic excitation energy / 0-0 style workflow.
- Do NOT use when:
  - the Gaussian TDDFT job has already run and the user wants the spectrum,
    excitation energies, orbital contributions, or plots → `gaussian-tddft-analysis`.
  - the user wants tuned ω (IOP(3/107)/IOP(3/108) values) → run
    `gaussian-tuned-omega` FIRST, then come back here (see step 2).
  - the user wants a ground-state optimization or ground-state frequency job →
    `gaussian-freq` / `gaussian-input-builder`.
  - the source frequency output has imaginary frequencies → `gaussian-fix-imag`
    first (see step 3).
  - the geometry has never been validated (unknown charge/multiplicity, broken
    connectivity, unclear molecule count) → `gaussian-structure-check` first.
  - the user wants an interaction/binding energy → `gaussian-deltae`.
  - the user wants a torsion/PES scan → `gaussian-scan`.

## Dependencies

`scripts/excited_state.py` is stdlib-only and writes text files; it runs
anywhere, including a login node. The environment facts below are needed for the
**generated inputs** and for the Gaussian run that happens after this skill, and
must come from `molagent.json`.

| need | molagent.json key | resolved via |
|---|---|---|
| Gaussian executable (for the later run, not for this script) | `binaries.gaussian` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" gaussian` |
| `module load` line for Gaussian in the job script | `binaries.gaussian_module` | `lib/molagent_runner.py` |
| scheduler + submission settings (for the later run) | `runner.mode`, `runner.slurm.{account,default_partition,qos,submitter}` | `lib/molagent_runner.py` |
| Gaussian scratch dir (`GAUSS_SCRDIR`) for the later run | `cluster.scratch_dir` | `molagent_config.scratch_dir()` |
| `%mem` / `%nprocshared` written into every generated `.com` | `skills.gaussian_tddft.mem`, `skills.gaussian_tddft.nprocshared` | pass explicitly as `--mem` / `--nprocshared` (the script's built-in defaults are hardcoded — see Limits) |

## Inputs / outputs

**Inputs** — exactly one source flag, chosen in step 1.

| item | flag | form |
|---|---|---|
| optimized Gaussian output (preferred) | `--optimized-output` (alias `--optimized-log`) | `.log` / `.out`; geometry taken from the LAST `Standard orientation` block (fallback `Input orientation`, then `Z-Matrix orientation`) |
| prepared Gaussian input | `--input-com` | `.com` / `.gjf` |
| checkpoint | `--oldchk` | `.chk`; REQUIRES `--template-input` or `--input-com` |
| route + post-coordinate blocks (Gen/GenECP/ECP/SCRF Read/tuned IOPs) | `--template-input` | `.com` / `.gjf` |
| existing same-level GS optimized reference (adiabatic only) | `--gs-reference-output` | `.log` / `.out` |

**Outputs** (working dir; `BASE` = `--output-prefix`, else the sanitized stem of
the source file with a trailing `_final_geometry` removed)

| file | when |
|---|---|
| `BASE_<label>.com` — one per generated job | with `--write` |
| `BASE_gs_reference_opt.com` | adiabatic mode with no confirmed same-level GS reference |
| `BASE_excited_state_summary.txt` | with `--write`, or with `--summary-output` |
| `BASE_<label>.chk` (referenced as `%chk` inside each `.com`) | with `--write` |
| JSON plan | only with `--json-output <path>` |

`<label>` is built by the script:

| job shape | label | example file |
|---|---|---|
| rooted (Root=n) | `<td\|tda>_<S\|T><root>_<job>` | `mol_td_S1_opt.com` |
| vertical, no root | `<td\|tda>_<singlets\|triplets\|5050>_n<NStates>_vertical` | `mol_td_singlets_n30_vertical.com` |
| adiabatic GS reference | `gs_reference_opt` | `mol_gs_reference_opt.com` |

## Procedure

### 1. Pick the source flag

```bash
ls -l <source_file>
```

Apply the first rule that matches:

| condition | flags |
|---|---|
| a finished ground-state `Opt` or `Opt Freq` `.log`/`.out` exists | `--optimized-output <file>.log` |
| the above AND the original input used Gen / GenECP / custom ECP / `SCRF=(...,Read)` / tuned-ω IOPs | `--optimized-output <file>.log --template-input <file>.com` |
| no usable log, but a valid `.chk` exists and the user wants `Geom=Check Guess=Read` | `--oldchk <file>.chk --template-input <file>.com` |
| only a prepared, not-yet-run `.com` exists | `--input-com <file>.com` |

CHECK: exactly one of `--optimized-output`, `--oldchk`, `--input-com` is in the
command, and the file exists.
ON FAIL (none given): the script prints `ERROR: Provide --input-com,
--optimized-output, or --oldchk.` — go back to this table.
ON FAIL (`--oldchk` without a template): the script prints `ERROR: --oldchk mode
requires --template-input or --input-com so method/basis/title/charge can be
copied.` — add `--template-input <file>.com`.

If only `--input-com` is available, ask the user verbatim: "This structure has
not been optimized. For production TDDFT the ground state should be optimized
and frequency-checked first. Do you want (a) prepare the ground-state
optimization first, or (b) run vertical TDDFT on this raw geometry anyway?"
Allowed answers: `a` → hand off to `gaussian-input-builder` / `gaussian-freq`
and stop; `b` → continue.

With `--input-com` the script automatically looks for `<stem>.log`, `<stem>.out`,
`<stem>_opt.log`, `<stem>_opt.out`, `<stem>_optfreq.log`, `<stem>_optfreq.out`
and takes the final geometry from the first one found. Pass
`--no-related-output` only if the user explicitly wants the coordinates written
in the `.com` itself.

### 2. Tuned-ω gate — decide BEFORE anything else

Run this on the route source (`--template-input` file if you have one, else the
`--optimized-output` log):

```bash
grep -i "IOP(3/10[78]" <route_source_file>
```

| user asked for tuned ω? | grep finds both `IOP(3/107=` and `IOP(3/108=` | action |
|---|---|---|
| no | — | continue to step 3, do not pass `--tuned-omega` |
| yes | yes | pass `--template-input <that file>` and `--tuned-omega`; continue |
| yes | no | STOP |

ON STOP: tell the user: "Tuned ω was requested but the template route has no
IOP(3/107=)/IOP(3/108=) values. This skill never invents IOP values. Run
`gaussian-tuned-omega` first (tuning input → xtune → tuned GS Opt → tuned GS
Freq), then rerun this skill with `--template-input <tuned GS Opt .com>`."
Do not continue. Do not write IOP numbers yourself.

CHECK after any later step that produces routes: every generated route contains
both `IOP(3/107=` and `IOP(3/108=` when `--tuned-omega` was used.
ON FAIL: stop and report — the template did not carry the IOPs through.

### 3. Imaginary-frequency gate

```bash
grep -c "Frequencies --" <source>.log
grep -A1 "Frequencies --" <source>.log | head -20
```

The script treats ANY frequency `< 0.0 cm^-1` as imaginary (there is no
`-20 cm^-1` tolerance here) and aborts with
`ERROR: Source frequency output contains N imaginary frequency/frequencies ...`.

| condition | action |
|---|---|
| source log has no `Frequencies --` lines | continue; the gate cannot fire |
| all frequencies ≥ 0.0 | continue |
| any frequency < 0.0 | STOP and ask the user |

ON STOP, ask verbatim: "The source frequency output contains N imaginary
frequency/frequencies (most negative <value> cm^-1). This is not a minimum. Do
you want (a) fix the geometry first with `gaussian-fix-imag`, re-optimize,
re-check, then run TDDFT, or (b) proceed anyway for a test?" Allowed answers:
`a` → run

```bash
python3 ../gaussian-fix-imag/scripts/fix_imaginary.py --freq-output <source>.log --write
```

then rerun the corrected `Opt Freq` job and restart this skill at step 1;
`b` → add `--allow-imaginary-source` to every command below.

Never add `--allow-imaginary-source` without an explicit user `b`.

### 4. Fix the job type, manifold, and roots — always pass them explicitly

Do not rely on `--request` parsing for production commands. Set `--job`,
`--manifold`, and exactly one of `--roots` / `--nstates` from these tables, and
keep `--request` as a short label only.

Job type:

| user says | `--job` |
|---|---|
| "UV spectrum", "UV-Vis", "absorption spectrum", "vertical excitation", "TDDFT", "excited states" | `vertical` |
| "optimize S1", "excited-state optimization", "relax S1/T1" | `opt` |
| "S1 frequency", "excited-state frequency" (geometry already ES-optimized) | `freq` |
| "S1 opt freq", "optimize and do frequency" | `optfreq` |
| "adiabatic excitation energy", "adiabatic" | `opt` plus `--adiabatic` (see step 5) |

Manifold:

| user says | `--manifold` |
|---|---|
| "UV-Vis", "absorption", "singlet states", nothing specific | `singlets` |
| "triplet states", "T1", "Tn" | `triplets` |
| "both singlet and triplet", "50-50" | `both` |

Theory: default is `TD`. Add `--tda` ONLY if the user said "TDA" or
"Tamm-Dancoff".

Roots and NStates — apply the first matching rule:

| condition | flags | resulting TD option |
|---|---|---|
| vertical, user gave no state count | `--manifold singlets` (no `--roots`, no `--nstates`) | `TD=(Singlets,NStates=30)` |
| vertical, user gave N states | `--manifold <m> --nstates N` | `TD=(<Manifold>,NStates=N)` |
| one root n, no explicit count | `--manifold <m> --roots n` | `NStates = n + 3`, `Root=n` |
| k roots of one manifold, no explicit count | `--manifold <m> --roots n1,n2,n3` | common `NStates = max(n) + 3` for all k jobs |
| any root with an explicit count | `--roots n --nstates N` | `NStates = max(N, n)` |
| root job, `--manifold both` | `--manifold both --roots n` | TWO jobs: `TD=(Singlets,...,Root=n)` and `TD=(Triplets,...,Root=n)` |

CHECK: `--roots` values are positive integers, comma or space separated.
ON FAIL: `ERROR: Could not parse root/state value '<x>'. Use integers such as
1,2,3.` or `ERROR: Root/state indices must be positive integers.` — fix the list.
ON FAIL: `ERROR: --nstates must be positive.` — supply an integer ≥ 1.

Hard rule: never generate `TD=(50-50,...,Root=n)`. Gaussian's 50-50 output
interleaves singlet and triplet numbering (S1 can be printed as
`Excited State 5`), so a 50-50 root is ambiguous. `--manifold both` with roots
is automatically split into separate Singlets and Triplets jobs — leave it split.

If `--job` is `opt`, `optfreq`, or `freq` and no root is given anywhere, the
script silently defaults to Root=1 of the chosen manifold (S1, or T1 for
`--manifold triplets`). Confirm that this is what the user wants before writing.

### 5. Adiabatic excitation energy — extra flags only

Use this step only when the user asked for an adiabatic excitation energy.

`E_ad = E(excited-state optimized) − E(ground-state optimized)`, both at the
SAME method / basis / solvent / tuned-IOP level.

| condition | flags |
|---|---|
| a same-level GS optimized `.log` already exists | `--adiabatic --gs-reference-output <gs_opt>.log` |
| no GS reference, or the level of theory is being changed here | `--adiabatic` (the script writes `BASE_gs_reference_opt.com`) |
| the source IS a GS optimized log at the same level, but a fresh GS Opt is wanted anyway | `--adiabatic --force-gs-reference-opt` |

The script will NOT reuse the source as the GS reference if any of `--method`,
`--basis`, `--solvent`, `--scrf-model`, `--eps`, `--scrf` is passed — it writes a
matching GS Opt input instead. That is correct; do not suppress it.

CHECK: `--adiabatic` forces `--job opt` even if `vertical` was requested.
ON FAIL (`ERROR: Adiabatic workflow needs a GS reference, but no coordinates are
available to prepare GS optimization.`): the source is checkpoint-only. Supply
`--gs-reference-output <gs_opt>.log`, or rerun with `--optimized-output` so
coordinates exist.

### 6. Method, basis, and solvent

Preserve what the template already has. Pass an override ONLY when the user
asked for a change.

| condition | flags |
|---|---|
| template/log route has `Method/Basis` and the user wants it kept | pass neither `--method` nor `--basis` |
| user asked for a different functional/basis | `--method wB97XD --basis "6-31G(d,p)"` |
| Gen / GenECP / custom ECP / mixed basis | `--template-input <prepared>.com` and do NOT pass `--basis` |
| gas phase, template is gas phase | pass no solvent flag |
| named solvent | `--solvent water --scrf-model IEFPCM` |
| custom dielectric | `--eps 3.0 --scrf-model IEFPCM` (writes `SCRF=(IEFPCM,Read)` + an `Eps=` post block) |
| user supplied a full SCRF string | `--scrf "SCRF=(SMD,Solvent=water)"` |

CHECK (B3LYP): if the resolved method is `B3LYP`/`RB3LYP`/`UB3LYP`, the summary
contains `Warning: B3LYP is usually not recommended for long-range
charge-transfer excited states`.
ON FAIL: none — relay this warning to the user verbatim and continue. Do not
switch the functional on your own; the user may want B3LYP deliberately.

ON FAIL (`ERROR: Route contains standalone Gen/GenECP but no clear Method/Basis
token. ...`): the template route writes `B3LYP Gen` as two tokens. Ask the user
for a template that uses `Method/Gen` or `Method/GenECP`. Do not hand-edit the
route.

If no method is found anywhere, the script uses `wB97XD`; if no basis is found,
`6-31G(d,p)`. Both appear as notes in the summary — relay them so the user can
object.

### 7. Dry run — nothing is written without `--write`

Run exactly the intended command WITHOUT `--write`:

```bash
python3 scripts/excited_state.py \
  --optimized-output molecule_optfreq.log \
  --request "UV spectrum" \
  --job vertical \
  --manifold singlets
```

Rooted example:

```bash
python3 scripts/excited_state.py \
  --optimized-output molecule_optfreq.log \
  --request "optimize S1 S2 S3" \
  --job opt \
  --manifold singlets \
  --roots 1,2,3
```

CHECK, on the printed `EXCITED-STATE WORKFLOW` block:
- `Charge/mult :` shows two integers, not `None None`;
- `Atoms :` is > 0, OR checkpoint mode is being used (`--oldchk` /
  `--use-checkpoint-if-available`);
- one `- <label>` entry appears per expected job;
- every `route :` line starts with `#P`;
- every `route :` line contains exactly one `TD=(` or `TDA=(`;
- every `route :` line contains `NoSymm`;
- for `--job opt` / `optfreq`: the route contains `Grid=UltraFine` and `XQC`;
- for `--job vertical`: the route contains no `Opt` and no `Freq` token;
- with `--tuned-omega`: the route contains `IOP(3/107=` and `IOP(3/108=`.

ON FAIL (`ERROR: ...` printed, exit code 2): look the message up in the Failure
modes table; rerun with `--verbose` for a traceback if the message is unclear.
ON FAIL (route missing `NoSymm`, or wrong TD/TDA count, or wrong job keyword):
stop and report. Never hand-edit a generated route.
ON FAIL (`Charge/mult : None None`): the source could not be parsed — supply
`--template-input <file>.com`, or a source whose charge/multiplicity line is
readable.

### 8. Show the plan and get confirmation

Show the user the label, route, and output filename of every planned job, then
ask: "These are the excited-state jobs I will write: <list>. Write them?"
Allowed answers: `yes` → step 9; `no` + correction → return to step 4.

CHECK: the user answered `yes`.
ON FAIL: do not run step 9.

### 9. Write the inputs

Rerun the step-7 command with `--write` and the resource flags from
`molagent.json`:

```bash
python3 scripts/excited_state.py \
  --optimized-output molecule_optfreq.log \
  --request "UV spectrum" \
  --job vertical \
  --manifold singlets \
  --mem <skills.gaussian_tddft.mem> \
  --nprocshared <skills.gaussian_tddft.nprocshared> \
  --write
```

Checkpoint variant:

```bash
python3 scripts/excited_state.py \
  --oldchk molecule_opt.chk \
  --template-input molecule_opt.com \
  --request "UV spectrum" \
  --job vertical --manifold singlets \
  --mem <skills.gaussian_tddft.mem> \
  --nprocshared <skills.gaussian_tddft.nprocshared> \
  --write
```

Excited-state frequency from an already ES-optimized geometry:

```bash
python3 scripts/excited_state.py \
  --optimized-output molecule_S1_opt.log \
  --template-input molecule_S1_opt.com \
  --request "S1 frequency" \
  --job freq --manifold singlets --roots 1 \
  --mem <skills.gaussian_tddft.mem> \
  --nprocshared <skills.gaussian_tddft.nprocshared> \
  --write
```

Add `--json-output BASE_excited_state_plan.json` when a machine-readable plan is
wanted. Use `--output <name>.com` ONLY when exactly one job is generated; with
more than one job it is ignored and the summary carries
`Warning: --output ... was ignored because multiple excited-state jobs are
generated.` Use `--output-prefix BASE` for multi-job runs.

CHECK: stdout lists a `note : Wrote Gaussian input: <file>` for each job, and
the summary file `BASE_excited_state_summary.txt` exists.
ON FAIL (`ERROR: No explicit coordinates available; use --oldchk or provide an
optimized output/input with coordinates.`): the source has no geometry — switch
to `--oldchk` + `--template-input`, or supply a source containing coordinates.
ON FAIL (`ERROR: Charge/multiplicity are required to write Gaussian input.`):
supply `--template-input` with a readable charge/multiplicity line.

The script overwrites existing files of the same name without asking. Before
rerunning in a directory that already contains `BASE_*.com`, ask the user:
"Files from a previous run exist (<names>). Overwrite them?" Allowed answers:
`yes` → rerun; `no` → rerun with a different `--output-prefix`.

### 10. Verify the written files

```bash
ls -l *_excited_state_summary.txt *.com
tail -c 20 <one_generated>.com | od -c | tail -2
```

CHECK, in every generated `.com` (the script controls line order/headers; do
not eyeball those — only these content facts can actually be wrong):
- with checkpoint mode: the route contains `Geom=Check` and `Guess=Read` and
  there are NO coordinate lines;
- without checkpoint mode: one coordinate line per atom follows the
  charge/multiplicity line;
- with `--eps`: an `Eps=<value>` block appears after the coordinates;
- the file ends with exactly one real blank final line (`od -c` shows `\n \n`).

ON FAIL on any of these: stop and report the file and the defect. Do not repair
a generated `.com` by hand — rerun the script with corrected flags.

Read the summary's `Important Notes / Warnings` section and relay to the user
every line starting with `Warning:` plus any line mentioning `imaginary`,
`B3LYP`, `checkpoint mode`, `adiabatic`, or `tuned omega requested`.

### 11. Hand the jobs off to Gaussian — this skill does not submit

Tell the user which `.com` files must be run. Build the job script from
`runner.slurm.*`, `binaries.gaussian`, `binaries.gaussian_module` and
`cluster.scratch_dir` — never hardcode an account, partition, or `g16` path.

Ordering constraints:
- `--job freq` inputs require an already ES-optimized geometry; run the matching
  `opt` job first.
- Adiabatic: both `BASE_gs_reference_opt.com` and the ES `opt` job must finish
  before any adiabatic energy is computed.

CHECK: one Gaussian `.log`/`.out` exists per generated `.com`.
ON FAIL: stop; analysis cannot run on a partial set.

### 12. Post-run check, then analysis

```bash
python3 ../gaussian-parse-output/scripts/parse_output.py <job>.log
```

CHECK: normal termination; for any excited-state `Freq` / `Opt Freq` job, no
imaginary frequency below `-20 cm^-1`.
ON FAIL (imaginary frequency in an ES optimization): route that output through
`gaussian-fix-imag`, rerun the displaced excited-state `Opt Freq`, re-check.

Then hand off:

```bash
python3 ../gaussian-tddft-analysis/scripts/tddft_analysis.py <tddft>.log --uvvis --plot
```

Adiabatic variant:

```bash
python3 ../gaussian-tddft-analysis/scripts/tddft_analysis.py \
  --excited-opt S1=molecule_td_S1_opt.log \
  --gs-reference molecule_gs_reference_opt.log \
  --adiabatic
```

CHECK: the analysis reports excitation energies for every job handed to it.
ON FAIL: report the missing log; do not compute excitation energies by hand.

## Defaults

| quantity | default | override |
|---|---|---|
| job type | inferred from `--request`; `vertical` if nothing matches | `--job {vertical,opt,optfreq,freq}` |
| theory | `TD` | `--theory {TD,TDA}` or `--tda` |
| manifold | `singlets` | `--manifold {singlets,triplets,both}` |
| NStates, vertical with no root | `30` | `--nstates N` |
| NStates, one root n | `n + 3` | `--nstates N` (used as `max(N, n)`) |
| NStates, k roots of one manifold | `max(roots) + 3`, common to all k jobs | `--nstates N` |
| root for `opt`/`optfreq`/`freq` with none given | `Root=1` of the manifold | `--roots n` or `S<n>`/`T<n>` in `--request` |
| `NoSymm` | always added to every TD/TDA route; conflicting `Symmetry` removed | not overridable |
| `Integral(Grid=UltraFine)` | ON for `opt`/`optfreq`, OFF for `vertical`/`freq` | `--add-ultrafine` (adds it to `vertical`/`freq` too) |
| `SCF=XQC` | ON for `opt`/`optfreq`, OFF for `vertical`/`freq` | `--add-xqc` |
| method | route's method; `wB97XD` if none found | `--method` |
| basis | route's basis; `6-31G(d,p)` if none found | `--basis` |
| SCRF model for `--solvent`/`--eps` | `IEFPCM` | `--scrf-model {IEFPCM,PCM,SMD,...}` |
| solvent | whatever the template has | `--solvent`, `--eps`, `--scrf` |
| related `.log` lookup with `--input-com` | ON | `--no-related-output` |
| use `%chk` as `%OldChk` when it exists | OFF | `--use-checkpoint-if-available` |
| `%mem` | source `%mem`, else `32GB` (hardcoded — pass the config value) | `--mem` |
| `%nprocshared` | source `%nprocshared`/`%nproc`, else `8` (hardcoded — pass the config value) | `--nprocshared` |
| imaginary-frequency source | refused | `--allow-imaginary-source` |
| geometry-quality warning | ON | `--no-geometry-warning` |
| file writing | dry run, nothing written | `--write` |
| output base name | source file stem, trailing `_final_geometry` stripped | `--output-prefix` |
| summary path | `BASE_excited_state_summary.txt` | `--summary-output` |
| JSON plan | not written | `--json-output <path>` |
| traceback on error | off (one-line `ERROR:`) | `--verbose` |

## Limits

- **Never runs Gaussian, never submits, never monitors, never parses spectra.**
  Post-processing is `gaussian-tddft-analysis`; parsing a raw log is
  `gaussian-parse-output`.
- **Never changes the ground-state charge/multiplicity to request triplets.**
  Triplet TDDFT on a closed-shell neutral molecule still runs from the `0 1`
  reference.
- **Never invents Gen/GenECP or custom basis blocks.** For Gen, GenECP, mixed
  basis, ECPs, or heavy atoms, use `--template-input` from
  `gaussian-input-builder` and pass no `--basis`.
- **`%mem` and `%nprocshared` defaults are hardcoded** in the script (`32GB`,
  `8`). Always pass `--mem` and `--nprocshared` from `molagent.json`.
- **`--request` is regex-scanned for `S<digit>` / `T<digit>` state labels, and
  those labels override `--roots`.** Do not put molecule names, formulas, or
  filenames containing such patterns into `--request`; set `--roots` instead.
- **`--request` job inference checks "freq" before "optimize"**, so a request
  such as "optimize S1 and get the frequency" resolves to `freq`, not `optfreq`.
  Always pass `--job` explicitly.
- **Excited-state `Opt`/`Opt Freq` always carries `Integral(Grid=UltraFine)` and
  `SCF=XQC`.** Do not strip them; they are required for stable ES optimization.
- **The adiabatic GS reference route deliberately has no `NoSymm`, no
  `UltraFine`, no `XQC`** — it is a ground-state job. Do not add them.
- **Adiabatic energies require identical method / basis / solvent / IOPs** on the
  ES and GS jobs. Never combine two logs computed at different levels.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `ERROR: Optimized output/log not found: <path>` | wrong path | fix the path; do not substitute another file |
| `ERROR: Input .com not found: <path>` | wrong path | fix the path |
| `ERROR: --oldchk mode requires --template-input or --input-com ...` | checkpoint source with no route donor | add `--template-input <file>.com` |
| `ERROR: Source frequency output contains N imaginary frequency/frequencies ...` | source is not a minimum | step 3: `gaussian-fix-imag`, or `--allow-imaginary-source` after explicit user consent |
| `ERROR: Could not find route section in <path>` | `.com`/`.gjf` has no `#` line | supply a valid prepared input from `gaussian-input-builder` |
| `ERROR: Could not find charge/multiplicity line in <path>` / `Could not parse charge/multiplicity line in <path>: ...` | malformed Gaussian input | ask the user to fix the source file |
| `ERROR: Route contains standalone Gen/GenECP but no clear Method/Basis token.` | template writes `B3LYP Gen` as two tokens | ask for a template using `Method/Gen` or `Method/GenECP` |
| `ERROR: No explicit coordinates available; use --oldchk or provide an optimized output/input with coordinates.` / `ERROR: No coordinates available for explicit-coordinate Gaussian input.` (the second at write time) | source has no geometry and checkpoint mode is off | use `--oldchk` + `--template-input`, or a source with coordinates |
| `ERROR: Charge/multiplicity are required to write Gaussian input.` | charge/multiplicity not parsed from source | add `--template-input` |
| `ERROR: Adiabatic workflow needs a GS reference, but no coordinates are available to prepare GS optimization.` | adiabatic from a checkpoint-only source | supply `--gs-reference-output`, or use `--optimized-output` |
| `ERROR: --nstates must be positive.` | `--nstates 0` or negative | supply an integer ≥ 1 |
| `ERROR: Could not parse root/state value '<x>'. Use integers such as 1,2,3.` | bad `--roots` list | rewrite as `1,2,3` |
| `ERROR: Root/state indices must be positive integers.` | `--roots 0` or negative | roots start at 1 |
| summary: `Warning: B3LYP is usually not recommended for long-range charge-transfer excited states` | method resolved to B3LYP | relay verbatim; continue only if the user wants B3LYP |
| summary: `Warning: optimized output did not clearly contain 'Optimization completed' or 'Stationary point found'.` | source log is not a converged optimization | confirm the optimization finished before production TDDFT |
| summary: `Warning: root optimization/frequency with 50-50 is ambiguous.` | rooted job with manifold `both` | use explicit `S<n>`/`T<n>` jobs; do not optimize a 50-50 root |
| summary: `Warning: --output <name> was ignored because multiple excited-state jobs are generated.` | `--output` with > 1 job | switch to `--output-prefix` |
| summary: `Tuned omega requested: this script does not tune omega ...` | `--tuned-omega` passed | verify the IOPs survived (step 2 CHECK); otherwise run `gaussian-tuned-omega` |
| summary: `No method found in template; using wB97XD default` / `No basis found in template; using 6-31G(d,p) default.` | route had no `Method/Basis` token | relay to the user; pass `--method`/`--basis` if that default is wrong |
| generated route has `Geom=Check Guess=Read` but no `%OldChk` | checkpoint mode inferred without a resolvable `.chk` | pass `--oldchk <file>.chk` explicitly |
| generated file has 0 atoms and is not a checkpoint job | source geometry block was not parsed | check the log has a `Standard orientation` block; rerun the source job |
