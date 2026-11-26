---
name: polymer-builder
description: Build the structure of a linear polymer (N repeat units, M parallel chains) from one monomer .mol2, .data or .lmp and the user's HEAD and TAIL atom ids, with regiochemistry, tacticity, junction dihedral, junction bond length and chain spacing; writes polymer.mol2 with coordinates and bonds, no force field. Use when the user says create a tetramer, build a 5-mer, make a polymer from this monomer, just the structure, or coordinates only. Not for a chain ready to simulate, ready for LAMMPS, with a force field or parameterized (use forcefield-opls, which builds the chain itself).
---

# polymer-builder

Builds `<outdir>/polymer.mol2`: N repeat units joined at HEAD and TAIL, copied into M parallel chains, with constructed (not minimized) coordinates and no force field.

## Inputs

| input | from | default |
|---|---|---|
| `<monomer>`: the monomer, `.mol2` (`@<TRIPOS>ATOM` and `@<TRIPOS>BOND`) or LAMMPS `atom_style full` `.data`/`.lmp` | file | — |
| `<head>`, `<tail>`: 1-based atom ids of the two polymerization sites, each the terminal H at the site or the heavy atom bonded to it | user | — |
| `<n>`: repeat units per chain | user | — |
| `<m>`: number of chains | user | 1 |
| `<regio>`, `<tacticity>`, `<dihedral>`: step 3 | user | ht, iso, 0 |
| `<bond_length>`: junction bond length in Å | default | 1.54; asked in step 5 when the junction is not C–C |
| `<spacing>`: distance between chains in Å | default | 12.0; 35 from step 4 |
| `<outdir>`: a new folder inside the monomer's folder, e.g. `pm6/pm6.mol2` → `pm6/pm6_5mer/` | default | — |

## Steps

1. Check that `<monomer>` ends in `.mol2`, `.data` or `.lmp`; for any other file ask the user for one of these. List its elements, for a `.mol2`:

   ```bash
   awk '/@<TRIPOS>ATOM/{f=1;next} /^@<TRIPOS>/{f=0} f && NF>=6 {split($6,s,"."); print s[1]}' <monomer> | sort -u
   ```

   For a `.data` or `.lmp`, read the masses with `sed -n '/^Masses/,/^Atoms/p' <monomer>`. Every element must be H, C, N, O, F, P, S, Cl, Br, I, Si or B (a mass within 0.1 amu of one of them). Any other element: report it and stop; the script mis-types it without a warning (`references/details.md`).
2. HEAD and TAIL: use the two ids the user gave in this conversation; otherwise ask, and wait for two integers:

   > I need the two polymerization sites as 1-based atom ids from `<monomer>`. Give HEAD and TAIL as two integers. Each may be the dangling terminal H at the site, or the heavy atom it is bonded to.

   Take them from the user only, not from charges, atom order, bond orders, symmetry, an analysis, the file name or a polymer you recognise: a wrong pair builds with the expected counts and no overlap, and nothing catches it. HEAD and TAIL must differ and lie between 1 and the monomer's atom count; otherwise ask again.
3. Set the options from the user's words:

   | the user said | option |
   |---|---|
   | a chain length | `--n-monomers <n>`; none given: ask "How many repeat units (integer N ≥ 1)?" |
   | a number of chains | `--n-chains <m>`; none given: 1 |
   | regioregular, head-to-tail, rr-, or nothing | `--regio ht` |
   | alternating TT/HH | `--regio alt` |
   | regiorandom, random regio, synthetic defects | `--regio random` |
   | isotactic, or nothing | `--tacticity iso` |
   | syndiotactic | `--tacticity syn` |
   | atactic | `--tacticity atac` |
   | a junction dihedral | `--junction-dihedral <dihedral>`; none given: 0 |

   `alt` and `random` differ from `ht` only when the HEAD and TAIL sites are chemically different; for equivalent sites use `--regio ht`.
4. Only when `<m>` > 1, measure the side-chain arms with structure-analyze:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/structure-analyze/scripts/describe_molecule.py <monomer> --json | python3 -c "import json, sys; a = json.load(sys.stdin)['structure']['sidechain_arm_sizes'] or [0]; print('arms =', a, ' longest =', max(a))"
   ```

   Longest arm of 5 or more heavy atoms (PM6 prints `arms = [5, 3, 5, 3, 5, 3, 5, 3]  longest = 5`): `<spacing>` = 35. The command fails or finds no arms: keep 12.0.
5. Build. The script is standard-library Python and runs on the login node.

   ```bash
   mkdir -p <outdir> && python3 $MOLAGENT_PKG_ROOT/skills/polymer-builder/scripts/build_polymer.py <monomer> \
       --head <head> --tail <tail> --n-monomers <n> --n-chains <m> \
       --regio <regio> --tacticity <tacticity> --junction-dihedral <dihedral> \
       --bond-length <bond_length> --inter-chain-spacing <spacing> \
       --overlap-threshold 0.9 --seed 42 \
       --output-prefix <outdir>/polymer 2>&1 | tee <outdir>/build.log
   ```

   Give all four of `--head`, `--tail`, `--n-monomers` and `--output-prefix`; a missing one makes the script wait for keyboard input. `--output-prefix` is a path without extension. Add `--write-data` only when the user asks for the `.data` file too. Then read the log:
   - `# junction atoms:` names an atom other than C: ask "What junction bond length in Å should I use for a `<el1>`–`<el2>` bond?", set `--bond-length` to the answer and build again.
   - `# polymer type: CONJUGATED` and the user named no dihedral: keep 0 and write "Junction dihedral 0 deg (default)." once in the report.
6. Check the counts:

   ```bash
   grep -E "^# (input|sanity|monomer|junction atoms|polymer type|tacticity requested):|^# regio=|ok=(True|False)|both files agree|inconsistency|component" <outdir>/build.log
   ```

   The log must show `ok=True` and `#   OK: both files agree and match the expected topology.`; otherwise see Results. With A atoms and B bonds in the monomer, each chain has A × N − 2 × (N − 1) atoms and B × N − 2 × (N − 1) + (N − 1) bonds, and the files hold M disconnected components of that many atoms.
7. Check the overlaps:

   ```bash
   grep -E "overlap check|atom pair\(s\) within|overlap classes" <outdir>/build.log
   ```

   `# overlap check: no atoms closer than 0.9 Å`: go to step 8. `# WARNING: <n> atom pair(s) within 0.9 Å`: report the count, the `# overlap classes:` line and this text, then stop:

   > `<n>` overlapping pairs. Relax before use: `lammps.sh plan <outdir>/polymer.mol2 <outdir>/relax --mode relax`, then `lammps.sh run <outdir>/relax`.

   The geometry is constructed and unminimized, so relaxation removes the overlaps; keep the dihedral, spacing and seed of the build.
8. Report the path of `polymer.mol2` (and of `polymer.data` with `--write-data`) and the overlap verdict. Run another skill only when the user asks.

## Results

| printed | next action |
|---|---|
| `ok=True` and `#   OK: both files agree and match the expected topology.` | step 7 |
| `ok=False`, `# WARNING: atom or bond count mismatch — check logic` or `#   WARNING: inconsistency — inspect the output files.` | stop and keep the files from further use; report the actual and expected atom and bond counts and the component count. A component count other than `<m>` means a junction bond is missing |
| `# overlap check: no atoms closer than 0.9 Å` | step 8 |
| `# WARNING: <n> atom pair(s) within 0.9 Å` and `# overlap classes:` | step 7 |
| the run waits at `HEAD atom id (1-based) ?`, `TAIL atom id (1-based) ?`, `number of monomers ?` or `output path without extension` | stop it; build again with all four required options |
| `Unknown extension: <ext>. Use .mol2 or .data/.lmp` | ask the user for a `.mol2`, `.data` or `.lmp` monomer |
| `ERROR: head and tail resolve to the same heavy atom`, `RuntimeError: HEAD and TAIL parents coincide — cannot build` or `KeyError: <id>` | step 2: ask for two different sites whose ids exist in the monomer |
| `RuntimeError: atom <id> has no bonded H` | the monomer has no terminal H at that site, or the id is wrong: step 2, ask for the capped monomer or the right site |
| `RuntimeError: atom <id> is H but has no heavy neighbor` or `RuntimeError: no reference neighbor found` | stop and report the message: the bond section does not connect that H (report the bond record; the file stays as it is), or a junction atom has no neighbor besides its H (the monomer is not supported) |
| `No such file or directory` for a path under `$MOLAGENT_PKG_ROOT` | `MOLAGENT_PKG_ROOT` is unset: stop; the user runs `/molagent:init --global`, then `/molagent:doctor` |
| `invalid int value: ''` | an option was left empty: fill it and build again |
| a `# X` comment in `Masses`, or an element outside step 1's list | report the atom type and stop |
| output named `<name>.mol2.mol2` | `--output-prefix` had an extension: build again with a path without extension |

## Options

| option | default | meaning |
|---|---|---|
| `--head`, `--tail`, `--n-monomers` | — | HEAD and TAIL atom ids (step 2); repeat units per chain |
| `--n-chains` | 1 | chains, side by side along +x |
| `--regio ht\|alt\|random` | ht | `ht`: all head-to-tail · `alt`: every other unit flipped, so TT and HH junctions alternate · `random`: each unit flipped with 50 % probability |
| `--tacticity iso\|syn\|atac` | iso | rotation of each unit about the junction bond. `iso`: every junction at `--junction-dihedral` · `syn`: alternately `--junction-dihedral` and `--junction-dihedral` + 180° · `atac`: random in [0, 360°) |
| `--junction-dihedral` | 0.0 | junction dihedral in degrees; 0 = coplanar |
| `--bond-length` | 1.54 | junction bond length in Å (C–C single bond) |
| `--inter-chain-spacing` | 12.0 | distance between chains in Å |
| `--overlap-threshold` | 0.9 | atom pairs closer than this many Å are reported |
| `--print-all-overlaps` | off | list every overlapping pair instead of the first 10 |
| `--seed` | 42 | random seed for `--tacticity atac` and `--regio random` |
| `--output-prefix` | — | output path without extension; writes `<prefix>.mol2` |
| `--write-data` | off | also write `<prefix>.data` |

## Outputs

| file | content |
|---|---|
| `<outdir>/polymer.mol2` | the chains; format in `references/details.md` |
| `<outdir>/polymer.data` | only with `--write-data`: LAMMPS `atom_style full`, atoms and bonds, no coefficients |
| `<outdir>/build.log` | the script's report: options, junction atoms, polymer type, junction tally, counts, overlaps |

## Limits

| cannot do | use instead |
|---|---|
| a force field or a LAMMPS data file to simulate | forcefield-opls: `opls.sh plan <monomer> <outdir> --head <head> --tail <tail> --n-monomers <n>` |
| relax the geometry | lammps-run `--mode relax` |
| charges for production: each unit keeps the monomer's charges and the removed junction H take theirs, so the chain total is not an integer | dft-charges-v2 or forcefield-opls |
| copolymers, branched or cross-linked chains, other end groups | none: tell the user the skill builds a homopolymer from one repeat unit |
| find HEAD and TAIL | the user |
| find rings or side chains | structure-analyze |
| crystal packing or a polymorph search | polymer-csp |
| fill a box with chains or solvent; 2-D or 3-D packing | one chain here, forcefield-opls, then solvent-pack and merge-data |
| a periodic chain bonded through the box; elements other than those of step 1 | none |
| more than 10000 atoms in total, A × N − 2 × (N − 1) per chain times M, at speed | a smaller N or M, or a batch job |
