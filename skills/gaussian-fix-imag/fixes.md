# Fixes: gaussian-fix-imag

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261202-bcee | 2026-12-02 | 20261202-ssaiev-3b76, 20261202-ssaiev-865a, 20261202-ssaiev-ccd7 |  | the Gen check also matches method/Gen; every error one ERROR line; %mem/%nprocshared from the user, else the template, then the log, none: --write stops; the log read by gaussian-parse-output/molio in the frame of the modes, the template by gaussian_input, the input by com_text |
| F-20261202-c823 | 2026-12-02 | 20261202-ssaiev-745d |  | route_without_hash takes P/N/T as the print flag only as a word of its own |
| F-20261202-e298 | 2026-12-02 | 20261202-ssaiev-4f11, 20261202-ssaiev-d717, 20261202-ssaiev-18d8, 20261202-ssaiev-c57b |  | a route with IOp words gives the Opt step and a --Link1-- Freq step on the same %chk (Geom=AllCheck Guess=Read) that repeats them, %NoSave only there; a template's connectivity table and a later --Link1-- job are left out with a note; a Counterpoise= or Guess=Fragment route stops |
