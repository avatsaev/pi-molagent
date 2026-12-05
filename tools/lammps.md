---
id: lammps
name: LAMMPS
kind: program
licence: free
config: binaries.lammps binaries.lammps_module binaries.lammps_fallback
commands: lmp_mpi lmp
modules: lammps
conda: lammps
check: {exe} -h | grep -m1 Simulator
version: Simulator - ([0-9]+ [A-Za-z]+ [0-9]{4})
runs: job
path: no
---

## Find

The skills start LAMMPS inside batch jobs, so it only has to exist where the jobs run.

1. Config: `binaries.lammps`. A value without a `/` is a command name, looked up on PATH after the module of
   `binaries.lammps_module` is loaded; a value with a `/` is the file itself.
2. PATH: `lmp_mpi`, then `lmp`.
3. Modules: a module whose name starts with `lammps` (`module avail lammps`). On many clusters the module system
   exists only on the compute nodes; init then looks there with a short job, after a yes.
4. Conda environments: `bin/lmp` or `bin/lmp_mpi` of an environment that holds the conda-forge package `lammps`.
5. Usual folders: `/usr/local/bin/lmp_mpi`, `/usr/local/bin/lmp`, `/opt/lammps/bin/lmp_mpi`.
6. `binaries.lammps_fallback`: a LAMMPS of its own path, used when the module does not load.

Instead, the user can give the module name (`binaries.lammps_module`), the command name or path
(`binaries.lammps`), or say that LAMMPS is not installed.

## Check

`lmp -h` prints a help text and runs no simulation; the check keeps its first line,
`Large-scale Atomic/Molecular Massively Parallel Simulator - <release>`, such as `7 Feb 2024 - Update 1`. The full
`lmp -h` lists the packages and styles built into this executable. Some builds stop right after that first line
with an error and a non-zero exit, such as a build with the GPU package on a node without a GPU (`Cuda driver error
100`); the version is still read. The skills write
`atom_style full` inputs with `pair_style lj/cut/coul/long` and `kspace_style pppm`, `dihedral_style nharmonic`, and
`improper_style cvff` or `harmonic`; these need the packages MOLECULE, KSPACE and EXTRA-MOLECULE in the list
(https://docs.lammps.org/Build_package.html).

Usual failures:
- `command not found`: the module is not loaded, or the name in `binaries.lammps` is not the name of this build
  (`lmp` against `lmp_mpi`).
- `error while loading shared libraries`: the module that built LAMMPS is missing a library it needs; load the
  module alone, without extra compiler or MPI modules.
- A style missing from the `-h` list: this build lacks its package; LAMMPS stops at that line of the input with
  `Unrecognized ... style`.

## Install

molagent installs nothing. These are the routes the user may take; each needs the user's own yes.

Site module, on a cluster: ask the site's help desk which module provides LAMMPS, then
```
module avail lammps
module load lammps
```

conda-forge (https://docs.lammps.org/Install_conda.html):
```
conda config --add channels conda-forge
conda create -n my-lammps-env
conda activate my-lammps-env
conda install lammps
```

Pre-built static Linux executables (https://docs.lammps.org/Install_linux.html): the archives at
https://download.lammps.org/static/ unpack into a `lammps-static` folder with the executables in
`lammps-static/bin/`. They hold most packages and are not compatible with MPI.

Source, with CMake (https://docs.lammps.org/Install_git.html and https://docs.lammps.org/Build_cmake.html):
```
git clone -b release https://github.com/lammps/lammps.git mylammps
cd mylammps
cmake -S cmake -B build -D PKG_MOLECULE=on -D PKG_KSPACE=on -D PKG_EXTRA-MOLECULE=on
cmake --build build
```

## Config

| key | holds | example |
|---|---|---|
| `binaries.lammps` | the LAMMPS command name or its path | `lmp_mpi` |
| `binaries.lammps_module` | the module that provides LAMMPS, loaded in every LAMMPS job | `lammps` |
| `binaries.lammps_fallback` | the path of a LAMMPS used when the module is missing or does not load | `/opt/lammps/bin/lmp_mpi` |
