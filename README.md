# molagent

**OPLS-AA / LAMMPS / Gaussian molecular simulation skills for the [pi coding agent](https://github.com/earendil-works/pi-mono).**

molagent is a pi package: 43 skills and a pi extension. A skill is a folder with a `SKILL.md`, which tells the model
how to do one task, and the scripts that do it. The extension names the loaded skills to the model, sets up your
machine with `/molagent:init`, puts the rules (`AGENTS.md`) and your site's settings into every session, and blocks
edits inside the package folder. A rule of `AGENTS.md` you do not want is left out of your sessions by its
opening words in `rules.off` of your `molagent.json`; the code guard stays on.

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
/molagent:init           measure this machine, find your programs, write molagent.json after your yes
/molagent:doctor         what is set, what is missing, and how to find it
```

Step by step: [`docs/INSTALL.md`](docs/INSTALL.md). Every setting: [`docs/CONFIG.md`](docs/CONFIG.md).

---

## Skills

The skills live in `packs/<field>/<pack>/<skill>/`. A field is a kind of work. Fields are grouped into categories
(table below); a category is switched on or off as a whole. Pi loads the skills of the categories that are on, and each
chat starts with a skill map naming them: its name and one line, by program, in a fixed number of characters however
many skills there are (`skill_map` in `docs/CONFIG.md`). pi reads a skill's text when a request needs it, and
`/skill:<name>` opens a loaded skill; the tool `molagent_skills` finds a loaded skill the map does not name. The skills are declared in `package.json`, so pi's settings list each one and switch
it off or on (`pi config`, or the app's settings).

**Categories.** In Pi Studio, categories are switched in Settings → Skills. In plain Pi, use Pi's own skill filters
in `settings.json`: the package's entry in `packages` takes `"skills": ["!packs/quantum-chemistry/**"]` to leave out Quantum chemistry. `catalog.json` lists the
categories: Core (always on), Molecular dynamics and Quantum chemistry and DFT (on by default), and Coarse-grained
simulations, Machine-learned interatomic potentials (MLIPs), Monte Carlo simulations, Kinetic Monte Carlo, QM/MM and
multiscale, and Cheminformatics and docking (off by default; no skills yet).

| Field | Skills |
|-------|--------|
| Core (always) | `skill-standard` (make or change a skill, also from a chat), `skill-feedback` (your problem log), `rules-standard` (add, check or fix a rule), `tool-pack` (your own pack for a program molagent does not cover), `plot-standards` (figures) |
| Building and analysing structures (always) | `structure-analyze`, `structure-convert`, `polymer-builder`, `wrap-unwrap`, `solvent-pack` |
| Trajectory analysis (any engine) | `equilibration-check`, `traj-rg`, `traj-msd`, `traj-rdf` |
| Molecular dynamics | `lammps` (the entry skill: which LAMMPS skill does what), `lammps-run`, `lammps-equilibrate`, `lammps-diagnose`, `lammps-restart`, `lammps-thermo`, `merge-data`, `extract-molecules` |
| Force fields | `forcefield-opls` (OPLS-AA through LigParGen and BOSS), `dft-charges-v2`, `dihedral-fit-pipeline` |
| Quantum chemistry | `gaussian` (the entry skill) and 17 `gaussian-*` skills that write Gaussian inputs and read Gaussian logs: [`docs/QUANTUM.md`](docs/QUANTUM.md) |

| Category | Fields |
|----------|--------|
| Core (always) | Core; Building and analysing structures |
| Molecular dynamics | Molecular dynamics; Force fields |
| Quantum chemistry and DFT | Quantum chemistry |

The force-field pipelines (`dft-charges-v2`, `dihedral-fit-pipeline`) run with Quantum chemistry and DFT switched off: their
instructions do not send the model to a Gaussian skill's text.

---

## Commands

| Command | What it does |
|---------|--------------|
| `/molagent:init` | Measures this machine, reads your job scripts, finds the programs every skill needs (also those of a category that is switched off), asks only what it could not find, shows the changes and writes them after your yes, with a dated backup |
| `/molagent:init --project` | The same for this folder's `.pi/molagent.json`: only the answers that differ from your file |
| `/molagent:doctor` | A checklist of what is missing, with how to find each value; then the programs, the skills and every value with its source |
| `/molagent:config` | Every value in effect, with the file it comes from (`/molagent:config edit`: the files that are read) |
| `/molagent:test <skill>` | Checks that a skill is ready and that its `SKILL.md` and `scripts/` are there; for `forcefield-opls`, a dry run of its job on ethanol, nothing submitted |
| `/reload` | Outside pi's terminal (the MolAgent app, pi-studio): loads the skills, the rules and the extensions again from disk and keeps the conversation; in pi's terminal it is pi's own `/reload` |

The command that asks (init) needs a dialog: pi's terminal or the MolAgent app.

---

## Configuration

Settings live in `molagent.json` files. They layer, a higher one winning key by key: the package's defaults, then
your file (`<agent folder>/molagent.json`, or the file `$MOLAGENT_CONFIG` names), then a project's file
(`.pi/molagent.json` in the folder pi starts in). The agent folder is pi's: `$PI_CODING_AGENT_DIR`, else
`~/.pi/agent`. `sharing`, `feedback` and `rules` are read from your file only. A `profile` saved by an earlier version, and `sharing.profile`, `sharing.skills` and `sharing.records`, are ignored. The model does not edit these
files: it writes a value you confirmed through the tool `molagent_config_write`, which shows the change in molagent's
own dialog first. Details: [`docs/CONFIG.md`](docs/CONFIG.md).

---

## Your own versions and your own packs

- **Make it mine.** To change a shipped skill for yourself only, ask for the change: the skill `skill-standard` makes
  it and can deliver it as your own version, a copy in `<agent folder>/skills/<name>/` with a `.molagent-base.json`
  that names the package commit it was made from. After `/reload`, the skill map names yours in place of the shipped one. When a
  package update changes the shipped skill, your version stays in use and the first session names the switch command
  (`node $MOLAGENT_PKG_ROOT/lib/user_skills.mjs use <name> ours` for the shipped skill, `use <name> mine` for yours).
  An own version pi cannot load (its frontmatter does not parse, or has no description) is named at each session start,
  and the shipped one is used.
- **Your own pack.** For a program molagent does not cover, the skill `tool-pack` finds it, checks that it starts
  where your jobs run, and writes a pack, after your yes at each step: `<agent folder>/molagent/packs/<field>/<pack>/`
  with its `tools/<id>.md` and `pack.json`, an entry skill in `<agent folder>/skills/<id>/`, and the config key
  `binaries.<id>`. A package update never writes there. A new skill never takes a shipped skill's name: a change of a
  shipped skill is an own version (make it mine). A pack is a list of skills in one folder that belong to a program.
- **A skill from a chat.** Ask "make a skill from this chat": `skill-standard` takes the work from the chat and the
  files it used, writes a brief (the job, the steps that worked with their commands, your corrections), shows it and
  waits for your yes. A long chat that pi summarized is written as a text file, which the model searches. The new skill is written into
  `<agent folder>/skills/<name>/`, with no pack and no working copy of the package. It is a small skill of one job,
  which other skills can call. molagent links it at `$MOLAGENT_SKILLS/<name>`, the skill view (the folder of links
  through which skills find each other), and its problems go into your log. A pack is needed only for a skill tied to
  a program.

---

## After a skill's work: the question and the problem log

When a script of a skill reaches a result, pi asks "Did <skill> do what you needed?" (Yes, No, Skip, Stop asking),
once per skill in a session. Yes keeps a line in the skill's `worked.md`; No opens a problem with your words, which
the model completes with your next message; no answer in 5 minutes counts as Skip. Stop asking sets `feedback.ask`
to `false` in your file.

With no question, in pi's terminal and the MolAgent app, each run of a skill's script adds one line to the skill's `runs.md`: the time, the package version,
shipped or your own version, ok or failed (the exit code, or the end state of the job it submitted), and the script's
file name, never its arguments or paths. `skill-feedback history` counts the runs and the answers per skill and
version. `feedback.count_runs` set to `false` in your file stops the count.

Your problem log is `<agent folder>/molagent/feedback/<skill>/`, or the folder `$MOLAGENT_FEEDBACK_DIR` names. The
skill `skill-feedback` keeps it: open problems in `open/`, closed ones in `done/`. At the first session after an
update, molagent closes the problems the update fixed.

The log also holds misses of the rules, under the name `rules`. A miss is something the model did or proposed that you
had to correct. It is logged when you correct the model, or type an answer of your own to one of its questions. Its
type is `wrong` or `unclear` (a rule line led there), `missing` (no text covers it) or `ignored` (the line is right and
was not followed), with the line itself in the field `text`. The skill `rules-standard` fixes the rules from the log:
it proposes one change per entry, shows before and after, and writes only after your yes.

---

## Updating

```bash
pi update --extensions
```

The first session after an update says in one message what changed for you: the problems the update closed, config
keys renamed in your file (with a backup), what is new in `CHANGELOG.md`, links in the agent folder to paths the
package no longer has (moved to the backups), and your own versions whose shipped skill changed (with the switch
command for each).

---

## The login node and the jobs (RULE #0)

The rules of `AGENTS.md` tell the model to keep the login node for light work: check its load and free memory before
python on data or a compute program, no fan-out, and a job for anything long, multi-core or memory-heavy. Before the
first submission of a chat it runs the allocation and limits commands of `cluster.preflight` and asks you when they
show the account or the partition short or full; it never submits to a partition of `runner.slurm.avoid_partitions`.
The model decides these; nothing is blocked.

The one guard in code: the edit and write tools are blocked inside the installed package folder. A shipped skill
changed there by other means is copied to your own skills at the next chat start.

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
├── packs/         the skills: packs/<field>/<pack>/<skill>/
├── tools/         one file per outside program: its config keys, how to find, check and install it
├── catalog.json   the skill fields (folders of packs/) and the skill categories, each listing its folders; `package.json` names it in `piStudio.skillCategories`, a key only Pi Studio reads
├── AGENTS.md      the rules, put into every session by the extension
├── examples/      example molagent.json files
├── docs/          INSTALL, CONFIG, QUANTUM
└── test/          the package tests
```

---

## License

[MIT](LICENSE).
