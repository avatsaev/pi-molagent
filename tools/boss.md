---
id: boss
name: BOSS
kind: program
licence: free-registration
config: ligpargen.boss_dir
commands: BOSS
modules: none
conda: none
check: grep -a -o -m1 'BOSS [0-9][0-9.]*' {exe}
version: BOSS ([0-9][0-9.]*)
runs: job
need: ligpargen.boss_dir:dir
via: apptainer
path: no
---

## Find

LigParGen runs BOSS, inside the LigParGen container, from the folder `ligpargen.boss_dir`, which it receives as
`BOSSdir`. The executable is the file `BOSS` in that folder.

1. Config: `ligpargen.boss_dir`, the BOSS folder; the executable is `<boss_dir>/BOSS`.
2. The environment variable `BOSSdir`, which BOSS's own set-up defines.
3. PATH: `BOSS`.

Instead, the user can give the BOSS folder (the one that holds `BOSS`, `oplsaa.par` and `scripts/`), or say that
BOSS is not installed.

## Check

The check starts no BOSS calculation: it reads the version string from the executable, such as `BOSS 5.1`. The
folder's `00README.txt` names the same version in its header. BOSS's own test (an optimisation of ethylene glycol
with `scripts/xOPT`, https://zarbi.chem.yale.edu/boss/download) is a calculation and is not part of this check.

Usual failures:
- No such file: `ligpargen.boss_dir` is not the top BOSS folder.
- A missing file reported by BOSS during a run: BOSS cuts paths after 80 characters
  (https://zarbi.chem.yale.edu/boss/download); keep the BOSS folder and the work folders short.
- Another BOSS runs: an old `setenv BOSSdir` line in `~/.cshrc` overrides the folder given, because the BOSS scripts
  run under csh.

## Install

molagent installs nothing. BOSS is available at no cost; its download asks for an email address and the acceptance
of the BOSS licence (the non-profit licence for academic use, the for-profit licence in a company):
https://zarbi.chem.yale.edu/boss/download, from the Jorgensen group (https://zarbi.chem.yale.edu/software.html).

The Linux build (64-bit Intel/AMD) needs the C shell for its scripts. From that page:
```
sudo apt install tcsh
cd ~
tar xzf boss1126.tar.gz
grep BOSSdir ~/.cshrc
export BOSSdir=~/boss
```
(`boss1126.tar.gz` is the name of the file downloaded there.) Then `ligpargen.boss_dir` is that folder.

## Config

| key | holds | example |
|---|---|---|
| `ligpargen.boss_dir` | the BOSS folder, bound into the LigParGen container and passed as `BOSSdir` | `/shared/sw/boss` |
