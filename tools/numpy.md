---
id: numpy
name: NumPy
kind: python-package
licence: free
config: none
commands: none
modules: none
conda: numpy
check: python3 -c "import numpy; print(numpy.__version__)"
version: ^([0-9][0-9.]*)
interpreter: python
---

## Find

NumPy is imported by the Python that runs the skill's script: `python3` on PATH, or `binaries.python` where the skill
starts that.

1. The Python of the skill: `binaries.python`, else `python3` on PATH.
2. Conda environments: the Python of any environment that holds the conda-forge package `numpy`.

molagent.json has no key of its own for NumPy. Instead, the user can give the path of a Python that has it
(`binaries.python`), or say that NumPy is not installed.

## Check

`python3 -c "import numpy; print(numpy.__version__)"` prints the version, such as `2.2.3`.

Usual failure: `ModuleNotFoundError: No module named 'numpy'`: this Python has no NumPy; set `binaries.python` to one
that has it.

## Install

molagent installs nothing. Routes from https://numpy.org/install/, each with the user's own yes:

conda:
```
conda create -n my-env
conda activate my-env
conda install numpy
```

pip:
```
pip install numpy
```

## Config

molagent.json has no key for NumPy; it comes with the Python that holds it (`binaries.python`).
