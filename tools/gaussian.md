---
id: gaussian
name: Gaussian 16
kind: program
licence: commercial
config: binaries.gaussian binaries.gaussian_module binaries.gaussian_root
commands: g16
modules: gaussian
conda: none
check: grep -a -o -m1 'Gaussian 16' "$(dirname {exe})/l1.exe"
version: Gaussian ([0-9]+)
runs: job
exe: binaries.gaussian
path: no
---

## Find

Gaussian runs only inside batch jobs, which load `binaries.gaussian_module` and start `binaries.gaussian`. It does not
have to exist on the machine where pi runs.

1. Config: `binaries.gaussian_module`, the module the jobs load; `binaries.gaussian`, the command name or path
   (`g16`).
2. PATH: `g16`, after the module is loaded.
3. Modules: a module whose name starts with `gaussian` (`module avail gaussian`). On many clusters the module system
   exists only on the compute nodes; init then looks there with a short job, after a yes.
4. Usual folders: `/usr/local/g16/g16`, `/opt/gaussian/g16/g16`.

Instead, the user can give the module name, the path of `g16`, or say that Gaussian is not available.

## Check

The check runs no Gaussian job and does not start `g16`: it reads the file `l1.exe` beside `g16`, which names
`Gaussian 16`. It shows that the files are there and that this user may read them. It reads the major version (16)
only: `l1.exe` holds no revision as plain text. The revision is printed near the top of every Gaussian log, such as
`Gaussian 16:  ES64L-G16RevB.01 20-Dec-2017`. Whether the licence lets this user run Gaussian shows only in the
first real job.

Usual failures:
- `g16: command not found` in a job: the module is not loaded, or `binaries.gaussian_module` names no module of
  this site.
- `Permission denied` on `l1.exe` or `g16`: this user may not read the Gaussian files; sites open them only to the
  users of their licence.
- A job that stops at once with an error about the scratch folder: `GAUSS_SCRDIR` is missing or not writable
  (https://gaussian.com/running/).

## Install

Gaussian is a commercial program and molagent never installs it. Access comes through a licence:
- On a cluster: ask the site's help desk whether the site holds a Gaussian licence, which module provides it, and
  which group a user must join.
- A licence of one's own: Gaussian, Inc. sells it (https://gaussian.com/pricing/).

Once installed, Gaussian's own set-up (https://gaussian.com/running/) is, in a Bourne shell:
```
export g16root=/location
. $g16root/g16/bsd/g16.profile
export GAUSS_SCRDIR=/location
```
A site module does this itself.

## Config

| key | holds | example |
|---|---|---|
| `binaries.gaussian` | the Gaussian command name or path | `g16` |
| `binaries.gaussian_module` | the module that provides Gaussian, loaded in every Gaussian job | `gaussian` |
| `binaries.gaussian_root` | the Gaussian install root (`GAUSS_EXEDIR`); derived from the binary when unset | `/opt/gaussian/g16` |
