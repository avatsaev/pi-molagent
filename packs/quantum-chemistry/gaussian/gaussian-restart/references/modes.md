# gaussian-restart: what each cause gets

Source: `scripts/restart.py`; checks in `test/skills/gaussian-restart/check.mjs`. The cause is gaussian-diagnose's.

| cause | geometry | route change |
|---|---|---|
| `scf` | lowest RMS force | `SCF=XQC` added; `XQC` already: `SCF=QC`; `QC` already, or an RO method (QC is not available for RO): `NEED` |
| `coordinates` | the last | `Cartesian` added to the Opt options; with ModRedundant constraints: `NEED` (`--no-cartesian`: the route unchanged, new redundant coordinates from the last geometry) |
| `step_limit`, `opt_not_converged` | lowest RMS force | none |
| `freq_not_stationary` | the last | `CalcFC` added to the Opt options |
| `cut_off`, `memory`, `disk` | the job's checkpoint exists and the log has a step: `MODE=opt_restart`; else the last | `opt_restart`: `Opt=(<the job's Opt options>,Restart)` alone, `%chk` the job's; `memory` needs `--mem-gb` |

Sources: AQME `qcorr.py` (MIT): XQC then QC, the geometry of lowest RMS force; Gaussian manual: `SCF=QC is not
available for restricted open shell (RO) calculations`, XQC adds a QC step when the first-order SCF fails
(gaussian.com/scf); `Opt=Restart`: the route holds the Opt keyword and the original job's options, no other input
(gaussian.com/opt); `Cartesian`: no partial optimization or frozen variables (gaussian.com/opt).

The geometry of a step is the orientation block before its force table (Input, else Z-Matrix, else Standard
orientation, as molio reads frames); of equal forces the later step. Geom=Check, Geom=AllCheck and Guess=Read leave
the route (the coordinates are written); Geom=Connectivity stays with its table, and a connectivity table under
a route without Geom=Connectivity is left out. The input's blocks (basis, SCRF Read, ModRedundant) are kept: a route
that needs them and no input beside the log stops with `give --com <input>`.

`opt_restart` continues in the job's checkpoint; the frequency step of an Opt Freq is not part of it (gaussian-freq
after it).
