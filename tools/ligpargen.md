---
id: ligpargen
name: LigParGen
kind: program
licence: free
config: ligpargen.src_dir ligpargen.conda_python ligpargen.container
commands: ligpargen
modules: none
conda: none
check: {exe} -h
version: LigParGen([0-9][0-9.]*)
runs: job
need: ligpargen.container:file ligpargen.src_dir:dir ligpargen.conda_python:file
via: apptainer
path: no
---

## Find

forcefield-opls runs LigParGen in a batch job, inside the container of `ligpargen.container`, as
`<conda_python> -m ligpargen.ligpargen` with the source folder `ligpargen.src_dir` on `PYTHONPATH` and BOSS from
`ligpargen.boss_dir` (see tools/boss.md). The container runtime is in tools/apptainer.md. All of
`ligpargen.container`, `ligpargen.boss_dir`, `ligpargen.src_dir` and `ligpargen.conda_python` must be set.

1. Config: `ligpargen.conda_python`, the Python of a conda environment with RDKit and Open Babel; the `ligpargen`
   command, when LigParGen was installed into that environment with pip, is beside it in the same `bin/` folder.
2. PATH: `ligpargen`.
3. Conda environments: `bin/ligpargen` of any environment.

Instead, the user can give the four paths above, or say that LigParGen is not installed.

## Check

`ligpargen -h` prints the usage, `usage: LigParGen2.1 ...`, and exits; it runs no BOSS. It imports RDKit and NumPy
first, so a working `-h` shows that they are in the environment; Open Babel is imported only when an input is
converted. The container and BOSS are checked by their
own files.

Usual failures:
- `ModuleNotFoundError: No module named 'rdkit'` (or `openbabel`): the Python is not the one of the LigParGen
  environment.
- `ERROR: Missing LigParGen config keys: ...` from a skill: one of the four keys above is not set.
- A run that ends without a `.lammps.lmp` file: BOSS failed; its log is in the run folder.
- `ERROR in atom order!!!` on a molecule with long bonds (C-Cl, C-S) or a near-planar geometry: LigParGen v2.1
  re-reads the reordered molecule without its bonds, and RDKit loses some. The patch
  `$MOLAGENT_PKG_ROOT/tools/patches/ligpargen-atom-order.patch` keeps them (it changes only
  `generateNewMoleculeWithProperOrder` in `ligpargen/tools/utilities.py`). After the user's yes, from the folder of
  `ligpargen.src_dir`: `git apply --check <patch>`, then `git apply <patch>`.

## Install

molagent installs nothing. These steps are those of LigParGen v2.1 (https://github.com/Isra3l/ligpargen,
"INSTALATION"); each needs the user's own yes. LigParGen needs BOSS (tools/boss.md) and conda (tools/conda.md).

```
conda create --name py37 python=3.7
conda activate py37
conda install -c rdkit rdkit
conda install -c conda-forge openbabel
git clone https://github.com/Isra3l/ligpargen.git
pip install -e ligpargen
```
LigParGen's own tests, from its folder: `python -m unittest test_ligpargen/test_ligpargen.py`. The atom-order patch
(Usual failures, above) is applied after the install.

The package names no recipe for the container of `ligpargen.container`; a site that has one gives its path.

## Config

| key | holds | example |
|---|---|---|
| `ligpargen.src_dir` | the LigParGen source folder (the `git clone`), bound into the container and put on `PYTHONPATH` | `/shared/sw/ligpargen` |
| `ligpargen.conda_python` | the Python of the LigParGen conda environment, started inside the container | `/shared/sw/miniconda3/envs/ligpargen/bin/python` |
| `ligpargen.container` | the Apptainer image (`.sif`) LigParGen and BOSS run in | `/shared/sw/boss_runtime.sif` |
