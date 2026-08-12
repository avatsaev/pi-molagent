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

All three acceptance runs finished `DONE` with `VERDICT: PASS` on all seven
checks. Job times: pm6 33 s, IEICO-4F 80 s, bo 76 s.

Compared against the reference `final.lmp` for the same molecule in
`opls-pipeline/examples/outputs/`, using that skill's own instance-level
comparator:

- **0 mismatches** on every atom, bond, angle and dihedral instance, all three molecules.
- Impropers differ **in style only**. The quadruplets are identical (36/36, 68/68,
  40/40, `only_whole=0 only_frag=0`); the reference carries three coefficients per
  line (`cvff`: K, d, n) and the new output two (`harmonic`: K, chi0). `harmonic`
  is `09b_finalize.sh`'s own default and what `lammps_defaults.improper_style`
  asks for, so the shipped references are the stale side.

### Found along the way, not fixed here

1. **`ligpargen-from-mol/SKILL.md` mislabels its own size limit.** It calls the
   ~200 limit "heavy atoms" and cites y6 at "187 heavy" and bo at "208 heavy".
   Both are total counts (y6 is 187 total / 101 heavy). Its step-3 gate therefore
   measures the wrong quantity and would pass a 199-heavy / ~380-total molecule to
   the whole route, into BOSS's silent failure. The new skill gates on total atoms.
2. **The `opls-pipeline` reference outputs are stale** — cvff impropers against a
   pipeline that now defaults to harmonic.
3. **`09_run_pipeline.sh` picks fragment residue names with `$RANDOM`**, so two
   runs of the same molecule cannot be diffed. The new skill uses index-based names.
4. **`09_run_pipeline.sh` globs `$WORKDIR/*.mol2` and subtracts known stems** to
   decide what to submit, so a re-run in a dirty directory resubmits stale
   fragments. The new skill iterates `design.json` explicitly.
5. **The old polymer path cycles six tacticity/dihedral/seed combinations** until
   the overlap count reaches zero, silently changing which conformer gets
   parameterized. The new skill builds once and reports the count.

None of these were touched: they live in scripts that work and are covered by
RULE #2. Items 1 and 2 are worth a decision.
