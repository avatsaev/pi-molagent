# Changelog

## [2.0.0] — 2026-12-05

### Added

- **New onboarding command `/molagent:init`** (P3d, P3e, P3f) — Automated discovery and configuration:
  - Probes the machine (scheduler, accounts, partitions, qos, login-node limits)
  - Scans job scripts in your home folder (with permission) to learn site patterns
  - Discovers installed programs the loaded skills need (runs checks on compute nodes when available)
  - Asks only what could not be found: account/partition/qos (when multiple or zero), time, programs not found
  - "I don't know: decide for me" option uses the most common value from job scripts or scheduler defaults
  - Writes a minimal `molagent.json` with only changed values, keeping dated backups
  - Records sources in `init.json` for each key (found where, answered when)
  - Dry-runs job headers with `sbatch --test-only` to validate settings before any real submission
  - Open items (site documents, conflicting paths) handed to the model for review after init completes
  - `--project` mode: writes only differences from your user file to `.pi/molagent.json`
  - New keys discovered: `runner.slurm.avoid_partitions`, `cluster.login_node_cpu_seconds`, `cluster.login_node_reserve_mb`, `cluster.login_node_max_busy_python`, `runner.local.ntasks`

- **Tool for model-driven config changes: `molagent_config_write`** (P3e) — Registered as a tool so the model can write config values the user confirmed, with molagent's own confirm dialog showing the change, its effect on guards, and the value's source; writes through init's backup and source-recording system.

- **Update management `/molagent:update`** (P6) — Handles package updates gracefully:
  - Session start detects package version changes and shows CHANGELOG news
  - Manages your own skill versions when shipped versions change:
    - Keep: preserve your version, record the new base
    - Take: adopt the new version, back up yours
    - Merge: three-way merge (shows conflicts when they occur)
    - Drop: remove your version when it now equals the shipped one
  - Renames moved config keys automatically
  - Detects broken links into the package and offers to remove them
  - Detects package updates that ship tools your own packs already provide
  - One-time problem log move from `<agent folder>/skill-feedback` to `<agent folder>/molagent/feedback`

- **User's own skill versions** (P6) — "Make it mine" workflow:
  - Core skill `skill-standard` handles customization: edit shipped skills, test, deliver as your own version
  - Your version in `<agent folder>/skills/<name>/` takes precedence over the shipped one
  - Pi loads it with the shipped skill's `requires` line and routing facts
  - `status.json` tracks whether each skill is shipped, your own version (based on which commit), or unknown base
  - Updates detect when your version diverges and offer merge/keep/take choices

- **User's own tool packs** (P7) — `tool-pack` core skill:
  - Add programs molagent doesn't know about to `<agent folder>/molagent/packs/<field>/<pack>/tools/<id>.md`
  - Write entry skills that use them in `<agent folder>/skills/<name>/`
  - Config schema extends automatically with `binaries.<id>` and `binaries.<id>_module` keys from your tools
  - Doctor shows "Your own packs" section

- **Work profiles** (P2) — Filter loaded skills by what you're working on:
  - Profiles: `molecular-dynamics`, `quantum-chemistry`, `coarse-grained`, `ml-potentials`, or everything
  - Set in `profile.work` array in config
  - Onboarding flow asks once at first run
  - Everything loads when no profile is set

- **Status tracking and smart program discovery** (P3c) — `status.json` written at every session start:
  - Program states: found (with version), configured (module name or path set but runs only in jobs), missing, broken, unchecked
  - Each skill's state: ready, blocked (waiting for which tools), or not loaded (outside work profile)
  - Checks run where programs are used: on login nodes for tools configured via modules, on compute nodes via a check job
  - Routes programs through their dependencies (ligpargen via apptainer, rdkit via conda env)
  - Doctor report reorganized: Programs table, Skills waiting list, checklist of only unset keys needed by loaded skills
  - Guard G2 names exact tools missing, their state, config key, and guide file

- **Question after skill's work** (P6b) — New `feedback.ask` config key:
  - After each skill completes successfully, pi asks "Did this do what you needed?"
  - Records worked times in `worked.md` with version, own/shipped status
  - Flags potential regressions when open problems exist on current version but worked records exist on other versions
  - Asks once per skill per session, skips when watched jobs are pending or other dialogs are open
  - 5-minute timeout (defaults to Skip)

- **Rules management** (P4b) — New core skill `rules-standard`:
  - Manages `AGENTS.md` files (the package's shipped rules, your own, and project rules)
  - Validates format: title, five sections (Machine, Jobs, Programs, Files, Reporting), one rule per line
  - Checks for history (dates, incidents), site values (accounts, partitions, paths, job settings)
  - Detects duplicate rules (fuzzy word-based matching)
  - `lib/rules_check.py` for command-line validation
  - User and project rules inherit from shipped rules, cannot duplicate them

- **Entry skills for programs** (P5b, P7) — New core meta skills:
  - `lammps` — LAMMPS setup and reference (run modes, table of builds, common patterns)
  - `gaussian` — Gaussian setup and reference (modules, scratch dir, job template)
  - Entry skills say how to get started with each program, then hand off to the specific skill

- **Optional program dependencies** (P7) — Skills declare optional tools with `metadata.optional`:
  - `dft-charges-v2` and `dihedral-fit-pipeline`: gaussian (they submit g16 jobs)
  - `solvent-pack`: lammps (only for `--conformers`)
  - `extract-molecules`: lammps (only for optional energy check)
  - `structure-convert`: openbabel (only for other formats)
  - Three analysis skills: matplotlib (only with `--plot`)
  - `gaussian-structure-check`: rdkit (only with `--smiles`)
  - Init asks optional programs only when "Now, one by one" is chosen and they're missing

- **Skill feedback enhancements** (P6, P6b) — Problem log improvements:
  - New location: `<agent folder>/molagent/feedback` (or `$MOLAGENT_FEEDBACK_DIR`)
  - Moved from old `<agent folder>/skill-feedback` automatically on first update
  - `worked.md` records successful skill runs with timestamp, version, own/shipped status, comment
  - `history` command shows worked records and closed problems for a skill
  - `complete <skill>` marks a worked run with a comment
  - Export includes worked records only when `sharing.feedback` is true
  - Session start sweeps closed problems the installed version fixes, waits max 3 seconds for lock

- **Program reference files** (P5a, P7) — `tools/*.md` documents each program:
  - Frontmatter: config keys, check command, install link, licence, requires, optional
  - Route facts as data: `runs` (here/job), `exe`, `need`, `via`, `path`, `condaenv`, `interpreter`
  - 14 program files: lammps, vmd, openbabel, gaussian, boss, ligpargen, python, git, conda, apptainer, rdkit, numpy, pandas, matplotlib
  - User tool files extend this for programs molagent doesn't know about

### Changed

- **Configuration system is now layered** (P3b) instead of first-found-wins:
  - Layers (lowest to highest priority): package defaults → user config → project config
  - Objects merge, lists replace, `null` replaces with null
  - User config: `$MOLAGENT_CONFIG` when set (missing: warning, no user layer), else `<agent folder>/molagent.json`
  - Project configs layer in lowest first: `.pi/molagent.json`, `molagent.json`, `.molagent.json`
  - Each value carries its source (layer and file) for diagnostics
  - Doctor and config show each value with its source
  - `profile` and `sharing` ignored in project files (user-only keys)
  - Broken files are skipped with a warning

- **Removed site-specific defaults** (P3b) — Config keys now have no default values that are site-specific:
  - Removed `runner.slurm.default_partition` default (was `high_priority`) — skills that need it stop and name the key
  - Removed `runner.slurm.max_walltime_h` default (was 240) — no cap when unset
  - Removed `runner.slurm.fallback_partitions` default (was `["standard"]`) — no fallback when unset
  - Removed `binaries.lammps_module` default (was `lammps/7Feb2024`) — job scripts leave the line out when unset
  - Doctor shows "NOT CONFIGURED" for unset site keys
  - Keeps `runner.slurm.request_walltime_h` default of 220 hours

- **Guard G5 (login node) now reads job environment** (P3b) instead of only SLURM_JOB_ID:
  - Off inside any scheduler's job (reads 7 job variables from SGE, PBS, LSF, SLURM, etc.)
  - Reason includes exact rule text with account/partition/qos from config (or "none is set")
  - Submits commands as batch jobs with account/partition/qos from config, never `--wrap`
  - Updated `AGENTS.md` line to match

- **Init writes only measured or answered values** (P3b, P3d, P3e, P3f) — Never writes placeholders:
  - `--project` mode writes only answers that differ from user file, plus measured facts for those answers
  - Never writes machine facts (scheduler, cluster name, accounts list) to project files
  - Time is asked when neither job scripts nor scheduler give a default
  - Account and partition: job scripts win over scheduler defaults
  - File values kept without asking when still valid; asked with reason when invalid
  - "Decide for me" writes the found value with source recorded as answer

- **Reorganized package structure** (P1, P2, P4a, P7):
  - Skills moved from flat `skills/` to `packs/` tree organized by work profile
  - Deleted `steering/`, `prompts/`, `agents/`, personal example files
  - `AGENTS.md` now at package root (shipped, loaded automatically), no symlink needed
  - Rules consolidated: 31 rules, 42 lines, one rule per line
  - Catalog-driven skill loading replaces hardcoded lists

- **Skill checks** (P3c, P3e, P7) — Program discovery and validation:
  - Session start no longer runs `which` or `--version` for every binary
  - One Python import check covers all Python packages (importlib.util.find_spec)
  - Versions read only where jobs run (compute nodes via check job, or on workstation)
  - Check job: 5-minute SLURM job runs program checks on compute nodes, writes `result.json`
  - Init waits up to 3 minutes for check job; continues with login-node view if still pending
  - Results folded in at next session start if job completed after init finished
  - Each check: tool, from (config/candidate/PATH/conda), kind (program/files/import), ok, exe, version, seconds, output

- **Skills count and organization** (P2, P5b, P7):
  - **26 → 33 skills**: added `lammps` and `gaussian` entry skills (P5b), `rules-standard`, `skill-standard` v2, `skill-feedback` v2, `tool-pack` (P4b, P6, P7)
  - Organized into work profiles: core (5), molecular-dynamics (12), quantum-chemistry (16)
  - Skill view built from catalog, resolved per work profile

- **Faster session start** (P3c) — Optimization:
  - Program state built in one pass, cached in `status.json`
  - Removed `which` calls, reduced binary probes
  - Session start overhead: +45 ms (within 1 s allowance)

### Fixed

- **Scheduler options parsed correctly** (P3d fix round) — G3c (avoid_partitions guard) now handles:
  - Submissions after shell control structures (`for`, `if`, `while`, `&&`, `||`, `;`)
  - Commands behind `time`, `nohup`, `env`, `command`, `nice`, `timeout`, `stdbuf`, `xargs`, `find -exec`
  - Commands inside `bash -c`, `eval`, `$()`, backticks, process substitution
  - Scheduler variables (`SBATCH_PARTITION`, `SLURM_PARTITION`, `SALLOC_PARTITION`) set via `export` or `NAME=value`
  - Scripts after `cd` (reads from new folder, tracks relative paths)
  - Options with optional values (taken only after `=` or joined to short option like `-I5`)
  - Builds option tables from `--help` output (110 sbatch, 119 srun, 94 salloc options)

- **Fraction hours in job scripts and config** (P3d fix round) — `lib/molagent_config.slurm_time()`:
  - Renders fractional hours correctly: 0.5 → `00:30:00`, 1.5 → `01:30:00`, 0.1667 → `00:10:00`
  - Rounds to the minute (half minute rounds up)
  - Init refuses typed time of 0 (would mean no time limit)
  - Dft-charges, dihedral-fit-pipeline, and molagent_runner all use the shared helper

- **Init and updates merge handling** (P3e, P6) — Better conflict handling:
  - Backups checked against file as read (catches concurrent changes)
  - Writes through atomic rename
  - Rolls back only on warnings the write adds
  - Project file values stay in effect when user file changes
  - CRLF files get members added with CRLF line endings
  - Non-object value in a new key's path: init stops before writing, names the conflict

- **Route facts moved to data** (P7) — Tool routing as frontmatter:
  - Moved from code (lib/status.mjs ROUTES table) to data (tools/*.md frontmatter)
  - Proof: 252 tool pairs, 0 differences; 594 skill pairs, 20 differences (all intended)
  - User tools files can declare routing via same frontmatter keys

- **User pack safety** (P7) — Tool-pack validation:
  - Try/catch per pack (one broken pack doesn't empty tools list)
  - Validates pack.json before loading
  - Refuses user tool IDs that conflict with shipped IDs (case-insensitive)
  - Refuses unsafe IDs: `__proto__`, `prototype`, `constructor`, anything with `../`
  - Check line must be program plus plain arguments only, shown before yes
  - Entry skill checks and runs go in jobs on login nodes
  - Requires IDs with no tools file blocked

### Deprecated

- **`MOLAGENT_PROFILE` environment variable** (P4a) — Removed in favor of `profile.work` in config
- **`steering/AGENTS.md` symlink pattern** (P4a) — No longer needed; shipped `AGENTS.md` loads automatically

### Removed

- **Steering folder and prompt templates** (P4a) — Deleted:
  - `steering/` (AGENTS.md, knowledge/, lessons/, about.example.md)
  - `prompts/` (hpc.md, lammps.md, gaussian.md, critic.md, verify.md, etc.)
  - `agents/` (critic.md, verifier.md, explorer.md, planner.md)
  - Personal examples (about.uarizona-puma.md, molagent.uarizona-puma.json, site.uarizona-puma.json)
  - `docs/STEERING.md`, `docs/MIGRATION.md`
  - Rules consolidated into shipped `AGENTS.md` at package root (41 lines, 30 rules)

## [1.4.0] — Unreleased (pre-architecture baseline at 8366d6a)

### Changed

- **RULE #0 is a budget, not a question.** G5 (`extension/loginguard.ts`) no longer opens a
  confirm dialog that could wait for days. On every bash and bg_start command on a login node it
  blocks parallel fan-out (python or compute sent to the background, `xargs -P`, `parallel`),
  blocks python/compute when the user's memory is short or busy python processes are already
  running, and runs everything else inside a CPU-time budget (`ulimit -t`), `nice 10` and
  `oom_score_adj 1000`. A block or a budget kill tells the agent to submit the work to SLURM
  itself. It reads load, not command words: `python3 script.py` is covered, `sbatch --wrap`
  is not stopped. New keys `cluster.login_node_cpu_seconds` (60), `login_node_reserve_mb` (300),
  `login_node_max_busy_python` (2); policy `"auto"` (default) or `"off"`, `"warn"`/`"strict"`
  read as `"auto"`. Off inside a SLURM job. RULE #0 text in `steering/AGENTS.md` updated.

### Added

- **Charge gate** `lib/check_charges.py` (stdlib), run by every skill that writes or runs a
  charged LAMMPS/mol2 file: forcefield-opls (verify_final), opls-pipeline (step 9), merge-data,
  extract-molecules, solvent-pack (input and every packed box), lammps-run (plan, before any MD),
  dft-charges-v2 (04_apply_to_mol2, 30_apply_sidecar). Every molecule must add up to a whole
  number within 0.001 e, the whole system within 0.01 e of a whole number and to the expected net
  charge (0 unless the user confirmed an ion: `--net-charge` / `--molecule-charge`), and H must be
  positive, O and F negative (exceptions: H on B/Si/metals, O on F). A failure quarantines the
  output; an unexpected net charge is a NEED question. Replaces the old `|SUM_Q| <= 0.5` checks.
- `lib/spread_charge.py`: spreads a molecule's charge leftover evenly over its atoms, only after
  the user said yes. forcefield-opls: a fragmented-route leftover (the only failed check, at most
  0.5 e) ends the run `STATE=NEEDS_DECISION` with the question; `opls.sh neutralize <outdir>`
  applies it, verifies again and finishes the run. lammps-run: `--uncharged` for models without
  charges, after the user confirmed.

- **Quantum (Gaussian) skillset — 14 new skills** under `skills/gaussian-*/`,
  fully independent from the existing OPLS-AA / LAMMPS workflow. Skills cover
  the complete DFT / TDDFT lifecycle as file builders and parsers; they do
  **not** execute Gaussian themselves — the user submits the produced `.gjf`
  via SLURM (see `steering/knowledge/gaussian.md` for the canonical template).
  - Step 1: `gaussian-structure-check`
  - Step 2 (input builders): `gaussian-input-builder`, `gaussian-sp`,
    `gaussian-freq`, `gaussian-fix-imag`, `gaussian-tuned-omega`,
    `gaussian-tddft`, `gaussian-deltae`, `gaussian-scan`
  - Step 4 (output analyzers): `gaussian-parse-output`, `gaussian-ir-raman`,
    `gaussian-tddft-analysis`, `gaussian-deltae-analysis`, `gaussian-scan-analysis`
- `docs/QUANTUM.md` — catalogue + pipeline diagram + per-skill usage examples
  for the new skillset.
- Reference databases bundled with their consumer skills:
  - `skills/gaussian-input-builder/data/{functionals,basis_sets,solvents}.txt`
  - `skills/gaussian-ir-raman/data/vibrational_scaling.txt`

  All defaults resolve via `Path(__file__)`, so scripts run from any CWD.
  Overridable via env vars `GAUSSIAN_FUNCTIONAL_DB`, `GAUSSIAN_BASIS_DB`,
  `GAUSSIAN_SOLVENT_DB`, `GAUSSIAN_SCALING_DB` and CLI flags.

### Changed

- `extension/env-check.ts` — `SKILL_REQUIREMENTS` extended with the 14
  `gaussian-*` entries (all `[]` deps: no binary requirements, since these
  skills are pure input-builders / output-parsers).
- `README.md` — tagline updated to "26 skills"; Skills section split into
  OPLS-AA / LAMMPS and Quantum (Gaussian) subsections; Docs section gains
  `docs/QUANTUM.md`.

### Migration notes

- No existing skill, config key, or lib helper was modified.
- No new binary or Python dependency is introduced. `gaussian-structure-check`
  optionally imports RDKit / OpenBabel for SMILES handling at runtime inside
  `try/except`; RULE #0 is therefore **not** triggered.
- Per-skill scripts retain env-var-driven default paths, so users with a
  pre-existing layout (e.g. flat directory with the original `Gaussian_*.txt`
  filenames) can keep working by setting the override env vars.

---

## [1.0.0] — 2026-05-14

### Fixed (pre-release hardening pass)

- `notify()` calls no longer use the invalid `"success"` type — pi only
  accepts `"info" | "warning" | "error"`.
- `/molagent:init` no longer writes `null` values into the starter
  `molagent.json` (binaries that were not discovered are simply omitted) and
  picks `runner.local.ntasks = min(cpus, 8)` instead of a hard-coded `4`.
- `/molagent:doctor` no longer launches the LAMMPS / VMD / Gaussian binaries
  to read their version string (previously could spawn an MPI job or hang on a
  Tcl console). Other binaries still use `--version`.
- `/molagent:doctor` LAMMPS-defaults section now reports `improper_style`.
- `MOLAGENT_PROFILE` is now actually wired up: the extension reads
  `examples/about.<key>.md` and appends it to the system prompt in
  `before_agent_start`. The previous `.pi/about.md` symlink was a no-op
  (pi never reads that file).
- `examples/molagent.json.example` is now valid JSON (uses `_comment` /
  `_*_doc` keys instead of `//` line comments) so `cp` → `JSON.parse` works
  for users without any post-processing.
- Removed the orphan `cluster.dihedral_fit_pipeline.default_partition_env`
  schema field (never read).
- Removed `skills/context7-mcp/` from the bundled tree (`context7` is
  installable as its own pi package; the dead `!./skills/context7-mcp`
  exclusion in `package.json` was deleted).
- Prompt templates (`/hpc`, `/lammps`, `/gaussian`, `/critic`, `/verify`,
  `/incident-log`, ...) no longer assume pi expands `@`-file references
  inside prompt-template bodies (it does not). They now instruct the LLM
  to call the `read` tool on a `$MOLAGENT_PKG_ROOT/...` path.
- `extension/index.ts`: removed an unreachable `await import("node:fs")` in
  a synchronous code path; `extension/commands.ts`: removed unused imports
  (`resolve`, `getSkillsRoot`, `loadConfig`).

### Added

- Initial release of `molagent` as a distributable pi package.
- TypeScript extension (`extension/`) with:
  - `session_start`: config loading, env probe, effective-config tempfile, footer status.
  - `tool_call`: RULE #0 login-node compute guard (`strict / warn / off`).
  - `before_agent_start`: short context header (ready skills, runner mode, slash commands).
  - `resources_discover`: registers `skills/` and `prompts/` paths with pi.
  - Commands: `/molagent:doctor`, `/molagent:init`, `/molagent:config`, `/molagent:test`.
- Shared Python library (`lib/`):
  - `molagent_config.py`: stdlib config reader (`config()`, `binary()`, `slurm_defaults()`, …)
  - `molagent_paths.py`: path resolution helpers (`skill_scripts()`, `add_skill_to_path()`)
  - `molagent_runner.py`: SLURM/local/dry-run dispatch (`render_slurm()`, `dispatch()`)
- Shell helpers (`lib/resolve_binary.sh`, `lib/resolve_ligpargen.sh`).
- 12 skills bundled (from `share_molagent/skills/`). `context7-mcp` is
  intentionally not bundled — install separately with
  `pi install npm:@upstash/context7-mcp` if desired.
- Steering content migrated from `claude_config/`:
  - `steering/AGENTS.md` (from `CLAUDE.md`; identity stripped, paths rewritten)
  - `steering/knowledge/hpc.md`, `lammps.md`, `gaussian.md`, `team_protocol.md`
  - `steering/lessons/installs-and-login.md`, `lammps-gotchas.md`,
    `verify-discipline.md`, `plot-discipline.md`
  - `steering/about.example.md` (generic template)
- Prompt templates: `/molagent-rules`, `/hpc`, `/lammps`, `/gaussian`,
  `/plot-discipline`, `/verify`, `/critic`, `/incident-log`.
- Subagent definitions: `agents/critic.md`, `agents/verifier.md`,
  `agents/explorer.md`, `agents/planner.md`.
- Example configs: `molagent.json.example`, `molagent.uarizona-puma.json`,
  `molagent.local-desktop.json`.
- Preserved user profile: `examples/about.uarizona-puma.md`.
- Documentation: `docs/INSTALL.md`, `docs/CONFIG.md`, `docs/STEERING.md`,
  `docs/MIGRATION.md`.

### Supersedes

`PI_ADAPTION_PLAN.md` (kept in `share_molagent/` for historical reference).

### Notes

- Skills in this release still contain the original hardcoded paths from
  `share_molagent`. Path-fixing Phases 2–5 (see `PI_EXTENSION_PREP_PLAN.md`)
  are tracked separately and will land in v1.1.0.
- The `MOLAGENT_PKG_ROOT` and `MOLAGENT_EFFECTIVE_CONFIG` env vars are set by
  the extension at `session_start` and consumed by skill scripts.
