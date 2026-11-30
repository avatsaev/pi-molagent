---
name: solvent-pack
description: >
  Pack copies of ONE molecule into an orthorhombic box at a target count, density or box
  size. The output format follows the input format. A `.mol2`, `.pdb` or `.xyz` in gives the
  same format out and is pure geometry — no force field, no LAMMPS. A LAMMPS
  `atom_style full` `.data`/`.lmp` in gives a `.data` out with its force field carried
  through, and can optionally harvest thermally sampled conformers first with a vacuum NVT
  run. Use for "build a solvent box", "pack 500 DME at 0.87 g/cm3", "make a bulk box of this
  molecule", "fill a 25 A cube with 100 water", "solvent box for a chi calculation", or
  "generate an initial configuration for MD". Packing is fixed by any two of count, density
  and box; the skill asks for the missing one and never guesses it. Single species only;
  triclinic boxes are hard-rejected.
---

# solvent-pack

Produces one (or `num_structures`) files containing `count` copies of a single input
molecule in an orthorhombic box, every molecule whole and no inter-molecular contact below
`min_dist`. The output is written in the format the input was given in.

## When to use

- The user asks to pack / build / fill a box with copies of one molecule, at a given
  density, count, or box size.
- The user needs a starting configuration for bulk MD, a solvent box, or a loose polymer box
  to be compressed by NPT afterwards.
- **Do NOT use** to combine two species into one file → pack each, then `merge-data`.
- **Do NOT use** to only wrap/unwrap or convert a file → `wrap-unwrap`.
- **Do NOT use** to pull molecules out of an existing box → `extract-molecules`.
- **Do NOT use** to generate force-field parameters → `forcefield-opls` first.

## Route

The input format decides everything. Establish it before anything else.

| input | output | force field | LAMMPS | scheduler | conformer harvest |
|---|---|---|---|---|---|
| `.mol2` `.pdb` `.xyz` | same format | none | not used | not used | **unavailable** |
| `.data` `.lmp` | `.data` | carried through | harvest only | harvest only | available |

**Geometry route** — placement, PBC contact check and writing. Placement is numpy and
runs for as long as the molecules are awkward: ten polymer chains take about a minute.
It goes wherever `runner.mode` says, which is the scheduler on a cluster. Sections marked
*LAMMPS route only* do not apply; do not read them, do not resolve `binaries.lammps`.

**LAMMPS route** — same packing, plus the force field is merged and carried into the output,
and a vacuum NVT conformer harvest is available.

The skill never converts between the two. A `.mol2` carries no `Masses` or `Coeffs`, so it
can never be written as a `.data`; asking for that is a hard error naming `forcefield-opls`.

## Inputs / outputs

**Input** — one file holding ONE molecule. Box must be orthorhombic; triclinic is rejected at
parse time. LAMMPS input must be `atom_style full` with Atoms lines `id mol type q x y z`,
plus `Masses` and the Coeffs sections it needs (`Velocities` is parsed and dropped).

**Output** — one folder, `<input stem>_packed/`, created INSIDE the folder the input came
from. `pentamer/final.lmp` gives `pentamer/final_packed/`. It holds the packed structure
`<stem>_packed<same extension>` and one subfolder `details/` with the batch script, the
compute-node YAML, the job log and any conformer harvest. Nothing is written beside the
input and nothing is written to the working directory. `num_structures > 1` writes
`<stem>_packed_1.<ext>` … `_N.<ext>` in the same folder. `--output` names the file
directly and its own folder becomes the run folder.

The box always starts at the origin. No `Velocities` and no image flags are written; the
packed file is a starting configuration, not an equilibrated one.

| format | box written as | bonds | charges |
|---|---|---|---|
| mol2 | `@<TRIPOS>CRYSIN` | `@<TRIPOS>BOND`, orders preserved | preserved |
| pdb | `CRYST1` | `CONECT` | not a pdb field |
| xyz | `Lattice="..."` in the comment | none | none |
| LAMMPS | header `xlo xhi` … | `Bonds` | preserved |

Atom names, atom types and residue fields are restored from the input molecule, so a packed
mol2 is the input molecule repeated, not a generic element dump.

## Procedure

### 1. Establish the route and the two numbers

```bash
S="$MOLAGENT_PKG_ROOT/skills/solvent-pack/scripts"
python3 "$S/molio.py" <input>
```

- CHECK: prints `format:` and, for a geometry input, the atom count, molar mass and
  `route: geometry only`.
- ON FAIL (`unrecognised format`, or extension/content mismatch): stop and report the
  message. Do not rename the file and do not convert it.

Packing is fixed by **any two of** `count`, `density`, `box`. The third follows.

- If the user gave two, you have everything. Proceed.
- If the user gave one, **ask for one more, and only that**:
  `"You gave <what they gave>. I need one more: a target density in g/cm^3, or a box edge in Angstrom. Which?"`
- If the user gave none, ask for two.

- CHECK: two of the three are now known, from the user.
- ON FAIL: do not proceed. Never supply a density from the molecule's identity — that water
  is 1.0 g/cm³ is exactly the kind of inference this skill must not make.

Everything else has a default (see Defaults) and is **stated in the report, not asked**.

### 2. Pack

```bash
python3 "$S/pack.py" --input <input> --count <n> --density <rho> --yes
```

Give `--box-cubic <L>` or `--box "X,Y,Z"` instead of `--density` when the user fixed the box.
`--mode` is inferred from which two you pass; pass it only to be explicit.

The run prints the feasibility verdict, then the audit, then packs.

- CHECK: `FEASIBLE` and, at the end, `Done.  Outputs:` with the path. On the LAMMPS route the
  input molecule is charge-checked first and every packed box after it is written
  (`lib/check_charges.py`: whole-number totals, net charge 0, H positive, O and F negative): each
  `CHARGE CHECK` block ends `VERDICT=PASS`.
- ON `[STOP] the input molecule stopped at the charge check`: nothing was packed or submitted.
  `VERDICT=NEED` → the molecule is an ion, or some H carry a negative charge: ask each NEED question
  verbatim, on yes re-run with the option it names, `--molecule-charge <its charge>` or
  `--min-h-charge <value>` (the lowest H charge the user confirmed). `VERDICT=FAIL` → report the failed lines verbatim; the input's
  charges are wrong. Never edit charges.
- ON `[STOP] ... packed file(s) failed the charge check`: those files were renamed
  `<file>.QUARANTINE`; report the failed lines.
- ON FAIL `[STOP] not attempting this pack`: the request is too dense for `min_dist` — see
  the gate below. Do not re-run with `--allow-dense` unless the user says so.
- ON FAIL `[ERR] you gave a count but no box and no density`: return to step 1 and ask.

#### The density gate

The packer places molecules one at a time and rejects any placement closer than `min_dist`.
That is the same as requiring exclusion bodies — spheres of radius `min_dist/2` on each atom
— never to overlap, so feasibility is a packing fraction:

```
phi = count * V_exclusion / V_box
```

Random sequential placement jams near `phi = 0.38` and slows sharply well before it.
Measured, 100 water at 1.0 g/cm³:

| `min_dist` | phi | result |
|---|---|---|
| 1.6 | 0.185 | packed in 1.2 s |
| 1.8 | 0.249 | packed in 10.7 s |
| 2.0 (default) | 0.325 | **did not finish in 120 s** |

`pack.py` computes `phi` before placing anything and stops above 0.30, printing the largest
`min_dist` that would work and the density factor that would work. Both are physical choices.

- ON `[STOP]`: put the two options to the user verbatim and let them choose:
  `"At <rho> g/cm^3 with min_dist <d> A this will stall (phi=<phi>). Either lower min_dist to <suggested> A, or pack at <factor>x the density into a bigger box and compress with NPT. Which?"`
- Never lower `min_dist` yourself. A contact criterion is chemistry, not a knob to satisfy a
  tool.

The default `min_dist` of 2.0 Å suits molecules with room around them — DME at 0.87 g/cm³
has 172 Å³ per molecule, a loose polymer box tens of thousands. Water at 1.0 g/cm³ has
29.9 Å³ and needs about 1.66 Å.

### 3. Verify

The run already scanned the result. Read its three verdicts.

- CHECK 1: `[OK]  Wrote '<output>'` and the atom count equals `count × atoms/mol`.
- ON FAIL 1: `[!!] WARNING: Could not place ... copy N` — those molecules were skipped and the
  real density is below target. Report how many are missing and ask whether to enlarge the
  box, lower the count, or lower `min_dist`.
- CHECK 2: `[OK]  No inter-molecular contacts below 1.50 Ang`.
- ON FAIL 2: report the count and state the file must be energy-minimised before production
  MD. Only re-pack if the user asks.
- CHECK 3: `[OK]  Bond check PASSED`.
- ON FAIL 3: `<n> bond(s) exceed 2.5 Ang` — C-S, S-S, P-O and metal-ligand bonds legitimately
  do; anything else means a molecule was split across PBC. List the bond types. Do not
  hand-edit the file.

### 4. Report

State the output path, the count and the achieved density. Then, on the LAMMPS
route only, the one-line conformer note above. Nothing else: not the seed, not
phi, not min_dist, and no advice about what to do with the file next.

### 5. Second species

Only if the user wants more than one species. Re-run steps 1–4 for it, then:

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/merge-data/scripts/merge.py" a_box.data b_box.data -o merged.data
```

- CHECK: follow `merge-data`'s own procedure; the solvent box must be at least as large as
  the polymer box on every axis.
- ON FAIL: re-pack the solvent to satisfy that. Never tile or replicate a packed box.

## LAMMPS route only — conformer harvest and scheduler

Skip this whole section for a geometry input.

The harvest runs a vacuum NVT trajectory and samples frames, so copies differ in
conformation instead of being rotations of one geometry. It is **off by default**.

Do not ask. Pack without it, and add one line to the report:

> Packed without conformer harvest: every copy is the same geometry, rotated.
> Add `--conformers` to sample shapes first — worth it for small flexible
> molecules, not for rigid ones or long chains.

Only pass `--conformers` when the user asks for it.

### Dependencies

| need | molagent.json key | resolved via |
|---|---|---|
| LAMMPS executable | `binaries.lammps` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" lammps` — needed only when harvesting locally |
| LAMMPS module in the batch job | `binaries.lammps_module` | fixed `module load` line in `scripts/pack_submit.slurm.tmpl`; compare it against the rendered `submit_pack_<label>.slurm` and abort on mismatch. Never edit the template |
| local vs scheduler | `runner.mode` | `submit: true` (slurm) or `false` (local) |
| account / partition / qos | `runner.slurm.*` | defaults inside `scripts/slurm_dispatch.py`; compare the rendered `#SBATCH` lines against these keys and abort on mismatch |
| MPI ranks and launcher | `runner.local.ntasks`, `runner.local.mpirun` | `--ntasks`, `--lammps-cmd` |
| packing thresholds | `skills.solvent_pack.default_min_dist`, `.default_dispersion_k` | `--min-dist`, `--dispersion-k` |

```bash
python3 -c "import json,os;c=json.load(open(os.environ['MOLAGENT_EFFECTIVE_CONFIG']));print(json.dumps({'runner':c.get('runner'),'binaries':c.get('binaries')},indent=1))"
```

- CHECK: prints JSON containing `runner.mode` and `binaries.lammps`.
- ON FAIL: stop and tell the user to run `/molagent:doctor`. Do not hardcode an account,
  partition, module or binary path.

### Running it

```bash
python3 "$S/pack.py" --input mol.data --count 500 --density 0.87 --conformers --yes
```

`runner.mode` decides where this runs: `slurm` submits, `local` runs here. `--submit` and
`--no-submit` override it for one call. Both routes submit — placement is numpy either way.

- Never harvest locally on a login node; the harvest launches LAMMPS.
- CHECK: the run printed `extracted <n> frames` with `n >= 1`, then `using <m> conformers`.
- ON FAIL: read `conformer_<label>/conformer.log` and `lammps_screen.log`, and match against
  Failure modes.
- After `--submit`, wait with `squeue -h -j "$JOBID" | wc -l` until it prints `0`, then read
  `pack_<jobid>.log` and apply the step 3 checks to it.

### YAML form

Every flag is also a flat `key: value` in a file passed as `--config run.yaml`. Allowed keys:
`input`, `output`, `mode`, `count`, `density`, `box_cubic`, `box`, `num_structures`,
`min_dist`, `dispersion_k`, `max_attempts`, `allow_dense`, `randomize`, `seed`, `conformers`,
`conformer_temp`, `conformer_count`, `conformer_timeout`, `allow_extreme_temp`,
`allow_conformer_fallback`, `submit`, `lammps_cmd`, `ntasks`, `mem`, `walltime`.

An unknown key is dropped with `[WARN] unknown YAML key` and its default is used silently, so
check the spelling. With `--config`, boolean CLI flags are ignored — set the YAML key instead.
`--yes` always applies.

## Defaults

Stated in the report, never asked.

| setting | default | override |
|---|---|---|
| output path | `<input stem>_packed/<stem>_packed<input ext>`, inside the input's folder | `--output` |
| output format | the input's format | not overridable |
| `mode` | inferred from which two of count/density/box are given | `--mode` |
| `min_dist` (Å) | 2.0 | `--min-dist` |
| `seed` | 20260817 — a run is reproducible | `--seed` (structure *i* uses `seed + i`) |
| `num_structures` | 1 | `--num-structures` |
| `dispersion_k` | 2 | `--dispersion-k` |
| `max_attempts` per molecule | 300000 | `--max-attempts` |
| `randomize` placement queue | true | `--no-randomize` |
| feasibility stop | `phi > 0.30` | `--allow-dense` |
| `conformers` | **false** | `--conformers` (LAMMPS route only) |
| close-contact scan | 1.5 Å | none |
| bond-length warning | 2.5 Å | none |
| `submit` | `runner.mode == 'slurm'` | `--submit` / `--no-submit` |

LAMMPS route, harvest only: `conformer_temp` = `min(500, 200 + 50*sqrt(n_heavy))` K ·
`conformer_count` = `min(count * num_structures, 100)`, hard-capped at 100 ·
`conformer_timeout` 7200 s · equilibration `(500,500,30)`, `(500,500,30)`, `(500,300,40)` ·
production `50 ps × conformer_count` · dump every 50 ps · timestep 2 fs, forced to 1 fs when
any stage is ≥ 600 K · thermostat damping `100 × dt` · `ntasks` `$SLURM_NTASKS` else 8 ·
`mem` 8gb · `walltime` 20:00:00.

## Limits

- **One species per invocation.** Two or more → run once each, then `merge-data`.
- **Triclinic is hard-rejected** at parse time, in every format. No workaround here.
- **Orthorhombic, origin-based boxes only.**
- **The skill does not convert formats.** It writes what it was given.
- **A geometry input has no force field**, so it cannot produce a `.data` and cannot be
  harvested. `forcefield-opls` first.
- **`atom_style full` only** for LAMMPS input: `id mol type q x y z`.
- **xyz carries no bonds**, so a packed xyz cannot be bond-checked. Molecules are still kept
  whole by construction.
- **pdb residue numbers wrap at 9999 and atom serials at 99999** — the format's limit, not
  the packer's. Above that, use mol2.
- **Geometry packing uses numpy**, so it is compute and belongs on a compute node. The
  narrow RULE #0 exception covers plotting, not this. `runner.mode` sends it to the
  scheduler; `--no-submit` is for a machine that has none.
- **Never edit the scripts to hardcode a run.** Every knob is a flag or a YAML key.
- LAMMPS route, harvest only: conformer T ≥ 1000 K is a hard error (`--allow-extreme-temp`
  bypasses it, and molecules fragment there) · T ≥ 800 K warns · T ≥ 600 K forces dt = 1 fs,
  never override it · zero harvested frames is a hard error by design;
  `--allow-conformer-fallback` hides it and destroys the ensemble · the harvest is
  scientifically wrong for long chains.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `[ERR] --input not found` | wrong path | correct it; do not create the file |
| `unrecognised format` | not mol2/pdb/xyz/LAMMPS | report; do not convert |
| `extension says X but the content looks like Y` | mislabelled file | ask the user which it is |
| `you gave a count but no box and no density` | only one of the three given | ask for one more (step 1) |
| `input is mol2 ... a LAMMPS data file cannot be written from it` | `.data` output from a geometry input | `forcefield-opls` first |
| `the conformer harvest ... needs a force field` | `--conformers` on a geometry input | drop it, or parameterize first |
| `[STOP] not attempting this pack` | `phi > 0.30` | put the two options to the user (step 2) |
| `Triclinic input box detected` | non-zero tilt | input must be rebuilt orthorhombic |
| `non-orthorhombic Lattice` / `cell angles are ...` | triclinic cell in an xyz/mol2/pdb | same |
| `no atomic mass known for element 'X'` | element outside the table | give an explicit box instead of a density |
| `[WARN] unknown YAML key` | misspelled key | fix it; the value was dropped and a default used |
| `WARNING: '<label>' longest dim ... vs smallest box side` | molecule longer than 0.9 × smallest side | enlarge the box or lower the count |
| `Could not place '<label>' copy N` | too dense for `min_dist` | density falls short — enlarge box, lower count, or lower `min_dist` |
| `found <n> close contact(s)` | contacts below 1.5 Å accepted | energy-minimise before production MD |
| `<n> bond(s) exceed 2.5 Ang` | split across PBC, or legitimately long | inspect the bond types first |
| `could not auto-detect lmp_mpi / lmp` | no LAMMPS on PATH, harvest on | set `--lammps-cmd` from `binaries.lammps`, or drop `--conformers` |
| `LAMMPS returned error code <n>` | FF styles in the data file differ from the fixed conformer styles | read `conformer_<label>/conformer.log`; drop `--conformers` |
| `LAMMPS dump produced 0 frames` | aborted mid-equilibration, or cutoff too large for the vacuum box | read the log; do not paper over it with `--allow-conformer-fallback` |
| `[ERR] sbatch rc=<n>` | submission rejected | report stderr verbatim; check `runner.slurm.*` |
