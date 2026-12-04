---
name: polymer-builder
description: Build the structure of one linear polymer chain of N repeat units from one monomer and the user's HEAD and TAIL atom ids, with the orientation of the units, the torsion at each junction (one value, or random syn and anti for conjugated rings), tacticity at backbone stereocentres and the junction bond length; writes polymer.mol2 with coordinates and bonds and no force field. Use when the user says create a tetramer, build a 5-mer, make a polymer from this monomer, just the structure, or coordinates only. Not for a chain with a force field, ready for LAMMPS (use forcefield-opls).
---

# polymer-builder

Builds `<outdir>/polymer.mol2`: one chain of N repeat units joined at HEAD and TAIL, with constructed (not minimized) coordinates and no force field.

## Inputs

| input | from | default |
|---|---|---|
| `<monomer>`: the repeat unit; a `.mol2` needs its `@<TRIPOS>ATOM` and `@<TRIPOS>BOND` sections | file | — |
| `<monomer_mol2>`: `<monomer>` when it is a `.mol2`, else `<outdir>/monomer.mol2` of step 1 | run | — |
| `<head>`, `<tail>`: 1-based atom ids of the two polymerization sites, each the terminal H at the site, or the heavy atom bonded to it when that atom has one H | user | — |
| `<n>`: number of repeat units | user | — |
| `<regio>`, `<torsion>`, `<pattern>`, `<tacticity>`: step 3 | user | ht, 180°, same, iso |
| `<bond_length>`: junction bond length in Å | default | 1.48 (sp2–sp2), 1.51 (sp2–sp3), 1.54 (sp3–sp3); asked in step 4 when the junction is not C–C |
| output formats besides `.mol2` | user | the monomer's format when it is not `.mol2` |
| `<outdir>`: a new folder inside the monomer's folder, e.g. `pm6/pm6.mol2` → `pm6/pm6_5mer/` | default | — |

## Steps

1. A `<monomer>` that is not a `.mol2`: convert it with structure-convert and build from `<outdir>/monomer.mol2`; the atom order stays, so HEAD and TAIL keep their ids. The monomer needs its bonds: act on structure-convert's Results.

   ```bash
   mkdir -p <outdir> && python3 $MOLAGENT_PKG_ROOT/skills/structure-convert/scripts/convert.py <monomer> <outdir>/monomer.mol2
   ```

2. HEAD and TAIL: use the two ids the user gave in this conversation; otherwise ask, and wait for two integers:

   > I need the two polymerization sites as 1-based atom ids from `<monomer>`. Give HEAD and TAIL as two integers. Each may be the dangling terminal H at the site, or the heavy atom it is bonded to when that atom carries only one H.

   An id of a heavy atom with two or three H (a CH2 or CH3 site): ask for the H to replace. Given the heavy atom, the script replaces the H that comes first in Python's set of its bonded atom ids, which need not be the lowest id (`references/details.md`). Take them from the user only, not from charges, atom order, bond orders, symmetry, an analysis, the file name or a polymer you recognise: a wrong pair builds with the expected counts and no overlap, and nothing catches it. HEAD and TAIL must differ and lie between 1 and the monomer's atom count; otherwise ask again.
3. Set the options from the user's words:

   | the user said | option |
   |---|---|
   | a chain length | `--n-monomers <n>`; none given: ask "How many repeat units (integer N ≥ 1)?" |
   | regioregular, head-to-tail, rr-, or nothing | `--regio ht` |
   | alternating TT/HH | `--regio alt` |
   | regiorandom, random regio, synthetic defects | `--regio random` |
   | a torsion, dihedral or angle between units, syn (0) or anti (180) | `--torsion <torsion>` |
   | random torsions, random syn and anti | `--torsion-pattern random` |
   | isotactic, syndiotactic, atactic | `--tacticity iso`, `syn`, `atac` |

   `alt` and `random` differ from `ht` only when the HEAD and TAIL sites are chemically different; for equivalent sites use `--regio ht`. The torsion's four atoms and the polymer types are in `references/details.md`.
4. Build. The script is standard-library Python and runs on the login node.

   ```bash
   mkdir -p <outdir> && set -o pipefail && python3 $MOLAGENT_PKG_ROOT/skills/polymer-builder/scripts/build_polymer.py <monomer_mol2> \
       --head <head> --tail <tail> --n-monomers <n> --regio <regio> --seed 42 \
       --output-prefix <outdir>/polymer 2>&1 | tee <outdir>/build.log; echo "BUILD_EXIT=$?"
   ```

   Add `--torsion`, `--torsion-pattern`, `--tacticity` and `--bond-length` when step 3 or the user set them. Give all four of `--head`, `--tail`, `--n-monomers` and `--output-prefix`; a missing one makes the script wait for keyboard input. `--output-prefix` is a path without extension. Then read the log:
   - `# junction atoms:` names an atom other than C: ask "What junction bond length in Å should I use for a `<el1>`–`<el2>` bond?", set `--bond-length` to the answer and build again.
   - `# backbone stereocentres: atom …` and the user named no tacticity: ask "The backbone has stereocentres (atoms `<ids>`): isotactic, syndiotactic or atactic? The chain is built isotactic." On syndiotactic or atactic, build again with `--tacticity syn` or `atac`.
   - Report the `# junction bond:` and `# building:` values the user did not set, as the defaults.
5. Check the counts:

   ```bash
   grep -E "^# (input|sanity|monomer|junction atoms|junction check|polymer type|backbone stereocentres|tacticity|NOTE)|^# regio=|ok=(True|False)|matches the expected|inconsistency|component" <outdir>/build.log
   ```

   The log must show `ok=True` and `#   OK: the .mol2 file matches the expected topology.`, and for N ≥ 2 `(OK)` at the end of `# junction check:`; otherwise see Results. With A atoms and B bonds in the monomer, the chain has A × N − 2 × (N − 1) atoms and B × N − 2 × (N − 1) + (N − 1) bonds, in one connected component.
6. Check the close contacts:

   ```bash
   grep -E "close contacts|^ {4}(FUSED|CLASH) |more (FUSED|CLASH)" <outdir>/build.log
   ```

   `# close contacts: none`: go to step 7. `# WARNING: close contacts: <f> FUSED …, <c> CLASH …`: FUSED pairs sit at bonding distance, CLASH pairs inside 70 % of van der Waals contact; each line below names the two chain atoms, their distance, and the monomer atom and unit of each, closest first. Ask the user, with the two counts and the closest pair, whether to relax the chain now with OpenBabel UFF (a batch job of up to 4 h) or keep the built geometry. To relax, follow structure-convert's Results:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/structure-convert/scripts/convert.py <outdir>/polymer.mol2 <outdir>/polymer_relaxed.mol2 --minimize
   ```

   `STATE=DONE`, or the answer `use it`: the relaxed chain replaces the built one, `mv <outdir>/polymer_relaxed.mol2 <outdir>/polymer.mol2`. `discard it`: delete `<outdir>/polymer_relaxed.mol2`. Relaxation moves the atoms, so the relaxed chain's torsions are UFF's, not `--torsion`. A chain kept with contacts goes into the report with "`<f>` FUSED and `<c>` CLASH pairs, the closest `<d>` Å between unit `<u1>` and unit `<u2>`; relax before use".
7. Write the other formats: each one the user asked for, and the monomer's format when it was not `.mol2`. Act on the result as structure-convert's Results say.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/structure-convert/scripts/convert.py <outdir>/polymer.mol2 <outdir>/polymer.<ext>
   ```

8. Report the paths of `polymer.mol2` and the other formats, the polymer type, the torsion and tacticity built, and the contact verdict: none, relaxed, or kept with the line of step 6. Run another skill only when the user asks.

## Results

| printed | next action |
|---|---|
| `BUILD_EXIT=0` | steps 5 and 6 |
| `# NOTE: --tacticity <t> has no effect: the backbone has no stereocentre` | tell the user: the polymer has no tacticity; the chain is built as asked otherwise |
| `ERROR: --torsion-pattern random needs both junction atoms sp2` (exit 1) | tell the user: random syn and anti exist for conjugated ring junctions only; build with one `--torsion` |
| `# junction check: … (WARNING)` (exit 0) | stop and keep the file from further use; report the line: a junction bond length or angle came out other than built |
| `ok=False`, `# WARNING: atom or bond count mismatch — check logic` or `#   WARNING: inconsistency — inspect the output file.` (exit 0) | stop and keep the file from further use; report the actual and expected atom and bond counts and the component count. More than one component means a junction bond is missing |
| the run waits at `HEAD atom id (1-based) ?`, `TAIL atom id (1-based) ?`, `number of monomers ?` or `output path without extension`, or stops there with `EOFError: EOF when reading a line` (exit 1) | stop it; build again with all four required options |
| `Unknown extension: <ext>. Use a .mol2 monomer; structure-convert converts other formats.` (exit 1) | step 1 |
| `ERROR: head and tail resolve to the same heavy atom` or `KeyError: <id>` (exit 1) | step 2: ask for two different sites whose ids exist in the monomer |
| `RuntimeError: atom <id> has no bonded H` (exit 1) | the monomer has no terminal H at that site, or the id is wrong: step 2, ask for the capped monomer or the right site |
| `RuntimeError: atom <id> is H but has no heavy neighbor` or `RuntimeError: no reference neighbor found` (exit 1) | stop and report the message: the bond section does not connect that H (report the bond record; the file stays as it is), or a junction atom has no neighbor besides its H (the monomer is not supported) |
| `ValueError: zero vector` (exit 1) | stop and report: two atoms the build lines up sit at one position (the HEAD and TAIL heavy atoms, or a junction H on its heavy atom); the file stays as it is |
| `ERROR: cannot tell the hybridization of junction atom <id> (…)` (exit 1) | stop and report the line: the junction carbon's type carries no hybridization (a bare `C`, as structure-convert writes it) and it has neither four bonded atoms nor three in a plane: an H or a bond is missing at that site, or the carbon's geometry is distorted; ask the user for a complete, undistorted monomer or one with SYBYL atom types |
| `No such file or directory` for a path under `$MOLAGENT_PKG_ROOT` (exit 2) | `MOLAGENT_PKG_ROOT` is unset: stop; the user runs `/molagent:init --global`, then `/molagent:doctor` |
| `FileNotFoundError` for `<monomer_mol2>` (exit 1) | the monomer path is wrong: fix it, or step 1 |
| `invalid int value: ''` (exit 2) | an option was left empty: fill it and build again |
| output named `<name>.mol2.mol2` | `--output-prefix` had an extension: build again with a path without extension |

## Options

| option | default | meaning |
|---|---|---|
| `--head`, `--tail`, `--n-monomers` | — | HEAD and TAIL atom ids (step 2); number of repeat units |
| `--regio ht\|alt\|random` | ht | `ht`: all head-to-tail · `alt`: every other unit flipped, so TT and HH junctions alternate · `random`: each unit flipped with 50 % probability |
| `--torsion` (also `--junction-dihedral`) | 180 | torsion A–B–C–D at each junction in degrees, IUPAC sign; for thiophene-type rings the ring S: 0 = syn, 180 = anti; for an sp3 backbone 180 = trans (`references/details.md`) |
| `--torsion-pattern same\|random` | same | `same`: every junction at `--torsion` · `random`: each junction at `--torsion` or `--torsion` + 180 at random; both junction atoms sp2 only |
| `--tacticity iso\|syn\|atac` | iso | at backbone stereocentres: `iso` every unit as the monomer, `syn` every other unit mirrored, `atac` random units mirrored (`# tacticity: mirrored units`); no effect without a stereocentre |
| `--bond-length` | 1.48, 1.51 or 1.54 | junction bond length in Å, by the hybridization of the two junction atoms (sp2–sp2, sp2–sp3, sp3–sp3) |
| `--print-all-overlaps` | off | list every FUSED and CLASH pair instead of the first 10 of each |
| `--seed` | 42 | random seed for `--torsion-pattern random`, `--tacticity atac` and `--regio random` |
| `--output-prefix` | — | output path without extension; writes `<prefix>.mol2` |

## Outputs

| file | content |
|---|---|
| `<outdir>/polymer.mol2` | the chain, relaxed when step 6 relaxed it; format in `references/details.md` |
| `<outdir>/polymer.<ext>` | the chain in each other format of step 7 |
| `<outdir>/monomer.mol2` | the converted monomer, when step 1 converted it |
| `<outdir>/build.log` | the script's report: options, junction atoms, polymer type, stereocentres, junctions, counts, junction check, close contacts |

## Limits

| cannot do | use instead |
|---|---|
| a force field or a LAMMPS data file to simulate | forcefield-opls: `opls.sh plan <monomer> <outdir> --head <head> --tail <tail> --n-monomers <n>` |
| a relaxation with a real force field, or MD | lammps-run |
| charges for production: each unit keeps the monomer's charges and the removed junction H take theirs, so the chain total is not an integer | dft-charges-v2 or forcefield-opls |
| several chains, or a box of chains | solvent-pack packs copies of the chain into a box |
| random torsions on an sp3 backbone (trans and gauche) | `--torsion` with one value |
| copolymers, branched or cross-linked chains, other end groups | none: tell the user the skill builds a homopolymer from one repeat unit |
