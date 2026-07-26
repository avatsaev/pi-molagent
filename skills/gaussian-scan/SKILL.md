---
name: gaussian-scan
description: Build Gaussian input files for a potential-energy-surface (PES) scan — relaxed dihedral/bond/angle scan, rigid scan, torsion profile, distance/separation scan between two fragments, or a generalized-internal-coordinate (GIC) scan. Takes one geometry (.xyz/.com/.gjf/.gau/.inp/.log/.out) plus a scan specification and writes one or many `.com` files, a text summary, and a JSON manifest. Use when the user says "PES scan", "torsion scan", "dihedral scan", "relaxed scan", "rigid scan", "scan the bond length", "scan the angle", "ModRedundant scan", "scan the distance between the two molecules", "GIC scan", or "energy profile along a coordinate". This skill only writes inputs; it never runs Gaussian and never analyzes results — pair it with `gaussian-scan-analysis`.
---

# gaussian-scan

Produces, in the working directory: one or many Gaussian `.com` scan inputs, a
workflow summary `.txt`, and a manifest `.json` that `gaussian-scan-analysis`
consumes. Six scan modes are supported; the mode is always chosen by the user's
request, never guessed.

## When to use

- User asks for a PES / torsion / dihedral / bond-length / bond-angle scan, an
  energy profile along a coordinate, or a ModRedundant scan.
- User asks to scan the separation / distance between two molecules or two
  fragments of one structure.
- User supplies explicit Gaussian GIC definitions to scan.
- Do NOT use when:
  - the Gaussian scan jobs already ran and the user wants the profile, minima,
    barrier, or plot → use `gaussian-scan-analysis`.
  - the user wants a single-point energy → use `gaussian-sp`.
  - the user wants a plain optimization or frequency job → use `gaussian-freq`.
  - the user wants an interaction/binding energy at fixed geometries or a
    counterpoise/BSSE correction → use `gaussian-deltae`.
  - the user wants OPLS `nharmonic` dihedral coefficients fitted to a DFT
    torsion scan (the full fit, not just the Gaussian input) → use
    `dihedral-fit-pipeline`.
  - the geometry has not been validated (unknown charge/multiplicity, broken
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
| `%mem` / `%nprocshared` written into every generated `.com` | `skills.gaussian_scan.mem`, `skills.gaussian_scan.nprocshared` | read from `$MOLAGENT_EFFECTIVE_CONFIG` with the `python3 -c` command in step 8 and pass the result as `--mem` / `--nprocshared` (the script's built-in defaults are hardcoded — see Defaults) |

## Inputs / outputs

**Inputs**

| item | form |
|---|---|
| geometry | `--input <file>` with suffix `.xyz`, `.com`, `.gjf`, `.gau`, `.inp`, `.log`, `.out`. For `.log`/`.out` the LAST geometry block is used (Standard, else Input, else Z-Matrix orientation). |
| optional route source | `--template-input <file>.com` — its route and post-coordinate blocks are reused instead of the ones in `--input` |
| scan specification | mode-dependent: `--coord` / `--scan-line` / `--gic-line` / `--gic-file` / fragment + direction flags (step 5) |

No other suffix is accepted.

**Outputs** (in the working directory; `BASE` = `--output-prefix`, else the
sanitized stem of `--input` plus `_<scan-mode>`)

| `--scan-mode` | files written with `--write` |
|---|---|
| all modes | `BASE_scan_workflow_summary.txt`, `BASE_scan_manifest.json` |
| `relaxed` | `BASE_relaxed_scan.com` (1 file) |
| `rigid-gaussian` | `BASE_rigid_gaussian_scan.com` (1 file) |
| `external-rigid` | `BASE_scan_0000.com` … `BASE_scan_<steps-1>.com` (exactly `--steps` files) |
| `external-relaxed` | `BASE_scan_0000.com` … `BASE_scan_<steps-1>.com` (exactly `--steps` files) |
| `gic-relaxed` | `BASE_gic_relaxed_scan.com` (1 file) |
| `auto-gic-relaxed` | `BASE_auto_gic_relaxed_scan.com` + `BASE_auto_gic_definition.txt` |

Every generated `.com` carries `%chk=`, `%mem=`, `%nprocshared=`, a `#P` route,
title, charge/multiplicity, Cartesian coordinates, then the scan / GIC /
constraint block, then any `SCRF=Read` data.

## Procedure

### 1. Pick the scan mode from the user's words

Match the user's request against this table. The mode is required; do not
default silently.

| user says | `--scan-mode` |
|---|---|
| "relaxed scan", "torsion/dihedral scan", "scan the bond/angle and optimize the rest", "ModRedundant" | `relaxed` |
| "rigid scan using Gaussian's Scan keyword" (explicit request only) | `rigid-gaussian` |
| "scan the distance/separation between the two molecules, single points", "interaction curve", "rigid translation" | `external-rigid` |
| "displace the fragment and optimize at each separation" | `external-relaxed` |
| "here are my GIC definitions", "scan this generalized internal coordinate" | `gic-relaxed` |
| "scan the centroid–centroid / center-of-mass distance between the two fragments" | `auto-gic-relaxed` |

CHECK: exactly one of the six mode strings has been selected.
ON FAIL: ask the user verbatim: "Which scan do you want? (a) relaxed
ModRedundant scan of an internal coordinate, (b) Gaussian rigid `Scan` keyword,
(c) rigid fragment translation with single points at each separation, (d)
fragment displacement with an optimization at each separation, (e) a scan of GIC
definitions you supply, (f) an automatic centroid/center-of-mass distance GIC
scan between two fragments." Allowed answers: `a`, `b`, `c`, `d`, `e`, `f`. Do
not proceed without an answer.

`rigid-gaussian` is legacy: select it only if the user explicitly named
Gaussian's `Scan` keyword. For internal-coordinate PES scans use `relaxed`.

### 2. Check the input file

```bash
ls -l <input_file>
```

CHECK: the file exists and its suffix is one of `.xyz .com .gjf .gau .inp .log .out`.
ON FAIL (missing file): stop and ask the user for the path.
ON FAIL (other suffix): stop and tell the user to convert to `.xyz`, or run
`gaussian-structure-check` on it first. Do not convert silently and do not
rename the file.

### 3. Fix method / basis / solvent for every scan point

Every point of a scan must use the same method, basis, solvent model,
dielectric, custom basis/ECP, and tuned-ω IOPs. The script applies one route to
all generated inputs — never hand-edit one generated `.com` to a different level
of theory.

- `--input` is a `.xyz`, or a `.com`/`.log` whose route has no `method/basis`
  token → both `--method` and `--basis` are mandatory.
- `--input` already has a usable route and the user wants to keep it → pass
  neither `--method` nor `--basis`.
- Custom basis / ECP / `SCRF=Read` blocks → pass
  `--template-input <template>.com` so the post-coordinate blocks are reused.
- Gas phase → pass nothing (or `--solvent none`).
- Named solvent → `--solvent toluene --scrf-model IEFPCM`.
- Custom dielectric → `--scrf-model IEFPCM --eps 3.0` (writes
  `SCRF=(model,Read)` plus an `Eps=` post line placed AFTER the scan lines).

CHECK: `--method` and `--basis` are either both present or both absent.
ON FAIL: the script raises `Both --method and --basis are required when
overriding method/basis.` — ask the user for the missing one. If neither is
available and the source has no route, ask: "Which functional/method and which
basis set should be used for every scan point?" Do not invent a level of theory.

### 4. Set charge and multiplicity

`.xyz` input carries no charge/multiplicity: the script uses `0 1`. `.com` /
`.log` input: the values are read from the file.

```bash
--charge <int> --multiplicity <int>
```

CHECK: the charge/multiplicity used matches what the user stated for this
molecule/ion/radical.
ON FAIL (input is `.xyz` and the species is not a neutral singlet, or the user
never said): ask "What are the charge and spin multiplicity of this system?"
Allowed answers: two integers. Do not assume neutral singlet for a radical,
anion, or cation.

### 5. Build the mode-specific scan specification

Use ONLY the block for the mode chosen in step 1.

**5a. `relaxed` and `rigid-gaussian`** — at least one `--coord` or `--scan-line`
is required.

`--coord` format is `TYPE:atoms:steps:step_size`:

| TYPE | atoms | meaning | example | expands to |
|---|---|---|---|---|
| `B` | exactly 2 | bond length, Å | `B:1,2:10:0.05` | `B 1 2 S 10 0.05` |
| `A` | exactly 3 | valence angle, degrees | `A:1,2,3:12:2.0` | `A 1 2 3 S 12 2.0` |
| `D` | exactly 4 | dihedral, degrees | `D:1,2,3,4:36:10.0` | `D 1 2 3 4 S 36 10.0` |
| `L` | exactly 4 | linear bend | `L:1,2,3,4:10:2.0` | `L 1 2 3 4 S 10 2.0` |

Atom indices are 1-based and follow the atom order of `--input` (for
`.log`/`.out`, the atom order of the last geometry block). `steps` must be > 0
and `step_size` must be nonzero. Anything Gaussian-specific that `--coord`
cannot express (freeze lines, `F`, ranges) goes verbatim through `--scan-line`,
repeatable.

CHECK: the number of `--coord`/`--scan-line` entries that are active `S` scan
commands is ≤ 3.
ON FAIL: the script raises `Gaussian simultaneous relaxed scans should use at
most 3 active S scan coordinates in one job`. Ask the user which ≤ 3
coordinates to scan simultaneously; run the remaining dimensions as separate
nested jobs. Do not raise the limit.

**5b. `external-rigid` and `external-relaxed`** — two disjoint fragments plus a
translation direction are required.

```bash
--fragment-fixed  "A:1-12" \
--fragment-moving "B:13-24,30" \
--direction com-vector \
--steps 12 --step-size 0.2 --start-offset 3.0
```

- Indices are 1-based; non-contiguous lists (`13-24,30`) are allowed.
- Displacement of point `i` is `start_offset + i * step_size` Å, for
  `i = 0 … steps-1`. The number of `.com` files equals `--steps` exactly.
- `--direction` choices: `com-vector` (mass-weighted fixed→moving centers),
  `centroid-vector`, `xyz` (with `--direction-vector 0,0,1`), `atom-pair` (with
  `--direction-atoms i,j`).
- `external-relaxed` only: add `--constraint-line "B 1 13 F"` (repeatable) to
  pass raw ModRedundant constraint lines; supplying any `--constraint-line`
  switches the job keyword from `Opt` to `Opt=ModRedundant`.

CHECK: the two fragments share no atom index, and every index is within
`1..N_atoms`.
ON FAIL: the script raises `Fixed and moving fragments overlap at atom
index/indices:` or `atom index/indices outside 1..N`. Recount the atoms in the
input and correct the ranges; do not drop the overlapping atoms silently.

If the user did not give atom ranges, add `--auto-detect-fragments` in the dry
run of step 6 to obtain a proposal (covalent-radius connectivity, scale 1.25).

**5c. `gic-relaxed`** — the user supplies exact GIC syntax.

```bash
--gic-file user_gic.txt          # and/or
--gic-line "R1 = ..." --gic-line "R1(NSteps=10,StepSize=0.1)"
```

`--scan-line` in this mode is also treated as raw GIC syntax. `--coord` is
rejected (it is ModRedundant syntax).

CHECK: at least one of `--gic-file`, `--gic-line`, `--scan-line` is present.
ON FAIL: the script raises `gic-relaxed requires --gic-file, --gic-line, and/or
--scan-line containing valid GIC syntax.` Ask the user: "Paste the exact GIC
definition and scan command lines." Do not write GIC syntax on the user's
behalf in this mode — use `auto-gic-relaxed` for that.

**5d. `auto-gic-relaxed`** — two disjoint fragments; the GIC lines are generated.

```bash
--fragment-fixed  "A:1-12" \
--fragment-moving "B:13-24" \
--gic-center centroid \
--gic-coordinate-name Rfrag \
--steps 10 --step-size 0.1
```

`--coord` and `--scan-line` are rejected in this mode. `--gic-center mass`
requires every element in the two fragments to be in the script's mass table.

CHECK: no `--coord` / `--scan-line` flag is present.
ON FAIL: the script raises `--coord/--scan-line are not used in
auto-gic-relaxed.` Remove those flags.

### 6. Dry run — nothing is written without `--write`

Run exactly the intended command WITHOUT `--write`. Invoke the script by its
full path (works from any current directory):

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/gaussian-scan/scripts/scan_workflow.py" \
  --input mol.log \
  --scan-mode relaxed \
  --coord "D:1,2,3,4:36:10.0" \
  --method wB97XD \
  --basis "6-31G(d,p)"
```

Fragment-mode dry run (replace the `--fragment-*` lines with
`--auto-detect-fragments` when asking for a proposal):

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/gaussian-scan/scripts/scan_workflow.py" \
  --input dimer.xyz \
  --scan-mode external-rigid \
  --fragment-fixed "A:1-12" --fragment-moving "B:13-24" \
  --direction com-vector --steps 12 --step-size 0.2 --start-offset 3.0 \
  --method wB97XD --basis "6-31G(d,p)" --charge 0 --multiplicity 1
```

CHECK: the printed summary ends with `Dry run: no files written because --write
was not used.`, the `Jobs` block lists the expected number of jobs (1 for
`relaxed` / `rigid-gaussian` / `gic-relaxed` / `auto-gic-relaxed`, `--steps` for
the external modes), the `Scan/GIC lines` block shows the intended coordinate,
and every `route:` line shows the same method/basis/SCRF.
ON FAIL (`ERROR: ...` printed): read the message and go to the Failure modes
table.
ON FAIL (routes differ between points): stop and report — do not patch generated
files.

Read the `Notes` block and relay every line to the user, in particular
`removed geom=connectivity`, `removed dangling connectivity block`,
`com-vector requested but atomic masses are missing`, and
`replaced existing job keyword option(s)`.

### 7. Fragment confirmation — required for `external-rigid`, `external-relaxed`, `auto-gic-relaxed`

Skip this step for `relaxed`, `rigid-gaussian`, and `gic-relaxed` when no
fragment flag was used.

Show the `Fragments` block from the dry-run summary verbatim and ask:

"These are the fixed and moving fragment atom ranges I will use: <block>.
Confirm they are correct?" Allowed answers: `yes` → go to step 8; `no` +
corrected ranges → go back to step 5b/5d and rerun step 6.

CHECK: the user answered `yes` to the exact ranges shown.
ON FAIL: do not run step 8. Auto-detected ranges must never be written to
production without this confirmation.

### 8. Write the production inputs

First resolve `%mem` / `%nprocshared` from `molagent.json`:

```bash
MEM=$(python3 -c "import json,os;c=json.load(open(os.environ['MOLAGENT_EFFECTIVE_CONFIG']));print((c.get('skills') or {}).get('gaussian_scan',{}).get('mem',''))")
NPROCSHARED=$(python3 -c "import json,os;c=json.load(open(os.environ['MOLAGENT_EFFECTIVE_CONFIG']));print((c.get('skills') or {}).get('gaussian_scan',{}).get('nprocshared',''))")
```

CHECK: both `$MEM` and `$NPROCSHARED` are non-empty.
ON FAIL: ask the user for `%mem` and `%nprocshared` explicitly. Do not fall
back to the script's hardcoded `24GB` / CPU-count defaults for a job that will
actually be submitted (see Defaults).

Rerun the step-6 command with `--write` appended (plus `--confirm-fragments`
for the fragment modes) and the resolved resource flags:

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/gaussian-scan/scripts/scan_workflow.py" \
  --input mol.log \
  --scan-mode relaxed \
  --coord "D:1,2,3,4:36:10.0" \
  --method wB97XD \
  --basis "6-31G(d,p)" \
  --mem "$MEM" \
  --nprocshared "$NPROCSHARED" \
  --write
```

Fragment-mode variant:

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/gaussian-scan/scripts/scan_workflow.py" \
  --input dimer.xyz \
  --scan-mode external-rigid \
  --fragment-fixed "A:1-12" --fragment-moving "B:13-24" \
  --direction com-vector --steps 12 --step-size 0.2 --start-offset 3.0 \
  --method wB97XD --basis "6-31G(d,p)" --charge 0 --multiplicity 1 \
  --mem "$MEM" \
  --nprocshared "$NPROCSHARED" \
  --confirm-fragments --write
```

CHECK: stdout contains `Wrote summary:`, `Wrote manifest:`, and one
`Wrote input:` line per planned job.
ON FAIL (`Refusing to write fragment-scan inputs until fragments are
confirmed`): complete step 7, then add `--confirm-fragments`.
ON FAIL (`Refusing to overwrite existing file`): ask the user "Files from a
previous run exist (<name>). Overwrite them?" Allowed answers: `yes` → rerun
with `--force`; `no` → rerun with a different `--output-prefix`.

### 9. Verify the written files

```bash
ls -l *_scan_manifest.json *_scan_workflow_summary.txt *.com
```

CHECK, in the generated `.com` files:
- every file has `%chk=`, `%mem=`, `%nprocshared=`, a `#P` route line, a blank
  line, a title, a blank line, and a charge/multiplicity line;
- `relaxed`: the route contains `Opt=ModRedundant`, and the scan line(s) appear
  after the coordinates;
- `rigid-gaussian`: the route contains both `Scan` and `Geom=ModRedundant`;
- `gic-relaxed` / `auto-gic-relaxed`: the route contains the GIC route keyword
  (default `Opt=ReadAllGIC`) and the GIC lines appear after the coordinates;
- external modes: `ls BASE_scan_*.com | wc -l` equals `--steps` (the script
  already guarantees the per-file content is correct once the count matches);
- if any route still contains `geom=connectivity`, a connectivity block with one
  line per atom, numbered `1..N`, is present after the coordinates;
- when `--eps` was used, the `Eps=` line comes AFTER the scan/GIC/constraint
  lines.

ON FAIL on any of these: stop and report the file and the defect. Do not repair
a generated `.com` by hand — rerun the script with corrected flags.

For `auto-gic-relaxed`, additionally show `BASE_auto_gic_definition.txt` to the
user and ask: "This GIC definition was generated automatically. Approve it
before I hand the job off?" Allowed answers: `yes` → step 10; `no` → switch to
`gic-relaxed` with the user's own GIC lines.

### 10. Hand the jobs off to Gaussian — this skill does not submit

Tell the user which `.com` files must be run, and that for the external modes
ALL points must complete before analysis. Build the job script from
`runner.slurm.*`, `binaries.gaussian` and `cluster.scratch_dir` (never hardcode
an account, partition, or `g16` path).

CHECK: one Gaussian `.log`/`.out` exists per generated `.com` (the manifest's
`expected_output_file` field lists the exact names).
ON FAIL: stop; the analysis step cannot run on a partial set.

### 11. Post-run check, then analysis

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/gaussian-parse-output/scripts/parse_output.py" <job>.log
```

CHECK: normal termination for every job.
ON FAIL: report which scan points failed and their error; do not interpolate
over missing points by hand.

Then hand off:

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/gaussian-scan-analysis/scripts/scan_analysis.py" \
  --manifest BASE_scan_manifest.json --plot
```

CHECK: the analysis reports an energy for every manifest job.
ON FAIL: report the missing scan index; do not build a partial profile by hand.

## Defaults

| quantity | default | override |
|---|---|---|
| scan mode | none — required | `--scan-mode {relaxed,rigid-gaussian,external-rigid,external-relaxed,gic-relaxed,auto-gic-relaxed}` |
| number of points/steps (external + auto-GIC modes) | `10` | `--steps` |
| step size (external + auto-GIC distance scans, Å) | `0.1` | `--step-size` |
| displacement at point 0 (external modes, Å) | `0.0` | `--start-offset` |
| translation direction (external modes) | `com-vector` | `--direction {com-vector,centroid-vector,xyz,atom-pair}` |
| direction vector for `--direction xyz` | `0,0,1` | `--direction-vector` |
| job type, `external-rigid` | `sp` | `--job {sp,opt,optfreq,freq}` (non-`SP` refused without `--force`) |
| job type, `external-relaxed` | `opt` (becomes `Opt=ModRedundant` when any `--constraint-line` is given) | `--job {sp,opt,optfreq,freq}` |
| GIC route keyword | `Opt=ReadAllGIC` | `--gic-route-keyword` |
| auto-GIC coordinate name | `Rfrag` | `--gic-coordinate-name` |
| auto-GIC center type | `centroid` | `--gic-center {centroid,mass}` |
| `NoSymm` | added automatically to `relaxed`, `gic-relaxed`, `auto-gic-relaxed`; never added to `rigid-gaussian` or the external modes | `--no-nosymm` |
| solvent | gas phase | `--solvent <name>` / `--eps <value>` |
| SCRF model | `IEFPCM` | `--scrf-model` |
| method / basis | reused from the `--input` (or `--template-input`) route | `--method` + `--basis` (both or neither) |
| charge / multiplicity | read from the source file; `0 1` for `.xyz` | `--charge`, `--multiplicity` |
| extra route keywords | none | `--extra-keyword <kw>` (repeatable) |
| `%mem` | `24GB` (hardcoded — pass the config value) | `--mem` |
| `%nprocshared` | `min(8, CPU count of the machine running the script)` (hardcoded — pass the config value) | `--nprocshared` |
| file writing | dry run, nothing written | `--write` |
| overwriting existing files | refused | `--force` |
| output base name | sanitized `<input stem>_<scan-mode>` | `--output-prefix` |
| summary / manifest path | `BASE_scan_workflow_summary.txt` / `BASE_scan_manifest.json` | `--summary`, `--manifest-json` |

## Limits

- **Never submits jobs and never analyzes results.** Profiles, minima, barriers
  and plots come from `gaussian-scan-analysis`.
- **`relaxed` allows at most 3 active `S` scan coordinates in one job.** Higher
  dimensionality → run nested jobs; the script refuses ≥ 4.
- **`--steps` must be > 0**, and `--step-size` must be nonzero for
  `external-rigid`, `external-relaxed`, `auto-gic-relaxed`.
- **`--coord` is forbidden in `gic-relaxed`** (ModRedundant syntax);
  **`--coord` and `--scan-line` are forbidden in `auto-gic-relaxed`**.
- **`external-rigid` with a non-`SP` job is refused** unless `--force`, because
  optimization undoes the rigid displacement. Only pass `--force` here if the
  user explicitly asked for it.
- **External and auto-GIC modes require exactly two disjoint fragments.**
  Overlapping or out-of-range indices are refused.
- **Auto-detection producing 1 fragment, or more than 2 fragments, refuses
  `--write`, and `--force` does NOT override it.** Supply explicit
  `--fragment-fixed` / `--fragment-moving` lists — this is the normal case for
  π-stacked or close-contact dimers, where the covalent-radius rule merges the
  molecules.
- **`--write` with any fragment flag requires `--confirm-fragments`**
  (`--force` bypasses the confirmation only for explicitly supplied fragments).
  Note `--force` is overloaded: it also enables overwriting and non-`SP`
  `external-rigid` jobs — never add it just to silence a confirmation prompt.
- **`auto-gic-relaxed` is experimental.** The generated GIC section must be
  inspected and approved before the job is run (step 9).
- **`rigid-gaussian` only on explicit user request**; it needs
  `Geom=ModRedundant` (added automatically) for Gaussian to read the scan
  variables after Cartesian coordinates.
- **Never mix levels of theory** across scan points; never hand-edit one
  generated `.com`.
- **Never keep `geom=connectivity` without a matching, atom-count-correct
  connectivity block.** The script enforces this; do not reintroduce it.
- **Input suffixes are limited to `.xyz`, `.com`, `.gjf`, `.gau`, `.inp`,
  `.log`, `.out`.** Anything else → `gaussian-structure-check` / convert first.
- **`%mem` and `%nprocshared` defaults are hardcoded in the script** and the
  `%nprocshared` default is derived from the CPU count of whatever machine runs
  the script (a login node in most cases). Always pass `--mem` and
  `--nprocshared` from `molagent.json`.
- **All output files land in the current working directory.** `cd` into the
  intended directory before running; there is no output-directory flag.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `ERROR: Unsupported input file type: <path>` | suffix not in the accepted list | convert / run `gaussian-structure-check`; do not rename the file |
| `ERROR: No Gaussian route section found in <path>.` | `.com`/`.gjf` has no `#` line | supply `--method` + `--basis`, or a `--template-input` with a route |
| `ERROR: Could not find charge/multiplicity line in <path>.` | malformed Gaussian input | ask the user to fix the source file |
| `ERROR: No Cartesian coordinates found in Gaussian input <path>.` | Z-matrix-only or empty geometry block | supply a Cartesian `.xyz`/`.com` |
| `ERROR: No usable geometry found in Gaussian output <path>.` | log has no Standard/Input/Z-Matrix orientation block (job crashed early) | check the Gaussian job finished; rerun it |
| `ERROR: Unsupported or malformed atom symbol '<s>' in <path>.` | element symbol not recognized (only `X` and `Bq` are accepted as dummy/ghost) | fix the symbol in the source; never let atoms be dropped silently |
| `ERROR: First line of XYZ must be atom count` / `XYZ file too short` / `Bad XYZ coordinate line` | malformed `.xyz` | fix the file; do not truncate it |
| `ERROR: --step-size must be nonzero for external/GIC distance scans.` | `--step-size 0` | set a nonzero Å value |
| `ERROR: Provide at least one --coord or --scan-line for relaxed/rigid Gaussian scans.` | no scan coordinate given | go back to step 5a |
| `ERROR: --coord must be TYPE:atoms:steps:step_size. Got: <s>` | wrong number of `:` fields | rewrite as e.g. `D:1,2,3,4:36:10.0` |
| `ERROR: Unsupported coordinate type <T>. Use B, A, D, or L.` | bad type letter | use `B`, `A`, `D`, or `L` |
| `ERROR: B/A/D scan requires two/three/four atoms.` or `L linear-bend scan requires exactly four atoms` | wrong atom count for the type | correct the atom list |
| `ERROR: Gaussian simultaneous relaxed scans should use at most 3 active S scan coordinates in one job` | ≥ 4 active `S` coordinates | ask the user which ≤ 3 to scan; split the rest into nested jobs |
| `ERROR: --coord uses ModRedundant syntax and is not compatible with gic-relaxed.` | `--coord` in `gic-relaxed` | move the coordinate into `--gic-line` GIC syntax |
| `ERROR: --coord/--scan-line are not used in auto-gic-relaxed.` | forbidden flags | remove them |
| `ERROR: gic-relaxed requires --gic-file, --gic-line, and/or --scan-line containing valid GIC syntax.` | no GIC input | ask the user for the exact GIC lines |
| `ERROR: External fragment scans require --fragment-fixed and --fragment-moving` / `auto-gic-relaxed requires --fragment-fixed and --fragment-moving` | fragments missing | go back to step 5b/5d |
| `ERROR: Fragment must look like A:1-10,15. Got: <s>` | missing label or separator | rewrite with a `LABEL:` prefix |
| `ERROR: Atom indices are 1-based and must be positive.` | index ≤ 0 | fix the range |
| `ERROR: Fragment <L> atom index/indices outside 1..<N>: [...]` | range refers to atoms not in the structure | recount atoms in the input; fix the ranges |
| `ERROR: Fragment <L> contains duplicate atom index/indices: [...]` | repeated index | remove the duplicate |
| `ERROR: Fixed and moving fragments overlap at atom index/indices: <ranges>` | overlapping fragments | remove the shared atoms from one fragment |
| `ERROR: Auto-detection found only one fragment; refusing to write production scan inputs.` | covalent-radius rule merged close-contact / π-stacked molecules | supply explicit non-contiguous `--fragment-fixed` / `--fragment-moving`; `--force` will not help |
| `ERROR: More than two fragments were auto-detected; specify --fragment-fixed and --fragment-moving explicitly.` | ≥ 3 detected groups | choose the two fragments explicitly |
| `ERROR: Refusing to write fragment-scan inputs until fragments are confirmed. Use --confirm-fragments or --force.` | `--write` without confirmation | complete step 7, then add `--confirm-fragments` |
| `ERROR: external-rigid with a non-SP job is not allowed by default` | `--job opt/optfreq/freq` in `external-rigid` | use `--job sp`, or switch to `--scan-mode external-relaxed`; `--force` only on explicit user request |
| `ERROR: --job must be sp, opt, optfreq, or freq` | bad `--job` value | use one of the four |
| `ERROR: --direction atom-pair requires --direction-atoms i,j` | missing flag | add `--direction-atoms i,j` |
| `ERROR: Atom-pair direction must be i,j` / `XYZ vector must be like 0,0,1` | malformed direction argument | rewrite with exactly 2 (resp. 3) comma-separated numbers |
| `ERROR: Direction vector has zero length.` | zero vector, or the two fragment centers coincide | give an explicit `--direction xyz` vector or `--direction atom-pair` |
| `ERROR: No method/basis found in source route. Provide --method and --basis.` | `.xyz` source, or route without a `method/basis` token | supply both `--method` and `--basis` |
| `ERROR: Both --method and --basis are required when overriding method/basis.` | only one given | supply both |
| `ERROR: Missing atomic masses for: <elements>` / `Cannot build mass-center GIC; missing atomic masses for: <elements>` | element outside the script's mass table with `--direction com-vector` or `--gic-center mass` | use `--direction centroid-vector` or `--gic-center centroid` |
| `ERROR: Refusing to overwrite existing file <path>. Use --force to overwrite.` | previous run's files present | ask the user; then `--force` or a new `--output-prefix` |
| summary note `com-vector requested but atomic masses are missing for ...; using centroid-vector instead.` | unsupported element in the mass table | expected fallback; relay it and confirm centroid is acceptable |
| summary note `removed geom=connectivity ...` / `removed dangling connectivity block ...` | route/connectivity mismatch in the source | expected and correct; relay the note, change nothing |
| summary note `replaced existing job keyword option(s): ...` | the source route already had `Opt(...)`/`Freq(...)`/`Scan(...)` options that were dropped | check the dropped options are not needed; re-add them via `--extra-keyword` |
| summary note `Automatic centroid/COM GIC generation is experimental.` | `auto-gic-relaxed` mode | inspect `BASE_auto_gic_definition.txt` before running (step 9) |
| Gaussian rejects the scan variables in a `rigid-gaussian` job | route/post-coordinate mismatch | re-check `Geom=ModRedundant` is present; prefer `--scan-mode relaxed` |
