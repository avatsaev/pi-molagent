# molagent

**OPLS-AA / LAMMPS / Gaussian molecular simulation skills for the [pi coding agent](https://github.com/earendil-works/pi-mono).**

molagent bundles **26 skills** in two independent skillsets:

- **OPLS-AA / LAMMPS** (12 skills) — parameterization, polymer building, LAMMPS
  data preparation, DFT charge / dihedral refinement, plotting.
- **Quantum / Gaussian** (15 skills) — full DFT / TDDFT input-builder and
  output-analyzer lifecycle; see [`docs/QUANTUM.md`](docs/QUANTUM.md).

Plus steering content (rules, knowledge, lessons, subagents) that keeps the
agent disciplined on HPC login nodes.

> **Private package.** Not published to npm. Install via git.

---

## Quick start

### One-liner (recommended)

```bash
curl -fsSL https://molagent.avatsaev.com/install.sh | bash
```

This installs pi, the pi-molagent extension, and three companion extensions
(`pi-web-access`, `@juicesharp/rpiv-ask-user-question`, `pi-powerline-footer`).
The script is idempotent — re-run it any time. Source:
[`site/install.sh`](site/install.sh).

> **Heads up.** The script tries HTTPS first then falls back to SSH. Since
> `pi-molagent` is currently a private repo, you need either an HTTPS git
> credential helper (e.g. `gh auth login`) or a registered GitHub SSH key on
> the machine. Override with `MOLAGENT_AUTH=https|ssh|auto`.

### Manual install

```bash
# 1. Install pi itself
npm install -g @earendil-works/pi-coding-agent

# 2. Install from GitHub (HTTPS — no SSH key required)
pi install git:github.com/avatsaev/pi-molagent
#   or via SSH:
pi install git:git@github.com:avatsaev/pi-molagent
#   project-local install (`.pi/git/` under cwd) — add `-l`:
pi install -l git:github.com/avatsaev/pi-molagent

# 2. Find the install path and symlink steering/AGENTS.md so pi auto-loads it.
#    `pi list` prints the package source paths.
pi list                                       # locate the install path
ln -s /abs/path/to/pi-molagent/steering/AGENTS.md ~/.pi/agent/AGENTS.md

# 3. Create config (run inside pi)
/molagent:init

# 4. Verify
/molagent:doctor
```

> Pi installs the package's skills and prompt templates automatically, but
> `AGENTS.md` is only auto-discovered from the global agent dir or a cwd
> ancestor — see [`docs/STEERING.md`](docs/STEERING.md) for the symlink /
> copy options.

---

## Skills

### OPLS-AA / LAMMPS workflow

| Skill | Purpose |
|-------|---------|
| `structure-analyze` | Mol2 / PDB structure analysis, ring detection, atom typing |
| `polymer-builder` | Build oligomers and polymer chains from monomer mol2 |
| `ligpargen-from-mol` | OPLS-AA parameterization via LigParGen + BOSS |
| `opls-pipeline` | End-to-end OPLS-AA pipeline (param → data → validate) |
| `solvent-pack` | Pack solvent boxes with Packmol + LAMMPS equilibration |
| `merge-data` | Merge multiple LAMMPS data files into one |
| `wrap-unwrap` | Wrap / unwrap LAMMPS trajectories across PBC |
| `extract-molecules` | Extract and renumber molecules from bulk LAMMPS data |
| `dft-charges` | DFT charge derivation (Gaussian g16, Hirshfeld / RESP) |
| `dihedral-fit-pipeline` | OPLS-AA dihedral fitting: DFT scan → LAMMPS coefficients |
| `plot-standards` | Publication-quality matplotlib figure standards |
| `find-skills` | List and describe available molagent skills |

### Quantum (Gaussian) workflow

Full reference: [`docs/QUANTUM.md`](docs/QUANTUM.md). Skills build / parse
Gaussian files; **the user runs `g16` separately** (typically via SLURM — see
[`steering/knowledge/gaussian.md`](steering/knowledge/gaussian.md)).

| Skill | Step | Purpose |
|-------|------|---------|
| `gaussian-structure-check`  | 1   | Pre-flight: SMILES / xyz / pdb / mol / mol2 / sdf / gjf → connectivity, fragments, charge/multiplicity |
| `gaussian-input-builder`    | 2   | Generic `.com` writer with functional / basis / solvent / dispersion DB validation |
| `gaussian-sp`               | 2-0 | Single-point energy `.com` |
| `gaussian-freq`             | 2-1 | Frequency / thermochemistry `.com` (optional `Opt`) |
| `gaussian-fix-imag`         | 2-2 | Repair imaginary normal modes (iterative) |
| `gaussian-tuned-omega`      | 2-3 | ω-tuning for range-separated DFT (ωB97X-D, LC-ωPBE) |
| `gaussian-tddft`            | 2-4 | TDDFT / TDA excited-state `.com` |
| `gaussian-deltae`           | 2-5 | ΔE / binding / interaction / counterpoise (BSSE) inputs |
| `gaussian-scan`             | 2-6 | PES scans (relaxed / rigid / external / GIC / auto-GIC) |
| `gaussian-adiabatic-ip-ea`  | 2-7, 4-5 | Adiabatic IP / EA: cation and anion Opt inputs from the neutral log, then IP_ad / EA_ad |
| `gaussian-parse-output`     | 4-0 | Generic `.log` parser (status, energies, geometry, freqs, HOMO/LUMO, charges) |
| `gaussian-ir-raman`         | 4-1 | IR / Raman spectrum + Lorentzian/Gaussian broadening + scaling factors |
| `gaussian-tddft-analysis`   | 4-2 | UV-vis + MO contributions + multi-calc comparison |
| `gaussian-deltae-analysis`  | 4-3 | Assemble final ΔE / binding from multiple `.log`s |
| `gaussian-scan-analysis`    | 4-4 | Energy vs scan coordinate; minima and maxima |

`context7-mcp` is intentionally **not** bundled — install the MCP server separately if desired.

---

## Configuration

All configuration lives in `molagent.json`.  
See [`docs/CONFIG.md`](docs/CONFIG.md) for the full schema reference.

Key sections:

```jsonc
{
  "binaries":        { "vmd": "...", "lammps": "lmp_mpi", "gaussian": "g16" },
  "ligpargen":       { "container": "...", "boss_dir": "...", "src_dir": "..." },
  "runner":          { "mode": "slurm", "slurm": { "account": "..." } },
  "cluster":         { "name": "uarizona-puma", "login_node_compute_policy": "auto" },
  "lammps_defaults": { "pair_style": "lj/cut/coul/long 12.0", ... }
}
```

---

## Slash commands

| Command | Description |
|---------|-------------|
| `/molagent:doctor` | Environment & skill readiness report |
| `/molagent:init` | Write starter `molagent.json` with auto-discovered paths |
| `/molagent:config` | Show / open effective config |
| `/molagent:test <skill>` | Run a smoke test for one skill |

### Knowledge (on-demand)

| Command | Loads |
|---------|-------|
| `/hpc` | UArizona Puma / HPC reference (partitions, `va`, walltime) |
| `/lammps` | LAMMPS OPLS-AA reference (defaults, binary table, recovery) |
| `/gaussian` | Gaussian g16 reference (module, `%nprocshared`, scrdir) |
| `/plot-discipline` | Plot conventions and audience-friendly polymer names |
| `/molagent-rules` | Full rule set (RULE #0 / #1 / #2 + Analysis Discipline) |

### Subagents

These commands inject the relevant protocol from `agents/*.md` so the active
LLM plays the subagent role in the current session. Pi does not spawn
separate agent processes.

| Command | Agent |
|---------|-------|
| `/critic <plan>` | Devil's-advocate review (`agents/critic.md`) |
| `/verify <claim> <data-paths>` | Blind re-derivation from raw data (`agents/verifier.md`) |
| `/incident-log <slug>` | Load a past-incident lesson |

---

## RULE #0 — Login-node budget

The extension guards the login node with a `tool_call` hook (G5,
`extension/loginguard.ts`) on every bash and bg_start command. It decides on
its own and never waits for an answer:

| Command | What happens |
|---------|--------------|
| python or a compute program sent to the background, `xargs -P`, `parallel` | blocked; the agent submits it to SLURM |
| python / compute while memory is short or 2 busy python processes run | blocked; the agent submits it to SLURM |
| anything else | runs inside a budget: 60 s CPU per process, `nice 10`, killed first if memory runs out |

Set `cluster.login_node_compute_policy` to `"off"` to disable it; the budget
numbers are `cluster.login_node_cpu_seconds`, `login_node_reserve_mb` and
`login_node_max_busy_python` in `molagent.json`. It is off inside a SLURM job.

--------|----------|
| `warn` (default) | Confirm prompt before allowing heavy Python |
| `strict` | Hard block — command is rejected |
| `off` | Guard disabled |

Set via `cluster.login_node_compute_policy` in `molagent.json`.

---

## Docs

- [`docs/INSTALL.md`](docs/INSTALL.md) — Installation and per-cluster setup
- [`docs/CONFIG.md`](docs/CONFIG.md) — Full config schema reference
- [`docs/QUANTUM.md`](docs/QUANTUM.md) — Gaussian skillset catalogue (15 skills, pipeline diagram, usage examples)
- [`docs/STEERING.md`](docs/STEERING.md) — How steering content integrates with pi
- [`docs/MIGRATION.md`](docs/MIGRATION.md) — Migrating from Claude Code + share_molagent

---

## Architecture

```
pi-molagent/
├── extension/          TypeScript extension (config, env-check, commands, RULE #0 budget)
├── skills/             26 SKILL.md-bearing skill directories (12 OPLS/LAMMPS + 14 Gaussian)
├── lib/                Shared Python + shell helpers (molagent_config.py, resolve_binary.sh, …)
├── steering/           AGENTS.md + knowledge/ + lessons/
├── prompts/            Pi prompt templates (/hpc, /lammps, /gaussian, /critic, /verify, …)
├── agents/             Subagent definitions (critic, verifier, explorer, planner)
├── examples/           molagent.json examples + preserved user profiles
└── docs/               INSTALL, CONFIG, QUANTUM, STEERING, MIGRATION
```

---

## External dependencies

Not shipped. Configure paths in `molagent.json`:

| Dependency | Config key | Skills |
|------------|------------|--------|
| VMD 1.9.4+ TopoTools | `binaries.vmd` | `opls-pipeline` |
| LigParGen 2.1 source | `ligpargen.src_dir` | `ligpargen-from-mol`, `opls-pipeline` |
| BOSS 5.1 | `ligpargen.boss_dir` | `ligpargen-from-mol`, `opls-pipeline` |
| BOSS apptainer image | `ligpargen.container` | `ligpargen-from-mol`, `opls-pipeline` |
| LAMMPS | `binaries.lammps` | `solvent-pack`, `dihedral-fit-pipeline`, `opls-pipeline` |
| Gaussian g16 | `binaries.gaussian` | `dft-charges`, `dihedral-fit-pipeline` |
| SLURM | *(auto-detected)* | all compute skills |

---

## License

Private — no license. Not for redistribution.
