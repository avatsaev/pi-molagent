---
name: solvent-pack
description: >
  Pack N copies of ONE molecule into an orthorhombic LAMMPS `atom_style full` data file at a
  target density, count, or box size. Three modes: `box-count` (box + count given),
  `count-density` (count + density given, cubic box computed), `box-density` (box + density
  given, count computed). Placement is best-of-K dispersion with a PBC minimum-separation
  constraint; per-species coefficients are merged with type-ID offsets; the packed box is
  scanned for close contacts and over-long bonds. Optionally harvests thermally sampled
  conformers first with a single-molecule LAMMPS NVT anneal in vacuum. Use for requests like
  "build a solvent box", "pack 500 DME at 0.87 g/cm3", "make a bulk box of this molecule",
  "fill a 200 A cube with 100 chains", "solvent box for a chi calculation", or "generate an
  initial configuration for MD". Single species only; triclinic boxes are hard-rejected.
---

# solvent-pack

Produces one (or `num_structures`) LAMMPS `atom_style full` data file(s) containing `count`
copies of a single input molecule in an orthorhombic box, with all Masses and Coeffs sections
carried over and every molecule placed without inter-molecular contacts below `min_dist`.

## When to use

- The user asks to pack / build / fill a box with copies of one molecule, at a given density,
  count, or box size.
- The user needs a starting configuration for bulk MD, a solvent box, or a loose polymer box
  to be compressed by NPT afterwards.
- **Do NOT use** to combine two different species into one file → pack each species with this
  skill, then use `merge-data`.
- **Do NOT use** to only wrap/unwrap or convert an existing file → use `wrap-unwrap`.
- **Do NOT use** to pull molecules out of an existing box → use `extract-molecules`.
- **Do NOT use** to generate force-field parameters → use `opls-pipeline` or
  `ligpargen-from-mol` first; this skill requires an already-parameterized data file.

## Dependencies

| need | molagent.json key | resolved via |
|---|---|---|
| LAMMPS executable (conformer harvest only) | `binaries.lammps` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" lammps`; used to build a `lammps_cmd:` YAML key ONLY when conformers = on and `submit: false` (step 3) — the scheduler path never uses it, since the batch job's `module load` puts `lmp_mpi` on PATH |
| LAMMPS module loaded inside the batch job | `binaries.lammps_module` | fixed literal `module load` line in `scripts/pack_submit.slurm.tmpl`; compare it against `binaries.lammps_module` in the rendered `submit_pack_<label>.slurm` and abort on mismatch (step 7b CHECK 1) — never edit the template |
| local vs scheduler dispatch | `runner.mode` | chooses `submit: true` (mode `slurm`) or `submit: false` (mode `local`) in `run.yaml` |
| account / partition / qos | `runner.slurm.account`, `runner.slurm.default_partition`, `runner.slurm.qos` | fixed defaults inside `scripts/slurm_dispatch.py`, not flag-exposed; compare the `#SBATCH` lines of the rendered `submit_pack_<label>.slurm` against these keys and abort on mismatch (step 7b CHECK 1) |
| MPI ranks and launcher | `runner.local.ntasks`, `runner.local.mpirun` | `--ntasks` / `ntasks:`; `lammps_cmd:` (see row 1) |
| conformer-run force-field styles | `lammps_defaults.*` | fixed inside `scripts/conformer_gen.py`; the exact style set and the CHECK that acts on it live in step 2 CHECK 3 — not restated here |
| packing thresholds | `skills.solvent_pack.default_min_dist`, `.default_dispersion_k`, `.bond_warn_threshold` | `--min-dist`, `--dispersion-k`; the bond threshold is not flag-exposed |

Read every value in one stdlib-only command (login-safe, no third-party imports):

```bash
python3 -c "import json,os;c=json.load(open(os.environ['MOLAGENT_EFFECTIVE_CONFIG']));print(json.dumps({'runner':c.get('runner'),'binaries':c.get('binaries'),'lammps_defaults':c.get('lammps_defaults'),'skill':(c.get('skills') or {}).get('solvent_pack')},indent=1))"
```

- CHECK: the command prints JSON containing `runner.mode` and `binaries.lammps`.
- ON FAIL (`KeyError: 'MOLAGENT_EFFECTIVE_CONFIG'` or file missing): stop and tell the user to
  run `/molagent:doctor`; do not hardcode an account, partition, module, or binary path.

## Inputs / outputs

**Input** — exactly one LAMMPS `atom_style full` data file describing ONE molecule, with
`Masses` and the `Pair Coeffs` / `Bond Coeffs` / `Angle Coeffs` / `Dihedral Coeffs` /
`Improper Coeffs` sections it needs. `Velocities` is parsed and dropped. Box must be
orthorhombic. Atoms lines must be `id mol type q x y z`.

**Outputs** (all relative to the working directory the command is run in; `<label>` =
input filename without its extension):

| path | when | content |
|---|---|---|
| `<output>` | `num_structures == 1` | packed LAMMPS data file |
| `<output_base>_1.data` … `_N.data` | `num_structures > 1` | one packed file per structure |
| `conformer_<label>/molecule.data` | `conformers: true` | single-molecule data file fed to LAMMPS |
| `conformer_<label>/conformer.in` | `conformers: true` | generated LAMMPS input |
| `conformer_<label>/conformers.dump` | `conformers: true` | `id type xu yu zu`, one frame per dump interval |
| `conformer_<label>/conformer.log` | `conformers: true` | LAMMPS log |
| `conformer_<label>/lammps_screen.log` | `conformers: true` | LAMMPS stdout+stderr |
| `pack_<label>_compute.yaml` | `--submit` | config re-read on the compute node, `submit` forced false |
| `submit_pack_<label>.slurm` | `--submit` | rendered batch script |
| `pack_<jobid>.log` / `pack_<jobid>.err` | `--submit` | job stdout / stderr |

The output box always starts at the origin: `xlo ylo zlo = 0` and `xhi yhi zhi = Lx Ly Lz`.
No `Velocities` and no image flags are written.

## Procedure

### 1. Ask the user every question below, in ONE batch, before doing anything else

Never fill any of these in from prior context, from an example YAML, or from the Defaults
table. Ask, then wait for answers.

1. `"Which single-molecule LAMMPS data file should I pack? (absolute path)"`
2. `"Which mode? box-count (you fix box + count, density follows) / count-density (you fix count + density, cubic box computed) / box-density (you fix box + density, count computed)"` — allowed answers: `box-count`, `count-density`, `box-density`.
3. Ask separately, only the ones the chosen mode needs:
   - `"How many molecules? (integer)"`
   - `"Target density in g/cm^3? (number)"`
   - `"Box size in Angstrom? (one number for a cubic edge, or three as Lx,Ly,Lz)"`
4. `"Output filename?"`
5. `"How many independent packed boxes (num_structures)? (integer; 1 unless you want replicates)"`
6. `"Randomize the placement queue? (on / off — off is deterministic with a fixed seed)"` and, if off or if reproducibility is wanted, `"Random seed? (integer)"`
7. `"dispersion_k — best-of-K trial placements? (1 = fast/sloppy, 5 = denser/slower, 10 = very dense)"`
8. `"min_dist — minimum inter-molecular atomic separation in Angstrom? (2.0 is typical for small solvents; larger for ionic liquids, big rings, polymers)"`
9. `"Run the LAMMPS NVT vacuum conformer harvest? (on / off)"` — state the rule when asking:
   ON for small flexible molecules (DME, glymes, alkyl chains); OFF for rigid molecules and
   OFF for long polymer chains, because an isolated chain in vacuum collapses to a globule on
   the ps timescale and the harvested geometry is unphysical — rely on post-packing NPT
   equilibration instead.
10. Only if conformers = on: `"How many conformers to harvest (max 100)?"` and
    `"Conformer production temperature in K? Default is the heavy-atom cap min(500, 200+50*sqrt(n_heavy)) — OK?"`
11. `"Submit to the scheduler or run locally?"` — and if submitting: `"ntasks?"`, `"mem?"`,
    `"walltime (HH:MM:SS)?"`.

- CHECK: every question above has an explicit answer from the user, or the user said
  "use defaults" after seeing the question.
- ON FAIL: do not proceed. Ask the missing question again. Do not guess.

### 2. Validate the input file before writing any config

Assign the path the user gave in step 1 and move into that directory — every remaining step
in this Procedure (run.yaml, outputs, `conformer_<label>/`) runs from here:

```bash
INPUT="<absolute path from step 1, question 1>"
cd "$(dirname "$INPUT")"
grep -nE "xy xz yz|xlo xhi|ylo yhi|zlo zhi|atoms$|atom types|Pair Coeffs|Masses|Velocities" "$INPUT" | head -20
```

- CHECK 1: no `xy xz yz` line, or its first three numbers are all `0`.
- ON FAIL 1: stop. Triclinic input is hard-rejected by the parser. Tell the user the molecule
  file must be rewritten in an orthorhombic cell (`wrap-unwrap`).
- CHECK 2: a `Masses` section exists and, if conformers will be run, a `Pair Coeffs` section
  exists.
- ON FAIL 2 with conformers on: stop and ask
  `"The input has no Pair Coeffs section, so the vacuum LAMMPS run cannot start. Turn the conformer harvest off, or supply a data file with Pair Coeffs. (off / new file)"`.
- CHECK 3 (conformers on only): the conformer run hardcodes the `lammps_defaults.*` style set
  (`pair_style lj/cut/coul/long 12.0`, `bond_style`/`angle_style`/`improper_style harmonic`,
  `dihedral_style nharmonic`) and no flag changes it. A LAMMPS data file stores no style
  directives, so ask the user:
  `"Was this data file generated as OPLS-AA (opls-pipeline / ligpargen-from-mol) — harmonic bonds/angles/impropers and nharmonic dihedrals? (yes / no / unsure)"`.
- ON FAIL 3 (`no`): the conformer harvest cannot run on this file. Ask whether to continue with
  `conformers: false` (allowed answers: `off` / `abort`).
- On `unsure`: continue. A style mismatch surfaces later as
  `[conformer_gen] LAMMPS returned error code <n>` (Failure modes).

### 3. Resolve the environment

```bash
LAMMPS_BIN="$("$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" lammps)"
echo "$LAMMPS_BIN"
PACK_PY="$MOLAGENT_PKG_ROOT/skills/solvent-pack/scripts/pack.py"
```

- CHECK: a path or executable name is printed and the command exits 0.
- ON FAIL: if conformers = off, ignore this (LAMMPS is not needed). If conformers = on, stop
  and report the resolver's message to the user; do not install or load anything.
- Decide dispatch from `runner.mode` read in Dependencies:
  `runner.mode == "slurm"` → `submit: true`. `runner.mode == "local"` → `submit: false`.
- Never run with `submit: false` on a login node when conformers = on; the conformer stage
  launches LAMMPS.
- If conformers = on AND `submit: false`, add the resolved command to `run.yaml` in step 4:
  `lammps_cmd: <runner.local.mpirun> -np <runner.local.ntasks> <LAMMPS_BIN>` (omit the
  `mpirun -np N` prefix when `runner.local.ntasks` is 1). Do not set `lammps_cmd` on the
  scheduler path — the batch job's `module load` puts `lmp_mpi` on PATH and auto-detection
  uses it.

### 4. Write the run config

Write `run.yaml` in the working directory that holds the input data file. Flat `key: value`
only — no nesting, no lists needed.

```yaml
input:             molecule.data
output:            packed.data
mode:              count-density
count:             500
density:           0.87
num_structures:    1
randomize:         false
seed:              42
min_dist:          2.0
dispersion_k:      2
conformers:        true
conformer_temp:    358
conformer_count:   100
conformer_timeout: 7200
submit:            false            # flip to true only at step 7b
ntasks:            8
mem:               8gb
walltime:          08:00:00
```

Write `submit: false` here even when step 3 chose scheduler dispatch — the AUDIT block in
step 5 is printed only by the local code path, which runs whenever `submit: false`.

Allowed keys only (any other key is silently ignored with a `[WARN] unknown YAML key`):
`input`, `output`, `mode`, `count`, `density`, `box_cubic`, `box`, `num_structures`,
`min_dist`, `dispersion_k`, `max_attempts`, `randomize`, `seed`, `conformers`,
`conformer_temp`, `conformer_count`, `conformer_timeout`, `allow_extreme_temp`,
`allow_conformer_fallback`, `submit`, `lammps_cmd`, `ntasks`, `mem`, `walltime`.
Dashed spellings (`min-dist`, `box-cubic`, …) are accepted for the same keys.

Include only the keys the chosen mode needs:
- `mode: box-count` → `count` + (`box_cubic` OR `box: "X,Y,Z"`)
- `mode: count-density` → `count` + `density` (box is cubic, computed)
- `mode: box-density` → `density` + (`box_cubic` OR `box: "X,Y,Z"`)

- CHECK: `grep -c ':' run.yaml` equals the number of lines you intended, and every key appears
  in the allowed list above.
- ON FAIL: fix the key name. A misspelled key is dropped silently and the run uses the default.

### 5. Dry-run the audit and show it to the user

```bash
python3 "$PACK_PY" --config run.yaml < /dev/null
```

With `submit: false` this prints the AUDIT block, then reads EOF at `Proceed?  [y/N]` and
exits 2. Exit code 2 here is expected. Copy the AUDIT block verbatim to the user.

- CHECK 0: the output contains the line `solvent-pack: dry-run AUDIT`.
- ON FAIL 0 (output instead starts with `User YAML:` / `Wrote compute-node YAML`): `run.yaml`
  still has `submit: true`; the scheduler path never prints the audit. Set `submit: false` and
  re-run this step.
- CHECK 1: no line beginning `[ERR]` appears; the audit prints `Box (Ang)`, `Count`,
  `Density (actual)` and — if conformers are on — the `Conformer plan` block.
- ON FAIL 1: match the `[ERR]` text against the Failure modes table and fix `run.yaml`.
- CHECK 2 (only when `density` was given): `Density mismatch` is `< 1.00 %`.
- ON FAIL 2: report the printed mismatch and ask
  `"Rounding to an integer molecule count gives <x> % density error. Accept, or change the count? (accept / <new count>)"`.
- CHECK 3: no `[!] WARNING: '<label>' longest dim ... vs smallest box side` line.
- ON FAIL 3: the molecule is longer than 0.9 × the smallest box side. Stop and ask
  `"The molecule's longest dimension is <d> A against a smallest box side of <L> A, so it will wrap heavily under PBC. Enlarge the box or lower the count? (box <L> / count <N> / proceed)"`.
- CHECK 4 (conformers on): the audit's `est wall ~<M> min` satisfies `M * 60 < conformer_timeout`
  AND, when submitting, `M < 0.5 * walltime_in_minutes`.
- ON FAIL 4: raise `conformer_timeout` and/or `walltime`, or lower `conformer_count`, then
  re-run this step.
- CHECK 5 (conformers on): `timestep` is `1 fs` whenever `T_max in sim >= 600`, and `2 fs`
  below that. This is set automatically; if it disagrees, stop and report — do not override.

### 6. Echo the resolved plan and get explicit approval

Present a single table to the user: mode, count, box (Lx × Ly × Lz), target density, actual
density, min_dist, dispersion_k, randomize, seed, conformers on/off with prod temperature and
frame count, dispatch target, ntasks, mem, walltime. Then ask:
`"Proceed with this exact plan? (yes / no / change <field> <value>)"`.

- CHECK: the user answered `yes`.
- ON FAIL: apply the requested change to `run.yaml` and return to step 5. Do not pass `--yes`
  before an explicit `yes`.

### 7a. Local run (only when `submit: false` and step 3 chose `runner.mode == "local"`)

```bash
python3 "$PACK_PY" --config run.yaml --yes
```

- CHECK: stdout ends with `Done.  Outputs:` followed by the absolute path of each written file.
- ON FAIL: match the error against the Failure modes table.

### 7b. Scheduler run (only when step 3 chose `runner.mode == "slurm"`)

**(a) Render without submitting.** Set `submit: true` in `run.yaml`, then:

```bash
python3 "$PACK_PY" --config run.yaml < /dev/null
```

It prints `User YAML:`, writes `pack_<label>_compute.yaml`, prints the `va` / `job-limits`
preflight, prints `Rendered: <path>`, then reads EOF at `sbatch?  [y/N]` and exits 2 WITHOUT
submitting. Exit code 2 here is expected.

- CHECK 0: a line `Rendered: .../submit_pack_<label>.slurm` is printed.
- ON FAIL 0: match the `[ERR]` text against the Failure modes table; nothing was submitted.

**(b) Verify the rendered script before submitting.**

```bash
grep -E "^#SBATCH|^module load|^python3" submit_pack_<label>.slurm
```

- CHECK 1: `--account`, `--partition`, `--qos` match `runner.slurm.account`,
  `runner.slurm.default_partition`, `runner.slurm.qos` from step 3, and `module load` matches
  `binaries.lammps_module`.
- ON FAIL 1: do not run the submit command below; report the exact mismatch (rendered value
  vs molagent.json value) to the user. Do not edit any script to fix it.
- CHECK 2: the preflight output shows non-zero remaining allocation for the account. If both
  preflight lines end in `-- not found in PATH`, this site provides no allocation tool: record
  that in the report and treat CHECK 2 as passed.
- ON FAIL 2: do not run the submit command below; report the preflight output to the user.
- CHECK 3: `--time` equals the approved walltime and `--ntasks` the approved ntasks.
- ON FAIL 3: do not run the submit command below; correct `run.yaml`, re-run from (a).

**(c) Submit.**

```bash
python3 "$PACK_PY" --config run.yaml --yes
```

`--yes` on the scheduler path skips only the `sbatch?` confirmation; the compute node re-reads
`pack_<label>_compute.yaml`, which has `submit` forced to false.

- CHECK: `Submitted: Submitted batch job <jobid>` is printed. Record the printed `<jobid>` as
  `JOBID=<jobid>`.
- ON FAIL (`[ERR] sbatch rc=<n>`): report stderr verbatim; do not resubmit.

### 8. Verify the packed file(s)

Only if step 7b submitted a job (skip this block for a step 7a local run — it already
finished before printing `Done.  Outputs:`): wait for the job first.

```bash
squeue -h -j "$JOBID" | wc -l          # repeat until it prints 0
```

- CHECK: prints `0`. Then continue with the checks below, reading `pack_<jobid>.log`.
- ON FAIL (prints `1`): the job is still queued or running. Wait and re-run this command; do
  not inspect the outputs yet.

```bash
head -15 <output>
```

Compare against the run stdout (or `pack_<jobid>.log` for a submitted job).

- CHECK 1: the printed `[OK]  Wrote '<output>'` atom count equals
  `count × atoms/mol` from the audit.
- ON FAIL 1: one or more `[!!]  WARNING: Could not place '<label>' copy N` lines appeared and
  those molecules were skipped, so the real density is below target. Report the number of
  missing molecules and ask
  `"<k> molecules could not be placed. Enlarge the box, lower the count, or lower min_dist? (box <L> / count <N> / min_dist <d>)"`.
- CHECK 2: the contact scan printed `[OK]  No inter-molecular contacts below 1.50 Ang`.
- ON FAIL 2: report the number of close contacts and state that the file must go through a
  LAMMPS energy minimisation before production MD. Only re-pack if the user asks.
- CHECK 3: the bond check printed `[OK]  Bond check PASSED`.
- ON FAIL 3: `[!!]  WARNING: N bond(s) exceed 2.5 Ang` — list the offending bond types to the
  user. C-S, S-S, P-O and metal-ligand bonds legitimately exceed 2.5 A; anything else means a
  molecule was split across PBC. Do not hand-edit the file.
- CHECK 4 (conformers on): the run printed `extracted <n> frames` with `n >= 1` and
  `using <m> conformers`.
- ON FAIL 4: read `conformer_<label>/conformer.log` and `conformer_<label>/lammps_screen.log`
  and match against the Failure modes table.
- CHECK 5: the header `atom types` / `bond types` counts equal the input's counts (single
  species, no type merging).
- ON FAIL 5: report the discrepancy; do not patch the file.

### 9. Second species / mixed system

Only if the user wants more than one species. Re-run steps 1–8 for the second species with its
own answers, then hand off:

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/merge-data/scripts/merge.py" polymer_box.data solvent_box.data -o merged.data
```

- CHECK: follow the `merge-data` skill's own procedure from here; the solvent box must be at
  least as large as the polymer box in every axis.
- ON FAIL: re-run this skill for the solvent with a box that satisfies that constraint. Never
  tile or replicate a packed box.

## Defaults

| setting | default | override |
|---|---|---|
| `output` | `packed_system.data` | `--output` / `output:` |
| `num_structures` | 1 | `--num-structures` / `num_structures:` |
| `min_dist` (inter-molecular, A) | 2.0 | `--min-dist` / `min_dist:` |
| `dispersion_k` | 2 | `--dispersion-k` / `dispersion_k:` |
| `max_attempts` per molecule | 300000 | `--max-attempts` / `max_attempts:` |
| `randomize` placement queue | true | `--no-randomize` / `randomize: false` |
| `seed` | none (non-reproducible) | `--seed` / `seed:` (structure *i* uses `seed + i`) |
| `conformers` | true | `--no-conformers` / `conformers: false` |
| `conformer_temp` | `min(500, 200 + 50*sqrt(n_heavy))` K, heavy = mass > 4.0 | `--conformer-temp` / `conformer_temp:` |
| `conformer_count` | `min(count * num_structures, 100)` | `--conformer-count` / `conformer_count:` |
| `conformer_timeout` | 7200 s | `--conformer-timeout` / `conformer_timeout:` |
| equilibration stages (T_start, T_end, ps) | `(500,500,30)`, `(500,500,30)`, `(500,300,40)` | none |
| production length | `50 ps × conformer_count` | `--conformer-count` only |
| dump interval | 50 ps | none |
| timestep | 2 fs, forced to 1 fs when any stage T ≥ 600 K | none |
| conformer thermostat damping | `100 × dt` | none |
| close-contact scan threshold | 1.5 A | none |
| bond-length warning threshold | 2.5 A | none |
| `submit` | false (local run) | `--submit` / `submit: true` |
| `ntasks` | `$SLURM_NTASKS`, else 8 | `--ntasks` / `ntasks:` |
| `mem` | `8gb` | `--mem` / `mem:` |
| `walltime` | `20:00:00` | `--walltime` / `walltime:` |
| LAMMPS command | auto-detect `lmp_mpi`, then `lmp`, prefixed `mpirun -np <ntasks>` when ntasks > 1 | `--lammps-cmd` / `lammps_cmd:` |
| confirmation gate | interactive `[y/N]` | `--yes` (only after the user approved step 6) |

## Limits

- **One species per invocation.** Two or more species → run once per species, then `merge-data`.
- **Triclinic input**: hard-rejected at parse time. No workaround inside this skill.
- **`atom_style full` only**: Atoms lines must be `id mol type q x y z`.
- **`conformer_count` is hard-capped at 100.** Requesting more is silently reduced to 100; the
  packer then samples those 100 conformers with replacement across all copies.
- **Conformer T ≥ 1000 K**: hard error. Only `--allow-extreme-temp` bypasses it, and at
  1000+ K isolated all-atom molecules in vacuum lose hydrogens or fragment, so the harvested
  conformers are unphysical. Do not pass it without the user explicitly asking.
- **Conformer T ≥ 800 K**: warning; inspect the harvested frames for stretched bonds.
- **Conformer T ≥ 600 K**: timestep is forced to 1 fs. At dt = 2 fs above 600 K LAMMPS aborts
  with `bond atoms missing`. Never override the timestep.
- **Empty conformer dump (0 frames)**: hard error by design. `--allow-conformer-fallback`
  silently substitutes the single input geometry and destroys the conformer ensemble — only
  use it when the user explicitly accepts a single-conformer box.
- **Conformer harvest is scientifically wrong for long polymer chains**: vacuum NVT collapses
  a chain to a globule. Use `conformers: false` and equilibrate with NPT afterwards.
- **Conformer force-field styles are fixed** — see step 2 CHECK 3 for the exact style set and
  the ask-the-user gate; no flag changes it.
- **No `Velocities` and no image flags** are written. The packed file needs energy minimisation
  and equilibration before production MD.
- **Never edit `scripts/pack.py`** or any other script to hardcode a run; every knob is a YAML
  key or a CLI flag.
- **With `--config`, boolean CLI flags are ignored.** `submit`, `conformers`, `randomize`,
  `allow_extreme_temp` and `allow_conformer_fallback` take their value from the YAML file;
  passing `--submit`, `--no-submit`, `--conformers`, `--no-conformers`, `--randomize` or
  `--no-randomize` on the same command line has no effect. Change the YAML key instead.
  `--yes` is not a YAML key and always applies.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `[ERR] --input not found: ...` | wrong path in `input:` | correct the path; do not create the file |
| `[ERR] --mode is required` | `mode:` missing or misspelled | set one of `box-count`, `count-density`, `box-density` |
| `[ERR] box-count mode requires --count and (--box-cubic OR --box)` (and the equivalents for the other two modes) | mode's two driving values not both given | add the missing key from step 4 |
| `[ERR] --box must be 'X,Y,Z' floats` | `box:` not three comma-separated numbers | use `box: "60.0,60.0,120.0"` or `box_cubic:` |
| `ValueError: [parse_lammps_data] Triclinic input box detected` | non-zero `xy xz yz` in the input | stop; the input must be rebuilt orthorhombic |
| `[WARN] unknown YAML key '<k>' -- ignoring` | key not in the allowed list of step 4 | fix the spelling and re-run; the value was silently dropped |
| `[ERR] could not auto-detect lmp_mpi / lmp` | no LAMMPS on PATH in a local run | add `lammps_cmd:` to `run.yaml` built from `binaries.lammps` (step 3), or set `conformers: false` |
| `[conformer_gen] LAMMPS command not found: '<cmd>'` | `lammps_cmd:` (or `--lammps-cmd`) points at a missing binary | re-resolve with `resolve_binary.sh lammps` |
| `[conformer_gen] Requested T_max=<T> K >= 1000 K` | `conformer_temp` too high | lower it to the heavy-atom cap; do not pass `--allow-extreme-temp` unasked |
| `[conformer_gen] LAMMPS returned error code <n>` | FF styles or coeffs in the data file do not match the fixed conformer styles | read `conformer_<label>/conformer.log`; if the styles differ, set `conformers: false` |
| `[conformer_gen] LAMMPS timed out (>N s)` | production length exceeds `conformer_timeout` | lower `conformer_count` or raise `conformer_timeout` |
| `[conformer_gen] Dump file not found` | LAMMPS aborted before production | read `conformer_<label>/lammps_screen.log` |
| `[conformer_gen] LAMMPS dump produced 0 frames` | run aborted mid-equilibration, or pair cutoff too large for the vacuum box | read `conformer_<label>/conformer.log`; fix the cause, do not use `--allow-conformer-fallback` to hide it |
| `[!] WARNING: '<label>' longest dim ... vs smallest box side` | molecule longer than 0.9 × the smallest box side | enlarge the box or reduce the count (step 5, CHECK 3) |
| `[!!] WARNING: Could not place '<label>' copy N after M attempts` | box too dense for `min_dist` | molecule is skipped and density falls short — enlarge box, lower count, or lower `min_dist` |
| `found <n> close contact(s)` with n > 0 | placement accepted contacts below 1.5 A | energy-minimise in LAMMPS before production MD |
| `[!!]  WARNING: <n> bond(s) exceed 2.5 A` | molecule split across PBC, or legitimately long bonds (C-S, S-S, P-O, metal-ligand) | inspect the listed bond types before assuming a packing artefact |
| `[ERR] sbatch rc=<n>` | submission rejected | report stderr verbatim; check account/partition/qos against `runner.slurm.*` |
| job log stops after the audit with no output file | compute-node run hit the walltime | raise `walltime` or lower `conformer_count` and resubmit |
