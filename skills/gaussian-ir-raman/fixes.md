# Fixes: gaussian-ir-raman

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261202-8920 | 2026-12-02 | 20261202-ssaiev-86ad, 20261202-ssaiev-fd1f, 20261202-ssaiev-200d, 20261202-ssaiev-1932, 20261202-ssaiev-e414, 20261202-ssaiev-9b5a, 20261202-ssaiev-724c |  | a field Gaussian printed as ************ stays on its own mode (an IR or frequency one stops); R/U/RO stripped from HF; a given --scaling-db is the only database; 'has no entries' for an empty one; every user mistake one ERROR line, every number option finite; --help names the database; the log read by gaussian-parse-output's read_text; SKILL.md to the standard + references/spectrum.md |
| F-20261202-8960 | 2026-12-02 | 20261202-ssaiev-c662, 20261202-ssaiev-88ae |  | the route is the one that starts at the last line beginning with '#', read by gaussian-parse-output's parse_route_cards: a route Gaussian wrapped at 70 columns joined as it cut it, an archive line ended at its first backslash |
