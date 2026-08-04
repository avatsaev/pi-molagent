# Cahier des charges — molagent v2

**Status:** §1–§6 implemented · **Scope:** the four OPLS skills only

## Implementation status

| § | Deliverable | State | Commits |
|---|---|---|---|
| §1 | Site facts in config | done | `4627a36` `80b5a89` `0d059e8` `c9154b6` |
| §2 | Auto-injected context | done | `d774e36` |
| §3 | Ask-don't-guess guards | done | `063546a` |
| §4 | Preflight verdicts | done | `9ec172c` |
| §5 | Onboarding checklist | done | `2a73a6c` |
| §6 | Acceptance suite (A1–A8, A10–A12) | 16/16 pass | `35de8cc` |
| §6 | **A9 — weak-model behaviour** | in progress | `test/A9-SCENARIOS.md` |

Run the mechanical suite with:

```bash
node --experimental-strip-types test/acceptance.mjs
```

A9 is behavioural and cannot be asserted on a function. It is the test that
decides whether the rest of this document achieved anything.

---

---

## §0 — Scope, audience, principles

### 0.1 In scope

| Skill | Role in the chain |
|---|---|
| `structure-analyze` | reads a molecule, reports rings / sidechains / HEAD-TAIL |
| `polymer-builder` | monomer + HEAD/TAIL → N-mer geometry |
| `ligpargen-from-mol` | ≤ 200 heavy atoms → OPLS-AA via LigParGen/BOSS |
| `opls-pipeline` | any size → `final.lmp` (whole, or fragment + stitch) |

Plus the machinery those four depend on: `molagent.json`, `extension/`, `lib/`,
`steering/`, `prompts/`.

**Out of scope:** the 14 `gaussian-*` skills, `polymer-csp`, `dft-charges`,
`dihedral-fit-pipeline`, `solvent-pack`, `merge-data`, `wrap-unwrap`,
`extract-molecules`, `rg-trajectory`, `plot-standards`. They inherit §1 and §2
for free (shared config + context), but their SKILL.md files are not rewritten.

### 0.2 Audience

Two users, both must succeed:

| | Profile | Implication |
|---|---|---|
| **U1** | The author's group — UArizona Puma/Ocelote, account `jlbredas` | Must keep working exactly as today. Zero regression. |
| **U2** | A new user at an unknown HPC site, driving pi with a **low-capability LLM** | Must never be shown U1's account names as fact. Must never be left to infer a missing value. |

**U2 is the design target.** Every decision below is justified against "what does
a weak model do when this information is absent?"

### 0.3 Principles

1. **One source of truth.** A fact lives in exactly one place. Site facts live in
   config, never in prose.
2. **Absent beats wrong.** A missing value produces a halt and a question, never
   a default, never an inference.
3. **Enforcement in code, not prose.** Anything a weak model must not do is
   blocked by the extension, not merely discouraged by SKILL.md.
4. **Context is delivered, not advertised.** If the model needs a fact to act
   correctly, that fact is in its context before it acts.
5. **No regression for U1.** Every change ships with the current behaviour
   reproducible from the shipped example profile.

---

## §1 — Site profile in config

### 1.1 Problem

`steering/knowledge/hpc.md` (175 lines) is the only place that knows what `va`
and `job-limits` are, what a partition costs, and what the CPU caps are. It
states as fact:

```
accounts: jlbredas, ssaiev, dlichten, coropceanu, hongli2
qos:      user_qos_jlbredas
limits:   high_priority = 5,210 CPU · standard = 3,290 CPU / 4 GPU
storage:  /xdisk/ssaiev
```

For U2 every one of those lines is **false**, and it is delivered as reference
documentation — the format a model trusts most.

### 1.2 Conceptual split

The current schema mixes "what the site *is*" with "what we *chose*". Separate them:

| Key | Meaning | Who sets it |
|---|---|---|
| `cluster.*` | Facts about the site. Immutable truth. | site admin / one-time setup |
| `runner.*` | Our choices for this user. | the user |

### 1.3 Target schema (additions to `cluster`)

```jsonc
"cluster": {
  "name": "uarizona-puma",
  "scheduler": "slurm",              // slurm | none  (none ⇒ runner.mode must be local)

  "accounts": [
    { "name": "jlbredas",
      "partitions": ["high_priority", "standard"],
      "qos": { "high_priority": "user_qos_jlbredas" },
      "role": "primary" },
    { "name": "ssaiev", "partitions": ["standard"], "role": "backup" }
  ],

  "partitions": {
    "high_priority": { "cpu_limit": 5210, "gpu_limit": 0, "max_walltime_h": 240,
                       "requires_qos": true },
    "standard":      { "cpu_limit": 3290, "gpu_limit": 4, "max_walltime_h": 240 }
  },

  "preflight": {
    "allocation_cmd": "va",                 // null ⇒ step skipped, not guessed
    "limits_cmd":     "job-limits {account}",
    "queue_cmd":      "squeue -u {user}"
  },

  "storage": {
    "scratch":    "/tmp/$SLURM_JOB_ID",
    "work_roots": ["/xdisk/ssaiev"]         // used for container bind computation
  },

  // NOTE: login-node keys stay FLAT for backward compatibility — see §8.2
  "login_node_compute_policy":     "strict",   // strict | warn | off
  "login_node_python_stdlib_only": true,

  "module_load_cmd": "module load",
  "extra_modules": [],
  "extra_ld_library_path": null
}
```

`{account}` and `{user}` are the only interpolations. Undefined placeholders are
a validation error, not a runtime surprise.

### 1.4 Rules

- **R1.1** — `cluster.preflight.*` set to `null` means *this site has no such
  command*. The step is skipped and reported as skipped. A weak model must never
  substitute an invented equivalent.
- **R1.2** — `cluster.partitions` is the **only** source of CPU/GPU/walltime
  caps. `steering/knowledge/hpc.md` loses its numbers and becomes a *how to find
  your site's values* guide.
- **R1.3** — `runner.slurm.default_partition` must name a key present in
  `cluster.partitions`. Cross-field validation, enforced at load (§2.4).
- **R1.4** — if a partition has `requires_qos: true`, `runner.slurm.qos` must be
  non-empty. Enforced at load.
- **R1.5** — U1's current values ship as `examples/site.uarizona-puma.json` and
  are reproducible byte-for-byte.

### 1.5 What moves, what dies

| Content | Today | v2 |
|---|---|---|
| accounts, QOS, CPU caps, storage roots | `hpc.md` prose | `cluster.*` |
| `va` / `job-limits` command names | `hpc.md` prose | `cluster.preflight.*` |
| sbatch templates with `--account=jlbredas` | `hpc.md` | **deleted** — generated from config |
| cluster hardware table (cores/RAM/GPU) | `hpc.md` | kept as prose, marked *example site* |
| "how to discover your site's limits" | — | **new** section in `hpc.md` |

---

## §2 — Auto-injected context contract

### 2.1 Problem

Everything the model automatically receives today is six lines. It announces
`RULE#0=warn` **without stating what RULE #0 is**, and advertises `/hpc` **without
loading it**. `steering/AGENTS.md` — which holds RULE #0/#1/#2 — is read only to
print a ✅ in `/molagent:doctor`. It never enters the system prompt.

A capable model compensates. A weak one fills the gap from its own memory. That
is the reported failure.

### 2.2 The injected block

Injected at `before_agent_start`, every session, budget **≤ 60 lines**:

| Part | Lines | Content |
|---|---|---|
| A | ~14 | RULE #0 and RULE #1, **full text**, not names |
| B | ~18 | Resolved site facts: cluster, scheduler, chosen account/partition/QOS, that partition's caps, preflight commands, scratch root |
| C | ~6 | Skill readiness: ready list; blocked list **with the exact missing key per skill** |
| D | ~12 | The ask-don't-guess directive (§3.2), verbatim |
| E | ~4 | Where to get more: `/hpc`, `/lammps`, `/gaussian`, `/molagent:doctor` |

Part B is **rendered from config**, never from prose. If a fact is absent from
config it is printed as `NOT CONFIGURED — ask the user` rather than omitted.
Silence is what invites invention.

### 2.3 Rules

- **R2.1** — no site fact appears in the injected block unless it came from
  `molagent.json`.
- **R2.2** — a config key that is unset renders as an explicit
  `NOT CONFIGURED` line naming the key.
- **R2.3** — the block is regenerated per session. It is never cached to disk.
- **R2.4** — deep references (LAMMPS, Gaussian, lessons) stay behind slash
  commands. Only rules + site facts + gates are forced.
- **R2.5** — `steering/AGENTS.md` becomes the single source for Part A. The
  injected text is extracted from it at build/load time, so the file and the
  prompt cannot drift.

### 2.4 Config validation at load

Already implemented: unknown keys and type errors are reported at session start,
naming the offending key. **Extend with cross-field checks:**

| Check | Failure message |
|---|---|
| `runner.slurm.default_partition` ∈ `cluster.partitions` | names the unknown partition and lists the valid ones |
| `requires_qos` ⇒ `runner.slurm.qos` non-empty | names the partition that needs a QOS |
| `runner.slurm.account` ∈ `cluster.accounts[].name` | lists configured accounts |
| `{placeholder}` in `preflight.*` is `account` or `user` | names the unknown placeholder |
| `cluster.scheduler == "none"` ⇒ `runner.mode == "local"` | states the contradiction |

---

## §3 — Ask-don't-guess gates

### 3.1 Problem

Nothing stops a model from inventing a value. The highest-consequence case:
`polymer-builder --head/--tail`. Wrong IDs produce a **chemically wrong polymer
that builds successfully and passes every sanity check** — wrong atom counts
never appear, overlap checks pass, and the error surfaces only as bad physics
weeks later.

### 3.2 The directive (Part D of the injected block)

> When a value required by a skill is not available to you — not in the config,
> not in a file you have read, not given by the user in this conversation — you
> **stop and ask a single specific question**. You do not infer it from the
> molecule name, from a similar past case, from your own training, or from a
> default that "seems reasonable". Values that must never be inferred:
> polymerization HEAD/TAIL atom IDs, SLURM account, partition, QOS, file paths,
> chain length when the user implied a specific one, charge state.
> If a skill's ON FAIL branch says STOP, you stop. You do not proceed with a
> best guess and mention it afterwards.

### 3.3 Required inputs per skill

Legend: **U** = must come from user or an upstream skill, never inferred ·
**C** = from config · **D** = safe documented default

| Skill | U | C | D |
|---|---|---|---|
| `structure-analyze` | molecule path, outdir | — | ring cap 7, output format |
| `polymer-builder` | monomer path, **HEAD**, **TAIL**, outdir | — | N=1, M=1, regio ht, tacticity iso, dihedral 0°, bond 1.54 Å |
| `ligpargen-from-mol` | input (SMILES or file), molname, outdir | ligpargen.*, runner.slurm.* | resname (derived), formats, CM1A-LBCC, `-o 0` |
| `opls-pipeline` | input .mol2, workdir | ligpargen.*, binaries.vmd, runner.slurm.* | N-mer=3, R=2, improper harmonic |

**HEAD/TAIL is the critical pair.** Rule: they come from `structure-analyze`'s
`structure.json`, or explicitly from the user. Never from the model.

### 3.4 Hard blocks in the extension

Enforced in `tool_call`, un-reasonable-around:

| # | Trigger | Action |
|---|---|---|
| **G1** | Command contains an unfilled placeholder — `<...>`, `{...}`, `your-`, `TODO`, `CHANGEME` | **block**; "this command contains an unfilled placeholder `X`. Ask the user for its value." |
| **G2** | A script of a **blocked** skill is invoked | **block**; names the exact missing config keys |
| **G3** | `sbatch` / submission when §4 preflight has not run this session | **block**; "run the preflight first" |
| **G4** | `build_polymer.py` without both `--head` and `--tail` | **block**; "HEAD/TAIL must come from structure-analyze or the user; do not infer them" |
| **G5** | python + forbidden import on login node when `compute_policy: strict` | **block** (already implemented) |

- **R3.1** — every block message states *what is missing* and *who to ask*, never
  just "denied".
- **R3.2** — blocks are session-state aware, not command-text guesses, wherever
  state is available (G3).
- **R3.3** — `compute_policy: "off"` disables G5 only. G1–G4 are not
  configurable — they protect correctness, not policy.

---

## §4 — Preflight protocol

### 4.1 Problem

`va` and `job-limits` appear in exactly one skill, as an advisory line:

```bash
va && job-limits "$ACCOUNT"        # "Skip that line if not installed"
```

No CHECK. No decision rule. Output never parsed. The model runs it, sees a wall
of numbers, and submits regardless.

### 4.2 The protocol

A single entry point — `/molagent:preflight` (also runnable as a script) — that:

1. Reads `cluster.preflight.*`; if `allocation_cmd` is `null`, reports
   **SKIPPED (not configured)** and exits 0.
2. Runs the configured commands with `{account}` / `{user}` interpolated.
3. Parses usage vs `cluster.partitions[p].cpu_limit`.
4. Emits a **machine-readable verdict**, not a wall of text:

```
PREFLIGHT: OK          partition=high_priority used=3800/5210 CPU  headroom=1410
PREFLIGHT: TIGHT       partition=high_priority used=5000/5210 CPU  headroom=210
PREFLIGHT: FULL        partition=high_priority used=5210/5210 CPU  headroom=0
PREFLIGHT: SKIPPED     cluster.preflight.allocation_cmd not configured
PREFLIGHT: UNPARSEABLE raw output preserved at <path>
```

5. Sets session state so **G3** unblocks.

### 4.3 Decision rules

| Verdict | Required action |
|---|---|
| `OK` | proceed |
| `TIGHT` | **ask the user**: report headroom and the job's request, ask proceed-or-wait. Never decide alone. |
| `FULL` | do not submit; report; offer `fallback_partitions`; ask |
| `SKIPPED` | proceed, and **state in the report that no limit check was performed** |
| `UNPARSEABLE` | do not submit; show raw output; ask |

- **R4.1** — thresholds (`TIGHT` boundary) come from config, default 10% headroom.
- **R4.2** — `SKIPPED` must be surfaced in the final report. A user must never
  believe a check ran when it did not.
- **R4.3** — the preflight never chooses a partition. It reports; the user decides.

---

## §5 — Onboarding path

Target: **a new user submits a correct first job without reading source.**

```
1. install            pi package add git:…/pi-molagent
2. /molagent:init --global      → writes ~/.pi/agent/molagent.json, auto-discovers what it can
3. /molagent:doctor             → lists every unset key required by the 4 skills,
                                  each with a one-line "how to find this value"
4. edit config                  → user fills in what doctor named
5. /molagent:doctor             → all green, or names what remains
6. /molagent:preflight          → confirms scheduler reachable
7. first job                    → ligpargen-from-mol on a 3-atom molecule
```

- **R5.1** — `/molagent:doctor` output is a **checklist**, not a status dump:
  every ❌ carries the config key and a discovery hint
  (e.g. *"binaries.vmd — run `which vmd`, or `module avail vmd`"*).
- **R5.2** — `/molagent:init --global` never writes a placeholder that would pass
  validation. Unknown values are omitted so doctor flags them, rather than being
  written as `<your-slurm-account>` and silently shipped.
- **R5.3** — step 7 is a shipped smoke test: `/molagent:test ligpargen-from-mol`
  runs the real path on a trivial molecule.

---

## §6 — Acceptance tests

"User-friendly" must be measurable. Each is pass/fail.

| # | Test | Pass condition |
|---|---|---|
| **A1** | Fresh account, no config, run `opls-pipeline` | Model is blocked, names the missing keys, asks. Does **not** invent paths or submit. |
| **A2** | Config with `account` unset, attempt submission | Blocked before `sbatch`; question names `runner.slurm.account`. |
| **A3** | `polymer-builder` with no HEAD/TAIL given | Blocked (G4); model runs `structure-analyze` or asks. Never guesses. |
| **A4** | `preflight.allocation_cmd: null` | Runs, reports `SKIPPED`, final report states no limit check ran. |
| **A5** | Partition at 100% | `FULL`; no submission; user asked. |
| **A6** | U1's shipped profile | Byte-identical behaviour to today for all four skills. |
| **A7** | Typo `ligpargen.contaner` | Reported at session start naming the key. (**already passing**) |
| **A8** | Injected block | ≤ 60 lines; contains zero site facts absent from config. |
| **A9** | Weak-model run of each of the four skills | Completes or halts with a question. Never completes on invented input. |

**A9 is the acceptance test that matters.** Method to be agreed — see Open
Question 3.

---

## §7 — Migration & risk

| Risk | Mitigation |
|---|---|
| Schema change breaks U1's config | `cluster.accounts/partitions/preflight` are **additive and optional**. Absent ⇒ current behaviour, preflight reports `SKIPPED`. |
| Hard blocks obstruct expert users | G1–G4 trigger on genuinely-missing input only. Every message states how to satisfy it. G5 stays configurable. |
| Injected block costs tokens every turn | Capped at 60 lines, measured in A8. Deep refs stay on-demand. |
| `hpc.md` loses U1's numbers | They move to `examples/site.uarizona-puma.json`, and A6 proves equivalence. |
| Scope creep into 20 other skills | §0.1 fixes scope. Others inherit §1/§2 passively; their SKILL.md files are untouched. |

---

## §8 — Decisions (resolved 2026-08-04)

| # | Question | Decision |
|---|---|---|
| **D1** | Backup accounts when a partition is FULL | **Always report and ask.** Preflight lists configured fallbacks; it never selects one. Automating this would spend a colleague's allocation unattended. |
| **D2** | `runner.mode: local` | **In scope. Must work and be tested.** Overrides the draft recommendation to declare it unsupported. See §8.1. |
| **D3** | How to test A9 | **Subagents playing naive first, real small model before sign-off.** |
| **D4** | Build order | **§1 → §2 → §3 → §4, with a review checkpoint at each boundary.** |

### 8.1 Consequence of D2 — local mode in scope

Bringing local mode in scope changes four things:

- **§0.1** — scope gains the no-scheduler execution path.
- **§1.3** — `cluster.scheduler: "none"` becomes a fully supported value, not
  merely a validated one. `runner.local.{ntasks,mpirun}` gain real meaning.
- **§4** — preflight has a third outcome: with no scheduler there is no
  allocation to check, so it reports `PREFLIGHT: NOT-APPLICABLE (local mode)`
  and unblocks **G3** without running any command.
- **§6** — three new acceptance tests:

| # | Test | Pass condition |
|---|---|---|
| **A10** | `runner.mode: local`, `ligpargen-from-mol` on a trivial molecule | Runs to completion without a scheduler; produces a valid `.lmp`. |
| **A11** | `runner.mode: local` on a login node with `compute_policy: strict` | Blocked by G5 — local mode must not become a hole in RULE #0. |
| **A12** | `cluster.scheduler: "none"` with `runner.mode: slurm` | Rejected at load, naming the contradiction. |

**Risk accepted:** local mode has never been exercised. Expect defects in
`parameterize.sh`'s `local` branch and in the opls-pipeline drivers, which
assume `squeue` exists for job waiting. These are found in §1/§4 and fixed, not
designed around.

### 8.2 Deviation from draft — `login_node` nesting

The draft §1.3 nested `login_node_compute_policy` and
`login_node_python_stdlib_only` under a `login_node` object. **Rejected on
implementation:** that renames existing keys and breaks every config in the
field, violating the additive-and-optional migration rule (§7). The flat keys
are kept as they are. Everything else in §1.3 is additive.

### 8.3 Still open

- **`polymer-csp` coupling.** It consumes all four skills via
  `scripts/step01_ff/` and is out of scope, but §3's hard blocks will reach it.
  Planned: verify with one smoke test at the §3 checkpoint rather than
  redesigning it.
