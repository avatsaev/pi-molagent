# Fixes: gaussian-freq

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261202-f1a0 | 2026-12-02 | 20261202-ssaiev-6128, 20261202-ssaiev-3834, 20261202-ssaiev-cbb7, 20261202-ssaiev-608e |  | help texts write % as %%; %mem/%nprocshared from the user, else the template, then the log (%nproc counts), none: --write stops; the log read by gaussian-parse-output (as-given geometry), .com atoms by molio, inputs by gaussian_input.com_text; the check suggests gaussian-input-builder |
| F-20261202-00e8 | 2026-12-02 | 20261202-ssaiev-a298, 20261202-ssaiev-2db5, 20261202-ssaiev-5973, 20261202-ssaiev-5672, 20261202-ssaiev-2633, 20261202-ssaiev-c7fd, 20261202-ssaiev-2785, 20261202-ssaiev-db67 |  | a counterpoise or Guess=Fragment .com gets its whole charge line, --charge with it and such a route from a log stop; Geom=Connectivity without a table, Geom=Check/Guess=Read beside written coordinates and ModRedundant-only blocks left out with a note; ReadIsotopes before the basis/ECP/PCM blocks; --eps under a route without SCRF Read stops; Gen test by has_gen_basis |
| F-20261202-8055 | 2026-12-02 | 20261202-ssaiev-aa38, 20261202-ssaiev-8b04 |  | --eps or --scrf-read-line with an input written with coordinates stop, saying they take a checkpoint input under SCRF=(<model>,Read); a connectivity table under a route without Geom=Connectivity is left out, with a note |
| F-20261203-91d8 | 2026-12-03 | 20261203-ssaiev-808f |  | the same NOTE in place of the termination WARNING when the optimization completed; check gaussian-freq-15 |
