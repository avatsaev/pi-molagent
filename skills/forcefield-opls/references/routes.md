# forcefield-opls: routes and checks

## Routes

`plan` picks the route and prints the reason.

| route | used for | method |
|---|---|---|
| WHOLE | ≤ 200 atoms; for a polymer, its basis oligomer (≥ 3 units, ≥ 150 atoms) when that fits, else the requested chain itself when it has ≤ 200 atoms; a 1-unit chain, and a chain of regio alt or random, is always the chain itself | one LigParGen run; a polymer basis is stored and the chain is built from it; a chain run itself stores nothing |
| STANDIN | a polymer chain of more than 200 atoms whose basis exceeds 200 atoms, or that is of regio alt or random; a molecule the fragmented design cannot cover; in both cases only when none of `--force-fragment`, `--max-fragment-atoms`, `--bridge-radius` is given | LigParGen runs of whole stand-ins (≤ 175 atoms, ≤ 106 heavy atoms, ≤ 490 AM1 valence orbitals): one unit or two units (a window of up to 5 ring-system blocks only where no unit piece fits), each side chain real or cut to CH3 after its first sp3 carbon. Every term is copied from a stand-in in which its atoms have identical surroundings out to ≥ 3 bonds. One stand-in serves all equivalent units and identical side chains. `plan` proves every term is matched before anything runs |
| FRAGMENTED | a single molecule > 200 atoms; a polymer basis when a fragment option is given | ≤ 170-atom fragments plus one bridge per cut, parameterized separately, stitched. Bridge radii 8 to 3 are tried and the largest that passes preflight (every atom, bond and angle covered, every fragment within the size limit) is used; when none passes, several smaller bridges cover the molecule |
| REUSE | a chain of 2 or more units of regio ht whose basis is stored in `<monomer>.oplsff/` with the same HEAD, TAIL and styles; a basis names each unit after the unit at the same place, which holds for units joined head to tail only | no LigParGen |
| DEFERRED | a chain built with overlapping atoms | the job relaxes it, then decides the route on the relaxed chain with the plan's fragment options |

A fragment option that cannot be met stops `plan` with `NEEDS_INPUT`, the reason for every radius tried and the option to drop (`--force-fragment` of a chain, `--max-fragment-atoms`, `--bridge-radius`). On the DEFERRED route `plan` exits 0 and the job checks the options on the relaxed chain: one that cannot be met ends the run `FAILED`, with the reason for every radius tried in `logs/redesign.log` (`test/skills/forcefield-opls/check.mjs`, forcefield-opls-2 and -3).

Fragments keep every ring whole. A molecule no ring-free design or stand-in covers stops `plan` with `NEEDS_INPUT`, naming each ring bond the covering design cuts; on the user's yes, `plan` with `--allow-ring-cuts` uses that design, each cut ring opened and capped with H in its fragment, the terms near each cut taken from a fragment in which the ring is whole (`test/skills/forcefield-opls/check.mjs`, forcefield-opls-ring-1 and -2, on `test/skills/fixtures/tri_cyclo_C40.mol2`).

## Checks of final.lmp

A term the coefficients do not cover stops the build before `final.lmp` is written, naming the term by its atoms: `finalize.py` exits 3 on the WHOLE route and for a chain built from a stored basis, 1 on the FRAGMENTED route, `polymer.py assemble` exits 2. Only `finalize.py --zero-fill-missing`, given by the user, writes such terms as zero, and verification then fails. Each stand-in's LigParGen charges add up to its formal charge within 0.001 e, and each fragment's to the formal charge LigParGen read from it, or the run ends `FAILED`, naming the stand-in or fragment, both totals and the logs that hold them (`test/skills/forcefield-opls/check.mjs`, forcefield-opls-18 and -21).

Every run checks `final.lmp`: atom count, required sections, one improper per atom with three neighbours, no isotope-rounded masses, charges summing to the net formal charge within 0.001 e with H positive and O, F negative, no unmatched terms, atoms inside the box, improper centre first, no duplicate impropers. The WHOLE route also matches LigParGen's own LAMMPS file instance by instance.

A charge leftover of at most 0.5 e ends the run `NEEDS_DECISION`; `neutralize` spreads it evenly over every atom after the user's yes and checks again. A larger leftover, or any other failed check, ends it `FAILED`, with the deliverables renamed `*.QUARANTINE`.
