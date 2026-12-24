# lammps-diagnose: causes

The first `ERROR` line of the log sets the cause; without one, a time-limit, cancel or memory line of the scheduler; without one, the thermo and the ending. The explanations of LAMMPS's own errors: `https://docs.lammps.org/Errors_details.html`.

| CAUSE | matched by | verdict | next step |
|---|---|---|---|
| `blew_apart` | `Bond atoms … missing` (or Angle, Dihedral, Improper), `Out of range atoms`, `Lost atoms`, `Non-numeric atom coords`, `Shake atoms … missing` | FAIL | lammps-restart from a frame before the error's step, with a smaller timestep; an error at once after the start: minimise first (lammps-run relax) |
| `neighbor_overflow` | `Neighbor list overflow`, `Too many neighbor bins` | FAIL | `neigh_modify one <n> page <n>` larger; or the box collapsed: the density in the thermo |
| `dump_snapshot` | `Dump file does not contain requested snapshot`, `Expected integer parameter instead of …` from `read_dump` | FAIL | the step after `read_dump` must be one of the dump's `ITEM: TIMESTEP` values; lammps-restart writes it |
| `missing_file` | `Cannot open`, `No such file` | FAIL | the path in `Last command` |
| `unknown_style` | `Unrecognized … style`, `Unknown command`, a package not installed | FAIL | a LAMMPS build with the package (the lammps pack's `references/running.md`), or another style |
| `kspace` | `Must use kspace_modify gewald`, `Must redefine kspace_style` | FAIL | the lammps pack's `references/crashes.md` |
| `command_order` | `… before simulation box is defined` | FAIL | the command after `read_data` |
| `data_file` | `Unknown identifier in data file`, `Unexpected end of data file` | FAIL | `read_data` got a file that is not a data file (a binary restart goes to `read_restart`), or a section with wrong lines |
| `input_error` | `Illegal`, `Expected integer`, `Incorrect args`, `Invalid`, `Unknown identifier` | FAIL | the line in `Last command` and its manual page |
| `memory` | `Failed to allocate`, `oom-kill`, `Out Of Memory` | FAIL | more memory per task, or more nodes |
| `time_limit` | `DUE TO TIME LIMIT` | FAIL | lammps-restart from the last frame or restart file |
| `cancelled` | `CANCELLED`, a `slurmstepd` line with `Killed` or `Terminated` | FAIL | lammps-restart, when the run should go on |
| `error` | another `ERROR` line | FAIL | the error line and the manual page of `Last command` |
| `nonfinite` | `nan` or `inf` in a thermo row of the last run | FAIL | lammps-restart before it, with a smaller timestep |
| `nonfinite_earlier` | `nan` or `inf` in an earlier run of the log, the last run finite and ended | DOUBT | that run, before the result is used |
| `cut_off` | no error, no scheduler line, no `Total wall time` | DOUBT | the job may still be running: `squeue`, `sacct`; stopped: lammps-restart |
| `heating` | the last temperature of a run above 3 times its median and above it by more than 100 K | DOUBT | the thermostat and the timestep |
| `geometry_warnings` | `Dihedral problem`, `Angle problem`, `Improper problem` | DOUBT | the structure, before the run is used |
| `none` | the run ended (`Total wall time`), finite thermo | PASS | the values: lammps-thermo; settled: equilibration-check |

`Bond/angle/dihedral extent > half of periodic box length` and `Inconsistent image flags` are reported as CHECK lines and judge nothing: they come with long molecules and with data files written without image flags.
