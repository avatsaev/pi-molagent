# forcefield-opls: routes and checks

## Routes

`plan` picks the route and prints the reason.

| route | used for | method |
|---|---|---|
| WHOLE | ≤ 200 atoms; for a polymer, its basis oligomer (≥ 3 units, ≥ 150 atoms) when that fits | one LigParGen run; a polymer basis is stored and the chain is built from it |
| STANDIN | a polymer whose basis exceeds 200 atoms; a molecule the fragmented design cannot cover; in both cases only when none of `--force-fragment`, `--max-fragment-atoms`, `--bridge-radius` is given | LigParGen runs of whole stand-ins (≤ 175 atoms, ≤ 106 heavy atoms, ≤ 490 AM1 valence orbitals): one unit or two units (a window of up to 5 ring-system blocks only where no unit piece fits), each side chain real or cut to CH3 after its first sp3 carbon. Every term is copied from a stand-in in which its atoms have identical surroundings out to ≥ 3 bonds. One stand-in serves all equivalent units and identical side chains. `plan` proves every term is matched before anything runs |
| FRAGMENTED | a single molecule > 200 atoms; a polymer basis when a fragment option is given | ≤ 170-atom fragments plus one bridge per cut, parameterized separately, stitched. Bridge radii 8 to 3 are tried and the largest that passes preflight (every atom, bond and angle covered, every fragment within the size limit) is used; when none passes, several smaller bridges cover the molecule |
| REUSE | a polymer stored in `<monomer>.oplsff/` with the same HEAD, TAIL, regio and styles | no LigParGen |
| DEFERRED | a chain built with overlapping atoms | the job relaxes it, then decides the route on the relaxed chain with the plan's fragment options |

A fragment option that cannot be met stops `plan` with `NEEDS_INPUT` and the reason for every radius tried.

## Checks of final.lmp

Every run checks `final.lmp`: atom count, required sections, one improper per atom with three neighbours, no isotope-rounded masses, charges summing to the net formal charge within 0.001 e with H positive and O, F negative, no unmatched terms, atoms inside the box, improper centre first, no duplicate impropers. The WHOLE route also matches LigParGen's own LAMMPS file instance by instance.

A charge leftover of at most 0.5 e ends the run `NEEDS_DECISION`; `neutralize` spreads it evenly over every atom after the user's yes and checks again. A larger leftover, or any other failed check, ends it `FAILED`, with the deliverables renamed `*.QUARANTINE`.
