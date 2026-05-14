# Changelog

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
