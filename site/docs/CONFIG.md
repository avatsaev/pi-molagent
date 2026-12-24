# molagent — Configuration reference

molagent's settings live in two files side by side: `site.json` holds where and how jobs run (`runner` and
`cluster`), and `molagent.json` holds everything else (programs, LigParGen, LAMMPS defaults, skills, rules, the
question after a skill's work). `/molagent:init` writes both for you ([`INSTALL.md`](#install)); `/molagent:doctor`
checks them; `/molagent:config` shows every value in effect with the file it comes from.

The agent folder is pi's own folder: `$PI_CODING_AGENT_DIR`, else `~/.pi/agent`.

## The layers

Every file found is read, and the values merge from the lowest layer to the highest:

| Layer | Files, in the order read | Written by |
|-------|--------------------------|------------|
| 1. package | the defaults in `extension/config.ts` | the package |
| 2. user (your files) | `$MOLAGENT_CONFIG` when it is set, else `<agent folder>/molagent.json`; then its site file beside it (`site.json`; `puma.site.json` for `puma.json`) | `/molagent:init`, `molagent_config_write`, "Stop asking" of the question after a skill's work, you |
| 3. project | in the folder pi starts in: `.pi/molagent.json`, then `molagent.json`, then `.molagent.json`; then `.pi/site.json` | `/molagent:init --project`, you |

- Objects merge key by key; a higher layer's value wins.
- A list, or any other value, replaces the lower one whole.
- `null` replaces the lower value with null.
- A file that does not parse is skipped with a warning; the others still load. A folder with more than one project
  file gets a warning too: all of them are read, the later winning.
- An unknown key is named at the session start, with the keys that section accepts.
- A `site.json` holds only `runner` and `cluster`; another key there is named at the session start and ignored. A
  `runner` or `cluster` still in a `molagent.json` of an earlier version is read too, below the `site.json` beside it;
  the first session start moves it into that `site.json`, with a dated backup.
- `~` at the start of a value, and `$HOME`, are expanded. Other `$VARIABLES` are left as they are (for example
  `/tmp/$SLURM_JOB_ID`, which the job expands).

Keep everyday settings in your file. A project file is for a deliberate difference in one folder, such as another
account or partition.

### Keys read from your file only

`feedback`, `model` and `rules` are read from your file only. In a project file they are ignored, with a warning.

### `$MOLAGENT_CONFIG`

`$MOLAGENT_CONFIG` names your file for this run, in place of `<agent folder>/molagent.json`; its site file is its own,
beside it, named after it: `puma.json` has `puma.site.json`, so two such files in one folder never share their job
settings (a file named `molagent.json` has `site.json`). Everything that writes your files writes those. A project's files still layer on top of it. When the file it names does not exist, the
session start says so and this run has no user file.

### The package's defaults

The defaults hold no site's values: no account, no partition, no fallback partitions, no longest job time, no time a
job asks for and no LAMMPS module. A key a loaded skill needs and no file sets is listed by `/molagent:doctor` with how to find its value,
and reads "NOT CONFIGURED" in the model's context, so the model asks instead of guessing.

---

## The tool `molagent_config_write`

The model never edits `molagent.json` or `site.json`. When you have confirmed a value (for example an open item of
`/molagent:init`), the model writes it with the tool `molagent_config_write`. The tool:

- writes only your files, each key in its own (`runner.*` and `cluster.*` in `site.json`, the rest in
  `molagent.json`; a site key still in your `molagent.json` moves out of it), and only a key the schema below knows (with the `binaries.<id>` keys of your own packs);
  it refuses a key with a segment `__proto__`, `prototype` or `constructor`;
- needs a dialog: without one it writes nothing and the model tells you the key and value to set;
- shows the change in molagent's own confirm dialog, in molagent's words, and writes only after your yes there.

The confirm dialog shows, in this order:

| Line | When | Says |
|------|------|------|
| `RUN:` | a `binaries.*` key, `runner.slurm.submitter` or a `cluster.preflight.*_cmd` key | that molagent will run this value as a program or command; for a `cluster.preflight.*_cmd` key, the model runs it before the first submission of a chat |
| `RUN:` | a `*_module` key | that molagent will load this module (`module load <value>`) |
| `File:` | always | the file of the key, and that a dated copy goes to `<agent folder>/molagent/backups/` first |
| `Key:` | always | the key and what it means |
| `In effect now:` | always | the value now, and the file or default it comes from |
| `New value:` | always | the value to write |
| a project line | a project file sets the key | that the project's value stays in effect in this folder, and what changes everywhere else |
| the last line | always | that the model asked for this change, and that its question and the answer it reports are kept in `init.json` |

After the write, `<agent folder>/molagent/init.json` records the key with the model's question and the answer it
reports. A write that would make the config load with a new warning is undone, and the file is put back as it was.
The new value is used after `/reload`.

---

## Schema

### Retired keys

`profile` (an earlier version's saved choice of kinds of work), `sharing` (the sharing answers of earlier versions),
`skill_map` (the skill map of earlier versions: the fields and packs took its place), `feedback.count_runs` (the run
count of skills of earlier versions), and `cluster.login_node_compute_policy`, `cluster.login_node_python_stdlib_only`,
`cluster.preflight.tight_headroom_fraction` and `skills.dihedral_fit_pipeline.default_partition` (read by nothing) are
ignored when a file holds them, with no warning. Which skills are loaded is
chosen by field: in Pi Studio's Settings → Skills, or with Pi's own skill filters in plain Pi (`skills` of the
package's entry in `settings.json`, such as `"!packs/quantum-chemistry/**"`). The fields are in `catalog.json`;
`package.json` names that file in its `piStudio.skillCategories` key, which only Pi Studio reads.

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
A rule switched off does not switch off molagent's one code guard: an edit or write inside the package folder, by a
tool or a shell command, stays blocked. The model writes the key with `molagent_config_write`, after your yes in its dialog (`rules-standard`).

### `feedback`

Your file only.

| Key | Default | Meaning |
|-----|---------|---------|
| `ask` | `true` | ask "Did <skill> do what you needed?" after a skill's work; "Stop asking" sets it to `false` |

The question comes when a script of a skill reaches a result (a job's result counts when the job ends), once per
skill in a session, only in pi's terminal or the MolAgent app, and never while another dialog is open or a job of a
skill is still waiting. Each dialog waits 5 minutes, then counts as Skip. Yes and No each write one line, with your
comment, in `<agent folder>/molagent/skill-logs/<skill>/summary.md` (`skill-feedback`); after No the model logs the
problem with your next message.

### `model`

Your file only.

| Key | Default | Meaning |
|-----|---------|---------|
| `remember` | `true` | a chat keeps the model and effort chosen in it, also when it is opened again, and a new chat starts with the last ones chosen in any chat; `false` leaves both to pi (`defaultModel` and `defaultThinkingLevel` of `settings.json`) |

It works in pi's terminal and in the MolAgent app. `--model`, `--models`, `--provider` or `--thinking` on pi's command
line win.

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
| `<id>`, `<id>_<word>` | — | a program of your own pack (`pack-standard`): its path or command, or its module |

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

Where and how jobs run. In `site.json`.

| Key | Default | Meaning |
|-----|---------|---------|
| `mode` | `slurm` | `slurm`: batch jobs; `local`: on this machine; `dry-run`: print the submit command and run nothing |

`runner.slurm`:

| Key | Default | Meaning |
|-----|---------|---------|
| `account` | — | the account (`--account`); it pays for the jobs |
| `default_partition` | — | the partition of a job when a skill names none; unset: the job names none and the scheduler's default applies, or the skill stops and names this key |
| `qos` | — | the quality of service (`--qos`); unset: the job names none |
| `avoid_partitions` | — | partitions molagent never sends a job to; the chat's SITE line marks them never |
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

What the site is. In `site.json`. Init measures the scheduler, the cluster's name and your accounts.

| Key | Default | Meaning |
|-----|---------|---------|
| `name` | `unknown` | the cluster's name |
| `scheduler` | `slurm` | `slurm`, or `none` (no scheduler: `runner.mode` must then be `local`) |
| `accounts` | — | your accounts: each `name`, and optional `partitions`, `qos` (a qos per partition) and `role` (`primary`, `backup`, `personal`) |
| `partitions` | — | per partition: `cpu_limit`, `gpu_limit`, `max_walltime_h`, `requires_qos` (`runner.slurm.qos` must then be set), `notes` |
| `preflight` | — | the commands of the allocation, the limits and the queue: `allocation_cmd`, `limits_cmd`, `queue_cmd` (`{account}` and `{user}` are filled in; `null`: the site has no such command). SITE names them; the model runs them when your own rules ask for the check |
| `login_node_minutes` | — | the minutes one command may run on the login node; longer work goes to a job. SITE gives it to the model |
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

`molagent.json`:

```jsonc
{
  "binaries": { "lammps_module": "<lammps module>", "vmd": "/path/to/vmd" },
  "ligpargen": { "container": "/path/to/boss.sif", "boss_dir": "/path/to/boss",
                 "src_dir": "/path/to/ligpargen", "conda_python": "/path/to/envs/ligpargen/bin/python" }
}
```

`site.json`, beside it:

```jsonc
{
  "runner": { "mode": "slurm",
              "slurm": { "account": "my-account", "default_partition": "standard", "avoid_partitions": [] } },
  "cluster": { "name": "my-cluster", "scheduler": "slurm" }
}
```

`examples/molagent.json.example` and `examples/site.json.example` hold every key molagent reads, with placeholders in
`<...>` and `/path/to/...`; `examples/molagent.local-desktop.json` and `examples/site.local-desktop.json` are the files
for a machine without a scheduler.

---

## Environment variables

| Variable | Set by | Meaning |
|----------|--------|---------|
| `PI_CODING_AGENT_DIR` | you (pi's own) | the agent folder; default `~/.pi/agent` |
| `MOLAGENT_CONFIG` | you | your file, in place of `<agent folder>/molagent.json`; its site file is its own (`puma.json`: `puma.site.json`) |
| `MOLAGENT_EFFECTIVE_CONFIG` | the extension, at each session start | the merged config, as a JSON file the skills' scripts read |
| `MOLAGENT_PKG_ROOT` | the extension | the package's folder |
| `MOLAGENT_SKILLS` | the extension | a folder with one link per skill (`$MOLAGENT_SKILLS/<name>`), your own versions in place of the shipped ones |

---

## What molagent keeps in the agent folder

The main paths:

| Path | Holds |
|------|-------|
| `molagent.json` | your settings |
| `site.json` | where and how your jobs run (`runner`, `cluster`) |
| `settings.json` | pi's own settings; the first session after an update rewrites the package's skill filters that name a moved skill folder, with a dated backup |
| `skills/<name>/` | your own versions of shipped skills (`<name>-local/`), the skills of your own packs and your own skills in no pack (pi loads this folder itself) |
| `molagent/init.json` | where each value init or `molagent_config_write` wrote came from, and your last answers |
| `molagent/site/` | the job scripts and site documents init reads |
| `molagent/backups/` | the dated copies of your files before each write, and items moved away (keeps the 5 newest of each) |
| `molagent/checks/` | the last check job of the programs |
| `molagent/status.json` | the state of each program and skill, written at each session start |
| `molagent/state.json` | the package version last seen, for the first session after an update |
| `molagent/model.json` | the model and effort chosen last, for the next new chat |
| `molagent/skill-logs/<skill>/` | your log of how each skill worked (`skill-feedback`): `summary.md`, one line per event, and one file per problem or fix in a folder per day; problems with the rules under `rules/` |
| `molagent/feedback/` | the problem log of earlier versions; nothing reads it any more |
| `molagent/your-versions/<name>/` | your version of a skill set aside by `use <name> ours` |
| `molagent/packs/<field>/<pack>/` | your own packs (`README.md`, `pack.json`, `tools/`), and your own `README.md` of a shipped pack: your rules for that pack, shown after the package's |
| `molagent/active-skills/` | the skill view `$MOLAGENT_SKILLS` points to (`active-skills-<hash>` for a package installed outside the agent folder) |
