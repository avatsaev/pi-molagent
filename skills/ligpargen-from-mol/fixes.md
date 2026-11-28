# Fixes: ligpargen-from-mol

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261127-348b | 2026-11-27 | 20261127-ssaiev-148e, 20261127-ssaiev-cdd0 | Atoms (incl H): 6 | mol_to_smiles.sh counts the atoms with the implicit H; the size step adds heavy atoms and valence orbitals with the measured limits; SKILL.md to the standard |
