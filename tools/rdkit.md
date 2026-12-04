---
id: rdkit
name: RDKit
kind: python-package
licence: free
config: none
commands: none
modules: none
conda: rdkit
check: python3 -c "import rdkit; print(rdkit.__version__)"
version: ^([0-9][0-9.]*)
---

## Find

forcefield-opls checks its input molecule with RDKit. It takes RDKit from `python3` when that imports it, else
from the conda environment `ligpargen.conda_env` of `ligpargen.conda_profile` (the environment LigParGen uses).

1. The Python of the skill: `python3` on PATH, or `binaries.python`.
2. Conda environments: the Python of `ligpargen.conda_env`, then of any environment that holds the conda-forge package
   `rdkit`.

molagent.json has no key of its own for RDKit. Instead, the user can name the conda environment
(`ligpargen.conda_env` with its `ligpargen.conda_profile`), or say that RDKit is not installed.

## Check

`python3 -c "import rdkit; print(rdkit.__version__)"` prints the version, such as `2025.09.6`.

Usual failures:
- `ModuleNotFoundError: No module named 'rdkit'`: this Python has no RDKit; use the Python of the environment that
  has it.
- An `ImportError` that names NumPy or a C++ library: the RDKit build does not match this Python or its NumPy.

## Install

molagent installs nothing. Routes from https://www.rdkit.org/docs/Install.html, each with the user's own yes:

conda-forge:
```
conda create -c conda-forge -n my-rdkit-env rdkit
conda activate my-rdkit-env
```

pip, from PyPI:
```
pip install rdkit
```

For the LigParGen environment, LigParGen's own steps install RDKit there (tools/ligpargen.md).

## Config

molagent.json has no key for RDKit; it comes with the Python or the conda environment that holds it.
