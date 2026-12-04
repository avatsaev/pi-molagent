# Fixes: gaussian-tddft-analysis

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261202-0edc | 2026-12-02 | 20261202-ssaiev-db0b, 20261202-ssaiev-bfa2, 20261202-ssaiev-2360, 20261202-ssaiev-b437, 20261202-ssaiev-d36a, 20261202-ssaiev-851f, 20261202-ssaiev-65ef |  | the route echo joined as Gaussian cuts it and an archive line ended at its backslash; the states and tables of the last TD step only; E(CIS/TDA) read; an unfinished TD or GS optimization flagged (gaussian-parse-output); file-not-found and --hwhm-ev messages; the GS SCF energy by gaussian-parse-output |
| F-20261203-36c3 | 2026-12-03 | 20261202-ssaiev-6e5b | HOMO/LUMO labels use alpha-electron indexing and should be checked manually | the open-shell warning says its alpha and beta transitions (50A -> 51A) are not read, instead of naming HOMO/LUMO labels it never writes; check gaussian-tddft-analysis-8 |
