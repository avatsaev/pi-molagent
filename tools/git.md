---
id: git
name: Git
kind: program
licence: free
config: none
commands: git
modules: git
conda: git
check: {exe} --version
version: git version ([0-9][^\s]*)
runs: here
---

## Find

git installs and updates the package itself (`pi install git:...`). skill-standard makes, compares and commits the
versions of a skill with it; skill-feedback uses it when it is there.

1. PATH: `git`.
2. Modules: a module whose name starts with `git`.
3. Conda environments: `bin/git` of an environment that holds the conda-forge package `git`.

molagent.json has no key for git: it must be on PATH.

## Check

`git --version` prints one line, such as `git version 2.52.0`.

Usual failure: `command not found`; git is not installed, or its module is not loaded.

## Install

molagent installs nothing. Routes from https://git-scm.com/install/linux, each with the user's own yes:

Debian or Ubuntu:
```
apt-get install git
```
Fedora:
```
dnf install git
```
RHEL and its derivatives ship git, often an older version; a newer one is built from a source tarball
(https://www.kernel.org/pub/software/scm/git/).

Site module, on a cluster: `module avail git`.

## Config

molagent.json has no key for git.
