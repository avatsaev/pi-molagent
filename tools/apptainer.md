---
id: apptainer
name: Apptainer
kind: container-runtime
licence: free
config: binaries.apptainer
commands: apptainer singularity
modules: apptainer singularity
conda: apptainer
check: {exe} --version
version: version ([0-9][^\s]*)
runs: job
---

## Find

The skills start the container inside the batch job, on the compute node, so the runtime only has to exist there.
The job takes `binaries.apptainer` when it is an executable file there, else `apptainer`, else `singularity` from
PATH.

1. Config: `binaries.apptainer`, a path or a command name.
2. PATH: `apptainer`, then `singularity` (the older name; the commands are the same).
3. Modules: a module whose name starts with `apptainer` or `singularity`.
4. Conda environments: `bin/apptainer` of an environment that holds the conda-forge package `apptainer`.
5. Usual folders: `/usr/bin/apptainer`, `/usr/local/bin/apptainer`, `/opt/apptainer/bin/apptainer`.

On many clusters the runtime exists only on the compute nodes, not on the login node; init then looks there with a
short job, after a yes. Instead, the user can give the path, or say that no container runtime is installed.

## Check

`apptainer --version` prints one line, such as `apptainer version 1.5.4-1.el9`, and starts no container;
`singularity`, where it is the same program under its older name, prints the
same line.

Usual failures:
- `command not found` on the login node, while the jobs work: the runtime is installed on the compute nodes only.
- The version prints, but a job stops with an error about user namespaces or FUSE: the machine's kernel settings
  do not allow unprivileged containers (https://apptainer.org/docs/admin/main/installation.html, system
  requirements); this is for the site's administrators.

## Install

molagent installs nothing. Apptainer is usually installed by the administrators of a machine. These are the routes
from https://apptainer.org/docs/admin/main/installation.html; each needs the user's own yes.

Site: ask the site's help desk whether Apptainer or Singularity exists on the compute nodes.

Unprivileged, from pre-built binaries, into a folder of the user's (needs `curl`, `rpm2cpio` and `cpio`):
```
curl -s https://raw.githubusercontent.com/apptainer/apptainer/main/tools/install-unprivileged.sh | \
    bash -s - install-dir
```
Then it runs as `install-dir/bin/apptainer`.

Packages, with administrator rights, on RHEL-like systems from EPEL:
```
sudo dnf install -y epel-release
sudo dnf install -y apptainer
```

## Config

| key | holds | example |
|---|---|---|
| `binaries.apptainer` | the path or command name of the container runtime | `/usr/bin/apptainer` |
