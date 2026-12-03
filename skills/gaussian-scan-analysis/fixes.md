# Fixes: gaussian-scan-analysis

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261201-c575 | 2026-12-01 | 20261201-ssaiev-1434, 20261201-ssaiev-0f05 |  | geometries and xyz through molio; the coordinate column of a one-log scan from its scan line; SKILL.md says what the script does |
| F-20261202-3de8 | 2026-12-02 | 20261202-ssaiev-de10, 20261202-ssaiev-299a |  | SCF energies, termination (the last job step), optimization flags, frequencies and thermochemistry through gaussian-parse-output; --help names gaussian-scan |
| F-20261202-7852 | 2026-12-02 | 20261202-ssaiev-38af, 20261202-ssaiev-fe68 |  | a counterpoise log's point energy is the full system's SCF energy, not a fragment's, and a one-log scan reads each point's counterpoise-corrected energy and BSSE |
| F-20261202-e485 | 2026-12-02 | 20261202-ssaiev-6b76, 20261202-ssaiev-f904 |  | a counterpoise scan's profile (relative energies, minimum, maximum, barrier, energy_found, min/max geometry, comparison tables) is its corrected energy, named in the tables; raw_interaction_Ha is the full system's SCF energy minus the fragments' in their own basis (NA for a post-SCF job); corrected energy and BSSE through gaussian-parse-output |
