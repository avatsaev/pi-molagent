# Fixes: gaussian-adiabatic-ip-ea

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261202-fec9 | 2026-12-02 | 20261202-ssaiev-9179, 20261202-ssaiev-454e, 20261202-ssaiev-4cfe, 20261202-ssaiev-42f5, 20261202-ssaiev-d46e, 20261202-ssaiev-fbd1, 20261202-ssaiev-80d5 |  | the neutral log read by gaussian-parse-output (its first route card joined as Gaussian cut it, the geometry as given), energies by parse_scf_energies, a template by gaussian_input, inputs written by com_text; %mem/%nprocshared from the user, else the template, then the log (%nproc counts), none: stop; ERROR lines for tracebacks; a WARNING for each unfinished log; SKILL.md to the standard |
