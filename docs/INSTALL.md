# molagent — Installation Guide

## Prerequisites

molagent is a pi coding agent package. You need pi installed first:

```bash
npm install -g @earendil-works/pi-coding-agent
```

## Install molagent

### From private git repository

```bash
pi install git:<molagent-repo-url>
# Example with SSH:
pi install git:git@github.com:your-org/pi-molagent
```

### Project-local install (recommended for shared HPC projects)

```bash
pi install -l git:git@github.com:your-org/pi-molagent
```

This writes to `.pi/settings.json` in the current directory.  
Teammates who run pi from the same directory will automatically get the package.

### Local path install (development / testing)

```bash
pi install /path/to/pi-molagent
# or from the parent directory:
pi install ./pi-molagent
```

---

## Configure molagent

After install, create your `molagent.json`:

```bash
/molagent:init
```

This runs in pi and writes a starter config to `.pi/molagent.json` with
auto-discovered binary paths. Edit the file to fill in cluster-specific paths.

### Config file location

molagent searches for config in this order (first found wins):

1. `$MOLAGENT_CONFIG` (env var — absolute path)
2. `.molagent.json` or `molagent.json` in the current directory
3. `.pi/molagent.json` in the current directory
4. `~/.pi/agent/molagent.json` (global user config)

### UArizona Puma (ssaiev / jlbredas group)

Copy the preserved working config and fill in the absolute paths:

```bash
cp <pkg>/examples/molagent.uarizona-puma.json ~/.pi/agent/molagent.json
# Edit and fill in:
#   ligpargen.container, ligpargen.boss_dir, ligpargen.src_dir,
#   ligpargen.conda_python, ligpargen.conda_profile,
#   binaries.vmd, binaries.lammps_fallback
```

### Local desktop (no SLURM)

```bash
cp <pkg>/examples/molagent.local-desktop.json .pi/molagent.json
# Edit binaries.lammps to your lmp binary path
```

---

## Verify installation

Inside pi, run:

```
/molagent:doctor
```

This prints a status table of all configured tools and skill readiness.

---

## External dependencies

molagent does **not** ship external scientific binaries. Install them separately
and point molagent at them via `molagent.json`.

### VMD 1.9.4+ with TopoTools

Required by: `opls-pipeline`  
Download: https://www.ks.uiuc.edu/Research/vmd/  
Config key: `binaries.vmd`

### LigParGen 2.1 + BOSS 5.1

Required by: `ligpargen-from-mol`, `opls-pipeline`  
LigParGen: https://github.com/leelasd/ligpargen  
BOSS: https://zarbi.chem.yale.edu/software.html (license required)  
Delivered as an apptainer container at most HPC sites.  
Config keys: `ligpargen.container`, `ligpargen.boss_dir`, `ligpargen.src_dir`

### LAMMPS

Required by: `solvent-pack`, `dihedral-fit-pipeline`, `opls-pipeline`  
Either a SLURM module (`binaries.lammps_module`) or a binary (`binaries.lammps`).  
UArizona Puma: `module load lammps/7Feb2024`

### Gaussian g16

Required by: `dft-charges`, `dihedral-fit-pipeline`  
Config keys: `binaries.gaussian`  
UArizona Puma: `module load gaussian/g16_C.02`

### SLURM

Required when `runner.mode = "slurm"` (the default).  
No config needed — molagent calls `sbatch` from PATH.  
Set `runner.mode = "local"` on a desktop without SLURM.

### Context7 (optional)

Context7 is a separate MCP server for fetching up-to-date library documentation.
molagent does **not** bundle it. To install:

```bash
pi install npm:@upstash/context7-mcp
```

Once installed, the standing rule in `steering/AGENTS.md` about when to call
Context7 applies automatically. No molagent-side configuration needed.

---

## User profile (optional)

To give the agent context about who you are, you have two options.

**Option A — env var (recommended).** Set `MOLAGENT_PROFILE=<key>` and the
extension will read `examples/about.<key>.md` from the package and append it
to the system prompt on every session:

```bash
export MOLAGENT_PROFILE=uarizona-puma     # loads examples/about.uarizona-puma.md
# Add to ~/.bashrc to persist
```

To define your own profile, drop a markdown file into the package at
`<pkg>/examples/about.<your-key>.md` and use the same env var.

**Option B — add the content to your AGENTS.md.** Copy the template into your
project- or global-level AGENTS.md (see `docs/STEERING.md` for the two
discovery paths):

```bash
cat <pkg>/steering/about.example.md >> ~/.pi/agent/AGENTS.md   # global
# or
cat <pkg>/examples/about.uarizona-puma.md >> ./AGENTS.md       # project-local
```

> Pi does **not** auto-load files under `.pi/about.md` or any non-`AGENTS.md`
> filename. Use one of the two options above.

See `docs/STEERING.md` for the complete steering integration story.
