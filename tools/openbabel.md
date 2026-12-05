---
id: openbabel
name: Open Babel
kind: program
licence: free
config: ligpargen.conda_env ligpargen.conda_profile
commands: obabel
modules: openbabel
conda: openbabel
check: {exe} -V
version: Open Babel ([0-9][0-9.]*)
runs: here
exe: none
condaenv: yes
---

## Find

The skills run `obabel` inside the conda environment that also holds RDKit for LigParGen: they source
`ligpargen.conda_profile` and activate `ligpargen.conda_env`.

1. Config: `bin/obabel` of the environment `ligpargen.conda_env` of the conda of `ligpargen.conda_profile`.
2. PATH: `obabel`.
3. Modules: a module whose name starts with `openbabel` (`module avail openbabel`).
4. Conda environments: `bin/obabel` of any environment that holds the conda-forge package `openbabel`.

Instead, the user can name the conda environment and its `conda.sh`, or say that Open Babel is not installed.

## Check

`obabel -V` prints one line, such as `Open Babel 3.1.0 -- Jun 13 2022 -- 01:38:45`, and converts nothing
(https://openbabel.org/docs/Command-line_tools/babel.html).

Usual failures:
- `command not found`: the environment is not activated, or it has no Open Babel.
- `conda activate` fails: `ligpargen.conda_profile` is not the `etc/profile.d/conda.sh` of the conda that holds
  `ligpargen.conda_env`.

## Install

molagent installs nothing. These are the routes the user may take; each needs the user's own yes.

conda-forge, into the environment LigParGen uses (https://github.com/Isra3l/ligpargen, step 4 of its
installation):
```
conda install -c conda-forge openbabel
```

Distribution packages and source (https://openbabel.org/docs/Installation/install.html): many Linux distributions
ship Open Babel. A build from source uses CMake, in a build folder beside the unpacked source:
```
mkdir build
cd build
cmake ../openbabel-<version> -DCMAKE_INSTALL_PREFIX=~/Tools/openbabel-install
make && make install
```

## Config

| key | holds | example |
|---|---|---|
| `ligpargen.conda_env` | the conda environment that holds `obabel` (and RDKit) | `ligpargen` |
| `ligpargen.conda_profile` | the `conda.sh` of the conda that holds that environment | `/shared/sw/miniconda3/etc/profile.d/conda.sh` |
