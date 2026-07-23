# `claude_config/` — Global Claude Code Configuration

This folder configures how Claude Code (the agent harness) behaves on
**every** task in this account. It is loaded automatically before any skill
runs. Understanding it is mandatory before reading the skill docs — the
skills assume the global rules.

```
claude_config/
├── about.md            ← user profile (Shamil Saiev, Brédas group, UArizona)
├── CLAUDE.md           ← main config: rules #0, #1, #2 + analysis discipline + team protocol pointers
├── settings.json       ← {skipDangerousModePermissionPrompt: true, effortLevel: high}
├── rules/
│   └── context7.md     ← when and how to use the Context7 MCP for library docs
├── knowledge/          ← reference cards loaded on demand
│   ├── hpc.md          ← Puma / Ocelote cluster reference + SLURM templates
│   ├── lammps.md       ← LAMMPS binaries, OPLS defaults, crash recovery
│   ├── gaussian.md     ← Gaussian g16 reference + SLURM template
│   └── team_protocol.md← Critic / Verifier / Explorer / Planner subagent briefs
└── lessons/            ← past-incident postmortems
    ├── installs-and-login.md
    ├── lammps-gotchas.md
    ├── plot-discipline.md
    └── verify-discipline.md
```

---

## The three hard rules (CLAUDE.md)

### RULE #0 — Login node is off-limits for compute

The login node (`junonia` on Puma) is shared by ~50 users. Running anything
heavy there hangs the node for everyone.

**Forbidden on login:**

- Any `python` / `python3` that imports `numpy`, `scipy`, `pandas`, `torch`,
  `tensorflow`, `rdkit`, `openbabel/pybel`, `DECIMER`, `MolScribe`, OCR.
- `conda activate <env>` followed by anything that spawns Python.
- `tesseract` / `opencv` / `ImageMagick` / `ffmpeg` on user data.
- Backgrounded or forked Python loops (`&`, `xargs -P`, `parallel`).

**Allowed on login (lightweight orchestration only):**

- Pure-stdlib Python (`python3 script.py`, no third-party imports),
  single-threaded, sub-minute.
- Standard shell binaries: `ls cat head tail grep jq awk sed wc sort find git
squeue sacct sbatch va job-limits`.
- **Narrow plotting exception** (2026-04-22): `matplotlib` + small `pandas`
  only, < 60 s, single-threaded, with the gate
  `pgrep -u $USER python` returning ≤ 1 before launch.

**When in doubt: SLURM.** All skills that need heavy Python (LAMMPS replays,
Gaussian extractions involving rdkit, etc.) submit through SLURM — this is
why every skill scripts/ folder includes a `.slurm` template alongside the
Python entry points.

Past incidents that produced this rule are kept in
[`lessons/installs-and-login.md`](../claude_config/lessons/installs-and-login.md)
(notable: 2026-04-09, 55 forked Python processes hung the node for hours).

### RULE #1 — Never install software without explicit user "yes"

**Forbidden without permission:** `conda install/create`, `mamba`, `pip
install`, source builds (`make`/`cmake`/`autotools`), downloading binaries,
modifying `~/.bashrc` / `LD_LIBRARY_PATH`, creating new conda envs.

The cluster has **every major scientific package preinstalled**. Before
claiming "I need to install X", the agent must:

1. Check `/knowledge/<tool>.md` — use the template verbatim, do not
   re-probe.
2. Run `grep -rIn "module load <tool>" /xdisk/ssaiev*/` to find the user's
   _own_ working invocation byte-for-byte.
3. Try the simplest one-line module load. **If it fails: report the exact
   error and ask.** Do not work around.

This rule has saved hours of mis-installation. The notable incident
(2026-04-29) was an attempt to `conda create -n lmpcf -c conda-forge lammps`
after `module load lammps/22Jul2025` had a transitive dependency removed — the
user already had `module load lammps/7Feb2024` working in a sibling directory
and the workaround was wasted effort.

### RULE #2 — Don't refactor working scripts

Validated user scripts (in `usefull_Scripts/`, in-flight simulation dirs,
production `submit.slurm` files) are off-limits to "improvements". When
automation is requested, **add a driver on top**; do not rewrite the
internals.

The notable incident (2026-04-21) was a request to "make `opls-pipeline`
fully automatic" interpreted as a license to rewrite `03_fragment_v2.py`,
`08b_build_trimer.py`, and `12_stitch_v2.py`. The BFS reorder "fix" passed
its own IEICO-4F test but silently broke PM6 trimer for five hours. Rule
that came out of this: separate "what must change" from "what already works".
For automation requests, add a NEW orchestrator/driver on top; opt-in flags
only, default OFF, and rerun the FULL previously-passing test set after any
change to validated internals.

---

## Analysis discipline (CLAUDE.md)

Mandatory for any numerical claim:

1. **No reference without verification.** Use the tightest setting that
   actually completed; if the nominal best didn't finish, drop it.
2. **Status before numbers.** Tabulate completion status FIRST, metrics
   SECOND. Never mix completed and incomplete data silently.
3. **Investigate red flags before trusting a number** — step/iteration at
   cap, runtime ≈ time limit, tolerance below noise floor → read the log.
4. **Every number carries its status.** Sample size, completion rate,
   caveats live in the same sentence as the number.
5. **Know the tool before tuning it.** Read the parameter definition; never
   reason across tools by analogy.

Operational tactics extending this are in
[`lessons/verify-discipline.md`](../claude_config/lessons/verify-discipline.md):

- On anomaly: enumerate candidate causes, run cheapest test first.
- After data replacement / re-run, audit EVERY downstream output for
  timestamps and staleness.
- Before claiming "X can't be reproduced," grep for the original generator
  script.
- Verify settings by READING the code, not by rendering figures.
- Do NOT `Read` PNG / PDF files unless the user explicitly asks.

The lessons file documents three textbook incidents:

- **2026-05-03 — chi = −18 mystery**: three wrong physical guesses before
  the real cause (`dt` mismatch between data files) surfaced via a `grep`.
- **2026-05-08 — 18 productions with wrong groups**: `group polymer type >
4` was inverted because the data file was polymer-first, not
  solvent-first. All `interaction*.txt` corrupt for 2 days.
- **2026-04-16 — unconverged reference**: ranking claim built on a
  calculation that hit its iteration cap silently.

---

## Team protocol

Non-trivial tasks compose **five roles**, with Claude (the Executor) at the
centre and subagents called in at gates:

| Role         | Implementation                                     | Job                                |
| ------------ | -------------------------------------------------- | ---------------------------------- |
| **Executor** | main agent                                         | Plan, write, execute               |
| **Critic**   | `general-purpose` subagent, devil's-advocate brief | Find flaws in plans/code/analyses  |
| **Verifier** | `general-purpose` subagent given **raw data only** | Blind re-derivation of analyses    |
| **Explorer** | `Explore` subagent                                 | Codebase search, context gathering |
| **Planner**  | `Plan` subagent                                    | Multi-step implementation design   |

Invocation triggers (full table in `knowledge/team_protocol.md`):

- Non-trivial implementation starting → **Planner**.
- Plan frozen, about to execute → **Critic**.
- Unfamiliar area of codebase → **Explorer**.
- Numerical claim being made → **Verifier** (given raw data only, never the
  conclusion).
- Code complete → `/review` skill OR Critic.
- Before destructive / shared-state / user-visible action → **Critic** (hard
  gate).
- User raises concern → **Critic**.

Communication rules:

1. **Announce every invocation** — "Spawning [role] to check [what] because
   [why]."
2. **Show verdicts verbatim** when concise, accurately summarized when long.
   Any disagreement or concern must survive the summary.
3. **Surface disagreements** — if a subagent finds a flaw and Executor
   disagrees, tell the user both views. Never silently override.
4. **Mark subagent output** — "Critic said:" or "Verifier's independent
   answer:" so the user can see the team at work.

Anti-patterns explicitly forbidden:

- _Theatre spawning_ — invoking a Critic for a trivial edit, or with a brief
  so constrained it can only rubber-stamp.
- _Output laundering_ — summarizing subagent findings so loosely that
  disagreements vanish.
- _Brief leakage_ — leaking the Executor's conclusion into the Verifier's
  brief.
- _Silent override_ — receiving a finding, deciding to ignore it, and not
  telling the user.

---

## Knowledge cards (loaded on demand)

These are _not_ always-on context — they live in `knowledge/` and are read
when the matching tool is active.

### `knowledge/hpc.md` — UArizona Puma / Ocelote

Cluster reference. Highlights:

- **Puma**: 94 CPUs/node, 512 GB RAM, V100S GPUs (4/node). Rocky Linux 9.
- **Ocelote**: 28 CPUs/node, 192 GB RAM, P100 GPUs (95 total). CentOS 7.
- Both share `/xdisk`, `/home`, `/groups`.
- **Accounts**: primary `jlbredas` (with `user_qos_jlbredas` QoS on
  `high_priority`); backups `ssaiev`, `dlichten`, `coropceanu`, `hongli2`;
  free preemptible `windfall`.
- **Live resource queries**: `va`, `job-limits jlbredas`, `squeue -u
ssaiev`, `uquota`.
- **Thresholds** for when to ask the user before submitting: memory ≥ 12 TB,
  CPUs ≥ 4 000, GPUs at limit.
- **Partition strategy**: `high_priority` (5 210 CPU limit, 0 GPU, fastest
  start) for CPU jobs; `standard` for GPU; `windfall` for non-urgent.
- **SLURM templates** for Puma 64-CPU CPU, Puma 92-CPU CPU, and Ocelote GPU,
  all with the canonical `module load lammps/7Feb2024` (auto-loads gnu13 +
  openmpi5; explicit version pins go stale).
- Max walltime 240 h (10 days), request 220 h.

### `knowledge/lammps.md` — LAMMPS reference

Three LAMMPS binaries are documented, all interchangeable except for special
needs:

| Binary                            | Where                                    | When                                 |
| --------------------------------- | ---------------------------------------- | ------------------------------------ |
| `lammps/7Feb2024` (system module) | `module load lammps/7Feb2024`            | **Default**                          |
| `lammps_kokkos` (user build)      | `/home/u20/ssaiev/lammps_kokkos/bin/lmp` | Fallback when module breaks; GPU     |
| `lammps` + PLUMED (user build)    | `/home/u20/ssaiev/lammps/bin/lmp`        | Required when input has `fix plumed` |

**OPLS-AA defaults** are baked into every skill output:

```lammps
units            real
atom_style       full
pair_style       lj/cut/coul/long 12.0
pair_modify      mix geometric tail yes
kspace_style     pppm 1.0e-4
bond_style       harmonic
angle_style      harmonic
improper_style   harmonic
dihedral_style   nharmonic
special_bonds    lj/coul 0.0 0.0 0.5
```

Styles MUST be defined BEFORE `read_data`. **Exception** (triclinic boxes):
place `kspace_style pppm` AFTER `read_data` — PPPM tables built before
`read_data` assume orthorhombic and crash on triclinic. See the LAMMPS
gotchas lesson.

**Standard 19-column `thermo_style`** is documented verbatim — it must be
copied character-for-character (RULE: _Copy LAMMPS commands character-for-
character — never simplify or paraphrase_).

**Crash recipes** (each with root cause and fix):

- PPPM out-of-range atoms at density < 0.7 → use Ewald for compression, switch.
- PPPM crash during annealing → it's a dynamics blowup, not kspace; reduce
  `dt` (2 → 1 → 0.5 fs), minimize, NVT-stabilize.
- `Bond atoms missing` at 800 K with `dt = 2` fs → use `dt = 1` fs above 600 K
  (C–H period ≈ 11 fs needs at least 5.5 sampling points).
- Simultaneous kspace + temperature switch → never. Stabilize PPPM at 300 K,
  _then_ heat.

**Polymer-solvent merging** is documented with a canonical snippet, with a
critical warning: **never** add `reset_atoms id`. It scatters polymer atom
IDs across the merged-system ID range and silently breaks Colvars
`atomNumbersRange` selectors. `reset_atoms mol solvent` is fine and
cosmetic.

**Critical mistakes** (8 items, each with a date and the production cost):

1. Writing inputs from scratch (always copy original, minimal changes).
2. `reset_timestep` doubling across mixed timestep phases.
3. Ewald during annealing.
4. `dt = 2 fs` above 600 K.
5. Truncated density CSV from `fix print` redefinition.
6. Forgetting `append yes` on dumps and `fix print` in continuations.
7. `reset_atoms id` in merge.
8. Inverted polymer/solvent group definitions (the 2026-05-08 incident, 18
   productions corrupted for 2 days).

### `knowledge/gaussian.md` — Gaussian g16

- **Canonical SLURM template**: 32 tasks, 60 GB RAM, 24 h walltime,
  `gaussian/g16` module, `GAUSS_SCRDIR=/tmp/$SLURM_JOB_ID` (not `/home` or
  `/xdisk`).
- **Resource matching** (critical): `%nprocshared` MUST equal `--ntasks`;
  `%mem` must be ≤ `--mem` with 10–20 % headroom.
- Standard input file structure with the **mandatory trailing blank line**
  (Gaussian fails silently without it).
- Restart pattern: `%oldchk=previous.chk` + `Geom=Checkpoint Guess=Read`.
- ModRedundant scan syntax: `D 2 5 6 9 S 36 10.000` (36 steps of 10°).
- Output conventions: `Optimization completed`, `SCF Done:` lines,
  `_tot_ener.txt` for relaxed scans.
- On Ocelote: max `--ntasks=28`, max `--mem=168gb`, partition `standard`
  (no `high_priority` for `jlbredas` on Ocelote).

### `knowledge/team_protocol.md`

Full briefing templates for each subagent role plus invocation triggers,
testing battery, disagreement resolution, cost awareness. Covered in
**Team protocol** above.

---

## Lessons (incident library)

These are postmortems, not rules. They explain _why_ rules exist.

- [`lessons/installs-and-login.md`](../claude_config/lessons/installs-and-login.md)
  — incidents behind RULE #0 and RULE #1.
- [`lessons/lammps-gotchas.md`](../claude_config/lessons/lammps-gotchas.md)
  — past LAMMPS / Colvars / PLUMED debugging incidents:
  - `kspace_style` before `read_data` on triclinic boxes.
  - `fix restrain dihedral` has a built-in +180° offset
    (`E = K[1 + cos(nφ − d)]` → minimum at `φ = d + 180`, not at `d`).
  - "Same initial" silently broken by pre-merge equilibration.
  - Inverted `group polymer type` vs data-file ordering (the 18-production
    incident).
  - Silent vacuum slab from solvent box smaller than polymer box.
  - The `dihedral-fit-pipeline` autopilot bypass incident → hard guard via
    `DIHFIT_ALLOW_AUTOPILOT` env var.
  - Refactoring working internals instead of adding a driver (the
    `opls-pipeline` BFS-reorder incident).
  - Stale-snapshot LAMMPS/Colvars/PLUMED syntax from training data → must
    consult Context7 first for any non-staple keyword.
- [`lessons/plot-discipline.md`](../claude_config/lessons/plot-discipline.md)
  — figure conventions, ONR-2026 short polymer names, comparison parity
  checklist, "what NOT to put on plots".
- [`lessons/verify-discipline.md`](../claude_config/lessons/verify-discipline.md)
  — operational tactics extending Analysis Discipline.

---

## Rules folder

### `rules/context7.md` — Context7 MCP

For any library / framework / SDK / API / CLI question — even well-known
ones (React, Next.js, LAMMPS, PLUMED) — consult Context7 instead of
training data. Training data is a frozen snapshot; libraries change.

Steps:

1. `resolve-library-id` with the library name and the user's question.
2. Pick by exact match, source reputation, code-snippet count, benchmark
   score.
3. `query-docs` with the selected ID and the full question.
4. If unsatisfied, retry with `researchMode: true` (more costly; git-pulls
   source repos + live web search).

The companion `context7-mcp` skill (in `skills/`) operationalizes this for
agent invocations.

For LAMMPS specifically, the lammps-gotchas lesson lists the **vetted
staples** (`fix nvt/npt` OPLS defaults, `lj/cut/coul/long`, `pppm`, `dump
custom`, standard `thermo_style`, `special_bonds`, `mix geometric`,
`nharmonic`, recovery checklist, polymer-solvent merging). Anything OUTSIDE
this list — consult Context7 first. Library IDs:

- `/websites/lammps` (or `/lammps/lammps`)
- `/websites/colvars_github_io_master`
- `/plumed/plumed2`

---

## Memory hygiene rules

These come from the bottom of `CLAUDE.md` and govern how the agent's memory
evolves:

- **One fact, one home.** Never restate a rule that already lives in
  `CLAUDE.md` / `knowledge/` / a skill — point to it instead.
- **New feedback enters as a promotion candidate** to `CLAUDE.md` /
  `knowledge/` / a skill — or it doesn't survive.
- **Project state** (job IDs, "X jobs running") belongs in project
  `STATUS.md`, not global memory.
- **Decay**: project memories with no activity for 60 days →
  `memory/projects/archive/`. Feedback older than 90 days must be promoted
  or deleted.

---

## Project memories (referenced, not duplicated here)

Loaded only when working on the relevant project:

- `onr_2026.md` — 13 polymers × 10 solvents
- `tpt_tt.md` — TPT-TT χ calculations, Colvars / PLUMED anti-aggregation
  walls
- `crystal_csp.md` — crystal structure prediction pipeline v2, two-tier
  VASP
- `dme_dihedral.md` — DME dihedral fit, V1 re-run pending

These are out of scope for this docs folder.

---

## User profile (`about.md`)

Important context for collaborators:

> **Shamil Saiev** — computational chemist, Brédas group, University of
> Arizona. Expertise: LAMMPS (MD), Gaussian (QC); conjugated polymers;
> solubility & CSP. HPC: UArizona Puma + Ocelote (account `jlbredas`).
>
> _How to collaborate well:_
>
> - Senior expert. Skip remedial explanations.
> - Verify before recommending (Analysis Discipline).
> - LAMMPS commands: copy-verbatim, never paraphrase.
> - Don't refactor working scripts. Add drivers on top.
> - Result-summary files: aligned plain-text or markdown tables, NOT raw
>   CSV (CSVs are hard to read in a plain editor).
