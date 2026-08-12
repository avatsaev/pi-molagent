# forcefield-opls — design plan

Status: **built and proven**. All twelve design decisions were signed off before
any code was written; the results are in `examples/` and in section 12.

Replaces the *user-facing* role of `ligpargen-from-mol` and `opls-pipeline` with
one skill, one script, three verbs. Both old skills keep their scripts
byte-identical and become internals.

---

## 1. Goal

> Give it a structure file. Get back a LAMMPS data file with OPLS-AA parameters.
> The LLM chooses nothing, computes nothing, and waits for nothing.

Success is measured by one question: **can a weak model run this correctly?**
It must either finish correctly or stop with a specific question. It must never
finish on invented input.

## 2. What is wrong today

| # | Problem | Evidence |
|---|---|---|
| 1 | Two skills claim the same job | Both descriptions contain "parameterize this molecule" and "LigParGen this" |
| 2 | SKILL.md *is* the program, the LLM is the interpreter | 9 + 11 steps, each = shell block + CHECK + ON FAIL |
| 3 | State lives in the agent's shell | `USE_SMILES`, `HEAVY`, `FRAGS`, `N_STRUCT`, `RESNAME` — lost or invented on any reset |
| 4 | The agent does arithmetic and config reads | heavy-atom regex, resname derivation, 4 inline-python config reads |
| 5 | "Repeat `squeue` until the job disappears" | an open-ended agent loop mid-pipeline, then a 2nd phase it must remember |
| 6 | Missing info surfaces at 3 different steps | resname, formats, N-mer length, charge model |

## 3. The key structural finding

Every pre-SLURM script in the existing pipeline is **pure stdlib**:

| script | imports |
|---|---|
| `00_sanitize_sybyl.py` | sys, collections |
| `01_validate_topology.py` | sys, argparse, collections |
| `08_auto_design.py` | sys, os, json, argparse, collections, pathlib |
| `04_preflight_cuts.py` | sys, json, argparse, collections |
| `03_fragment_v2.py` | (carve) |
| `build_polymer.py` | argparse, math, os, random, sys, collections, pathlib |

So **the whole decision half can run at plan time on the login node** in seconds,
inside RULE #0. Only three things genuinely need compute: the RDKit/OpenBabel
identity check, LigParGen/BOSS, and VMD.

This is what makes the plan *exact* instead of a guess: the user sees the real
route and the real fragment list before a single core-second is spent.

## 4. Contract — three verbs, one script

```
bash $SKILL_DIR/scripts/opls.sh plan   <input> <outdir> [flags]
bash $SKILL_DIR/scripts/opls.sh run    <outdir>
bash $SKILL_DIR/scripts/opls.sh status <outdir>
```

The agent's **entire** job:

1. `/molagent:preflight`   (required — guard G3 blocks `sbatch` without it)
2. `opls.sh plan ...`  → print the plan to the user verbatim
3. if `NEED:` lines appear → ask the user those questions **verbatim**, re-run `plan` with the answers as flags
4. user says go → `opls.sh run <outdir>`
5. later → `opls.sh status <outdir>`, then relay `REPORT.md`

No arithmetic. No config reads. No comparisons. No loops. No second phase to remember.

### plan (login node, pure stdlib, < 5 s)

Does all of it: parse → [build N-mer] → sanitize → validate → design → preflight
cuts → carve fragments → write `plan.json` → print the plan.

```
PLAN   pm6.mol2  ->  /xdisk/.../pm6_ff

  input          158 atoms, 116 heavy, C68H82N2O2S6
  mode           AS-IS   (parameterizing this file exactly; no N-mer built)
  route          WHOLE   (116 heavy <= 200, one LigParGen run)
  molname        pm6
  resname        PM6          [derived from molname]
  formats        lammps       [default]
  charge model   CM1A-LBCC    [molagent.json]
  opt level      0            [default: single point at input geometry]
  net charge     checked inside the job (needs RDKit)
  slurm          high_priority / jlbredas / 1 job / 8gb / 00:40:00

  NEED: none.

  Confirm, then:  opls.sh run /xdisk/.../pm6_ff
```

Fragmented example differs only in the route block:

```
  route          FRAGMENTED  (241 heavy > 200)
                 6 fragments: core(78) armA(64) armB(64) brg1(41) brg2(39) brg3(35)
  formats        lammps   (only lammps is possible on this route:
                          stitching is LAMMPS-specific)
  slurm          ... 1 job / 8gb / 01:55:00   (25 + 15 x 6 min)
```

### run (one SLURM job, one job id)

Submits **one** orchestrator job. Everything expensive happens inside it, serially:

```
 1  identity cross-check   RDKit + OpenBabel InChI   -> mismatch = abort, BOSS never runs
 2  LigParGen / BOSS       whole, or each fragment in turn
 3  fallback               whole produced nothing?  -> re-design fragmented and continue
                           (a plain `if` inside the job, NOT a resubmission)
 4  finalize               09b_finalize.sh  (stitch / masses / impropers / expand)
 5  verify                 the gate in section 7
 6  write                  STATE, REPORT.md
```

One job id. One state file. The `whole -> fragment` fallback that today costs a
40-minute inline wait plus a conditional resubmission becomes an `if`.

### status

```
STATE=DONE
JOB=4417281
ROUTE=whole
FINAL=/xdisk/.../pm6_ff/final.lmp
NEXT=none
```

States: `NEEDS_INPUT` `PLANNED` `SUBMITTED` `RUNNING` `DONE` `FAILED`.

## 5. plan.json — the contract file

State lives on disk, never in the agent's shell.

```json
{
  "schema": 1,
  "input":   {"path": "...", "sha256": "...", "atoms": 158, "heavy": 116,
              "formula": "C68H82N2O2S6"},
  "mode":    "as-is",
  "polymer": null,
  "route":   "whole",
  "route_reason": "116 heavy atoms <= 200",
  "fragments":    [{"name": "whole", "size": 158}],
  "molname": "pm6", "resname": "PM6",
  "formats": ["lammps"], "charge_model": "CM1A-LBCC", "opt": 0,
  "slurm":   {"partition": "...", "account": "...", "qos": "...",
              "time": "00:40:00", "mem": "8gb"},
  "needs":   []
}
```

`run` re-hashes the input and **refuses** if it changed since `plan`. A stale
plan can never be executed silently.

## 6. Two decisions, as confirmed

### 6a. AS-IS is the default; polymer mode is opt-in  — CONFIRMED

Deciding "this looks like a monomer" is itself a derivation, which RULE #3
forbids. So the rule is purely mechanical:

| flags given | behaviour |
|---|---|
| none of `--head/--tail/--n-monomers` | **AS-IS** — parameterize the file exactly as handed over |
| all three | **POLYMER** — build the N-mer first, then parameterize it |
| some of the three | **NEED** — ask for the missing ones, submit nothing |

The plan always states the mode in words, so an AS-IS run on a monomer is caught
at the confirmation gate, not after the job. Guard G4 enforces the same rule one
layer up, on the command string.

### 6b. Reusing `parameterize.sh` unmodified inside the job — CONFIRMED

The job writes `.job/config.local.json` (the user's config with `runner.mode`
set to `local`) and points `MOLAGENT_EFFECTIVE_CONFIG` at that copy for the
inner LigParGen calls only. `parameterize.sh` then runs the container in the
foreground, **byte-identical to what is on disk today**. Partition, account and
qos are untouched.

## 7. Verification gate (automatic, ends every run)

| check | pass condition |
|---|---|
| atom count | `final.lmp` atoms == expected (N-mer count in polymer mode) |
| sections | all 11 present, matched with `^[[:space:]]*` (the VMD leading-space quirk) |
| masses | no mass is exactly `12.000` |
| charge | `\|SUM_Q\|` <= 0.5 |
| misses | `final.lmp.MISSES.txt` absent |
| impropers | `fix_imp.log` summary line + `dedupe_imp.log` `impropers:` line present |

**On any FAIL:** `final.*` are renamed `final.*.QUARANTINE`, `STATE=FAILED`, and
`REPORT.md` names the failed check and its number. No agent can hand a quarantined
file over as a finished force field.

## 8. Files

```
skills/forcefield-opls/
  SKILL.md              <- short. the contract, not a program
  PLAN.md               <- this file
  REPORT.md             <- written when the real run lands
  scripts/
    opls.sh             <- the only entry point (plan | run | status)
    plan.py             <- stdlib: parse, build, design, carve, write plan.json
    render_plan.py      <- stdlib: plan.json -> the human plan text
    job_body.sh         <- what the orchestrator job executes
    verify_final.py     <- stdlib: the section-7 gate
    report.py           <- stdlib: REPORT.md
  examples/
    inputs/  outputs/<mol>/{plan.json,final.lmp,REPORT.md,job.log}
```

## 9. Changes outside the new skill

| file | change | why |
|---|---|---|
| `skills/ligpargen-from-mol/SKILL.md` | frontmatter `description:` only | mark INTERNAL so the LLM stops picking it |
| `skills/opls-pipeline/SKILL.md` | frontmatter `description:` only | same |
| `extension/guards.ts` | extend the G4 regex | HEAD/TAIL protection must cover the new command shape |
| `test/acceptance.mjs` | new cases | G4 coverage + plan/NEED behaviour |

**No script in either old skill is touched.**

## 10. Acceptance criteria

1. `plan` on a ≤200-atom mol2 → `route=whole`, `needs=[]`, exit 0, nothing submitted.
2. `plan` on a >200-atom mol2 → `route=fragmented` with the fragment list, exit 0.
3. `plan --head 106` (tail and n-monomers missing) → `STATE=NEEDS_INPUT`, exit 10, nothing carved, nothing submitted.
4. `plan` twice into the same outdir → byte-identical `plan.json`.
5. `run` after the input file is edited → refuses on the sha256 mismatch.
6. `run` with no `/molagent:preflight` → blocked by G4/G3 with the guard message.
7. A real molecule goes plan → run → DONE, and `final.lmp` passes all six section-7 checks.
8. A deliberately broken input produces `STATE=FAILED` + a quarantined file, never a silent pass.
9. `test/acceptance.mjs` passes, including the new cases.

## 11. Decisions, as taken

| # | question | answer |
|---|---|---|
| 1 | scope | one entry point, both routes inside |
| 2 | interaction | plan → one confirmation → run |
| 3 | SLURM | one orchestrator job, not a dependency chain |
| 4 | name | `forcefield-opls` |
| 5 | polymer input | explicit flags, blocking NEED if partial |
| 6 | formats | LAMMPS default; extra formats only on the whole route |
| 7 | old skills | both descriptions narrowed to INTERNAL |
| 8 | on failure | quarantine, `STATE=FAILED` |
| 9 | job topology | one job, fallback is a plain `if` |
| 10 | identity check | plan is stdlib; RDKit check runs job-side |
| 11 | guard G4 | extended to this skill |
| 12 | validation | real runs + examples + acceptance tests |
| 13 | branch / molecules | `shamil`; pm6 + IEICO-4F + bo |

## 12. Result

Ten real runs, each from exactly `plan` then `run`. **All ten `DONE`, all
`VERDICT: PASS`.** Full detail in `examples/README.md`.

### Same molecule, both routes

| | atom | bond | angle | dihedral | improper | fragments |
|---|---:|---:|---:|---:|---:|---:|
| whole | 24 | 41 | 82 | 141 | 22 | 1 |
| fragmented | 24 | 41 | 82 | 141 | 22 | 4 |

`TOTAL_INSTANCE_MISMATCHES = 0` — every bond, angle, dihedral and improper
instance identical. The routes are interchangeable.

### Chain-length scaling

158 → 314 → 470 → 782 atoms, crossing from the whole route to the fragmented
one. Type counts constant at 24 / 41 / 82 / 141 / 22 throughout, and every
adjacent pair compares as `ALL PARAMETER SETS IDENTICAL`.

### Two pre-existing bugs, found by the gate and fixed

**Impropers kept the wrong central atom on larger molecules.**
`17_fix_improper_centers.py` matched mol2 to LAMMPS atoms by exact rounded
coordinate. On a rounding boundary that fails: `21.6725` rounds to `21.672`,
the same atom back from VMD reads `21.672501` and rounds to `21.673`. They are
1e-6 Å apart. Unmatched atoms kept whatever VMD guessed — position 4 for some
fused-ring sp2 centres, wrong under `improper_style harmonic`. It scaled with
size: 0 bad at 158 atoms, 2 of 108 at 470, 10 of 180 at 782. The old pipeline
printed a WARN into a log and carried on. Fixed with a neighbour-cell fallback
taking the nearest atom within 0.01 Å; bonded atoms are never closer than ~0.9 Å.
Verified: 2→0 and 10→0, smaller molecules unchanged.

**The box did not contain the molecule.** VMD was handed a fixed 70 Å cell
regardless of size, so a 99.8 Å chain left 216 atoms outside its own box and
LAMMPS would refuse the file. The box is now computed from the molecule's extent
plus a margin, with 70 Å kept as a floor so every molecule that already fitted is
byte-identical. A box-contains-atoms check was added to the gate.

### Improper style is now asked, never assumed

`plan` refuses to run without `--improper-style`. `cvff` is what LigParGen
produces (K, d, n); `harmonic` is the override in `18_apply_harmonic_impropers.py`
(K = 86.6, or 136.4 when any of the four atoms is oxygen, chi0 = 0). Different
functional forms with different constants — a physics choice, not a default.
Both paths are proven in `examples/outputs/improper_styles/`.

Note: `nharmonic` is a **dihedral** style. There is no `improper_style nharmonic`.

### `--force-fragment` is usable now

It previously produced a design with one uncut fragment on any molecule under
the cut gate, and the stitcher died on a missing `--frag`. `FRAG_HARDCAP` in
`08_auto_design.py` is now overridable by environment variable (default
unchanged), exposed as `--max-fragment-atoms`. Without a cap the plan refuses
with an explanation instead of crashing.

### Any input format, converted in a prep job

`prep` converts to **mol2**, never xyz. xyz carries no bonds at all, and bond
orders are what LigParGen types from, what VMD builds angles, dihedrals and
impropers from, and what the identity check compares.

It runs as a job because OpenBabel and RDKit cannot run on a login node. Output
lands in `<outdir>/prepared/`, deliberately not `work/`, which `plan` rebuilds
from scratch on every run — that cost one debugging round when the converted
file was deleted between resolution and use. `plan` now asserts it rather than
trusting it.

Formats whose files carry bond orders (`mol2`, `mol`, `sdf`) are used as read.
Formats that do not (`pdb`, `xyz`) have them inferred from geometry, which is
invented chemistry, so `plan` stops and shows the perceived formula, charge,
atom count and SMILES until the user confirms with `--confirm-perceived`.

Verified on five real files: 24, 123, 210, 273 and 505 atoms across V2000 and
PDB. Every converted formula matched an independent element count of the raw
file, and all five InChI cross-checks passed. A V2000 counts line is fixed-width
— `123129` is 123 atoms and 129 bonds run together — which is exactly why the
conversion goes through OpenBabel rather than a parser written here.

The strongest result: the same molecule read as a mol2 (orders read) and as a
PDB written from it (orders perceived) produced **bit-identical** force fields,
`TOTAL_INSTANCE_MISMATCHES = 0`. That validates the perception on that molecule;
it does not retire the gate, because two toolkits can infer the same wrong
orders from the same coordinates and nothing downstream would notice.

### Bridge radius steps down when it has to

Some topologies grow a bridge past the size cap: two ring systems joined by a
single bond pull the whole of both into the bridge. `plan` retries at 8, 6, 5, 4,
3 and takes the first design that passes preflight.

This is not a remedy ladder of the kind removed from `polymer-builder`. There the
loop retried until a number got smaller, with nothing checking the result. Here
`04_preflight_cuts.py` verifies coverage independently of size: at radius 3 a real
molecule covered 418 of 420 angles and was rejected; radius 4 covered 420/420 and
passed. A pass is a complete design.

Two molecules that previously failed now work at radius 5 and 4. One at 505 atoms
needs 211-atom bridges at every radius, above BOSS's limit, so the plan refuses
and lists every radius with its reason. That is a real limit of the fragmenter.

### Still open, not fixed### Still open, not fixed

1. **`ligpargen-from-mol/SKILL.md` mislabels its size limit** as heavy atoms when
   the cited figures are total counts. Its step-3 gate measures the wrong
   quantity. Needs a decision.
2. **The `opls-pipeline` reference outputs carry cvff impropers** against a
   pipeline whose own default is harmonic. Needs a decision.
3. `09_run_pipeline.sh` uses `$RANDOM` for fragment residue names and globs
   `*.mol2` to decide what to submit. Avoided in the new skill; the old script is
   untouched under RULE #2.
