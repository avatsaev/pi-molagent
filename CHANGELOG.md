# Changelog

## [Unreleased]

### Fixed

- **solvent-pack no longer writes boxes with wrong bonds.** A LAMMPS data file lists its atoms in any order; the packer
  took the line for the atom number, so bonds joined the wrong atoms, and the job still ended with PASS. Atoms are now
  read by their number, and every written file is read again and compared with its molecules: a file that fails is
  renamed `.QUARANTINE`.
- solvent-pack never leaves out a molecule that finds no place: it starts again, up to 5 times, then stops without a file.
- `--conformers` works in a batch job: the job gets a copy of the settings, which name LAMMPS.

### Changed

- solvent-pack packs blends in one command: several `--input` files with `--count`, or `--ratio` by weight, volume or
  number and `--atoms`.
- Packing takes seconds instead of many minutes for long chains, and its job asks for 1 core and 1 hour, 8 cores with
  `--conformers`.
- Conformers of long chains (`--conformer-mode chain`): the chain no longer collapses onto itself.

## [5.0.1] - 2026-12-24

### Fixed

- **A chat keeps the model and effort you chose in it**, also when it is opened again, and a change of model no longer
  puts the effort back to the default. A new chat starts with the last model and effort you chose in any chat, no
  longer with `defaultModel` of `settings.json`. `"model": {"remember": false}` in your `molagent.json` leaves both to pi.

## [5.0.0] - 2026-12-21

### Changed

- **The rules come in layers.** Each chat starts with `AGENTS.md`, the fields that are on with their packs (one line
  each) and your skills that are in no pack, one short line each. The model goes down from there: the pack's
  `README.md`, which holds the pack's rules (molagent adds the pack's skills that are on as it is read, and your own
  `README.md` of that pack after it), then the skill's `SKILL.md`. The skill map, and pi's list of every skill, are no
  longer at the start of a chat.
- **When the list does not settle the pack, the model searches first.** `AGENTS.md` has it run `molagent_skills`
  with the work in a few words (each skill found names its field and pack) before it asks you.
- **A question of general knowledge is answered without reads.** One that names no program, file or skill, and asks
  nothing of your work (what NVT and NPT are), needs no pack `README.md` and no `SKILL.md`.
- **Your own rules win over molagent's where they differ**, except on safety (installing software, the login node,
  deleting or overwriting files), where the stricter rule holds.
- **Each skill's description opens with a sentence the lists show whole**, at most 110 characters, that sets the
  skill apart from the others of its pack; the skill standard asks it of every skill.
- **Fields and packs are regrouped.** Core (building, analysis, figures, jobs), molagent itself (skills, rules,
  structure), Molecular dynamics (lammps, force-fields) and Quantum chemistry and DFT (gaussian). `catalog.json` is
  version 3: it lists the fields, each with its folder and whether it is always on or on by default; the categories
  are gone. Skill folders moved (`lib/path_moves.json` names each move). pi's skill filters of the package in your
  `settings.json` that name a moved folder are rewritten at the first session, with a backup; a filter over a pack
  that was split is named, for you to set again.
- **Where and how jobs run is in `site.json`.** `runner` and `cluster` live in `site.json` beside your
  `molagent.json`, and in a project's `.pi/site.json`. `/molagent:init` and `molagent_config_write` write each key in
  its own file. The first session moves `runner` and `cluster` out of your `molagent.json` into the `site.json`
  beside it, with a backup. A file `$MOLAGENT_CONFIG` names has its own site file: `puma.json` has `puma.site.json`.
- **`pack-standard` takes the place of `tool-pack`.** Your own pack gets a `README.md` (what it covers, whether its
  program is set up, a task no skill does) in place of an entry skill. It also adds a pack with no program and a
  skill to a pack, and checks the structure of fields and packs.
- **`rules-standard` writes and checks your own `README.md` of a shipped pack**: your rules for that pack, read right
  after the package's.
- **The guard also stops shell commands** that write inside the package folder: redirections, the common file
  commands, `sed -i`, a git command that changes the folder.
- **The login node.** SITE gives the minutes one command may run there (`cluster.login_node_minutes`); the commands of
  `cluster.preflight` are named in SITE, and the model runs them when your own rules ask for that check.

### Fixed

- **A Gaussian job asks for more memory than `%mem`.** Nine gaussian-* skills asked for the memory of the job and wrote
  that number as `%mem`; they now ask for `%mem` by name. `dft-charges-v2` submits its job with `%mem` + 15 %, as
  `dihedral-fit-pipeline` does; it asked for `%mem` exactly.
- **A LAMMPS dump with unwrapped positions and image flags** (`xu yu zu` or `xsu ysu zsu` beside `ix iy iz`) is read
  right. The box was added a second time, without a warning: `wrap-unwrap` wrote atoms whole boxes away, and
  `traj-msd` took these positions, so a mean-squared displacement and D from such a dump should be computed again.

### Removed

- **The entry skills `lammps` and `gaussian`**: their packs' `README.md` files hold what they held.
- **`tool-pack`**, now `pack-standard`.
- **The skill map** and its key `skill_map`, and the unused keys `cluster.login_node_compute_policy`,
  `cluster.login_node_python_stdlib_only`, `cluster.preflight.tight_headroom_fraction` and
  `skills.dihedral_fit_pipeline.default_partition`: ignored without a warning; you can delete them.

## [4.1.0] - 2026-12-20

### Changed

- **skill-feedback is a small log.** Whenever the work did not go as a skill's SKILL.md says (a script failed or gave a
  wrong result, the SKILL.md was wrong or unclear, the plan had to change or a step had to be worked around, or you
  corrected the model), the model writes one log file at once and goes on; it reads nothing to write it. The log is
  `<agent folder>/molagent/skill-logs/<skill>/`: `summary.md`, one line per event (worked, did not work, problem,
  fix), and one file per problem or fix in a folder per day, each with the same parts: what happened, where, what was
  done, what should change. A problem tied to no skill goes under `rules`. A log holds only the skill's work, never
  the chat, and is never changed afterwards: a fix is logged as a file of its own that names the logs it fixes.
- **The question after a skill's work** keeps Yes and No as lines of the skill's `summary.md`, with your comment;
  after No the model logs the problem with your next message.

### Removed

- **The old problem log's machinery**: open and closed problems, duplicate search, ideas, the closing of problems
  after an update, export and import, the log check, the log's move and its locks, `$MOLAGENT_FEEDBACK_DIR`,
  `FIXES.md`, the run count of skills (`runs.md`) and the warning on a skill that worked before an update and fails
  after it. Your old log stays where it was, in `<agent folder>/molagent/feedback`, untouched; nothing reads it any
  more. The keys `feedback.count_runs` and `sharing` are ignored without a warning; you can delete them.

## [4.0.0] - 2026-12-15

### Removed

- **`/molagent:onboarding` and the work profile.** The command, its questions, the session-start reminder to run
  it, the "Work profile" part of the doctor and the `profile` key are gone. Which skills are loaded is chosen by
  skill category, no longer by a profile: in Pi Studio's Settings → Skills, or with Pi's own skill filters in plain
  Pi. A `profile` in your `molagent.json`, and the keys `sharing.profile`, `sharing.skills` and `sharing.records`,
  are ignored without a warning; you can delete them. `sharing.feedback` stays.

### Changed

- **Skill categories: `catalog.json` is version 2.** It lists 11 fields and 9 categories (Core, always on; Molecular
  dynamics and Quantum chemistry and DFT, on by default; Coarse-grained simulations, Machine-learned interatomic
  potentials (MLIPs), Monte Carlo simulations, Kinetic Monte Carlo, QM/MM and multiscale, and Cheminformatics and
  docking, off by default and without skills yet), and the line `/molagent:init` is named by. Each category lists
  its `folders` (such as `packs/molecular-dynamics`), which is all Pi Studio reads of it. The work `choices` are
  gone. `package.json` names the file in a `piStudio.skillCategories` key, which only Pi Studio reads; no skill
  folder moved.
- **`/molagent:init` and the doctor check the programs of every skill**, also of a category that is switched off,
  so a category switched on later finds its programs ready. `/molagent:init` asks for the programs of the
  Quantum chemistry skills although a saved profile left them out.
- **The session block names only the skills Pi loaded.** The ready and not-ready skills, and the skills the block
  points to, are those Pi has on, with the skill map on or off: a skill switched off (its category, or a filter such
  as `!packs/quantum-chemistry/**`) is never named.
- **The force-field pipelines run without the Gaussian skills' texts.** `dihedral-fit-pipeline` and
  `dft-charges-v2` state what the model needs to report (what the scan setup prints, where the logs are) instead of
  sending it to `gaussian-scan`, `gaussian-scan-analysis` or `gaussian-input-builder`, so they run with Quantum
  chemistry and DFT switched off. Their scripts still call the Gaussian skills' scripts.
- **`status.json` is contract 2.** It has no `profile`, no per-skill `loaded` and no `needed_by[].loaded`; a version-1
  file is not carried over as the `previous` one.

## [3.3.0] - 2026-12-10

### Changed

- **The Python of the skills follows the Pi-Studio daemon.** `binaries.python` still wins when you set it; else
  `$PI_STUDIO_PYTHON`, the Python the daemon manages, when that file is executable; else `python3` on `PATH`. The
  built-in default `binaries.python = "python3"` is gone, so an unset key means "not chosen". The doctor names
  Settings → Extensions first for a missing Python when the variable is set.
- **`plot-standards` shows each figure it builds.** Each build or restyle ends with the `show_figure` tool for the
  figures you asked about (`path`, `script`, `data`, `title`, `caption`); where the tool does not exist (plain Pi) the
  step is skipped.
- **Every session names the Python for plots and sends figures through `plot-standards`.** The block each chat
  starts with has a PLOTS part: a plot the model makes goes through `plot-standards` unless you ask otherwise, and
  the Python it uses is the one the doctor found, with where it came from. A model no longer probes interpreters or
  offers a conda install when Pi-Studio's Python is there.
- **The plots of `gaussian-scan-analysis`, `gaussian-tddft-analysis`, `gaussian-ir-raman` and
  `dihedral-fit-pipeline` run on that Python and are shown in the chat** with `show_figure` where Pi-Studio provides
  it; elsewhere the answer names each PNG's path.

## [3.2.2] - 2026-12-10

### Fixed

- The texts on the work profile say what it does: every skill is loaded in every session; the profile chooses which
  skills the skill map at the start of each chat names, and the model finds the others when a request needs one.
  README, the docs, the site, onboarding's summary and warnings, and the doctor ("Fields in the skill map",
  "Outside your profile").

## [3.2.1] - 2026-12-10

### Fixed

- The text file of a chat is readable by its user only, also with `--out`, and `from_chat.md` deletes it once the
  user has confirmed the brief.
- The misses of the rules: a line number after a file's path (`AGENTS.md:12`, also before the line as `grep -n`
  gives it), and a link to its folder, name the same file.
- A skill folder whose frontmatter name is another folder's gets the line of a clash only when pi loads both under
  that name; a folder pi does not load gets no such line.
- The doctor's line for a pack.json that does not parse also says that the skill folders it names count as in no
  pack.

## [3.2.0] - 2026-12-09

### Changed

- **A skill from a chat follows Anthropic's skill-creator.** The model takes the work from the chat it holds and the
  files the chat used: the tools, the steps that worked with their exact commands, every correction of the user, the
  inputs and outputs; the brief comes first, and the user fills the gaps. `chat_facts.py` writes a chat as a text
  file (`--out`, one line per fact, nothing cut) for a chat that pi summarized or an earlier one; the model searches
  it with grep. `--max-chars` and the `CUT` lines are gone.

### Fixed

- **The misses of the rules:** the same line in the rule files of two projects is two entries; an entry that comes
  back keeps all its earlier fixes. `--text` names the path of the line's file.
- **A skill folder whose frontmatter name is another skill's name** gets a line that names that skill and says pi
  keeps the first of two skills of one name.
- **The doctor names a pack.json that does not parse once**, under "Your own packs".

## [3.1.1] - 2026-12-09

### Fixed

- **A miss of the rules that comes back after its fix is found again.** `summary rules` lists the entries closed as
  `fixed` with their fix; `add rules` on the same line answers `STATE=DUPLICATE`; `seen` opens the entry again with
  `STATE=CAME_BACK` and keeps the earlier fix. The text match ignores case and a note in brackets after the line.
- **The chat start names a pack.json that does not parse**, and a pack.json that names `rules`, which no skill takes.
- **A skill folder whose frontmatter name differs from the folder** gets a line that says pi loads it under that name,
  that it has no `$MOLAGENT_SKILLS` path and no log, and to make the two names the same.
- **status.json keeps contract 1:** a skill in no pack has field and pack `""`.
- The chat-start lines about skills read `molagent: skills:`; the doctor's section is "Skill problems".

## [3.1.0] - 2026-12-09

### Added

- **A skill from a chat.** `skill-standard` starts from the chat when you say so, writes a brief and waits for your
  yes (`references/from_chat.md`); `scripts/chat_facts.py` reads the chat's session file for it.
- **A skill of yours in no pack has its `$MOLAGENT_SKILLS` path and its log.** Other skills call it the usual way.
- **The log takes misses about rules.** The name `rules`, the type `ignored` and the option `--text` (the line that
  led there).
- **A note after an answer you typed to a question.** The model logs it when it shows that its proposal did not fit.
- **`rules-standard` fixes the rules from the log.** One proposed change per entry, written after your yes.

### Changed

- **The Reuse rules of the skill standard and the `AGENTS.md` line "One skill, one job".** A job of its own is its own
  small skill.
- **The `AGENTS.md` line on logging** covers your correction and your typed answer.
- **Rule ideas are logged under `rules`.**

## [3.0.0] - 2026-12-09

### Removed

- **The login-node guard (G5).** Rule lines of `AGENTS.md` tell the model to check the node's load and free memory
  first, never to fan out, and to submit heavy work as a job; nothing is blocked or budgeted.
- **The allocation check before a submission (G3, G3b).** A rule line has the model run the commands of
  `cluster.preflight` before the first submission of a chat and ask you when the account or the partition is short
  or full.
- **The block of a submission to a partition of `runner.slurm.avoid_partitions` (G3c).** A rule line forbids it, and
  the chat's SITE line marks those partitions never.
- **The block of a script of a skill that is not ready (G2).** The chat's NOT ready lines tell the model not to run
  such a skill; the scripts of lammps-run, forcefield-opls and dihedral-fit-pipeline stop before a submission and
  name each missing program's config key.
- **The block of a polymer build without HEAD or TAIL (G4).** RULE #3 has the model ask you for the two atom ids.
- **The settings that only fed the guards.** `cluster.login_node_*`, `cluster.preflight.tight_headroom_fraction` and
  `runner.slurm.fallback_partitions` are accepted and not used; the `GUARD:` line of the config tool's dialog is gone.

### Changed

- **The package-folder guard (G6) covers the edit and write tools.** It is the one guard in code; a shipped skill
  changed in the package folder by other means is copied to your own skills at the next chat start.
- **No script waits at the keyboard.** build_polymer.py requires `--head`, `--tail`, `--n-monomers` and
  `--output-prefix`; a gate of dihedral-fit-pipeline prints its GATE block and ends the stage.
- **plot-standards** picks its route from `runner.mode` and the node's load and free memory.

## [2.1.0] - 2026-12-08

### Added

- **A skill map in place of the list of every skill.** Each chat starts with a map of the skills in at most
  `skill_map.budget` characters (8,000 by default): the loaded skills by program, a name and one line each; with
  more skills the lines shorten, then names only, then a count per program. With the shipped skills a chat starts
  at about half its size. `skill_map.on: false` gives pi's own list back.
- **The tool `molagent_skills`.** pi finds a skill by a query, a program or a field among every skill that is on,
  also one the map does not name.

### Changed

- **pi's settings list every shipped skill.** `package.json` declares `packs/`, so `pi config` and the app's
  settings show each skill and switch it off or on.
- **A skill that is not loaded can still be found.** The map gives the skills of a kind of work your profile leaves
  out as a count per program; `molagent_skills` finds one when a request needs it, and `/skill:<name>` opens it.
- **pi knows both versions of a skill you made your own.** The map names `<name>` once, with your version's line and
  path; `/skill:<name>` opens the shipped text. An own version that keeps the shipped name gets pi's name-collision
  notice at the start, and pi uses yours.

## [2.0.7] - 2026-12-07

### Changed

- **The rules and your site's settings are sent once per chat.** They are a section of the system prompt, which pi
  sends again only when its text changes; before, every message of yours added a new copy (about 2,000 tokens each).
  A chat started before this release keeps the copies it has.

## [2.0.6] - 2026-12-07

### Changed

- **Your version of a shipped skill is `<name>-local`.** Make it mine makes `<agent folder>/skills/<name>-local/`,
  which pi uses in place of `<name>`; `node $MOLAGENT_PKG_ROOT/lib/user_skills.mjs use <name> package` and
  `use <name> local` switch (`ours` and `mine` still work). Its log starts empty; the problems it fixes are closed in
  `<name>`'s log, pointing to its own `FIXES.md`. Own versions named `<name>` keep working.

### Fixed

- **Fixes of your own packs and local versions close their problems.** skill-feedback reads their `FIXES.md` and
  `tests/*.mjs`; `fixed --own <folder>` writes a row there.

## [2.0.5] - 2026-12-07

### Changed

- **A package update needs no command.** Your own version of a skill stays in use when the package's changes; the
  first session names the switch: `node $MOLAGENT_PKG_ROOT/lib/user_skills.mjs use <name> ours` (the package's;
  yours goes to `<agent folder>/molagent/your-versions/<name>`) or `use <name> mine` (yours, named no more). An own
  version equal to the package's or never edited, and links to package paths that no longer exist, go to the backups
  by themselves, and the problem log moves once by itself. The backups keep the 5 newest of each item.

### Added

- **Guard G6: no edits inside the package folder.** Each update resets that folder, so the agent's edit and write
  tools and the shell commands that write there are blocked, with the way to make the skill your own. A skill edited
  there by hand is saved as your own version at the next session start, when that comes before the next update.

### Removed

- **`/molagent:update`**, with its merge.

## [2.0.4] - 2026-12-07

### Fixed

- **The guard line of the rules names every guard.** It listed three; it now also names forcefield-opls's partial
  polymer request, the account, the avoided partition and the login node.

## [2.0.3] - 2026-12-07

### Fixed

- **The guards judge only the commands that run.** Reading, listing or grepping a skill's scripts, `grep sbatch`,
  `man sbatch`, `sbatch --account=X`, `build_polymer.py --help`, a note or heredoc that names a script, and a grep
  for "python" are no longer blocked. A script run through a variable, `cd`, `bash -c`, `conda run`, `sbatch --wrap`
  or a job script being submitted is now checked, and so is python sent to the background by `| tee log &`.

## [2.0.2] - 2026-12-07

### Fixed

- **forcefield-opls: a mol2 with a bond of order `un`.** `plan` names each such bond and sends the file through
  `opls.sh prep`, which perceives every bond order from the geometry; `plan` then needs `--confirm-perceived`, as for
  a pdb or xyz.

### Removed

- **The placeholder guard (G1).** It refused normal commands with `<` and `>`, such as `lmp < in.lammps > out.log`.

## [2.0.1] - 2026-12-06

### Fixed

- **`/reload` in the MolAgent app and pi-studio.** pi has its own `/reload` only in the terminal; in the app the
  word went to the model. molagent now adds `/reload` there: it loads the skills, the rules and the extensions
  again from disk and keeps the conversation; during a run it says to wait. In the terminal pi's own `/reload` stays.
  When another extension already has a `/reload`, molagent leaves it that one.

## [2.0.0] - 2026-12-05

### Added

- **A patch for LigParGen's "ERROR in atom order!!!".** `tools/patches/ligpargen-atom-order.patch` keeps the
  bonds when LigParGen v2.1 reorders a molecule's atoms, which it lost on long bonds (C-Cl, C-S) and near-planar
  geometries. `tools/ligpargen.md` says how to apply it to your LigParGen copy.
- **New rules in `AGENTS.md`.** A heavy command started on the login node by mistake is stopped and reported;
  a job is submitted as a script file, never with `sbatch --wrap`; results go to the filesystem the user names, and
  nothing on it is taken as backed up. Folders: one layout for siblings, one `README.md` in each project, task and
  item folder holding only the present state and pointing to the subfolders' `README.md`, no loose logs or test
  files. A program found on disk while its key is unset is offered to you and saved with `molagent_config_write`
  after your yes, then the work carries on.
- **`/molagent:onboarding`: your kind of work.** It asks what kinds of work you do and writes `profile` into your
  `molagent.json`. Only the skills of your work load, plus the fields Core and "Building and analysing structures",
  which always load; with no profile, or "Everything", every skill loads. The fields and choices are in
  `catalog.json`.
- **A new `/molagent:init`.** It measures this machine (`lib/probe.py`), reads the job scripts that worked for you
  (the site folder `<agent folder>/molagent/site/`, a folder you name, or your home folder after your yes), finds
  the programs the loaded skills need, and asks only what it could not settle: the account, the partitions never to
  use, the partition, the qos, the hours a job asks for, the cores of runs on this machine, and the programs not
  found, behind one "now or later" question. Each of the account, partition, qos, hours and cores questions starts
  with "I don't know: decide for me", which keeps your value, writes the value found, or leaves the key unset; it
  never makes a value up. On a SLURM login node it can check the programs in one short job on a compute node,
  after your yes. It shows the values found and every change with its source, writes only after your yes, with a
  dated backup in `<agent folder>/molagent/backups/` and the source of each value in
  `<agent folder>/molagent/init.json`, then tries the settings with `sbatch --test-only` (no job is made). What it
  cannot settle (site documents, unread job-script lines, a program found in several places) goes to the model,
  which asks you. `--project` writes only the answers that differ from your file into this folder's
  `.pi/molagent.json`.
- **The tool `molagent_config_write`.** The model writes a value you confirmed only through it: molagent's own
  confirm dialog shows the file, the key and its meaning, the value in effect now and the new one, a `GUARD:` line
  when the change turns a guard off or makes it weaker or stricter, and a `RUN:` line when molagent will run the
  value or load it as a module. Only your file, only a key of the schema, with a dated backup.
- **`runner.slurm.avoid_partitions`.** Partitions molagent never sends a job to; guard G3c blocks a submission that
  names one, by its option, its scheduler variable, or the `#SBATCH` lines of the script it submits.
- **`/molagent:update` and the first session after an update.** The first session after a package update closes the
  problems in your log the update fixed, moves renamed config keys in your file (with a backup), shows what is new
  in this file, and names links in the agent folder to package paths that no longer exist. `/molagent:update` then
  asks what needs an answer: your own versions of changed skills (keep, take the new one, merge), own versions that
  now equal the shipped one, those links, your own packs that the package now covers, and the one move of the
  problem log.
- **Your own versions of shipped skills ("make it mine").** `skill-standard` can deliver a change as your own version
  in `<agent folder>/skills/<name>/`, with `.molagent-base.json` naming the package commit it was made from; pi
  loads it in place of the shipped skill. An own version pi cannot load is named at each session start, and the
  shipped one is used.
- **Your own packs: the core skill `tool-pack`.** For a program molagent does not cover, it finds the program,
  checks that it starts where your jobs run, and writes a pack in `<agent folder>/molagent/packs/<field>/<pack>/`
  with an entry skill in `<agent folder>/skills/<id>/` and the config key `binaries.<id>`, after your yes at each
  step. Later it makes a task you repeat a skill of that pack. `/molagent:doctor` lists your packs.
- **The question after a skill's work.** When a script of a skill reaches a result, pi asks "Did <skill> do what you
  needed?" (Yes, No, Skip, Stop asking), once per skill in a session. Yes keeps a line in the skill's `worked.md`; No
  opens a problem that the model completes with your next message; "Stop asking" sets the new key `feedback.ask` to
  `false`. A skill that worked on an older version and fails on this one is named at the session start.
- **Switch off a rule of the package for yourself: `rules.off`.** Each entry, the opening words of one rule line of
  the package's `AGENTS.md`, leaves that line out of your sessions; your own `molagent.json` only. An entry that
  matches no rule or several leaves every rule in and is named at the session start and in `/molagent:doctor`, which
  lists the rules switched off. The code guards (G1 to G5) keep their own keys. `rules-standard` writes the key
  through `molagent_config_write`, after your yes.
- **The run count of skills.** Each run of a skill's script adds one line to the skill's `runs.md` in your problem
  log, with no question: the time, the package version, shipped or own, ok or failed (the exit code, or the end
  state of the job it submitted) and the script's file name. `skill-feedback history` shows the runs next to the Yes
  and No answers, and a skill whose runs were ok on an older version and failed at least twice on this one, with no ok
  run, is named at the session start. The new key `feedback.count_runs` (default `true`) turns it off.
- **The core skill `rules-standard`** and `lib/rules_check.py`: add, change or check the rules of your own and your
  projects' `AGENTS.md` files, in one form, after your yes.
- **Entry skills `lammps` and `gaussian`.** Each says which skill of its pack does what, whether the program is set
  up, and what no skill covers.
- **Program guides `tools/<id>.md`**, one for each of 14 outside programs: their config keys, how to find, check and
  install them. Each skill names the programs it needs in its frontmatter (`metadata: requires`, and `optional` for
  those only some modes start). Each program has a state (found, configured, unchecked, missing, broken), written
  with each skill's state to `<agent folder>/molagent/status.json` at every session start; only missing and broken
  block a skill.
- **Charge gate** `lib/check_charges.py` (stdlib), run by every skill that writes or runs a charged LAMMPS or mol2
  file: forcefield-opls, merge-data, extract-molecules, solvent-pack (the input and every packed box), lammps-run
  (before any MD) and dft-charges-v2. Every molecule must add up to a whole number within 0.001 e, the whole system
  within 0.01 e of a whole number and to the expected net charge (0 unless the user confirmed an ion:
  `--net-charge`), and H must be positive, O and F negative (exceptions: H on B, Si or metals, O on F). A failure
  quarantines the output; an unexpected net charge is a NEED question, and so are negative H charges in a file the
  user gave (`--min-h-charge` then accepts H down to the value the user confirmed). Replaces the old
  `|SUM_Q| <= 0.5` checks.
- `lib/spread_charge.py`: spreads a molecule's charge leftover evenly over its atoms, only after the user said yes.
  forcefield-opls: a leftover of at most 0.5 e, the only failed check, ends the run `STATE=NEEDS_DECISION` with the
  question; `opls.sh neutralize <outdir>` applies it, checks again and finishes the run. lammps-run: `--uncharged`
  for models without charges, after the user confirmed.
- **Quantum (Gaussian) skillset — 14 `gaussian-*` skills** in `packs/quantum-chemistry/gaussian/`. They cover the
  DFT / TDDFT lifecycle as file builders and parsers and do **not** start Gaussian themselves; each input runs as a
  batch job.
  - Step 1: `gaussian-structure-check`
  - Step 2 (input builders): `gaussian-input-builder`, `gaussian-sp`, `gaussian-freq`, `gaussian-fix-imag`,
    `gaussian-tddft`, `gaussian-deltae`, `gaussian-scan`, `gaussian-adiabatic-ip-ea`
  - Step 4 (output analyzers): `gaussian-parse-output`, `gaussian-ir-raman`, `gaussian-tddft-analysis`,
    `gaussian-deltae-analysis`, `gaussian-scan-analysis`
- `docs/QUANTUM.md` — catalogue, pipeline diagram and usage examples of the Gaussian skills.
- Reference databases bundled with their skills: `gaussian-input-builder/data/{functionals,basis_sets,solvents}.txt`
  and `gaussian-ir-raman/data/vibrational_scaling.txt`, overridable with `GAUSSIAN_FUNCTIONAL_DB`,
  `GAUSSIAN_BASIS_DB`, `GAUSSIAN_SOLVENT_DB`, `GAUSSIAN_SCALING_DB` and command-line options.
- **`structure-convert`**, a new skill: converts a structure file to another format (mol2, sdf, pdb, mmCIF, CIF,
  xyz, extxyz, gro, LAMMPS data and dump, POSCAR, Gaussian and ORCA files; every other format through OpenBabel),
  keeps every atom in its order with its id, writes charges exactly and reads each result back as a check.
  `--template` puts new positions into an existing file; `--minimize` removes atom overlaps with UFF. Every skill
  that reads or writes structure files now does it through its readers and writers.
- **`dft-charges-v2`**: Hirshfeld-CM5 charges from a Gaussian optimisation, written into the molecule's mol2 and into
  forcefield-opls's `final.lmp` and `final.mol2`; for a polymer repeat unit, interior, head and tail charge sets that
  charge a chain of any length.
- **The core skills `skill-feedback` and `skill-standard`.** `skill-feedback` keeps your own log of problems with
  skills: one file per problem, open ones in `open/`, closed ones with their reason and proof in `done/`, ideas in
  `ideas.md`; it closes by itself each problem a package update fixes and exports the log with your name redacted.
  `skill-standard` creates or changes a skill to the package's standard, keeping the old version's results unless a
  logged fix changes them.

### Changed

- **RULE #0 is a budget, not a question.** G5 (`extension/loginguard.ts`) no longer opens a confirm dialog that could
  wait for days. On every bash and bg_start command on a login node it blocks parallel fan-out (python or compute
  sent to the background, `xargs -P`, `parallel`), blocks python/compute when the user's memory is short or busy
  python processes are already running, and runs everything else inside a CPU-time budget (`ulimit -t`), `nice 10`
  and `oom_score_adj 1000`. A block or a budget kill tells the agent to submit the work as a batch job itself. New
  keys `cluster.login_node_cpu_seconds` (60), `login_node_reserve_mb` (300), `login_node_max_busy_python` (2);
  policy `"auto"` (default) or `"off"`, `"warn"`/`"strict"` read as `"auto"`. Off inside a batch job of any
  scheduler, and where `cluster.scheduler` is `"none"`.
- **The skills moved into packs**, `packs/<field>/<pack>/<skill>/`. In a session, a script reaches another skill at
  `$MOLAGENT_SKILLS/<name>/`, a folder of links the extension makes at each session start.
- **The config files layer.** The package's defaults, your file and a project's files are all read and merge key by
  key (a list replaces the lower one), where before the first file found was the only one. `$MOLAGENT_CONFIG` names
  your file and no longer hides a project's files. `profile`, `sharing` and `feedback` are read from your file only.
  `/molagent:config` and `/molagent:doctor` show the file each value comes from.
- **No site's values in the package's defaults.** `runner.slurm.default_partition`, `fallback_partitions`,
  `max_walltime_h`, `request_walltime_h`, `binaries.lammps_module` and `skills.dihedral_fit_pipeline.default_partition`
  have no default any more: set them, or let `/molagent:init` find them. With `request_walltime_h` unset (it was
  220 h), a job script names no time and the scheduler's default time applies; set it to keep a time of your own. A skill that needs one names the key; `/molagent:doctor`
  lists it with how to find its value.
- **One `AGENTS.md`, at the package root**, put into every session by the extension: no link to make.
  `/molagent:update` offers to remove an old link `<agent folder>/AGENTS.md` to `steering/AGENTS.md`.
- **The problem log** is `<agent folder>/molagent/feedback/`, or the folder `$MOLAGENT_FEEDBACK_DIR` names (an
  absolute path; a relative one is refused).
  `/molagent:update` moves a log from `<agent folder>/skill-feedback/` once, with a backup.
- **`/molagent:doctor`** starts with the checklist of what is missing, each item with how to find it; it lists every
  program with its state, path or module and version, the skills waiting and for what, the optional programs not
  found, your own versions and packs, and every value with its source.
- A time in hours may have a fraction in job scripts: `0.5` is `00:30:00`.
- **`/molagent:test <skill>`** tests the skill in use: your own version when pi loads it, named in the message, else
  the shipped one. A skill with no `scripts/` (such as `lammps`, `gaussian`, `rules-standard`) is tested on its
  `SKILL.md` alone and passes when pi loads it; before, it failed.
- **Problem ids in `FIXES.md` carry no user name.** `skill_feedback.py fixed` writes the user name in each id as the
  same short hash an export uses, and `sweep` closes a problem whose id a row names in either form, so the problems
  in your log are closed as before.
- **The example configs** `examples/molagent.json.example` and `examples/molagent.local-desktop.json` hold only keys
  molagent reads, with placeholders (`<account>`, `<partition>`, `/path/to/...`) in place of a site's values; each
  loads with no warning.
- **The website's docs** (`site/docs/`) are the package's `INSTALL.md`, `CONFIG.md` and `QUANTUM.md`, copied by
  `site/sync-docs.sh`, which removes any other doc there and turns links to package files and to the other docs into
  links that work on the site.
- **`forcefield-opls` does the whole OPLS-AA job**, in place of `opls-pipeline` and `ligpargen-from-mol`. It takes
  any 3D format `structure-convert` reads and builds a polymer chain itself from your HEAD and TAIL atom ids and the
  chain length. Impropers: `--improper-style cvff` (default) or `harmonic`, both on LigParGen's own atoms in
  LigParGen's order; LigParGen's V4 torsion term is written. A ring bond is cut only with `--allow-ring-cuts`, after
  your yes.
- **The improper style goes with the data file.** `final.lmp` names it after `Improper Coeffs`
  (`Improper Coeffs  # cvff`); lammps-run, solvent-pack and dihedral-fit-pipeline take it from there, and merge-data
  stops on two files written for different improper styles.
- **`polymer-builder` builds one chain, mol2 in and out**; other formats go through `structure-convert`, a data file
  with a force field through `forcefield-opls`. Units are placed along the replaced C-H bonds, with the junction
  torsion you give and real tacticity at sp3 stereocentres.
- **The LAMMPS data tools keep everything.** extract-molecules has `list` and `check` commands and keeps velocities,
  every other section and tilted boxes; merge-data writes charges exactly, keeps molecules whole and takes inputs of
  other box lengths; wrap-unwrap writes charges exactly and keeps the PairIJ and class2 Coeffs.
- **The Gaussian skills share one reader and one writer**: logs through `gaussian-parse-output`, inputs through
  `gaussian-input-builder`, with `%mem` and `%nprocshared` from your config. Counterpoise and `Guess=Fragment` inputs
  keep their whole charge line, and an Opt Freq job with IOp words is written as an Opt step and a `--Link1--` Freq
  step that repeats them, since Gaussian passes no route IOp to the Freq step of Opt Freq.
- **`plot-standards`** ships its plot and `rebuild_all.py` templates as scripts (`scripts/plot_template.py`,
  `scripts/rebuild_all_template.py`).
- **A shortened option stops a skill's script** instead of running as another option: options are typed whole.

### Removed

- `steering/`, `prompts/` and `agents/`, with the commands `/hpc`, `/lammps`, `/gaussian`, `/plot-discipline`,
  `/molagent-rules`, `/critic`, `/verify` and `/incident-log`: the rules are in `AGENTS.md`, the program knowledge in
  the entry skills and `tools/<id>.md`.
- `docs/STEERING.md` and `docs/MIGRATION.md`.
- The site example files and `examples/about.*.md`, and `MOLAGENT_PROFILE`, which loaded one of them.
- `gaussian-tuned-omega` is no longer shipped, and with it the config key `binaries.xtune`: molagent does not tune
  omega. Tuned IOPs already in an input are still kept (`gaussian-tddft --tuned-omega`, `gaussian-adiabatic-ip-ea`).
  `binaries.xtune` in your `molagent.json` is an unknown key, unless a pack of your own has `tools/xtune.md`.
- The skills `opls-pipeline` and `ligpargen-from-mol` (use `forcefield-opls`), `dft-charges` (use `dft-charges-v2`),
  `polymer-csp` and `demo-mode`.
- `polymer-builder`'s LAMMPS input, several chains and `.data` output.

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
