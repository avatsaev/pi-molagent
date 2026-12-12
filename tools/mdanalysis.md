---
id: mdanalysis
name: MDAnalysis
kind: python-package
licence: free
config: none
commands: none
modules: none
conda: mdanalysis
check: python3 -c "import MDAnalysis; print(MDAnalysis.__version__)"
version: ^([0-9][0-9.]*)
interpreter: python
---

## Find

The trajectory skills read binary trajectories (`.xtc`, `.trr`, `.dcd`) through MDAnalysis, imported by the Python
that runs their scripts: `binaries.python`, else the Python Pi-Studio manages, else `python3` on PATH. Text
trajectories (LAMMPS dump, xyz, extended xyz, gro, pdb) need only NumPy.

1. The Python of the skill: `binaries.python`, else `python3` on PATH.
2. Conda environments: the Python of any environment that holds the conda-forge package `mdanalysis`.

molagent.json has no key of its own for MDAnalysis. Instead, the user can give the path of a Python that has both
NumPy and MDAnalysis (`binaries.python`), or say that MDAnalysis is not installed.

## Check

`python3 -c "import MDAnalysis; print(MDAnalysis.__version__)"` prints the version, such as `2.9.0`.

Usual failures:
- `ModuleNotFoundError: No module named 'MDAnalysis'`: this Python has no MDAnalysis; set `binaries.python` to one
  that has it.
- An `ImportError` that names NumPy: the MDAnalysis build does not match this Python's NumPy.

## Install

molagent installs nothing. Routes from https://www.mdanalysis.org/pages/installation_quick_start/, each with the
user's own yes:

conda-forge:
```
conda create -c conda-forge -n my-md-env mdanalysis
conda activate my-md-env
```

pip, from PyPI:
```
pip install MDAnalysis
```

Then set `binaries.python` to the Python of that environment.

## Config

molagent.json has no key for MDAnalysis; it comes with the Python that holds it (`binaries.python`).
