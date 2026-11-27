# Fixes: polymer-builder

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261125-3fbe | 2026-11-25 | 20261125-ssaiev-e4eb, 20261125-ssaiev-a9c9, 20261125-ssaiev-cd4f |  | SKILL.md rewritten to the skill standard: --write-data and the overlap rule documented; --junction-dihedral help corrected for syn |
| F-20261126-0f4a | 2026-11-26 | 20261126-ssaiev-c5ad, 20261126-ssaiev-a9ee, 20261126-ssaiev-be85, 20261125-ssaiev-11b9, 20261126-ssaiev-fc92, 20261126-ssaiev-dea2 |  | Each unit is placed along the C-H bonds it replaces, so junction bonds and angles are exact for every regio; vinyl tacticity by mirroring units; elements read in exact case; junction bond length and dihedral by junction type; junction check in the log; grid overlap check; example monomer with aromatic bond labels; relaxation through structure-convert --minimize |
| F-20261127-060c | 2026-11-27 | 20261127-ssaiev-5115 |  | The --help describes the monomer argument as the repeat unit in a .mol2 file |
