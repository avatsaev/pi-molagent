# molagent — Installation and setup

## Prerequisites

molagent is a package of the pi coding agent, which needs Node.js and npm:

```bash
npm install -g @earendil-works/pi-coding-agent
```

## Install molagent

### One-liner

```bash
curl -fsSL https://molagent.avatsaev.com/install.sh | bash
```

What it does ([`site/install.sh`](https://github.com/avatsaev/pi-molagent/blob/main/site/install.sh)):

1. Checks that Node.js 18 or newer and npm are on PATH. It does not install Node.
2. Installs pi globally with npm, unless pi is on PATH already.
3. Installs these pi packages, each unless `pi list` shows it already:
   - `npm:pi-web-access`
   - `npm:@juicesharp/rpiv-ask-user-question`
   - `npm:pi-powerline-footer`
   - `git:github.com/avatsaev/pi-molagent`

It is safe to run again. It uses no sudo and changes no PATH.

`avatsaev/pi-molagent` is a public repository: the HTTPS clone needs no GitHub account. The script tries HTTPS
first, then SSH (a GitHub SSH key; check with `ssh -T git@github.com`).

| Variable | Default | Meaning |
|----------|---------|---------|
| `MOLAGENT_AUTH` | `auto` | `auto`: HTTPS, then SSH. `https` or `ssh`: only that one |
| `MOLAGENT_REF` | — | the git tag, branch or commit of pi-molagent to install |
| `MOLAGENT_LOCAL` | — | `1`: install into `./.pi/` (`pi install -l`) instead of your agent folder |

```bash
curl -fsSL https://molagent.avatsaev.com/install.sh | MOLAGENT_AUTH=ssh MOLAGENT_REF=<tag> bash
```

To read the script first: `curl -fsSL https://molagent.avatsaev.com/install.sh -o install.sh`, then `less install.sh`
and `bash install.sh`.

### By hand

```bash
pi install git:github.com/avatsaev/pi-molagent             # HTTPS
pi install git:git@github.com:avatsaev/pi-molagent         # SSH
pi install git:github.com/avatsaev/pi-molagent@<tag>       # one tag or commit
pi install -l git:github.com/avatsaev/pi-molagent          # this project only: .pi/settings.json
pi install /path/to/pi-molagent                            # a local copy
```

With `-l`, pi writes the package into the project's `.pi/settings.json`, so whoever starts pi in that folder gets it.

---

## Set up molagent

The agent folder is pi's own folder: `$PI_CODING_AGENT_DIR`, else `~/.pi/agent`. molagent keeps your settings in
`<agent folder>/molagent.json` and, for where and how jobs run, `<agent folder>/site.json` (your files), and its own
files in `<agent folder>/molagent/`.

### 1. Your skills: fields

The skills are grouped into fields, and each field into packs (one program or one kind of work each). The fields:
Core and molagent itself (always on), Molecular dynamics and Quantum chemistry and DFT (on by default), and
Coarse-grained simulations, Machine-learned interatomic potentials (MLIPs), Monte Carlo simulations, Kinetic Monte
Carlo, QM/MM and multiscale, and Cheminformatics and docking (off by default; no packs yet). In Pi Studio, switch them
in Settings → Skills. In plain Pi, use Pi's own skill filters: the package's entry in `packages` of `settings.json`
takes `"skills": ["!packs/quantum-chemistry/**"]`, for example. Pi Studio loads the skills of the fields that are on;
plain Pi loads every skill unless a filter leaves it out. Each chat starts with the fields that are on and their
packs; the model reads a pack's `README.md` for its rules and its skills. There is no command for this step.

### 2. Your machine: `/molagent:init`

Init measures, reads and finds first, asks only what it could not settle, and writes nothing before your yes. Press
Escape at any question to stop: nothing is written.

| Step | What init does |
|------|----------------|
| 1 of 4, this machine | `lib/probe.py` reads the scheduler, your accounts and partitions, their qos and time limits, and the login node's limits |
| 2 of 4, your job scripts | It asks where the job scripts that worked for you are: only the site folder; also a folder or a documentation link you type; or also a search of your home folder (at most 4 folders deep, the first 4 KB of each file, files up to 256 KB, hidden folders and the agent folder skipped; only files with `#SBATCH` or `#PBS` lines are read). It reads the account, partition, qos, time, module lines and how each program starts. It only reads. |
| 3 of 4, the programs | The state of each program the skills need, those of every field on or off (found, configured, unchecked, missing, broken), and the places found for it |
| the questions | Only what was not found or is a real choice (below); the program questions come after the check |
| the check of the programs | On a SLURM login node, after your yes: one job of 1 core and 5 minutes at most on a compute node checks each program where your jobs run, and init waits up to 3 minutes for it. On a machine where the jobs run here, the same checks run here, without a question. |
| 4 of 4, the changes | The values found, then what is added, changed and kept, each with its source; then "Write these changes to <file>?" |

After your yes, init copies each file as it was to `<agent folder>/molagent/backups/`, writes only the changed keys
(`runner` and `cluster` in `site.json`, the rest in `molagent.json`),
and records where each value came from in `<agent folder>/molagent/init.json`. On SLURM it then tries the settings it
wrote with `sbatch --test-only`: the job headers only, so no job is made, and a refusal names the key to change.
Last comes a summary, and the session reloads to use the new settings.

#### The questions

A value your file already has, and that is still valid, is kept without a question. A value init can choose by its
rules (the only one found, the one most of your job scripts use, or the scheduler's default) is written without a
question and shown in the summary. A question comes only when nothing decides between several candidates, or when
your file's value is no longer valid (the reason is in the question). The qos is written when your job scripts name
one; otherwise none is written, and a job that names no qos gets the scheduler's default.

| Question | Asked when | Writes |
|----------|------------|--------|
| the account (it pays for the jobs) | several accounts and none chosen by your file, your job scripts or your default account | `runner.slurm.account` |
| the partitions never to use | the site has two or more partitions; pick one at a time, then Done ("None that I know of" is first) | `runner.slurm.avoid_partitions` |
| the partition (the queue a job waits in) | several usable partitions and none chosen by your file, your job scripts or the scheduler's default | `runner.slurm.default_partition` |
| the qos (quality of service: a job's priority and limits) | the partition requires one and your job scripts name none, or your file's is no longer allowed | `runner.slurm.qos` |
| the hours a job asks for | neither your job scripts nor the partition give a time | `runner.slurm.request_walltime_h` |
| the cores of runs on this machine | no scheduler, and your file's value is not a whole number of 1 or more | `runner.local.ntasks` |
| the check job on a compute node | a SLURM login node, once the settings passed `sbatch --test-only`; "No" is first | nothing |
| set the missing programs now or later | two or more programs the skills need were not found; "Later" is first | nothing |
| each program | it was not found (when two or more were not found, only after "Now"), or it was found in two or more places | its keys in `tools/<id>.md` |

The account, partition, qos, hours and cores questions start with the option "I don't know: decide for me". Its text
says what it does: keep the value your file has, write the value found (the one most of your job scripts use, or the
scheduler's default), leave the key unset (`/molagent:doctor` then names it), or, when your file's value is no longer
valid and nothing was found, write nothing and leave your file's value as it is. It never makes a value up. The other
options are the values found (account, partition, qos), "Type another", and "Leave unset" or "Leave as it is". A
typed time must be a number of hours above 0.

A program question offers the places found, a path or module name to type, "Not installed here" (remembered in
`init.json`), or "Leave unset". With "Later", the programs not found are not asked; the summary and
`/molagent:doctor` name each with its config key and guide. A program that only some modes of a skill start is
asked only after "Now".

#### The summary

The last message says which file was saved and where its backup is, the values "found and used unless you change
them", the skills ready and those waiting with the program each waits for, and the open items. It ends with where
your settings and your site folder are.

Open items are what init cannot settle itself: the site documents and links (rules, limits), job-script lines it
could not read, and a program you left unset although two or more places were found. After the summary they go to
the model, which asks you about each one; a value you confirm is written through `molagent_config_write`
([`CONFIG.md`](#config)), a rule through the skill `rules-standard`.

#### The site folder

`<agent folder>/molagent/site/` is read at every init. Put there the job scripts that worked for you on this machine
(any file name) and your site's documents about jobs (rules, limits, example job headers). Init reads the scheduler
lines, the module lines and the line that starts each program; nothing there is changed or sent anywhere.

#### Your file or a project's

```
/molagent:init              your files, <agent folder>/molagent.json and site.json (or $MOLAGENT_CONFIG and its own site file); --global is the same
/molagent:init --project    this folder's .pi/molagent.json and .pi/site.json
```

Use your file for everyday settings: it applies in every folder. `--project` writes only the answers that differ
from your file, and what was measured for one of them (such as the longest time of the partition you chose); it never writes
the facts of the machine. Init still asks the account and the partition there when several are found.

### 3. Check: `/molagent:doctor`

The report starts with what to do: each key still unset that a skill needs, with how to find its value, and
each program a loaded skill waits for, with its config key and guide (`tools/<id>.md`). It also shows your own versions that pi does not load, the skills waiting and for what, the optional programs not found, your
own packs, every value with the file it comes from, the programs with their state, path or module
and version, and each skill's readiness.

### 4. Try a skill: `/molagent:test forcefield-opls`

It runs the job script of `forcefield-opls` on ethanol in dry-run mode: it reads every `ligpargen.*` key, renders
the job's scheduler lines and the container command, and stops before anything is submitted. For another skill,
`/molagent:test <skill>` checks that it is ready and that its `SKILL.md` and `scripts/` are there.

### A machine without a scheduler

On a desktop, init finds no scheduler and writes `cluster.scheduler` `"none"`, `runner.mode` `"local"` and the cores
runs may use (`runner.local.ntasks`).
`examples/molagent.local-desktop.json` and `examples/site.local-desktop.json` are a starting point for such files.

---

## Updating molagent

```bash
pi update --extensions
```

The first session after an update says in one message: config keys renamed in your file (with a backup), `runner`
and `cluster` moved from your `molagent.json` to the `site.json` beside it (with a backup), pi's skill filters of the
package that named a moved skill folder (rewritten in `settings.json`, with a backup), what is new in `CHANGELOG.md`,
your own versions pi does not load, links in the agent folder (`AGENTS.md`, `skills/*`, `agents/*`) to package paths
that no longer exist (moved to the backups), and your own versions whose shipped skill changed. For each changed skill, the message names the switch:

```bash
node $MOLAGENT_PKG_ROOT/lib/user_skills.mjs use <name> ours   # the shipped skill; yours goes to molagent/your-versions/<name>
node $MOLAGENT_PKG_ROOT/lib/user_skills.mjs use <name> mine   # yours, named no more until the shipped one changes again
```

Your own version stays in use until you switch; either switch can be undone with the other, and `/reload` applies it.
An own version that equals the shipped one, or that you never edited, goes to the backups (5 kept of each). Each
update resets the package folder: the edit and write tools, and shell commands that write there, are blocked, and a
skill edited there by hand is saved as your own version at the next session start, when that comes before the next
update.

---

## External programs

molagent ships no scientific program and installs none. `/molagent:init` finds them and `/molagent:doctor` names
what is missing. Each program has a guide, `tools/<id>.md`, with how to find it, how to check it and how to install
it; each install step needs your own yes.

| Program | Guide | Config keys |
|---------|-------|-------------|
| LigParGen | `tools/ligpargen.md` | `ligpargen.container`, `ligpargen.src_dir`, `ligpargen.conda_python` |
| BOSS | `tools/boss.md` | `ligpargen.boss_dir` |
| Apptainer | `tools/apptainer.md` | `binaries.apptainer` |
| VMD | `tools/vmd.md` | `binaries.vmd` |
| LAMMPS | `tools/lammps.md` | `binaries.lammps`, `binaries.lammps_module`, `binaries.lammps_fallback` |
| Gaussian 16 | `tools/gaussian.md` | `binaries.gaussian`, `binaries.gaussian_module`, `binaries.gaussian_root` |
| RDKit, Open Babel | `tools/rdkit.md`, `tools/openbabel.md` | `ligpargen.conda_env`, `ligpargen.conda_profile` |
| conda | `tools/conda.md` | `ligpargen.conda_profile` |
| Python, NumPy, pandas, Matplotlib, MDAnalysis | `tools/python.md`, `tools/numpy.md`, `tools/pandas.md`, `tools/matplotlib.md`, `tools/mdanalysis.md` | `binaries.python` |
| git | `tools/git.md` | none |

`forcefield-opls` runs LigParGen in a batch job, inside the Apptainer container of `ligpargen.container`, with BOSS
from `ligpargen.boss_dir`: `ligpargen.container`, `ligpargen.boss_dir`, `ligpargen.src_dir` and
`ligpargen.conda_python` must all be set.

Jobs go through SLURM when `runner.mode` is `"slurm"`, the default; molagent submits them with
`runner.slurm.submitter` (default `sbatch`). On a machine without a scheduler, set `runner.mode` to `"local"` (init
does it).
