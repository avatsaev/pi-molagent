---
id: conda
name: conda
kind: program
licence: free
config: ligpargen.conda_profile
commands: conda
modules: none
conda: none
check: {exe} --version
version: conda ([0-9][0-9.]*)
runs: here
exe: ligpargen.conda_profile:file
---

## Find

Skills that need Open Babel or RDKit source the `conda.sh` of `ligpargen.conda_profile` and activate the
environment `ligpargen.conda_env`, in the shell or in a batch job.

1. Config: `ligpargen.conda_profile`, the `etc/profile.d/conda.sh` of a conda install; the executable is
   `bin/conda` of the same install, which `conda.sh` names in `CONDA_EXE`.
2. The environment variable `CONDA_EXE`, set in a shell where conda is initialised.
3. PATH: `conda`.
4. Usual folders: `~/miniforge3`, `~/miniconda3`, `~/anaconda3`, each with `etc/profile.d/conda.sh`.

Instead, the user can give the path of `conda.sh`, or say that conda is not installed.

## Check

`conda --version` prints one line, such as `conda 25.7.0`. It changes nothing. `conda env list` shows the
environments, among them `ligpargen.conda_env`.

Usual failures:
- `conda activate` fails with a message about shell initialisation: `conda.sh` was not sourced first; the skills
  source `ligpargen.conda_profile` themselves.
- `EnvironmentNameNotFound`: `ligpargen.conda_env` is not an environment of this conda.

## Install

molagent installs nothing. Miniforge, the installer of the conda-forge community
(https://github.com/conda-forge/miniforge), with the user's own yes:
```
curl -L -O "https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-$(uname)-$(uname -m).sh"
bash Miniforge3-$(uname)-$(uname -m).sh
```
Other installers (Miniconda, Anaconda): https://docs.conda.io/projects/conda/en/latest/user-guide/install/index.html.

Site module, on a cluster: ask the site's help desk which module provides conda.

## Config

| key | holds | example |
|---|---|---|
| `ligpargen.conda_profile` | the `conda.sh` of the conda install that holds the LigParGen environment | `/shared/sw/miniconda3/etc/profile.d/conda.sh` |
