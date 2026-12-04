# Fixes: dft-charges-v2

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261201-e3f2 | 2026-12-01 | 20261201-ssaiev-9306, 20261201-ssaiev-dc86, 20261201-ssaiev-86b9, 20261201-ssaiev-9c58, 20261201-ssaiev-7c22, 20261201-ssaiev-00e3, 20261201-ssaiev-4360, 20261201-ssaiev-5d18, 20261128-ssaiev-a967 |  | One script, dft_charges.py (pick, com, job, check, apply, split, sidecar), on molio (replace_charges added), gaussian-parse-output's cm5_rows (added) and lib/molagent_runner (preflight added); apply matches the log by position or through --com and charges --target files by the bond graph, using the geometry for equivalent atoms; SKILL.md to the standard |
| F-20261203-55e3 | 2026-12-03 | 20261201-ssaiev-33ce |  | Step 7 names as sidecar targets the files that number the units, polymer-builder's mol2 and forcefield-opls's final.lmp, and a Results row sends the target has units [1] stop of a mol2 with one substructure to final.lmp |
