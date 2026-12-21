# molagent

**OPLS-AA / LAMMPS / Gaussian molecular simulation skills for the [pi coding agent](https://github.com/earendil-works/pi-mono).**

molagent is a pi package: 41 skills in packs, and a pi extension. A skill is a folder with a `SKILL.md`, which tells
the model how to do one task, and the scripts that do it. A pack is a folder of skills for one program or one kind of
work, with a `README.md` that holds its rules. The extension starts each chat with the rules (`AGENTS.md`), the fields
and packs that are on, and your site's facts; sets up your machine with `/molagent:init`; and blocks writes inside
the package folder. A rule of `AGENTS.md` you do not want is left out of your sessions by its opening words in
`rules.off` of your `molagent.json`; the code guard stays on.

> Not published to npm. Install it with git.

---

## Quick start

```bash
curl -fsSL https://molagent.avatsaev.com/install.sh | bash
```

or by hand:

```bash
npm install -g @earendil-works/pi-coding-agent
pi install git:github.com/avatsaev/pi-molagent        # SSH: pi install git:git@github.com:avatsaev/pi-molagent
```

Then, inside pi:

```
/molagent:init           measure this machine, find your programs, write molagent.json and site.json after your yes
/molagent:doctor         what is set, what is missing, and how to find it
```

Step by step: [`docs/INSTALL.md`](docs/INSTALL.md). Every setting: [`docs/CONFIG.md`](docs/CONFIG.md).

---

## Skills

The skills live in `packs/<field>/<pack>/<skill>/`. A field is a kind of work, and each field holds packs: one program
or one kind of work each. Each pack's `README.md` holds its rules and the knowledge for what no skill does. Each chat
starts with the fields that are on and their packs, one line each, and the skills of yours that are in no pack. The
model goes down from there: the field and the pack of the request, then the pack's `README.md` (molagent adds the
pack's skills to it as it is read), then the skill's `SKILL.md`. `/skill:<name>` opens a loaded skill; the tool
`molagent_skills` finds one by what it does. The skills are declared in `package.json`, so pi's settings list each one
and switch it off or on (`pi config`, or the app's settings).

**Fields.** In Pi Studio, fields are switched in Settings → Skills. In plain Pi, use Pi's own skill filters in
`settings.json`: the package's entry in `packages` takes `"skills": ["!packs/quantum-chemistry/**"]` to leave out
Quantum chemistry. `catalog.json` lists the fields: Core and molagent itself (always on), Molecular dynamics and
Quantum chemistry and DFT (on by default), and Coarse-grained simulations, Machine-learned interatomic potentials
(MLIPs), Monte Carlo simulations, Kinetic Monte Carlo, QM/MM and multiscale, and Cheminformatics and docking (off by
default; no packs yet).

| Field | Pack | Skills |
|-------|------|--------|
| Core | building | `polymer-builder`, `solvent-pack`, `structure-convert`, `wrap-unwrap` |
| Core | analysis | `structure-analyze`, `equilibration-check`, `traj-rg`, `traj-msd`, `traj-rdf` |
| Core | figures | `plot-standards` |
| Core | jobs | none: the rules of batch jobs |
| molagent itself | skills | `skill-standard` (make or change a skill, also from a chat), `skill-feedback` (your log of how each skill worked) |
| molagent itself | rules | `rules-standard` (add, check or fix a rule) |
| molagent itself | structure | `pack-standard` (add or change a field or a pack, your own pack for a program molagent does not cover, and the check of the structure) |
| Molecular dynamics | lammps | `lammps-run`, `lammps-equilibrate`, `lammps-diagnose`, `lammps-restart`, `lammps-thermo`, `merge-data`, `extract-molecules` |
| Molecular dynamics | force-fields | `forcefield-opls` (OPLS-AA through LigParGen and BOSS), `dft-charges-v2`, `dihedral-fit-pipeline` |
| Quantum chemistry and DFT | gaussian | 17 `gaussian-*` skills that write Gaussian inputs and read Gaussian logs: [`docs/QUANTUM.md`](docs/QUANTUM.md) |

The force-field pipelines (`dft-charges-v2`, `dihedral-fit-pipeline`) run with Quantum chemistry and DFT switched off:
their instructions do not send the model to a Gaussian skill's text.

[`docs/PRINCIPLES.md`](docs/PRINCIPLES.md) says why the rules are laid out this way.

---

## Commands

| Command | What it does |
|---------|--------------|
| `/molagent:init` | Measures this machine, reads your job scripts, finds the programs every skill needs (also those of a field that is switched off), asks only what it could not find, shows the changes and writes them after your yes, with a dated backup |
| `/molagent:init --project` | The same for this folder's `.pi/molagent.json` and `.pi/site.json`: only the answers that differ from your files |
| `/molagent:doctor` | A checklist of what is missing, with how to find each value; then the programs, the skills and every value with its source |
| `/molagent:config` | Every value in effect, with the file it comes from (`/molagent:config edit`: the files that are read) |
| `/molagent:test <skill>` | Checks that a skill is ready and that its `SKILL.md` and `scripts/` are there; for `forcefield-opls`, a dry run of its job on ethanol, nothing submitted |
| `/reload` | Outside pi's terminal (the MolAgent app, pi-studio): loads the skills, the rules and the extensions again from disk and keeps the conversation; in pi's terminal it is pi's own `/reload` |

The command that asks (init) needs a dialog: pi's terminal or the MolAgent app.

---

## Configuration

Settings live in two files side by side: `site.json` holds where and how jobs run (`runner`, `cluster`), and
`molagent.json` holds the rest. They layer, a higher one winning key by key: the package's defaults, then your files
(`<agent folder>/molagent.json` and the `site.json` beside it, or the file `$MOLAGENT_CONFIG` names and its own site
file, `puma.json` with `puma.site.json`), then a
project's files (`.pi/molagent.json` and `.pi/site.json` in the folder pi starts in). The agent folder is pi's:
`$PI_CODING_AGENT_DIR`, else `~/.pi/agent`. `feedback` and `rules` are read from your file only. A `profile`,
`sharing`, `skill_map` or `feedback.count_runs` saved by an earlier version is ignored. The model does not edit these
files: it writes a value you confirmed through the tool `molagent_config_write`, which shows the change in molagent's
own dialog first and puts it in its own file. Details: [`docs/CONFIG.md`](docs/CONFIG.md).

---

## Your own versions and your own packs

- **Make it mine.** To change a shipped skill for yourself only, ask for the change: the skill `skill-standard` makes
  it and can deliver it as your own version, a copy in `<agent folder>/skills/<name>-local/` with a `.molagent-base.json`
  that names the package commit it was made from. After `/reload`, pi loads yours in place of the shipped one, and the pack's list of skills names it. When a
  package update changes the shipped skill, your version stays in use and the first session names the switch command
  (`node $MOLAGENT_PKG_ROOT/lib/user_skills.mjs use <name> ours` for the shipped skill, `use <name> mine` for yours).
  An own version pi cannot load (its frontmatter does not parse, or has no description) is named at each session start,
  and the shipped one is used.
- **Your own pack.** For a program molagent does not cover, the skill `pack-standard` finds it, checks that it
  starts where your jobs run, and writes a pack, after your yes at each step: `<agent folder>/molagent/packs/<field>/<pack>/`
  with its `README.md` (what the pack covers, whether the program is set up, a task no skill does), `tools/<id>.md`
  and `pack.json`, and the config key `binaries.<id>`. A pack with no program, and a skill added to a pack, go the
  same way. A package update never writes there. A new skill never takes a shipped skill's name: a change of a
  shipped skill is an own version (make it mine).
- **Your rules for a shipped pack.** `<agent folder>/molagent/packs/<field>/<pack>/README.md` beside no `pack.json`
  holds your own rules for a pack of the package (how you run LAMMPS, for example); the model reads it right after the
  package's `README.md` of that pack. `rules-standard` writes and checks it.
- **A skill from a chat.** Ask "make a skill from this chat": `skill-standard` takes the work from the chat and the
  files it used, writes a brief (the job, the steps that worked with their commands, your corrections), shows it and
  waits for your yes. A long chat that pi summarized is written as a text file, which the model searches. The new skill is written into
  `<agent folder>/skills/<name>/`, with no pack and no working copy of the package; each chat names it, with its one
  line, under the skills in no pack. It is a small skill of one job,
  which other skills can call. molagent links it at `$MOLAGENT_SKILLS/<name>`, the skill view (the folder of links
  through which skills find each other), and its problems go into your log. A pack is needed only for a skill tied to
  a program.

---

## After a skill's work: the question and the log

When a script of a skill reaches a result, pi asks "Did <skill> do what you needed?" (Yes, No, Skip, Stop asking),
once per skill in a session. Yes and No each keep one line, with your comment, in the skill's `summary.md`; after No
the model logs the problem with your next message; no answer in 5 minutes counts as Skip. Stop asking sets
`feedback.ask` to `false` in your file.

Whenever the work did not go as a skill's SKILL.md says, the model logs it at once with `skill-feedback` and goes on:
a script failed or gave a wrong result, the SKILL.md was wrong or unclear, the plan had to change or a step had to be
worked around, or you corrected the model. A problem tied to no skill goes under `rules`. The log is
`<agent folder>/molagent/skill-logs/<skill>/`: `summary.md` holds one line per event (worked, did not work, problem,
fix), and each problem or fix is one file in a folder per day, always with the same parts: what happened, where, what
was done, what should change. A log holds only the skill's work, never the chat. Nothing is read to write a log, and
a log is never changed afterwards: a fix made with `skill-standard` or `rules-standard` is logged as a file of its
own that names the logs it fixes.

---

## Updating

```bash
pi update --extensions
```

The first session after an update says in one message what changed for you: config keys renamed in your file (with a
backup), `runner` and `cluster` moved from your `molagent.json` to the `site.json` beside it (with a backup), pi's skill
filters of the package that named a moved skill folder (rewritten in `settings.json`, with a backup), what is new in
`CHANGELOG.md`, links in the agent folder to paths the package no longer has (moved to the backups), and your own
versions whose shipped skill changed (with the switch command for each).

---

## The login node and the jobs

The rules of `AGENTS.md` keep the login node for light work: one command at a time, in the foreground, that finishes
within the minutes SITE gives for the login node (`cluster.login_node_minutes`); everything else goes to a job, and a
heavy command started there by mistake is stopped at once. The jobs pack (`packs/core/jobs/README.md`) holds the rules
of batch jobs: anything long, multi-core or memory-heavy goes to the scheduler, never to a partition of
`runner.slurm.avoid_partitions`, always as a script file. SITE names the commands of `cluster.preflight`; the model
runs them when your own rules ask for that check. The model decides these; nothing is blocked.

The one guard in code: a write inside the installed package folder is blocked, by the edit and write tools and by a
shell command (a redirection, the common file commands, `sed -i`, a git command that changes the folder). A shipped
skill changed there by other means is copied to your own skills at the next chat start.

---

## External programs

molagent ships no scientific program. `/molagent:init` finds them; `tools/<id>.md` says how to find, check and
install each one, and installing is always your step.

| Program | Config key | Needed by | Needed only by some modes of |
|---------|------------|-----------|------------------------------|
| LigParGen and BOSS, in an Apptainer container | `ligpargen.*`, `binaries.apptainer` | `forcefield-opls` | |
| VMD | `binaries.vmd` | `forcefield-opls` | |
| RDKit | `ligpargen.conda_env`, `ligpargen.conda_profile` | `forcefield-opls` | `gaussian-structure-check` |
| LAMMPS | `binaries.lammps`, `binaries.lammps_module` | `lammps-run`, `dihedral-fit-pipeline` | `solvent-pack`, `extract-molecules` |
| Gaussian 16 | `binaries.gaussian`, `binaries.gaussian_module` | | `dft-charges-v2`, `dihedral-fit-pipeline` |
| Open Babel | `ligpargen.conda_env`, `ligpargen.conda_profile` | | `structure-convert` |
| NumPy | the Python of `binaries.python` | `plot-standards`, `solvent-pack`, `dihedral-fit-pipeline` | |
| pandas | the Python of `binaries.python` | `plot-standards` | |
| Matplotlib | the Python of `binaries.python` | `plot-standards`, `dihedral-fit-pipeline` | `gaussian-ir-raman`, `gaussian-tddft-analysis`, `gaussian-scan-analysis` |
| git | none | `skill-standard` | |

---

## Layout

```
pi-molagent/
├── extension/     the pi extension: config, commands, init, updates, the package-folder guard, the question after a skill's work
├── lib/           shared helpers (Node and Python) of the extension and the skills
├── packs/         the skills: packs/<field>/<pack>/, each pack a README.md and its skills
├── tools/         one file per outside program: its config keys, how to find, check and install it
├── catalog.json   the fields (folders of packs/); `package.json` names it in `piStudio.skillCategories`, a key only Pi Studio reads
├── AGENTS.md      the rules, put into every session by the extension
├── examples/      example molagent.json and site.json files
├── docs/          INSTALL, CONFIG, QUANTUM, PRINCIPLES
└── test/          the package tests
```

---

## License

[MIT](LICENSE).
