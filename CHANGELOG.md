# Changelog

## [Unreleased]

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
