# Fixes: gaussian-tddft

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261202-9c5d | 2026-12-02 | 20261202-ssaiev-a78b, 20261202-ssaiev-6bae, 20261202-ssaiev-61de, 20261202-ssaiev-56da |  | a .com read by gaussian-input-builder with its atoms by molio; the log by gaussian-parse-output (as-given geometry); inputs by com_text; %mem/%nprocshared from the user or the source, none: --write stops; messages name gaussian-fix-imag and gaussian-input-builder |
| F-20261202-b4fd | 2026-12-02 | 20261202-ssaiev-599c, 20261202-ssaiev-433b, 20261202-ssaiev-27c8, 20261202-ssaiev-9509, 20261202-ssaiev-4a84, 20261202-ssaiev-bfdd, 20261202-ssaiev-6990, 20261202-ssaiev-844b, 20261202-ssaiev-b776 |  | optfreq with IOp words: the Opt step and a --Link1-- Freq step (Geom=AllCheck Guess=Read) repeating them; left out with a note: Geom=Connectivity without a table, Geom=Check/Guess=Read with coordinates, a table under no Geom=Connectivity, ModRedundant lines, the PCM block with --eps, a later --Link1-- job; a fragment .com gets its whole charge line; such a route without Fragment= atoms stops |
| F-20261203-8290 | 2026-12-03 | 20261203-ssaiev-8705 |  | references/jobs.md: the last job's geometry, the last complete Frequencies table |
