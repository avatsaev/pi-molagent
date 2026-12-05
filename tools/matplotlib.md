---
id: matplotlib
name: Matplotlib
kind: python-package
licence: free
config: none
commands: none
modules: none
conda: matplotlib
check: python3 -c "import matplotlib; print(matplotlib.__version__)"
version: ^([0-9][0-9.]*)
interpreter: python
---

## Find

Matplotlib is imported by the Python that runs the skill's script: `python3` on PATH, or `binaries.python` where the skill
starts that.

1. The Python of the skill: `binaries.python`, else `python3` on PATH.
2. Conda environments: the Python of any environment that holds the conda-forge package `matplotlib`.

molagent.json has no key of its own for Matplotlib. Instead, the user can give the path of a Python that has it
(`binaries.python`), or say that Matplotlib is not installed.

## Check

`python3 -c "import matplotlib; print(matplotlib.__version__)"` prints the version, such as `3.10.0`.

Usual failure: `ModuleNotFoundError: No module named 'matplotlib'`: this Python has no Matplotlib; set `binaries.python` to one
that has it.

## Install

molagent installs nothing. Routes from https://matplotlib.org/stable/install/index.html, each with the user's own
yes:

conda-forge:
```
conda install -c conda-forge matplotlib
```

pip, from PyPI:
```
pip install matplotlib
```

## Config

molagent.json has no key for Matplotlib; it comes with the Python that holds it (`binaries.python`).
