# Fixes: lammps-run

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261201-395b | 2026-12-01 | 20261201-ssaiev-731a |  | Check lammps-run-4 puts a fake mpirun on PATH that runs its program, so job_body.sh's mpirun branch runs without Open MPI inside the package tests |
| F-20261202-30ed | 2026-12-02 | 20261128-ssaiev-0ac6, 20261128-ssaiev-50b3, 20261128-ssaiev-6a56, 20261128-ssaiev-b3ff, 20261128-ssaiev-5276, 20261128-ssaiev-803b, 20261128-ssaiev-6df7, 20261128-ssaiev-b57b, 20261128-ssaiev-6e0b, 20261128-ssaiev-b20c, 20261128-ssaiev-e3ae, 20261128-ssaiev-fa87, 20261128-ssaiev-c285, 20261128-ssaiev-2744, 20261128-ssaiev-5cb8, 20261128-ssaiev-76ff, 20261128-ssaiev-1224 |  | plan reads .lmps, stops on an unreadable file or a folder with a space, copies a spaced name with _ and replaces only its own copy, keeps no settings for a .mol2, ALERTs a differing timestep; verify_run.py reads PotEng, fails huge numbers, tests a tilted cell; lammps.sh: options first, VANISHED with sacct, results/ logs, staging stops run, --help; no empty sections; tab settings (c3671f3) |
