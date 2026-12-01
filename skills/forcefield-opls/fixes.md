# Fixes: forcefield-opls

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261127-d8ce | 2026-11-27 | 20261127-ssaiev-3df8 |  | A17 uses opls-pipeline's pm6 example, rebuilt from correct bond labels, which passes verification |
| F-20261127-d3cd | 2026-11-27 | 20261127-ssaiev-62c6, 20261127-ssaiev-b085, 20261127-ssaiev-ccc5, 20261127-ssaiev-c069, 20261127-ssaiev-d649, 20261127-ssaiev-4162, 20261127-ssaiev-b8ba |  | Fragment options are never overridden by stand-ins, on molecules and chains; the deferred plan keeps them and redesign.py applies them; redesign.py accepts --force-fragment; REPORT.md reads the tidied layout and states the charges right; examples rebuilt with a current README; SKILL.md to the standard |
| F-20261201-8249 | 2026-12-01 | 20261127-ssaiev-2570, 20261201-ssaiev-c31d, 20261201-ssaiev-e42c |  | plan passes the builder's torsion default (180) and no --bond-length; the attempt loop of 09_run_pipeline.sh uses --torsion and --torsion-pattern and takes the first chain without FUSED pairs; lib/check_contacts.py reads its files with molio, elements from the type or else the atom name |
