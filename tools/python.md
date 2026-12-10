---
id: python
name: Python
kind: program
licence: free
config: binaries.python
commands: python3 python
modules: python
conda: python
check: {exe} --version
version: Python ([0-9][0-9.]*)
runs: here
---

## Find

Every skill script is Python 3. Most need only the standard library; the Python packages some of them need have
their own files (rdkit, numpy, pandas, matplotlib). `binaries.python` is the Python the batch jobs and the plotting
steps start.

1. Config: `binaries.python`, a command name looked up on PATH, or a path. A value set here always wins.
2. `$PI_STUDIO_PYTHON`, the Python the Pi-Studio daemon manages, when that file is executable.
3. PATH: `python3`, then `python`.
4. Modules: a module whose name starts with `python`.
5. Conda environments: `bin/python` of an environment.

Instead, the user can give the path of the Python to use, such as one of a conda environment that holds numpy,
pandas and matplotlib.

## Check

`python3 --version` prints one line, such as `Python 3.12.2`.

Usual failures:
- `command not found` in a batch job: the job's shell does not have the Python of the login shell; set
  `binaries.python` to a path.
- `ModuleNotFoundError: No module named '...'` from a skill: this Python lacks a package; see that package's file.

## Install

molagent installs nothing. Python 3 comes with most Linux systems (https://docs.python.org/3/using/unix.html). Other
routes, each with the user's own yes:

Site module, on a cluster: `module avail python`.

conda, which brings its own Python: tools/conda.md.

Source (https://www.python.org/downloads/source/, steps at https://docs.python.org/3/using/unix.html):
```
./configure
make
make altinstall
```

## Config

| key | holds | example |
|---|---|---|
| `binaries.python` | the Python 3 the skills' jobs and plotting steps start | `python3` |
