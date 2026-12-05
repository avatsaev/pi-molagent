---
id: pandas
name: pandas
kind: python-package
licence: free
config: none
commands: none
modules: none
conda: pandas
check: python3 -c "import pandas; print(pandas.__version__)"
version: ^([0-9][0-9.]*)
interpreter: python
---

## Find

pandas is imported by the Python that runs the skill's script: `python3` on PATH, or `binaries.python` where the skill
starts that.

1. The Python of the skill: `binaries.python`, else `python3` on PATH.
2. Conda environments: the Python of any environment that holds the conda-forge package `pandas`.

molagent.json has no key of its own for pandas. Instead, the user can give the path of a Python that has it
(`binaries.python`), or say that pandas is not installed.

## Check

`python3 -c "import pandas; print(pandas.__version__)"` prints the version, such as `2.2.3`.

Usual failure: `ModuleNotFoundError: No module named 'pandas'`: this Python has no pandas; set `binaries.python` to one
that has it.

## Install

molagent installs nothing. Routes from https://pandas.pydata.org/docs/getting_started/install.html, each with the
user's own yes:

conda-forge:
```
conda install -c conda-forge pandas
```

pip, from PyPI:
```
pip install pandas
```

## Config

molagent.json has no key for pandas; it comes with the Python that holds it (`binaries.python`).
