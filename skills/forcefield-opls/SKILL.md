---
name: forcefield-opls
description: Build a complete OPLS-AA force field for one organic molecule and hand back a LAMMPS data file. WATER: use this skill and run it — it hands back a ready TIP4P LAMMPS data file plus the settings it needs, immediately, with no question about which model. Do not write water parameters yourself, do not offer a choice of models, do not ask whether they want a box. Takes mol2, mol/sdf, pdb, xyz or anything else OpenBabel reads — non-mol2 inputs are converted in a short prep job. Handles any size — molecules of 200 atoms or fewer go through LigParGen whole, larger ones are fragmented, parameterized per fragment and stitched, and the script decides which. Optionally builds an N-mer first from user-supplied HEAD/TAIL. Use when the user says "OPLS", "OPLS-AA", "parameterize this molecule", "force field for my molecule/polymer/solvent", "LigParGen this", "I need a LAMMPS data file with parameters", "final.lmp", or hands over a mol2 and asks for MD input files.
---

# forcefield-opls

Four commands. The scripts decide the route, do the arithmetic, run the
scheduler job and verify the result. **You choose nothing and compute nothing.**

```
S="$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh"

bash "$S" prep   <input> <outdir>            # only if the input is not a .mol2
bash "$S" plan   <input> <outdir> [flags]
bash "$S" run    <outdir>
bash "$S" status <outdir>
```

## When to use

- The user hands over a `.mol2` and wants OPLS-AA parameters for LAMMPS, at any size.
- The user wants an N-mer of a monomer parameterized (they must supply HEAD and TAIL).
- Do NOT use to replace CM1A-LBCC charges with DFT/CM5 charges → run this first, then `dft-charges`.
- Do NOT use to build a periodic box or a mixture → run this on the single molecule, then `solvent-pack` / `merge-data`.
- Do NOT use to only inspect rings / sidechains / backbone → `structure-analyze`.
- Do NOT use to only build polymer geometry with no force field → `polymer-builder`.
- Do NOT invoke `ligpargen-from-mol` or `opls-pipeline` yourself. They are the internals of this skill and this skill calls them.

## Polymers

"Build me a pentamer ready for simulation" is one command, not two skills:

    opls.sh plan <monomer> <outdir> --head H --tail T --n-monomers 5

It builds the chain and parameterizes it. Do not run `polymer-builder` first —
that builds the geometry twice and stops twice.

## Scope

Run the scripts. Do not reason about what they would produce, lay out routes and
trade-offs, or offer a menu of options they already decide. When a decision is
genuinely the user's the script stops and prints the question — relay that and
nothing else. Asked for a file, produce the file: do not run it, do not
equilibrate it, do not pick a temperature, do not ask whether they meant a box.

## Procedure

### 1. Prep — only when the input is not a `.mol2`

```bash
bash "$S" prep <absolute input> <absolute outdir>
```

Skip it for a `.mol2`. For anything else `plan` refuses and prints this exact
command, so run `plan` first and do what it says.

One short job converts the file to mol2 and cross-checks the molecule's identity
with RDKit and OpenBabel, neither of which runs on a login node. Wait, then
continue to step 2 unchanged.

### 2. Plan

```bash
bash "$S" plan <absolute input.mol2> <absolute outdir>
```

Read **only the exit code**:

| exit | meaning | what you do |
|---|---|---|
| 0 | planned | go to step 3 |
| 10 | a fact is missing | the output has `NEED:` lines. **Ask the user those questions verbatim.** Do not answer them yourself, do not guess, do not derive. Re-run step 1 with their answer as flags. |
| 2 | bad usage / bad input path | fix the path, or ask the user for a valid Tripos mol2 |
| 3 | the input could not be processed | the message names the log. Report it. Do not hand-edit the input. |
| 4 | molagent.json is incomplete | the message names the exact key. Ask the user to set it, then `/molagent:doctor`. Never invent a partition, account or path. |
| 5 | a sibling skill is missing | report it. Do not copy or substitute scripts. |

Nothing is submitted at this step, whatever the exit code.
### 3. Confirm

Print the plan block **as it is** — it states the route, the fragments, every
default and where each came from — and wait. If the mode line reads `AS-IS` and
they meant a polymer, re-run step 2 with `--head`, `--tail`, `--n-monomers`.

### 4. Run

```bash
bash "$S" run <outdir>
```

Depends on `runner.mode`: `slurm` prints `STATE=SUBMITTED` and one job id then
returns — **stop there**; `local` runs in the foreground; `dry-run` prints the
job script and submits nothing. The work is identical in all three. Do not poll
it, and do not run anything from `opls-pipeline` or `ligpargen-from-mol` by
hand.

### 5. Status

```bash
bash "$S" status <outdir>
```

| STATE | meaning |
|---|---|
| `PLANNED` | planned, not submitted |
| `NEEDS_INPUT` | waiting on a user answer; `STATE.detail` has the question |
| `SUBMITTED` / `RUNNING` | the job is working. Nothing for you to do. |
| `DONE` | `forcefield/final.lmp` passed every check |
| `FAILED` | outputs quarantined; `REPORT.md` names the failed check |
| `VANISHED` | the job left the queue without writing a final state |

The `NEXT=` line says exactly what to do. Follow it.

### 6. Report

Read `<outdir>/REPORT.md` and relay it: route, fragment table, net formal charge,
verification table, file paths. Report the net formal charge explicitly and ask
the user to confirm it matches the protonation state they intended — it comes
from the structure alone and nothing downstream questions it.

## Flags for `plan`

| flag | default | notes |
|---|---|---|
| `--name` | input basename | used for filenames and the residue code |
| `--resname` | first 3 letters of the name, X-padded | exactly 3 characters |
| `--charge-model` | `ligpargen.charge_model`, else `CM1A-LBCC` | `CM1A` or `CM1A-LBCC` |
| `--opt` | `0` | BOSS optimization level; `0` = single point at the input geometry |
| `--improper-style` | **none — you must ask** | `cvff` or `harmonic`. See below. |
| `--confirm-perceived` | off | required when the input carried no bond orders. See below. |
| `--head` `--tail` `--n-monomers` | none | **all three together** switch on polymer mode |
| `--regio` `--tacticity` `--junction-dihedral` `--seed` | `ht` `iso` `0` `42` | polymer geometry only |
| `--force-fragment` | off | fragment even when the molecule would fit whole |
| `--max-fragment-atoms` | designer's own cap | lower it to force a small molecule to fragment for real |

## Input formats

| format | bond orders | what happens |
|---|---|---|
| `.mol2` | read from the file | used directly, no prep |
| `.mol` `.sdf` | read from the file | prep converts to mol2 |
| `.pdb` `.xyz` and the rest | **perceived from geometry** | prep converts, then you must confirm |

Everything converts to **mol2**: bond orders are what LigParGen types from, what
VMD builds angles and dihedrals from, and what the identity check compares. The
converted file is kept at `<outdir>/prepared/input.converted.mol2`; your original
is never touched.

**Perceived orders are invented chemistry.** `plan` stops and shows the perceived
formula, charge, atom count and SMILES, and continues only once the user confirms
and you re-run with `--confirm-perceived`. Do not confirm for them: RDKit and
OpenBabel agreeing is not proof — both can infer the same wrong orders.

## Bridge radius

On the fragmented route each cut also gets a *bridge* fragment spanning it, which
supplies the bonded terms crossing the cut. Its size is set by a radius.

`plan` tries every radius from 8 down to 3, checks each candidate with
`04_preflight_cuts.py` — which walks the real fragment set and confirms every
atom, bond and angle is covered and no fragment is over the size limit — and uses
the **largest that passes**. Nothing is predicted; a design is accepted because
it was measured. The plan prints the whole window:

```
  bridge radius  5 (largest of 5,4 that fit)
                 8-6    too large        fragJ1 186 exceeds hardcap 175
                 5,4    valid (5 used)   210/210 atoms, 223/223 bonds, 420/420 angles
                 3      loses coverage   418/420 angles
```

Most molecules have one usable value: too large will not go through LigParGen,
too small stops covering the joint. `--bridge-radius N` pins it.

A chain built from a monomer is relaxed when its atoms overlap — the plan reports
how many pairs, the run fixes them, and fragmentation is decided afterwards
because it follows the geometry. A structure **you** supply is never modified:
that stops and tells you.

If **no** radius works, one more pass runs: a single bridge must cover every term
crossing its cut at once, so where ring systems meet at one atom it must contain
all of them. That pass keeps what fits and covers the rest with several smaller
fragments — an angle needs two of the hub's neighbours, never four. The plan says
`multi-bridge cover` when used; if that fails too it refuses, listing every radius.

## Improper style — always ask, never assume

`plan` refuses to run without `--improper-style`, unless the molecule cannot have
impropers — one needs a central atom with exactly three neighbours, so a structure
with none has nothing to choose between. Then it does not ask, and says so.

| | what it is | coefficients |
|---|---|---|
| `cvff` | what LigParGen itself produces | K (about 2.2), d, n |
| `harmonic` | the OPLS override in `18_apply_harmonic_impropers.py` | K = **86.6**, or **136.4** when any of the four atoms is oxygen; chi0 = 0 |

Different functional forms with different constants, so the answer changes the
physics of every out-of-plane term. Ask which their simulations use, and wait.

## HEAD and TAIL

**They come from the user. Always.** No script in this package finds them and
none will be added. Never derive them from charges, atom order, bond orders,
symmetry, a structural analysis, or a polymer you recognise.

A wrong pair does not fail loudly: the build succeeds, the atom and bond counts
come out exactly as expected — they depend only on how many atoms are removed,
never on which — and the overlap check passes. Nothing downstream catches it.

Ask for two integers and wait:

> "I need the two polymerization sites as 1-based atom ids from this monomer.
> Give HEAD and TAIL as two integers. Each may be the dangling terminal H at
> the site, or the heavy atom it is bonded to."

## Route

`08_auto_design.py` decides, on **total atoms, hydrogens included**. At or below
its limit the molecule goes whole through LigParGen; above it, it is carved,
parameterized per fragment and stitched. The plan quotes the designer's own
decision line, so the limit lives in one place and this skill never predicts it.

BOSS does not fail loudly above that limit — it returns success and writes empty
output. **If the whole attempt produces nothing anyway, the job re-designs as
fragmented and carries on inside the same job.** You resubmit nothing.

`--force-fragment` fragments regardless; below the cut gate it also needs
`--max-fragment-atoms <N>`, and says so if you forget.

## Verification

Every run ends with checks on `final.lmp`: atom count, the sections this molecule
should have, the improper count against what the topology implies, no
isotope-rounded masses, `|SUM_Q| ≤ 0.5`, no `MISSES` file, and every improper
centred at position 1 with no duplicates.

On the **whole route** there is one more: LigParGen wrote its own LAMMPS file for
that molecule, so it goes through the same compressor and is compared instance by
instance — two independent routes to one answer. Impropers are excluded when
`harmonic` replaced them. The fragmented route has no such reference.

Any failure renames the outputs to `*.QUARANTINE` and sets `STATE=FAILED`.
**A quarantined file is not a force field.** Do not hand it over, hand-edit it,
or resubmit unchanged.

## Outputs

A run that passes is filed like this:

```
<outdir>/
  REPORT.md     read this first
  PLAN.txt      what was decided
  STATE         DONE
  plan.json     the frozen contract
  prep.json     what the input was, and what it was converted from
  forcefield/   final.lmp  final.mol2  final.FF.txt   <- the answer
  ligpargen/    whole route only: the molecule as LigParGen wrote it, in all
                ten formats (GROMACS, CHARMM, OpenMM, Tinker, Q, Desmond,
                XPLOR, PQR, LAMMPS, BOSS)
  input/        the mol2 that was actually parameterized
  logs/         every log, one place
  .job/         scheduler script, ids and job output
```

On the fragmented route LigParGen runs once per fragment, so those files describe
fragments rather than your molecule; they are dropped.

A run that **fails** keeps everything, `work/` included — at that point it is the
evidence. An untidied directory means something went wrong.

## Limits

- **One molecule per run.** No boxes, no mixtures.
- **Charges on the fragmented route are per-fragment CM1A-LBCC**, so the total need not be an exact integer and the distribution is not identical to a whole-molecule run. For production accuracy, run `dft-charges` afterwards.
- **Output is a LAMMPS data file.** That is what this skill produces; there is no option for the other LigParGen formats, because the fragmented route stitches a LAMMPS file and there is no stitcher for the rest.
- **`plan` needs nothing but Python** — pure stdlib and single-threaded, so it is login-safe, but it is not instant: it runs the fragment search, which costs roughly 2 s at 150-250 atoms, 3-4 s at 250-300, and about a minute at 500+ where several bridge radii are tried. Everything that needs RDKit, OpenBabel, BOSS or VMD happens in `prep` and `run`.
- **The output directory must be on shared storage** when a scheduler is used. Everything the job reads and writes lives under it, including its own log. `prep` and `run` refuse a node-local path rather than let the job die silently.
