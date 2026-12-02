# Fixes: gaussian-tuned-omega

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261202-04da | 2026-12-02 | 20261202-ssaiev-29d6, 20261202-ssaiev-3848, 20261202-ssaiev-98f6, 20261202-ssaiev-40bf, 20261202-ssaiev-59dc, 20261202-ssaiev-05a5, 20261202-ssaiev-7701 |  | logs read by gaussian-parse-output as given (fix-imag: Standard orientation, gaussian-fix-imag's modes, choice, displacement), inputs by gaussian_input and molio, written by com_text; %mem/%nprocshared from the user, else the starting files, none: --write stops; the TDDFT command calls gaussian-tddft's excited_state.py, paths as given; no modes, a Z-matrix stop; only negative modes are imaginary |
