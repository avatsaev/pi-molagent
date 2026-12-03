# Fixes: gaussian-structure-check

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261201-a436 | 2026-12-01 | 20261201-ssaiev-b04e, 20261201-ssaiev-fb43 |  | structure files through molio, covalent radii from molio and valences in the skill (no RDKit dependence), RDKit only for SMILES, no numpy or networkx |
| F-20261202-02cc | 2026-12-02 | 20261202-ssaiev-bb4c |  | with --state the charge and multiplicity the file does not carry are the user's: Confirm q/m? is False and the confirmation message goes; check gaussian-structure-check-3 |
