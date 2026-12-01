# Fixes: lammps-run

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261201-395b | 2026-12-01 | 20261201-ssaiev-731a |  | Check lammps-run-4 puts a fake mpirun on PATH that runs its program, so job_body.sh's mpirun branch runs without Open MPI inside the package tests |
