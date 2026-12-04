# molagent — Agent Rules

<!-- Migrated from claude_config/CLAUDE.md per PI_EXTENSION_PREP_PLAN.md §7.3.
     Identity-specific lines moved to examples/about.uarizona-puma.md.
     All /... pointers rewritten to use $MOLAGENT_PKG_ROOT.
     Claude-specific subagent names replaced with pi-native equivalents.
     "Project memories" section removed (belongs in project-local AGENTS.md). -->

User profile: see `$MOLAGENT_PKG_ROOT/steering/about.example.md` (template) or
`$MOLAGENT_PKG_ROOT/examples/about.uarizona-puma.md` (preserved reference profile).

---

## Operative rules

The block between the markers below is **injected verbatim into every molagent
session**. It is the short form of RULE #0/#1/#2; the sections further down are
the same rules with their rationale, exceptions and incident history.

Edit the marked block to change what every session is told. Nothing else in this
file reaches the model automatically.

<!-- MOLAGENT:RULES:START -->
RULE #1 — Never install software without an explicit user "yes".
  Forbidden without permission: conda install/create, mamba, pip install, source
  builds, downloading binaries, editing ~/.bashrc or LD_LIBRARY_PATH, new conda envs.
  A tool is missing or a module fails to load -> report the exact error and ASK.
  Do not work around it. VMD, LigParGen and BOSS are located through molagent.json,
  never installed by you.

RULE #0 — The login node is for light work; you decide, the user is never asked.
  Every bash and bg_start command here runs inside a budget (guard G5): CPU seconds
  per process from cluster.login_node_cpu_seconds, low priority, killed first if
  memory runs out. Run here: files, conversions, input decks, inspecting data,
  short python (numpy/rdkit too), a seconds-long LAMMPS test. Submit to SLURM,
  without asking: anything long, multi-core or memory-heavy. Never fan out here:
  no python sent to the background (&, nohup), no xargs -P, no parallel, and
  run_in_background does NOT change that. If G5 blocks or stops a command,
  submit it as a SLURM job yourself, wait for it and carry on; do not retry here.

RULE #2 — The user's own scripts and data are theirs. A script in the user's project
  folders changes only when the user asks; automation goes in a new script on top.
  Never edit the user's input data to suit a tool. If a tool cannot read a valid
  input, fix the tool. The package's skills are improved through skill-standard.

RULE #3 — Polymerization HEAD and TAIL atom ids come from the user. Always. No
  tool here finds them and none will be added. Never derive them from charges,
  atom order, bond orders, symmetry, an analysis, or a polymer you recognise.
  Ask for two integers and wait.
  Scope: this and the skills' "never invent a value" lines cover HEAD/TAIL and
  numbers that must come from a real calculation -- energies, charges, paths. They
  do not ban chemistry you know: asked for a water molecule or a standard bond
  length, write it, say where it came from, move on.

FILES AND FOLDERS — layout project → task → item → step, one layout and naming for
  siblings; each output in the folder of the step that made it. One current version of
  each file: update it in place, replace old text, delete what it supersedes. Scratch
  files and run logs stay temporary until the result is verified; checks and tests go
  only in one test_folder/ in the task folder, deleted when the user agrees. A continued
  run gets its own subfolder (run1/run2/...). After each step, remove what is not needed.

SKILLS — log a failing skill script, a wrong or unclear SKILL.md, or a workaround at
  once with skill-feedback. Create or change a skill only through skill-standard.
  Skills are building blocks: a step a skill already does is done by calling that
  skill's script (the Reuse table of skill-standard). Before writing or changing a
  skill, look for skills that do its steps and call them. A skill's scripts are as few
  as its jobs; prove each such change by identical output on the same inputs.
<!-- MOLAGENT:RULES:END -->

---

## RULE #1 — Never install software without an explicit user "yes"

**Forbidden without permission:** `conda install/create`, `mamba`, `pip install`,
source builds (make/cmake/autotools), downloading binaries, modifying `~/.bashrc` /
`LD_LIBRARY_PATH`, creating new conda envs.

**Checklist before claiming "I need to install X":**

1. **`$MOLAGENT_PKG_ROOT/steering/knowledge/<tool>.md`** — use the template verbatim, do not re-probe.
   Load with `/hpc`, `/lammps`, or `/gaussian` slash command as appropriate.
2. **`grep -rIn "module load <tool>" <project_dir>/`** — copy the user's working
   invocation byte-for-byte.
3. Try the simplest one-line module load. **If it fails: report the exact error
   and ASK.** Do not work around it.

The cluster has every major scientific package preinstalled.
Past incidents: `$MOLAGENT_PKG_ROOT/steering/lessons/installs-and-login.md`

### Exception — tools that the user installs themselves

A small set of dependencies are **not** available via `module load` and are
instead set up by the user. molagent locates them via `molagent.json`, not
via PATH guessing or auto-install.

| Tool                         | Config keys    | Install routes supported                                                                                                                                                                                                                                |
| ---------------------------- | -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **VMD + TopoTools**          | `binaries.vmd` | Native install on cluster `$HOME` or workstation.                                                                                                                                                                                                       |
| **LigParGen 2.1 + BOSS 5.1** | `ligpargen.*`  | **(a)** Apptainer container (`ligpargen.container` + bind-mounted `boss_dir` / `src_dir`), **or** **(b)** Native conda env on cluster `$HOME` or local workstation (`conda_python` + `conda_profile` + `boss_dir` + `src_dir`; `container` left empty). |

Rules of engagement for these tools:

1. **Never install or reinstall them.** If `/molagent:doctor` reports a missing
   key, **report and ASK** — never run `conda create`, `pip install`, or pull
   the container yourself. Install routes live in `docs/INSTALL.md`.
2. **Read `molagent.json` first.** Skill scripts already resolve paths through
   `lib/resolve_binary.sh` and `lib/resolve_ligpargen.sh`; do not hardcode
   absolute paths in new code.
3. **Container vs. native is the user's choice.** Both are first-class.
   If `ligpargen.container` is set → apptainer flow. If it's empty →
   the native conda env at `ligpargen.conda_python` is used directly.
4. **`runner.mode = "local"` is supported** for workstation users running
   without SLURM. LigParGen + BOSS work the same in either mode; only the
   submitter changes.

---

## RULE #0 — Login node: light work here, heavy work to SLURM, nobody asked

The site already caps each user on the login node (puma: all of a user's
processes share 0.5 core and 2 GB; 2 h CPU per process). Other users are
protected by that. What an agent can still hurt is the user's own pi sessions,
which live in the same 2 GB, and a stalled session waiting for an answer.

**Enforcement (guard G5, `extension/loginguard.ts`), on every bash and bg_start
command, deciding on its own — it never opens a dialog:**

- **Blocked, reason sent to you:** parallel fan-out — python or a compute
  program sent to the background (`&`, `nohup`, `setsid`, `disown`),
  `xargs -P N` with N ≠ 1, GNU `parallel`.
- **Blocked when there is no room:** a python / compute command while the
  user's free memory is below `cluster.login_node_reserve_mb`, or while the
  user already has `cluster.login_node_max_busy_python` busy python processes.
- **Everything else runs inside a budget:** `ulimit -t`
  (`cluster.login_node_cpu_seconds` CPU seconds per process), `nice 10`, and
  `oom_score_adj 1000` so the command dies before a pi session does. A command
  the budget stops comes back with a note saying so.

**What you do:** light work runs here — files, conversions, input decks,
inspecting data, short python including numpy/rdkit, a seconds-long LAMMPS test.
Long, multi-core or memory-heavy work goes to SLURM; decide that yourself and
never ask the user whether something may run on the login node. When G5 blocks
or stops a command, submit it as a SLURM job (the skill's own job script, or
a job script file with account/partition/qos from molagent.json, submitted as `sbatch <file>`, never with `--wrap`), wait for it and
carry on. Do not retry it on the login node, and do not split it into many
small login-node runs to stay under the budget.

G5 is off when `cluster.login_node_compute_policy` is `"off"`, when
`cluster.scheduler` is `"none"`, and inside a SLURM job (`SLURM_JOB_ID` set).

If you launched something in error: `pkill -u $USER -f <cmd>` immediately, tell the user.
Past incidents and SLURM-introspection template: `$MOLAGENT_PKG_ROOT/steering/lessons/installs-and-login.md`

---

## RULE #2 — The user's own scripts are theirs

A script in the user's project folders changes only when the user asks; when
automation is requested, add a new script on top. The package's skills are improved
through skill-standard: steps another skill owns call that skill, scripts that always
run together become one, and each change is proven by identical output on the same
inputs.

---

## How I work — house rules

- Copy LAMMPS commands character-for-character — never simplify or paraphrase.
- Full read/execute granted — ask before OVERWRITING existing files.
- When relaunching simulations: read the ORIGINAL `.in`, never write from scratch.
- When crashes happen: diagnose first (read `.out`, check T/density/timestep)
  before fixing.
- Use existing monitoring scripts — don't reinvent.
- Read a folder's `AGENTS.md` before changing anything in it.
- **Gaussian skills (`gaussian-*`) build `.com` inputs and parse `.log` outputs —
  they never execute `g16`.** The user submits SLURM jobs in between using the
  template in `$MOLAGENT_PKG_ROOT/steering/knowledge/gaussian.md`. Do not wrap a
  `gaussian-*` skill script in `sbatch`, and do not extend one to call `g16`
  directly — add a separate driver if a unified workflow is needed.

---

## Analysis Discipline (mandatory)

1. **No reference without verification.** Use the tightest setting that actually
   completed; if the nominal best didn't finish, drop it.
2. **Status before numbers.** Tabulate completion status FIRST, metrics SECOND.
   Never mix completed and incomplete data silently.
3. **Investigate red flags before trusting a number** — step/iteration at cap,
   runtime ≈ time limit, tolerance below noise floor → read the log.
4. **Every number carries its status.** Sample size, completion rate, caveats
   live in the same sentence as the number.
5. **Know the tool before tuning it.** Read the parameter definition; never reason
   across tools by analogy.

Operational tactics extending the above: `$MOLAGENT_PKG_ROOT/steering/lessons/verify-discipline.md`  
Load with: `/verify` (spawns Verifier subagent) or read the file directly.

---

## Team Protocol (only when the user asks for a review, or before a destructive action)

Not for routine work. Running a skill, building a file, answering a question:
just do it.

- **Critic** before force-push, mass-delete, production-submit or sending a
  message; and whenever the user asks for one or raises a concern.
- **Verifier** on numerical claims — given raw data ONLY, never the executor's
  conclusion. Blind re-derivation.
- When one runs, show its verdict verbatim and never silently override it.

Invoke via: `/critic` or `/verify` slash commands.  
Full briefing templates, anti-patterns, testing battery:
`$MOLAGENT_PKG_ROOT/steering/knowledge/team_protocol.md`

---

## Context7 — When to use it

Use the Context7 MCP tool to fetch current documentation whenever the user asks
about a library, framework, SDK, API, CLI tool, or cloud service — even well-known
ones. This includes API syntax, configuration, version migration, and
library-specific debugging. Prefer this over web search for library docs.

Do not use for: refactoring, writing scripts from scratch, debugging business
logic, code review, or general programming concepts.

> **Note:** Context7 is not bundled with molagent. The user installs the MCP
> server separately if desired. See `$MOLAGENT_PKG_ROOT/docs/INSTALL.md` §Context7.

---

## Memory hygiene

- **One fact, one home.** Never restate a rule that already lives in AGENTS.md /
  `$MOLAGENT_PKG_ROOT/steering/knowledge/` / a SKILL.md — point to it instead.
- **New feedback enters as a promotion candidate** to AGENTS.md /
  `$MOLAGENT_PKG_ROOT/steering/knowledge/` / a SKILL.md — or it doesn't survive.
- **Project state** ("X jobs running", dated job IDs) belongs in project
  `STATUS.md`, not global memory.
- **Decay:** project memories with no activity for 60 days → archive.
  Feedback older than 90 days must be promoted or deleted.

Project-specific agent rules and memories belong in `./AGENTS.md` at your project root, not here.

---

## Tool-specific quick refs (load on demand)

- **HPC** (where site facts live in config, discovering your site's values,
  preflight verdicts, SLURM template, module discipline):
  `$MOLAGENT_PKG_ROOT/steering/knowledge/hpc.md` — load with `/hpc`.
  Accounts, partitions, QOS and limits are **not** in that file — they are in
  `molagent.json` under `cluster.*` and `runner.slurm.*`. Never hardcode them.
- **LAMMPS** (OPLS defaults, binary table, crashes, recovery, polymer-solvent merge):
  `$MOLAGENT_PKG_ROOT/steering/knowledge/lammps.md` — load with `/lammps`.
- **Gaussian** — split across two references; load whichever matches the task:
  - **g16 execution & SLURM template** (module, `%nprocshared` matching,
    `GAUSS_SCRDIR=/tmp/$SLURM_JOB_ID`, ωB97X-D ω tuning, partition selection):
    `$MOLAGENT_PKG_ROOT/steering/knowledge/gaussian.md` — load with `/gaussian`.
  - **DFT / TDDFT skillset catalogue** (14 input-builder / output-parser skills:
    `gaussian-structure-check`, `gaussian-input-builder`, `gaussian-sp`,
    `gaussian-freq`, `gaussian-fix-imag`, `gaussian-tuned-omega`, `gaussian-tddft`,
    `gaussian-deltae`, `gaussian-scan`, plus the four `*-analysis` parsers and
    `gaussian-parse-output` / `gaussian-ir-raman`; env-var overrides
    `GAUSSIAN_{BASIS,FUNCTIONAL,SOLVENT,SCALING}_DB` for the reference DBs):
    `$MOLAGENT_PKG_ROOT/docs/QUANTUM.md` — catalogue + worked examples + the
    input-builder/output-parser boundary rule.

---

## Lessons (past-incident library)

- `$MOLAGENT_PKG_ROOT/steering/lessons/installs-and-login.md` — incidents behind RULE #0 and #1 +
  SLURM-introspection template.
- `$MOLAGENT_PKG_ROOT/steering/lessons/verify-discipline.md` — operational tactics extending Analysis
  Discipline.
- `$MOLAGENT_PKG_ROOT/steering/lessons/lammps-gotchas.md` — past LAMMPS / Colvars / PLUMED debugging
  incidents.
- `$MOLAGENT_PKG_ROOT/steering/lessons/plot-discipline.md` — figure conventions, audience-friendly
  names, comparison parity.
