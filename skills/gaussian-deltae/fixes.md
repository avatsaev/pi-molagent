# Fixes: gaussian-deltae

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261202-0fba | 2026-12-02 | 20261202-ssaiev-87ac, 20261202-ssaiev-c1ec, 20261202-ssaiev-71a7, 20261202-ssaiev-908b, 20261202-ssaiev-d744, 20261202-ssaiev-464c, 20261202-ssaiev-f457 | ERROR: nope.xyz | a log read by gaussian-parse-output (geometry as given, route card, Link 0), a .com by read_gaussian_input with molio atoms, an .xyz by molio, inputs written by com_text; %mem/%nprocshared from the user, else the template, then the complex source (%nproc counts), none: --write stops; --method/--basis replace only the method/basis word; a missing file named with its reason |
