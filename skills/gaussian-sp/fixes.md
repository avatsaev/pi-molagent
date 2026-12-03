# Fixes: gaussian-sp

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261202-90ae | 2026-12-02 | 20261202-ssaiev-0972, 20261202-ssaiev-77a3, 20261202-ssaiev-d293 |  | help texts write % as %%; %mem/%nprocshared from the user, else the starting .com, then the log (%nproc counts), none: --write stops; the log read by gaussian-parse-output (as-given geometry), .com atoms by molio, inputs written by gaussian_input.com_text |
| F-20261202-ee6d | 2026-12-02 | 20261202-ssaiev-4dae, 20261202-ssaiev-5f48, 20261202-ssaiev-a9c1, 20261202-ssaiev-68e8, 20261202-ssaiev-d452, 20261202-ssaiev-f721, 20261202-ssaiev-d5ff |  | a counterpoise or Guess=Fragment .com gets its whole charge line (read with fragments=True), --charge with it and such a route from a log stop; Geom=Connectivity without a written table, Geom=Check/Guess=Read beside written coordinates and ModRedundant-only blocks are left out with a note; --eps replaces the source's SCRF Read block; the checkpoint Gen test is gaussian_input.has_gen_basis |
| F-20261202-0c33 | 2026-12-02 | 20261202-ssaiev-ebdc |  | a connectivity table as the first block of a source whose route has no Geom=Connectivity is left out, with a note (gaussian-scan's and gaussian-deltae's rule) |
| F-20261203-e147 | 2026-12-03 | 20261203-ssaiev-3736 |  | an Opt Freq log whose optimization completed and whose last step or job did not end normally gives a NOTE and the input, with a SKILL.md row: tell the user and go on; check gaussian-sp-13 |
