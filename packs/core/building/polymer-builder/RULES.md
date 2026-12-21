# polymer-builder: HEAD and TAIL

polymer-builder and every skill that builds a chain through it follow these rules.

- HEAD and TAIL, the two polymerization sites, come from the user: use the two ids the user gave in this conversation; otherwise ask, and wait for two integers:

  > I need the two polymerization sites as 1-based atom ids from `<monomer>`. Give HEAD and TAIL as two integers. Each may be the dangling terminal H at the site, or the heavy atom it is bonded to when that atom carries only one H.

- No tool finds them and none will be added. Take them from the user only, not from charges, atom order, bond orders, symmetry, an analysis, the file name or a polymer you recognise: a wrong pair builds with the expected counts and no overlap, and nothing catches it.
- An id of a heavy atom with two or three H (a CH2 or CH3 site): ask for the H to replace. Given the heavy atom, the script replaces the H that comes first in Python's set of its bonded atom ids, which need not be the lowest id (`references/details.md`).
- HEAD and TAIL must differ and lie between 1 and the monomer's atom count; otherwise ask again.
