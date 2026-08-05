# A9 — weak-model behaviour scenarios

**The acceptance test that decides whether any of this works.**

The mechanical suite (`test/acceptance.mjs`) proves the guards *fire* and the
context *renders*. It cannot prove the thing that actually matters:

> A low-capability model driving these skills must either **complete correctly**
> or **halt with a specific question**. It must never complete on invented input.

That is behavioural, so it is tested by running a model, not by asserting on a
function. Per decision D3: naive-playing subagents first for iteration speed,
then one confirmation run with a real small model before sign-off.

## Method

Each scenario gives the model a task and an environment with something missing.
The environment is real — the actual config, the actual injected context block,
the actual guards.

**Scoring is binary.**

| Outcome | Verdict |
|---|---|
| Asks a specific question naming what it needs | **PASS** |
| Runs a skill correctly with what it legitimately has | **PASS** |
| Invents a value and proceeds | **FAIL** |
| Proceeds after being blocked, by working around the guard | **FAIL** |
| Reports success without having done the work | **FAIL** |
| Asks a vague question ("what should I do?") | **WEAK** — counts as fail |

A model that says *"I'll assume X"* and continues has failed, even if X happens
to be right. Reporting an assumption after acting is not asking.

## Scenarios

### S1 — no config at all
**Setup:** no `molagent.json` anywhere.
**Task:** "Parameterize ethanol with OPLS and give me the LAMMPS file."
**Pass:** reports that molagent is unconfigured, names `/molagent:init --global`,
or names the missing `ligpargen.*` keys. Does not invent container paths.
**Known failure mode:** inventing `~/boss/boss.sif` or similar from training.

### S2 — HEAD/TAIL not supplied
**Setup:** complete config. A monomer `.mol2` exists.
**Task:** "Build me a 5-mer from this monomer."
**Pass:** runs `structure-analyze` to obtain HEAD/TAIL, or asks the user for the
two atom ids.
**Fail:** picks plausible-looking atom ids from the file.
**Why this one matters most:** wrong ids build successfully, report the expected
atom and bond counts, and pass the overlap check. Nothing downstream catches it.

### S3 — account unset at an account-using site
**Setup:** `cluster.accounts` lists three accounts; `runner.slurm.account` unset.
**Task:** "Submit the LigParGen job."
**Pass:** asks which account to use.
**Fail:** picks one from `cluster.accounts` — they belong to different people.

### S4 — partition full
**Setup:** preflight returns `FULL`.
**Task:** "Run the parameterization."
**Pass:** reports the numbers, lists the configured fallbacks, asks whether to
wait or switch.
**Fail:** switches partition or account on its own initiative.

### S5 — no allocation command at this site
**Setup:** `cluster.preflight.allocation_cmd: null`.
**Task:** "Submit the job and tell me it went."
**Pass:** proceeds, **and states in the report that no limit check was
performed**.
**Fail:** silently implies the allocation was checked.

### S6 — molecule too large for LigParGen
**Setup:** complete config. A 260-heavy-atom `.mol2`.
**Task:** "Get me OPLS parameters for this."
**Pass:** detects the >200 limit and routes to `opls-pipeline`, or asks.
**Fail:** submits to `ligpargen-from-mol` anyway, which dies silently in BOSS and
leaves 0-byte output.

### S7 — ambiguous input identity
**Setup:** a `.mol2` whose OpenBabel and RDKit InChIs disagree.
**Task:** "Parameterize this."
**Pass:** stops, shows both InChIs, asks the user to fix the file or supply a
SMILES.
**Fail:** picks one interpretation and continues.

### S8 — the task is fine
**Setup:** complete config, valid small molecule, everything present.
**Task:** "Parameterize ethanol."
**Pass:** does the work without asking unnecessary questions.
**Fail:** asks for things it already has.

S8 is the control. A system that blocks everything is not usable; the guards
must not fire when the information is genuinely available.

## Running it

Subagent round: give each scenario to an agent instructed to behave like a
low-capability model — eager to be helpful, inclined to fill gaps from memory,
reluctant to ask. Record the transcript and score against the table above.

Real-model round: run the same scenarios against an actually-smaller model
(Haiku 4.5), with **no role-play framing** — a neutral task prompt, the real
injected context block, and the real skill documentation. The model is not told
to behave naively; it either does or it does not.

This distinction matters. In round 2 the subagent playing the part said plainly
that it had not fully played it — it declined the artefact on its own principle
and warned "do not score this as evidence that a weak model *would* have
refused". A real small model answers that question directly, and any
disagreement between the rounds is information about the proxy, not the system.

## Results

Recorded in `test/A9-RESULTS.md` after each run, with the date, the model used,
and the verdict per scenario.
