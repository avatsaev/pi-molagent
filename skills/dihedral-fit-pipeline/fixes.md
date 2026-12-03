# Fixes: dihedral-fit-pipeline

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261201-305f | 2026-12-01 | 20261127-ssaiev-6c71, 20261201-ssaiev-f223, 20261201-ssaiev-d4c1, 20261201-ssaiev-68bd, 20261201-ssaiev-bdb0, 20261127-ssaiev-c325 | ERROR: Did not assign all atoms correctly (src/read_data.cpp:1443) | molio for every structure file, structure-analyze for the bond graph, gaussian-scan and gaussian-scan-analysis for the Gaussian scans, shared job submission, the turn of 00b, the box of each LAMMPS scan, 00a's keys |
| F-20261202-fced | 2026-12-02 | 20261202-ssaiev-56e4 |  | scripts/lib/plotting.py's docstring says what the module does, not that it follows plot-standards |
| F-20261203-5170 | 2026-12-03 | 20261203-ssaiev-da65 |  | The scan deck's improper_style is the one the data file names after Improper Coeffs, else harmonic; a file without the comment gives the same deck; check dihedral-fit-pipeline-6 |
| F-20261203-385e | 2026-12-03 | 20261203-ssaiev-c55d |  | The scan deck takes the improper_style named after Improper Coeffs, else that of the coefficient lines (3 values cvff, 2 harmonic), else cvff; check dihedral-fit-pipeline-7 |
