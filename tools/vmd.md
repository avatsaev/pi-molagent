---
id: vmd
name: VMD
kind: program
licence: free-registration
config: binaries.vmd
commands: vmd
modules: vmd
conda: none
check: {exe} -dispdev text -eofexit < /dev/null
version: VMD for \S+, version (\S+)
runs: job
---

## Find

1. Config: `binaries.vmd`, the path of the `vmd` start script (or a command name, looked up on PATH).
2. PATH: `vmd`.
3. Modules: a module whose name starts with `vmd` (`module avail vmd`).
4. Usual folders: `/usr/local/bin/vmd`, `/opt/vmd/bin/vmd`, `~/vmd/bin/vmd`.

The skills run VMD in text mode, without a display, often inside a batch job. Instead of a search, the user can give
the path of `vmd`, or say that VMD is not installed.

## Check

`vmd -dispdev text -eofexit < /dev/null` starts VMD without graphics, reads nothing and exits
(https://www.ks.uiuc.edu/Research/vmd/current/ug/node246.html). A working VMD prints a line
`Info) VMD for LINUXAMD64, version 1.9.4a55 (October 19, 2021)`. The skills build topologies with VMD's TopoTools plugin:
`package require topotools` must work in this VMD.

Usual failures:
- `No such file or directory`: `binaries.vmd` points to a folder that moved, or to the library folder instead of the
  start script.
- An error about a display or OpenGL: VMD was started without `-dispdev text`.
- `can't find package topotools`: this VMD has no TopoTools plugin.

## Install

molagent installs nothing. VMD is free of charge; its download needs a registration and the acceptance of the VMD
licence (https://www.ks.uiuc.edu/Research/vmd/current/ig/node1.html).

Site module, on a cluster: ask the site's help desk whether a VMD module exists, then `module avail vmd`.

Pre-compiled Unix version (https://www.ks.uiuc.edu/Development/Download/download.cgi?PackageName=VMD, install
steps at https://www.ks.uiuc.edu/Research/vmd/current/ig/node6.html): after unpacking the archive, edit
`$install_bin_dir` (where the `vmd` start script goes) and `$install_library_dir` (the other VMD files) in the
`configure` script, then
```
./configure
cd src
make install
```
Then `binaries.vmd` is `$install_bin_dir/vmd`.

## Config

| key | holds | example |
|---|---|---|
| `binaries.vmd` | the path of the `vmd` start script | `/opt/vmd/bin/vmd` |
