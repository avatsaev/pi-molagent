# molagent

**OPLS-AA / LAMMPS / Gaussian molecular simulation skills for the [pi coding agent](https://github.com/earendil-works/pi-mono).**

molagent bundles **33 skills** organized by work profile:

- **Molecular dynamics** (12 skills) — OPLS-AA parameterization, polymer building,
  LAMMPS data preparation, solvent packing, DFT charge / dihedral refinement.
- **Quantum chemistry** (16 skills) — full DFT / TDDFT input-builder and
  output-analyzer lifecycle; see [`docs/QUANTUM.md`](docs/QUANTUM.md).
- **Core** (5 skills) — skill management, plotting standards, structure analysis.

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

# 3. Create config (run inside pi)
/molagent:init

# 4. Verify
/molagent:doctor
```

> Pi installs the package's skills automatically. The package includes a
> shipped `AGENTS.md` file at the root with operational rules that pi loads
> automatically as part of the extension.

---

## Skills

### OPLS-AA / LAMMPS workflow

| Skill | Purpose |
|-------|---------|
| `structure-analyze` | Mol2 / PDB structure analysis, ring detection, atom typing |
| `polymer-builder` | Build oligomers and polymer chains from monomer mol2 |
| `forcefield-opls` | OPLS-AA force field of a molecule or polymer chain via LigParGen + BOSS, as a LAMMPS data file |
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

Configuration lives in `molagent.json` files, which layer together:
1. Package defaults (built-in)
2. User config (`~/.pi/agent/molagent.json` or `$MOLAGENT_CONFIG`)
3. Project config (`.pi/molagent.json`, `molagent.json`, or `.molagent.json` in cwd)

Objects merge, lists replace. Each value carries its source for diagnostics.

Run `/molagent:init` to create a starter file with auto-discovered paths — it
asks only what could not be found. Run `/molagent:doctor` for a checklist of
unset keys.

Key sections:

```jsonc
{
  "profile":         { "work": ["molecular-dynamics"] },  // filter skills by work profile
  "binaries":        { "vmd": "...", "lammps": "lmp_mpi", "gaussian": "g16" },
  "ligpargen":       { "container": "...", "boss_dir": "...", "src_dir": "..." },
  "runner":          { "mode": "slurm", "slurm": { "account": "...", "avoid_partitions": [] } },
  "cluster":         { "name": "my-cluster", "scheduler": "slurm" },
  "lammps_defaults": { "pair_style": "lj/cut/coul/long 12.0", ... },
  "feedback":        { "ask": "ask" }  // ask after each skill's work
}
```

See [`docs/CONFIG.md`](docs/CONFIG.md) for the full schema reference.

---

## Slash commands

| Command | Description |
|---------|-------------|
| `/molagent:init` | Measure this machine, discover programs, write `molagent.json` after a yes |
| `/molagent:doctor` | Environment & skill readiness report with checklist |
| `/molagent:update` | After a package update: handle own skill versions (keep/take/merge), broken links |
| `/molagent:config` | Show / open effective config |
| `/molagent:test <skill>` | Run a smoke test for one skill |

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

- [`docs/INSTALL.md`](docs/INSTALL.md) — Installation and configuration guide
- [`docs/CONFIG.md`](docs/CONFIG.md) — Full config schema reference with layered config system
- [`docs/QUANTUM.md`](docs/QUANTUM.md) — Gaussian skillset catalogue (16 skills, pipeline diagram, usage examples)

---

## Architecture

```
pi-molagent/
├── extension/          TypeScript extension (config, env-check, commands, init, updates)
├── packs/              Skill packs organized by work profile (core, molecular-dynamics, quantum-chemistry, ...)
│   ├── core/meta/      Core management skills (skill-standard, skill-feedback, rules-standard, tool-pack)
│   └── */              Work-profile-specific skill packs
├── lib/                Shared Python + JS helpers (init, updates, status, tools, probe, config, runner, ...)
├── tools/              Program reference files (lammps.md, gaussian.md, rdkit.md, ...)
├── catalog.json        Skill catalog with work profiles
├── AGENTS.md           Operational rules (shipped, loaded automatically)
├── examples/           molagent.json examples
├── test/               Acceptance tests and fixtures
└── docs/               INSTALL, CONFIG, QUANTUM
```

Skills can be customized: use the core skill `skill-standard` to edit a shipped
skill ("make it mine" creates your own version), or `tool-pack` to add a tool
and entry skill of your own.

---

## External dependencies

Not shipped. Configure paths in `molagent.json`:

| Dependency | Config key | Skills |
|------------|------------|--------|
| VMD 1.9.4+ TopoTools | `binaries.vmd` | `forcefield-opls` |
| LigParGen 2.1 source | `ligpargen.src_dir` | `forcefield-opls` |
| BOSS 5.1 | `ligpargen.boss_dir` | `forcefield-opls` |
| BOSS apptainer image | `ligpargen.container` | `forcefield-opls` |
| LAMMPS | `binaries.lammps` | `solvent-pack`, `dihedral-fit-pipeline`, `lammps-run`, `forcefield-opls` |
| Gaussian g16 | `binaries.gaussian` | `dft-charges`, `dihedral-fit-pipeline` |
| SLURM | *(auto-detected)* | all compute skills |

---

## License

Private — no license. Not for redistribution.
