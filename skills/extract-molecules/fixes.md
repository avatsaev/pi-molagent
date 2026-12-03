# Fixes: extract-molecules

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261202-a945 | 2026-12-02 | 20261127-ssaiev-a551, 20261128-ssaiev-c9f4, 20261128-ssaiev-4d8e, 20261128-ssaiev-a150, 20261128-ssaiev-7e44, 20261128-ssaiev-210e, 20261128-ssaiev-d314, 20261128-ssaiev-e005, 20261128-ssaiev-72f2, 20261128-ssaiev-95b1 |  | extract.py writes charges, coordinates, box and tilt so that they read back as the same numbers, keeps the xy xz yz line and every Coeffs and Type Labels section, reads header counts and section names with a comment or a tab, refuses a repeated -m id and an -o that names the input, and its --help gives molecule k the ids after molecule k-1 (dda777a) |
| F-20261202-356c | 2026-12-02 | 20261125-ssaiev-a468, 20261128-ssaiev-5f87, 20261128-ssaiev-f226 |  | The velocities of the chosen atoms are kept with their new ids, as LAMMPS does (the user's decision on 5f87), so no Velocities section is dropped; type labels in the bonded sections are read, and a bonded line that cannot be read stops the run (dda777a, 42a8ef6) |
