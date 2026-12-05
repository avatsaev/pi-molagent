# molagent — Configuration Reference

Configuration lives in `molagent.json` files, which **layer together** (not
first-found-wins). Run `/molagent:init` to create a starter file with
auto-discovered paths. Run `/molagent:doctor` to see the effective config and
validate it.

## Layered configuration

Layers merge from lowest to highest priority:

| Layer | Location | Written by |
|-------|----------|------------|
| 1. Package | Built-in defaults | molagent package |
| 2. User | `$MOLAGENT_CONFIG` (when set), else `~/.pi/agent/molagent.json` | `/molagent:init` or you |
| 3. Project | `.pi/molagent.json`, then `molagent.json`, then `.molagent.json` (all in cwd, lowest first) | `/molagent:init --project` or you |

**Merge rules:**
- Objects merge (deeper layers add to or override keys in lower layers)
- Lists replace (a list in a higher layer replaces the entire list from lower layers)
- `null` replaces with null (use to unset a lower layer's value)
- Each value carries its source (layer and file) — see `/molagent:config show` or `/molagent:doctor`

**Special keys (user-only, ignored in project files):**
- `profile` — work profile selection
- `sharing` — problem log export settings
- `feedback` — question-after-work setting

**When `$MOLAGENT_CONFIG` is set:**
- It names the user's config file (must be an absolute path)
- If the file is missing, a warning is shown and there is no user layer
- Project files still layer on top of it

**Prefer the user file for everyday settings** and use project files only for
deliberate per-project overrides (e.g., a different account or partition).

The package's built-in defaults contain **no site-specific values**
(no `ligpargen.*` paths, no account, no partition) — `/molagent:doctor` shows
"NOT CONFIGURED" for unset keys that loaded skills need.

---

## Schema

### `profile`

Filters which skills are loaded. User-only key (ignored in project files).

| Key | Default | Values |
|-----|---------|--------|
| `work` | `[]` (everything) | Array of field IDs: `"molecular-dynamics"`, `"quantum-chemistry"`, `"coarse-grained"`, `"ml-potentials"`, or `[]` for everything |

**Example:**
```jsonc
{
  "profile": { "work": ["molecular-dynamics"] }  // loads only molecular-dynamics skills
}
```

### `sharing`

Controls what gets included when exporting the problem log. User-only key (ignored in project files).

| Key | Default | Values |
|-----|---------|--------|
| `feedback` | `false` | Whether to include `worked.md` (successful skill runs) in exports |

### `feedback`

Controls the question asked after each skill's work. User-only key (ignored in project files).

| Key | Default | Values |
|-----|---------|--------|
| `ask` | `"ask"` | `"ask"`: pi asks "Did this do what you needed?" after each successful skill run. `"skip"`: never ask |

The question is asked once per skill per session, only in terminal or RPC mode (not JSON mode), never while another dialog is open or a watched job is pending. Times out after 5 minutes (defaults to Skip). Records worked runs in `<agent folder>/molagent/feedback/<skill>/worked.md`.

### `binaries`

Paths to external executables. Omit any key to fall back to PATH lookup. User tool packs (via `tool-pack` skill) can add `binaries.<id>` and `binaries.<id>_module` keys dynamically.

| Key | Default | Required for |
|-----|---------|--------------|
| `vmd` | PATH lookup | `forcefield-opls` (topology, VMD convert steps) |
| `lammps` | `lmp_mpi` | `lammps-run`, `dihedral-fit-pipeline` (required); `solvent-pack` (optional: only with `--conformers`), `extract-molecules` (optional: energy check), `forcefield-opls` (optional: energy check) |
| `lammps_module` | — | SLURM `module load` statement in job scripts. Unset: lammps is taken from PATH |
| `lammps_fallback` | — | Fallback binary when module load fails |
| `gaussian` | `g16` | `dft-charges-v2` (optional), `dihedral-fit-pipeline` (optional), `gaussian-scan` (optional) |
| `gaussian_module` | — | Module providing Gaussian (e.g. `gaussian/g16`), rendered into job scripts |
| `gaussian_root` | — | Gaussian install root (GAUSS_EXEDIR). Derived from the binary path when unset |
| `vasp` | — | VASP executable (e.g. `vasp_std`) |
| `vasp_module` | — | Module providing VASP. Site-specific: licensed builds are usually private group modules |
| `apptainer` | `apptainer` | `forcefield-opls` |
| `python` | `python3` | Rendered into SLURM scripts |
| `xtune` | — | The xtune script of `gaussian-tuned-omega` |

### `ligpargen`

LigParGen + BOSS configuration.  
Required by: `forcefield-opls`.

Two install routes are first-class — the `container` key selects between them:

- **Apptainer container** (HPC sites): set `container` to the `.sif` image and
  `boss_dir` / `src_dir` to the host directories that get bind-mounted in.
- **Native conda env** (cluster `$HOME` or local workstation): leave
  `container` empty (`""`) or omit it. molagent then uses `conda_python`
  directly with `boss_dir` / `src_dir` pointing at the native install tree.

Paths may be anywhere on disk — cluster scratch, `$HOME`, or `/opt` on a
laptop. `docs/INSTALL.md` §LigParGen documents both routes end-to-end.

| Key | Default | Description |
|-----|---------|-------------|
| `container` | — | Apptainer `.sif` image path. **Leave empty for the native (no-apptainer) flow.** |
| `boss_dir` | — | BOSS install directory. Container route: host bind-mount target. Native route: install root on the local filesystem. |
| `src_dir` | — | Patched LigParGen source tree. Same dual role as `boss_dir`. |
| `conda_python` | — | Absolute path to conda env Python binary. Required when `container` is empty; used as the in-container interpreter when `container` is set. |
| `conda_profile` | — | `conda.sh` profile path (sourced before activation in the native flow). |
| `conda_env` | `ligpargen` | Conda environment name |
| `charge_model` | `CM1A-LBCC` | LigParGen `-cgen` flag |
| `default_formats` | `["lammps"]` | Output formats |

### `runner`

Controls how SLURM jobs are submitted or whether they run locally.

| Key | Default | Values |
|-----|---------|--------|
| `mode` | `slurm` | `"slurm"` \| `"local"` \| `"dry-run"` |

#### `runner.slurm`

| Key | Default | Description |
|-----|---------|-------------|
| `account` | — | SLURM account (`#SBATCH --account`). `/molagent:init` discovers this |
| `default_partition` | — | Primary partition. **Unset: skills that need it stop and name this key**. Init discovers this |
| `qos` | — | QOS string. Unset: the job names none and the scheduler's default applies |
| `fallback_partitions` | — | In order. Reported by the preflight when the primary partition is full; never auto-selected |
| `avoid_partitions` | — | Array of partition names molagent must never send a job to. Guard G3c blocks submissions that name any of these |
| `submitter` | `sbatch` | sbatch binary or wrapper script |
| `max_walltime_h` | — | Hard cap (hours); unset: no cap. Init measures this from the partition's limits |
| `request_walltime_h` | `220` | Walltime written into job scripts when a skill does not specify one |

#### `runner.local`

| Key | Default | Description |
|-----|---------|-------------|
| `ntasks` | `min(os.cpus(), 8)` | CPU cores for `mpirun -np`. `/molagent:init` writes the auto-detected value; capped at 8 to avoid pinning every workstation core. Set explicitly to override. |
| `mpirun` | `mpirun` | MPI launcher binary |

### `cluster`

Cluster identity, scheduler type, and RULE #0 enforcement policy. `/molagent:init` measures many of these values automatically.

| Key | Default | Description |
|-----|---------|-------------|
| `name` | `unknown` | Free-form label shown in status bar. Init measures this from SLURM's ClusterName |
| `scheduler` | `slurm` | `"slurm"` or `"none"` (no batch scheduler; `runner.mode` must be `"local"`) |
| `accounts` | — | Array of account objects with `name`, `partitions`, `qos` (per-partition QOS map), and `role` (primary/backup/personal). Init measures this from `sacctmgr` |
| `partitions` | — | Object mapping partition names to partition objects with `cpu_limit`, `gpu_limit`, `max_walltime_h`, `requires_qos`, and `notes` |
| `preflight` | — | Preflight check commands: `allocation_cmd`, `limits_cmd`, `queue_cmd`, `tight_headroom_fraction` |
| `login_node_compute_policy` | `auto` | `"auto"`: the login-node budget G5 (see below) \| `"off"`: disabled. `"warn"` and `"strict"` are old names for `"auto"`; nothing asks the user any more |
| `login_node_cpu_seconds` | `60` | CPU seconds one process may use on the login node; then it is stopped and the agent submits it to SLURM. Init measures this from cgroup limits |
| `login_node_reserve_mb` | `300` | Free memory (MB) kept for the pi sessions; below it python/compute commands go to SLURM. Init measures this from cgroup limits |
| `login_node_max_busy_python` | `2` | Busy python processes of the user at which new python commands go to SLURM. Init measures this from cgroup limits |
| `login_node_python_stdlib_only` | `true` | Informational; used in doctor report |
| `scratch_dir` | `/tmp/$SLURM_JOB_ID` | `GAUSS_SCRDIR` and temporary directories |
| `module_load_cmd` | `module load` | Rendered into job scripts |
| `extra_modules` | — | Modules loaded before the tool module in every generated job, e.g. `["intel", "contrib"]` |
| `extra_ld_library_path` | — | Prepended to `LD_LIBRARY_PATH` in generated jobs, for site libraries a tool build links against (e.g. HDF5) |

### `lammps_defaults`

OPLS-AA force-field defaults written verbatim into generated LAMMPS input files.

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

Skill-specific knobs. All optional; built-in defaults are listed.

#### `skills.solvent_pack`

| Key | Default |
|-----|---------|
| `default_min_dist` | `2.0` Å |
| `default_dispersion_k` | `2` |
| `bond_warn_threshold` | `2.5` Å |

#### `skills.merge_data`

| Key | Default |
|-----|---------|
| `default_overlap_cutoff` | `3.0` Å |

#### `skills.polymer_csp`

| Key | Default | Description |
|-----|---------|-------------|
| `default_partition` | — | Partition for the long CSP stages (VASP, dedupe, recall, GIWAXS). Falls back to `runner.slurm.default_partition` |

#### `skills.dihedral_fit_pipeline`

| Key | Default |
|-----|---------|
| `default_partition` | `high_priority` |
| `outlier_mad_factor` | `5.0` |
| `outlier_min_kcal` | `1.0` kcal/mol |

#### `skills.dft_charges`

| Key | Default |
|-----|---------|
| `method` | `M06-2X` |
| `basis` | `6-31G**` |
| `pop` | `Hirshfeld` |

---

## Environment variables (set by the extension)

These are written at `session_start` and consumed by skill scripts.
Do not set them manually in normal use.

| Variable | Value |
|----------|-------|
| `MOLAGENT_EFFECTIVE_CONFIG` | Path to the merged config JSON tempfile |
| `MOLAGENT_PKG_ROOT` | Absolute path to the package root |
| `MOLAGENT_PROFILE` | *(user-set)* Profile key for `examples/about.<key>.md` |
| `MOLAGENT_CONFIG` | *(user-set)* Override config file path |
