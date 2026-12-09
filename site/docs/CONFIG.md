# molagent — Configuration reference

molagent's settings live in `molagent.json` files. `/molagent:init` writes them for you
([`INSTALL.md`](#install)); `/molagent:doctor` checks them; `/molagent:config` shows every value in effect with the
file it comes from.

The agent folder is pi's own folder: `$PI_CODING_AGENT_DIR`, else `~/.pi/agent`.

## The layers

Every file found is read, and the values merge from the lowest layer to the highest:

| Layer | File | Written by |
|-------|------|------------|
| 1. package | the defaults in `extension/config.ts` | the package |
| 2. user (your file) | `$MOLAGENT_CONFIG` when it is set, else `<agent folder>/molagent.json` | `/molagent:init`, `/molagent:onboarding`, `molagent_config_write`, "Stop asking" of the question after a skill's work, you |
| 3. project | in the folder pi starts in: `.pi/molagent.json`, then `molagent.json`, then `.molagent.json` | `/molagent:init --project`, you |

- Objects merge key by key; a higher layer's value wins.
- A list, or any other value, replaces the lower one whole.
- `null` replaces the lower value with null.
- A file that does not parse is skipped with a warning; the others still load. A folder with more than one project
  file gets a warning too: all of them are read, the later winning.
- An unknown key is named at the session start, with the keys that section accepts.
- `~` at the start of a value, and `$HOME`, are expanded. Other `$VARIABLES` are left as they are (for example
  `/tmp/$SLURM_JOB_ID`, which the job expands).

Keep everyday settings in your file. A project file is for a deliberate difference in one folder, such as another
account or partition.

### Keys read from your file only

`profile`, `sharing` and `feedback` are read from your file only. In a project file they are ignored, with a warning.

### `$MOLAGENT_CONFIG`

`$MOLAGENT_CONFIG` names your file for this run, in place of `<agent folder>/molagent.json`. Everything that writes
your file writes that one. A project's files still layer on top of it. When the file it names does not exist, the
session start says so and this run has no user file.

### The package's defaults

The defaults hold no site's values: no account, no partition, no fallback partitions, no longest job time, no time a
job asks for and no LAMMPS module. A key a loaded skill needs and no file sets is listed by `/molagent:doctor` with how to find its value,
and reads "NOT CONFIGURED" in the model's context, so the model asks instead of guessing.

---

## The tool `molagent_config_write`

The model never edits `molagent.json`. When you have confirmed a value (for example an open item of
`/molagent:init`), the model writes it with the tool `molagent_config_write`. The tool:

- writes only your file, and only a key the schema below knows (with the `binaries.<id>` keys of your own packs);
  it refuses a key with a segment `__proto__`, `prototype` or `constructor`;
- needs a dialog: without one it writes nothing and the model tells you the key and value to set;
- shows the change in molagent's own confirm dialog, in molagent's words, and writes only after your yes there.

The confirm dialog shows, in this order:

| Line | When | Says |
|------|------|------|
| `GUARD:` | the key controls a guard | what the change does to it: turns it OFF, makes it WEAKER, makes it stricter, turns it on, or changes it; with the old and the new value |
| `RUN:` | a `binaries.*` key, `runner.slurm.submitter` or a `cluster.preflight.*_cmd` key | that molagent will run this value as a program or command |
| `RUN:` | a `*_module` key | that molagent will load this module (`module load <value>`) |
| `File:` | always | your file, and that a dated copy goes to `<agent folder>/molagent/backups/` first |
| `Key:` | always | the key and what it means |
| `In effect now:` | always | the value now, and the file or default it comes from |
| `New value:` | always | the value to write |
| a project line | a project file sets the key | that the project's value stays in effect in this folder, and what changes everywhere else |
| the last line | always | that the model asked for this change, and that its question and the answer it reports are kept in `init.json` |

The guards it names: G5, the login-node budget (`cluster.login_node_*`); G3 and G3b, the checks before a submission
(`cluster.scheduler`, `runner.mode`, `cluster.preflight.*`, `cluster.accounts`); G3c, the partitions never to use
(`runner.slurm.avoid_partitions`).

After the write, `<agent folder>/molagent/init.json` records the key with the model's question and the answer it
reports. A write that would make the config load with a new warning is undone, and the file is put back as it was.
The new value is used after `/reload`.

---

## Schema

### `profile`

Which skills load, from `/molagent:onboarding`. Your file only.

| Key | Value |
|-----|-------|
| `work` | the ids of the work choices in `catalog.json`: `molecular-dynamics`, `quantum-chemistry`, `coarse-grained`, `ml-potentials`, `other`, `everything` |
| `other` | the words typed for `other` |
| `date` | the day of the answers, YYYY-MM-DD |

No `profile`, or `everything`: every skill loads. Otherwise the fields Core and "Building and analysing structures"
load, and the fields of each choice (`catalog.json`).

```jsonc
{ "profile": { "work": ["molecular-dynamics"] } }
```

### `skill_map`

The skill map: what each chat starts with in place of pi's list of every skill.

| Key | Default | Meaning |
|-----|---------|---------|
| `on` | `true` | `true`: the map, and the tool `molagent_skills` for the skills it does not name. `false`: pi's own list: every skill that is on with its full description, also the ones your profile leaves out and the shipped text of a skill you made your own |
| `budget` | `8000` | the most characters the map takes (4 characters are about 1 token); at least 1000 |

The map names each loaded skill with one line, by field and program. With more skills than the budget holds, the
lines get shorter, then only names are given, then only programs with their number of skills. A program of a kind of
work your profile leaves out is always a number. A skill you switched off in pi's settings is in neither.

### `sharing`

Your file only. All `false` by default.

| Key | Meaning |
|-----|---------|
| `profile` | the onboarding answers may be shared with the MolAgent team (nothing is sent yet) |
| `feedback` | `skill-feedback export` also writes the `worked.md` lines (the times a skill did what you needed) and the `runs.md` lines (each run of a skill, ok or failed) |
| `skills`, `records` | kept by `/molagent:onboarding`; nothing reads them yet |

### `rules`

Your file only.

| Key | Default | Meaning |
|-----|---------|---------|
| `off` | — | rules of the package's `AGENTS.md` left out of your sessions: each entry the opening words of one rule line, without its leading `- `, matched from the start of the line, case and spaces aside |

```jsonc
{ "rules": { "off": ["Ask the user which filesystem results go to"] } }
```

An entry that matches no rule, or more than one, leaves every rule in and is named at the session start and in
`/molagent:doctor`, which also lists the rules switched off. A section whose rules are all off loses its heading too.
A rule switched off does not switch off molagent's code guards (G2, G3, G3b, G3c, G4, G5, G6), which have their own
keys; the login-node budget (G5) is `cluster.login_node_compute_policy`. The model writes the key with
`molagent_config_write`, after your yes in its dialog (`rules-standard`).

### `feedback`

Your file only.

| Key | Default | Meaning |
|-----|---------|---------|
| `ask` | `true` | ask "Did <skill> do what you needed?" after a skill's work; "Stop asking" sets it to `false` |
| `count_runs` | `true` | count each run of a skill's script, with no question, as one line of `<log>/<skill>/runs.md`; `false`: no line |

The question comes when a script of a skill reaches a result (a job's result counts when the job ends), once per
skill in a session, only in pi's terminal or the MolAgent app, and never while another dialog is open or a job of a
skill is still waiting. Each dialog waits 5 minutes, then counts as Skip. Yes writes a line in
`<log>/<skill>/worked.md`; No opens a problem in `<log>/<skill>/open/`. The log `<log>` is
`$MOLAGENT_FEEDBACK_DIR` when it is set, else `<agent folder>/molagent/feedback`.

The run count works in the same two places. Each bash call that runs a script of a skill adds one line to
`<log>/<skill>/runs.md` when it ends: `- <time> | <version>+<commit> | shipped or own@<base commit> | ok or failed |
exit <code> or job <state> | <script file name>`; exit 0 is ok. A call that submits a job adds its line when the job
ends, ok when its state is `COMPLETED`; a call that ends with a `NEED` question adds none. The line holds no argument
and no path.

### `binaries`

Programs. A key left out falls back to the default, or to PATH.

| Key | Default | Meaning |
|-----|---------|---------|
| `vmd` | — | VMD (`forcefield-opls`) |
| `lammps` | `lmp_mpi` | the LAMMPS program |
| `lammps_module` | — | the module that provides LAMMPS (`module load <this>`); unset: LAMMPS is taken from PATH |
| `lammps_fallback` | — | a LAMMPS program, by its absolute path, to fall back on |
| `gaussian` | `g16` | the Gaussian program |
| `gaussian_module` | — | the module that provides Gaussian |
| `gaussian_root` | — | the Gaussian install folder (GAUSS_EXEDIR); unset: derived from the program |
| `vasp`, `vasp_module` | — | VASP and its module; no shipped skill reads them today |
| `apptainer` | `apptainer` | the container runtime of LigParGen |
| `python` | `python3` | the Python of molagent's job scripts; the Python packages (NumPy, pandas, Matplotlib) are looked for in it |
| `<id>`, `<id>_<word>` | — | a program of your own pack (`tool-pack`): its path or command, or its module |

Which skill needs which program: the table "External programs" of [`README.md`](https://github.com/avatsaev/pi-molagent/blob/main/README.md).

### `ligpargen`

LigParGen and BOSS, for `forcefield-opls`. It runs LigParGen in a batch job inside the Apptainer container, so
`container`, `boss_dir`, `src_dir` and `conda_python` must all be set.

| Key | Default | Meaning |
|-----|---------|---------|
| `container` | — | the Apptainer `.sif` image |
| `boss_dir` | — | the BOSS folder, bound into the container |
| `src_dir` | — | the LigParGen source folder, bound into the container |
| `conda_python` | — | the Python of the LigParGen conda environment |
| `conda_profile` | — | the `conda.sh` of that conda; with `conda_env`, RDKit and Open Babel are found through it |
| `conda_env` | `ligpargen` | the conda environment's name |
| `charge_model` | `CM1A-LBCC` | LigParGen's charge model |
| `default_formats` | `["lammps"]` | no shipped skill reads it today |

### `runner`

Where and how jobs run.

| Key | Default | Meaning |
|-----|---------|---------|
| `mode` | `slurm` | `slurm`: batch jobs; `local`: on this machine; `dry-run`: print the submit command and run nothing |

`runner.slurm`:

| Key | Default | Meaning |
|-----|---------|---------|
| `account` | — | the account (`--account`); it pays for the jobs |
| `default_partition` | — | the partition of a job when a skill names none; unset: the job names none and the scheduler's default applies, or the skill stops and names this key |
| `qos` | — | the quality of service (`--qos`); unset: the job names none |
| `avoid_partitions` | — | partitions molagent never sends a job to; a submission that names one is blocked (guard G3c) |
| `fallback_partitions` | — | named by the check before a submission when the partition is full; never chosen by molagent |
| `submitter` | `sbatch` | the program that submits a job script (`sbatch`, or a wrapper of your site) |
| `max_walltime_h` | — | the longest a job may run, in hours; unset: no cap. Init measures it from the partition you chose |
| `request_walltime_h` | — | the hours a job asks for when a skill does not say; unset: the job script names no time, and the scheduler's default time applies |

A time in hours may have a fraction: `0.5` is `00:30:00` in a job script.

`runner.local`:

| Key | Default | Meaning |
|-----|---------|---------|
| `ntasks` | `4` | the cores a run on this machine may use (`mpirun -np`); init measures your share of this machine |
| `mpirun` | `mpirun` | the MPI launcher |

### `cluster`

What the site is. Init measures the scheduler, the cluster's name, your accounts and the login-node budget.

| Key | Default | Meaning |
|-----|---------|---------|
| `name` | `unknown` | the cluster's name |
| `scheduler` | `slurm` | `slurm`, or `none` (no scheduler: `runner.mode` must then be `local`, and guard G5 is off) |
| `accounts` | — | your accounts: each `name`, and optional `partitions`, `qos` (a qos per partition) and `role` (`primary`, `backup`, `personal`) |
| `partitions` | — | per partition: `cpu_limit`, `gpu_limit`, `max_walltime_h`, `requires_qos` (`runner.slurm.qos` must then be set), `notes` |
| `preflight` | — | the check before the first submission of a session: `allocation_cmd`, `limits_cmd`, `queue_cmd` (`{account}` and `{user}` are filled in; `null`: the site has no such command) and `tight_headroom_fraction` (default `0.10`) |
| `login_node_compute_policy` | `auto` | `auto`: the login-node budget (guard G5) is on; `off`: it is off. `warn` and `strict` are read as `auto` |
| `login_node_cpu_seconds` | `60` | the CPU seconds one process may use on the login node; then it is stopped and the model submits the work as a job |
| `login_node_reserve_mb` | `300` | the free memory (MB) kept for your pi sessions; below it, python and compute commands go to a job |
| `login_node_max_busy_python` | `2` | at this many busy python processes of yours, new python commands go to a job |
| `login_node_python_stdlib_only` | `true` | `plot-standards` reads it to choose where its figures are built |
| `scratch_dir` | `/tmp/$SLURM_JOB_ID` | the scratch folder of jobs (`GAUSS_SCRDIR` for Gaussian) |
| `module_load_cmd` | `module load` | how a job script loads a module |
| `extra_modules` | — | modules loaded before the program's module in each job, such as `["<module>"]` |
| `extra_ld_library_path` | — | put in front of `LD_LIBRARY_PATH` in jobs; no shipped skill reads it today |

The session start checks these together: `runner.slurm.default_partition` must be in `cluster.partitions` (when that
is set), in the account's `partitions`, and not in `runner.slurm.avoid_partitions`; `runner.slurm.account` must be in
`cluster.accounts` (when that is set); a partition with `requires_qos` needs `runner.slurm.qos`.

### `lammps_defaults`

The OPLS-AA styles `lammps-run` writes into its LAMMPS decks.

| Key | Default |
|-----|---------|
| `pair_style` | `lj/cut/coul/long 12.0` |
| `pair_modify` | `mix geometric tail yes` |
| `kspace_style` | `pppm 1.0e-4` |
| `bond_style` | `harmonic` |
| `angle_style` | `harmonic` |
| `improper_style` | `cvff` |
| `dihedral_style` | `nharmonic` |
| `special_bonds` | `lj/coul 0.0 0.0 0.5` |

### `skills`

The schema accepts `skills.solvent_pack` (`default_min_dist` 2.0, `default_dispersion_k` 2, `bond_warn_threshold`
2.5), `skills.merge_data` (`default_overlap_cutoff` 3.0), `skills.polymer_csp.default_partition`,
`skills.dihedral_fit_pipeline` (`default_partition`, `outlier_mad_factor` 5.0, `outlier_min_kcal` 1.0) and
`skills.dft_charges` (`method` M06-2X, `basis` 6-31G\*\*, `pop` Hirshfeld). No shipped skill reads them today.

---

## Example

```jsonc
{
  "profile": { "work": ["molecular-dynamics"] },
  "binaries": { "lammps_module": "<lammps module>", "vmd": "/path/to/vmd" },
  "ligpargen": { "container": "/path/to/boss.sif", "boss_dir": "/path/to/boss",
                 "src_dir": "/path/to/ligpargen", "conda_python": "/path/to/envs/ligpargen/bin/python" },
  "runner": { "mode": "slurm",
              "slurm": { "account": "my-account", "default_partition": "standard", "avoid_partitions": [] } },
  "cluster": { "name": "my-cluster", "scheduler": "slurm" }
}
```

`examples/molagent.json.example` holds every key molagent reads, with placeholders in `<...>` and `/path/to/...`;
`examples/molagent.local-desktop.json` is a file for a machine without a scheduler.

---

## Environment variables

| Variable | Set by | Meaning |
|----------|--------|---------|
| `PI_CODING_AGENT_DIR` | you (pi's own) | the agent folder; default `~/.pi/agent` |
| `MOLAGENT_CONFIG` | you | your file, in place of `<agent folder>/molagent.json` |
| `MOLAGENT_FEEDBACK_DIR` | you | the problem log's folder, in place of `<agent folder>/molagent/feedback`; an absolute path (or `~/...`): a relative one is refused |
| `MOLAGENT_EFFECTIVE_CONFIG` | the extension, at each session start | the merged config, as a JSON file the skills' scripts read |
| `MOLAGENT_PKG_ROOT` | the extension | the package's folder |
| `MOLAGENT_SKILLS` | the extension | a folder with one link per skill (`$MOLAGENT_SKILLS/<name>`), your own versions in place of the shipped ones |

---

## What molagent keeps in the agent folder

The main paths:

| Path | Holds |
|------|-------|
| `molagent.json` | your settings |
| `skills/<name>/` | your own versions of shipped skills, and the skills of your own packs (pi loads this folder itself) |
| `molagent/init.json` | where each value init or `molagent_config_write` wrote came from, and your last answers |
| `molagent/site/` | the job scripts and site documents init reads |
| `molagent/backups/` | the dated copies of your file before each write, and items moved away (keeps the 5 newest of each) |
| `molagent/checks/` | the last check job of the programs |
| `molagent/status.json` | the state of each program and skill, written at each session start |
| `molagent/state.json` | the package version last seen, for the first session after an update |
| `molagent/feedback/` | your problem log (unless `$MOLAGENT_FEEDBACK_DIR` is set) |
| `molagent/your-versions/<name>/` | your version of a skill set aside by `use <name> ours` |
| `molagent/packs/<field>/<pack>/` | your own packs |
| `molagent/active-skills/` | the skill view `$MOLAGENT_SKILLS` points to (`active-skills-<hash>` for a package installed outside the agent folder) |
