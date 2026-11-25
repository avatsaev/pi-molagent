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

RULE #0 — The login node is off-limits for compute.
  Forbidden here (run_in_background does NOT make these allowed): python importing
  numpy/scipy/pandas/torch/tensorflow/rdkit/openbabel/DECIMER or any ML or
  cheminformatics library; `conda activate` then anything spawning python;
  tesseract/opencv/imagemagick/ffmpeg on user data; backgrounded or forked python
  loops (&, xargs -P, parallel).
  Allowed here, and expected -- do NOT submit for these: writing or converting a
  structure file, generating an input deck, inspecting data, pure-stdlib python
  under a minute on one core, shell tools, a seconds-long LAMMPS run on a few atoms.
  Submit when it needs a chemistry library, over a minute, or more than one core.

RULE #2 — Don't refactor working scripts. A validated user script is off-limits to
  "improvements". When automation is wanted, add a driver on top; never rewrite
  the internals. Never edit the user's input data to suit a tool. If a tool
  cannot read a valid input, fix the tool.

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

## RULE #0 — Login node is off-limits for compute

**Forbidden on login** (no exception, `run_in_background=true` does NOT change this):

- Any `python` / `python3` invocation that imports numpy, scipy, pandas, torch,
  tensorflow, rdkit, openbabel/pybel, DECIMER, MolScribe, OCR, or any
  ML/cheminformatics library.
- `conda activate <env>` followed by anything that spawns Python.
- Tesseract / OpenCV / ImageMagick / ffmpeg on user data.
- `&`-backgrounded or forked Python loops (`xargs -P`, `parallel`).

**Allowed on login** (lightweight orchestration only):

- Pure-stdlib Python (`python3 script.py`, no third-party imports), single-threaded,
  sub-minute.
- Standard shell binaries: `ls cat head tail grep jq awk sed wc sort find git
squeue sacct sbatch va job-limits`.
- **Narrow plotting exception** (2026-04-22): matplotlib + small pandas only, < 60 s,
  single-threaded. **Gate:** `pgrep -u $USER python` must return ≤ 1 before launch.
  Serial only.

**When in doubt, SLURM.**  
If you launched something in error: `pkill -u $USER -f <cmd>` immediately, tell the user.  
Past incidents and SLURM-introspection template: `$MOLAGENT_PKG_ROOT/steering/lessons/installs-and-login.md`

> **Enforcement:** The molagent extension enforces RULE #0 via a `tool_call` hook.
> Default policy is `warn` (confirm prompt). Set `cluster.login_node_compute_policy`
> to `"strict"` (hard block) or `"off"` (disabled) in `molagent.json`.

---

## RULE #2 — Don't refactor working scripts

Validated user scripts are off-limits to "improvements". When automation is
requested, **add a driver on top**; do not rewrite the internals.

---

## How I work — house rules

- Copy LAMMPS commands character-for-character — never simplify or paraphrase.
- Full read/execute granted — ask before OVERWRITING existing files.
- When relaunching simulations: read the ORIGINAL `.in`, never write from scratch.
- When crashes happen: diagnose first (read `.out`, check T/density/timestep)
  before fixing.
- Use existing monitoring scripts — don't reinvent.
- Read a folder's `AGENTS.md` before changing anything in it.
- **Gaussian skills (`gaussian-*`) build `.gjf` inputs and parse `.log` outputs —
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
