# Fixes: gaussian-input-builder

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261201-ccdc | 2026-12-01 | 20261201-ssaiev-c70f, 20261201-ssaiev-384d, 20261201-ssaiev-98de |  | the input text in gaussian_input.py for every gaussian skill; resources only from the user; unknown jobs, scans and nameless solvents stop; no --interactive |
| F-20261202-0ce7 | 2026-12-02 | 20261202-ssaiev-a766 |  | strip_route_hash takes P/N/T as the print flag only as a word of its own ('# pop=', '# PBE1PBE', '#TD=' keep their first word) |
| F-20261202-6e40 | 2026-12-02 | 20261202-ssaiev-8475 | Could not find Gaussian route section | read_gaussian_input skips '!' comment lines before the route |
