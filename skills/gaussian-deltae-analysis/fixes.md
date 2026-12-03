# Fixes: gaussian-deltae-analysis

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261202-1937 | 2026-12-02 | 20261202-ssaiev-a06d, 20261202-ssaiev-0716, 20261202-ssaiev-a8cf |  | route, thermochemistry and frequencies of a log read by gaussian-parse-output (the first route card, so an Opt Freq log no longer differs in its method/basis word from a single point of the same level; HPModes frequencies counted once); --help and the summary name gaussian-deltae and gaussian-fix-imag |
| F-20261202-4fab | 2026-12-02 | 20261202-ssaiev-9e4f |  | the SCF energy of a log is the whole system's (gaussian-parse-output system_scf_energies, a counterpoise log's fragment calculations left out); the counterpoise corrected energy and BSSE by parse_counterpoise |
| F-20261203-2045 | 2026-12-03 | 20261203-ssaiev-bbf8 |  | references/logs.md and the docstring: the last job or step decides the termination, the last complete Frequencies table is read |
