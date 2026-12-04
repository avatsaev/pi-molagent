---
name: structure-analyze
description: Describe one organic molecule from a .mol2 or LAMMPS data file - its rings of 3 to 7 atoms (more on request), aromatic or not, fused ring systems, backbone bonds and dihedrals, the sp3 junction atoms where side chains attach, the side-chain arm lengths and the heavy-atom dihedrals of a ring-free molecule. Use when the user says analyze this structure, what does this molecule look like, how many rings, which rings are aromatic, find the side chains, sidechain length, junction atoms, backbone bonds, inter-ring bonds, topology of this mol2, or asks for the atom count before parameterizing.
---

# structure-analyze

Writes a text report `structure_report.txt` and a JSON file `structure.json` of one molecule's rings, ring systems, backbone bonds and dihedrals, junction atoms and side-chain arms.

## Inputs

| input | from | default |
|---|---|---|
| `<mol>`: absolute path of one molecule: a `.mol2` with its own `@<TRIPOS>BOND` section, or a LAMMPS `atom_style full` data file (`.data`, `.lmp`) with a `Masses` section; the extension in any letter case (`.MOL2` too) | user | — |
| `python3`: any Python 3 on `PATH`; the scripts use the standard library only and read no `molagent.json` key | default | `python3` |
| `<outdir>`: an existing folder for the reports | user | — |
| `<large_rings>`: how many rings of more than 7 atoms the molecule has; `<max_ring_size>`: the atom count of the largest of them | user | 0; 7 |
| `<anchor_a>`, `<anchor_b>`: the two atom ids of the bond from a periodic chain to its own image, in a data file | user | — |

## Steps

1. Check the input. A `.mol2`:

   ```bash
   m="<mol>"; ls -ld "$m" "<outdir>" && echo "EXT=${m##*.}"; grep -c "^@<TRIPOS>ATOM" "$m"; grep -c "^@<TRIPOS>BOND" "$m"; awk '{sub(/\r$/,"")} /^@<TRIPOS>ATOM/{f=1;next} /^@<TRIPOS>/{f=0} f&&NF>=6&&$1+0>0{n++} END{print "file_atoms="n+0}' "$m"; awk '{sub(/\r$/,"")} /^@<TRIPOS>BOND/{f=1;next} /^@<TRIPOS>/{f=0} f&&NF>=4&&$1+0>0{b++} END{print "file_bonds="b+0}' "$m"
   ```

   A `.data` or `.lmp`: every mass printed is within 0.5 amu of H 1.008 (and below 1.1, so deuterium 2.014 fails), C 12.011, N 14.007, O 15.999, F 18.998, S 32.06, Cl 35.45, Br 79.904 or I 126.904.

   ```bash
   m="<mol>"; ls -ld "$m" "<outdir>" && echo "EXT=${m##*.}"; awk '{sub(/\r$/,"")} NF==2&&$2=="atoms"{print "file_atoms="$1; exit}' "$m"; awk '{sub(/\r$/,"")} /^ *Masses/{f=1;print;next} f&&/^ *[A-Z]/{exit} f' "$m"
   ```

2. Run the analysis. Add `--raw` when the user asks for the atoms of each ring, ring system, backbone bond, junction and arm.

   ```bash
   python3 "$MOLAGENT_PKG_ROOT/skills/structure-analyze/scripts/describe_molecule.py" "<mol>" > "<outdir>/structure_report.txt" 2>&1; echo "EXIT=$?"; cat "<outdir>/structure_report.txt"
   ```

   The report has `# atoms=<n>  bonds=<m>` with `<n>` equal to `file_atoms`, and the lines `Total rings:`, `Ring sizes:` (when there are rings), `Ring systems (fused clusters):`, `Junction atoms (sp3 C: ring → sidechain):`, `Sidechain arms:`, `Backbone bonds (` and `Backbone dihedrals:`. Each `WARNING` or `INFO` line at the top has its row in Results.
3. Ask the user, and wait for the answer: "Does this molecule contain a ring of more than 7 atoms (an ethylenedioxy strap, a crown-ether ring, an 8-membered lactam)? Answer no, or give how many such rings it has and the number of atoms in the largest." On no, go to step 4. Otherwise run again with the largest size as `<max_ring_size>` and compare:

   ```bash
   python3 "$MOLAGENT_PKG_ROOT/skills/structure-analyze/scripts/describe_molecule.py" "<mol>" --max-ring-size <max_ring_size> > "<outdir>/structure_report_ring<max_ring_size>.txt" 2>&1; echo "EXIT=$?"; diff "<outdir>/structure_report.txt" "<outdir>/structure_report_ring<max_ring_size>.txt"
   ```

4. Only for a data file whose step 3 answer was no (a molecule with a larger ring: Limits): ask the user, and wait for the answer: "Is this chain bonded to its own periodic image across the box edge? Answer no, or give the two atom ids of that bond." On no, go to step 5. With two ids as `<anchor_a>` and `<anchor_b>`, check that both are atoms of the file and count the dihedral of that bond:

   ```bash
   awk -v a=<anchor_a> -v b=<anchor_b> '{sub(/\r$/,"")} /^ *Atoms/{f=1;next} f&&/^ *[A-Z]/{exit} f&&NF&&($1==a||$1==b){print "atom "$1" is in the file"}' "<mol>"; python3 "$MOLAGENT_PKG_ROOT/skills/structure-analyze/scripts/auto_detect.py" "<mol>" <anchor_a> <anchor_b> > "<outdir>/auto_detect_pbc.txt" 2>&1; echo "EXIT=$?"; cat "<outdir>/auto_detect_pbc.txt"
   ```

5. Write the JSON for a downstream skill; add `--max-ring-size <max_ring_size>` when step 3 kept the raised report.

   ```bash
   python3 "$MOLAGENT_PKG_ROOT/skills/structure-analyze/scripts/describe_molecule.py" "<mol>" --json > "<outdir>/structure.json"; e=$?; echo "EXIT=$e"; [ $e -eq 0 ] && python3 -c "import json,sys;s=json.load(open(sys.argv[1]))['structure'];print('n_atoms=',s['n_atoms'],'rings_total=',s['rings_total'],'ring_systems=',s['ring_systems'],'arms=',s['sidechain_arm_sizes'],'ringfree_dih=',s['n_heavy_atom_backbone_dihedrals'])" "<outdir>/structure.json"
   ```

6. Report the atom and bond counts, the rings with the aromatic and non-aromatic split, the ring sizes, the ring-system sizes, the junction count, the arm lengths and the backbone bond and dihedral counts, each number copied from `structure_report_ring<max_ring_size>.txt` when step 3 kept it, else from `structure_report.txt`, or from `structure.json`, and the backbone dihedral count from step 4 when it ran, each read as `references/definitions.md` defines it. Then hand on:

   | the user wants | next |
   |---|---|
   | a force field | forcefield-opls |
   | a polymer chain | polymer-builder: ask the user for the HEAD and TAIL atom ids, two integers, and wait |
   | a torsion fit, `rings_total` 0 | dihedral-fit-pipeline, with the quartets of `heavy_atom_backbone_dihedrals` |
   | a torsion fit, `rings_total` above 0 | dihedral-fit-pipeline, with quartets the user gives; `--raw` lists the backbone bonds; `heavy_atom_backbone_dihedrals` is empty |

## Results

| printed | next action |
|---|---|
| step 1, a mol2: `EXT=mol2` in any letter case, both counts `1`, `file_atoms` and `file_bonds` above 0 | step 2 |
| step 1, a data file: `EXT=data` or `lmp` in any letter case, `file_atoms` above 0, and every `Masses` line on the list | step 2 |
| step 1: `EXT=` anything else (`pdb`, `xyz`, `sdf`) | STOP; ask the user for a `.mol2`, `.data` or `.lmp` file of the molecule |
| step 1, a mol2: a count other than `1`, `file_atoms=0` or `file_bonds=0` | STOP; ask the user for a regenerated mol2 of one molecule, with `@<TRIPOS>ATOM` lines of at least 6 columns and an integer id, and its own `@<TRIPOS>BOND` block: the bonds come from the file only |
| step 1, a data file: no `file_atoms=` line, `file_atoms=0`, no `Masses` lines, or a mass off the list | STOP; the user corrects the header or the `Masses` block |
| step 1: `ls: cannot access` | check the path `<mol>`, or ask the user to create `<outdir>` |
| step 2: `EXIT=0` and `# atoms=<n>` equal to `file_atoms` | read the warning lines, then step 3 |
| step 2: `# atoms=` not equal to `file_atoms` | STOP; report both numbers |
| `WARNING: No rings detected in the molecule.` | expected for a ring-free molecule (alkane, ether, DME) and for one whose rings all have more than 7 atoms (cyclooctane, cyclo-S8, a crown ether): step 3 finds those; else report it word for word, confirm with the user and go back to step 1 |
| `INFO: detected <k> heavy-atom backbone dihedral(s) (ring-free fallback).` | the `<k>` quartets of `heavy_atom_backbone_dihedrals`, the ones a torsion fit uses |
| `WARNING: No aromatic rings detected.` | expected with no ring or with aliphatic rings only (cyclohexane, dioxolane); for an aromatic molecule report it word for word and look for missing bonds or H in step 1 |
| `WARNING: No junction atoms (sp3 C linking ring to sidechain) found.`, `WARNING: No sidechain arms found.` | expected with no ring, or a core without side chains; check the side chains against the junction rule of `references/definitions.md`; report it |
| `WARNING: Only 1 ring found -- no backbone bonds possible.` | expected for one ring without chain bonds; `Backbone bonds` is 0 |
| steps 2, 3 and 5: `EXIT=1`, `ValueError: Unsupported extension: .<ext>` | as the `EXT=` row |
| steps 2 to 5: `EXIT=1`, `FileNotFoundError` | check the path `<mol>` |
| `can't open file` naming a script | `$MOLAGENT_PKG_ROOT` is not set or wrong: run inside pi, or set it to the package folder that holds this skill's SKILL.md |
| step 2, 3 or 5: `EXIT=1` and any other `KeyError`, `IndexError`, `ValueError` or `DataError` traceback | STOP; the file is not a valid mol2 or `atom_style full` data file, or is cut short or edited (a 5-column atom line, a word in a number field): report the failing line; the file stays as it is |
| steps 2, 3 and 5: `EXIT=2` and `usage:` | correct the option: `<max_ring_size>` is one integer |
| step 3: `EXIT=0`, `Total rings:` higher by exactly `<large_rings>`, and every ring size added to `Ring sizes:` from 8 to `<max_ring_size>` | use `structure_report_ring<max_ring_size>.txt` |
| step 3: `EXIT=0` and `diff` prints nothing | the raised cap found no new ring: keep `structure_report.txt`, tell the user, and ask the user to check the ring size |
| step 3: `EXIT=0` and any other difference | keep `structure_report.txt`; tell the user both `Total rings:` and `Ring sizes:` lines and which report is used |
| step 4: `EXIT=0` and `No anchor atoms specified (PBC bond not accounted for).` | fewer than two ids reached the script: run step 4 again with both |
| step 4: `EXIT=1`, `ValueError: invalid literal for int()` | an id is not an integer: ask the user for the two atom ids again |
| step 4: `EXIT=0`, `Anchor atoms: <anchor_a>, <anchor_b>`, fewer than two `atom <id> is in the file` lines | an id is not an atom of this file, or the two ids are the same atom: ask the user for the two atom ids again |
| step 4: `EXIT=0`, both `atom <id> is in the file` lines, `Anchor atoms: <anchor_a>, <anchor_b>` and `Backbone dihedrals:` 1 above step 2 | step 6 reports this count |
| step 4: `EXIT=0`, both `atom <id> is in the file` lines, `Anchor atoms: <anchor_a>, <anchor_b>` and `Backbone dihedrals:` equal to step 2 | the pair adds no dihedral by the rule of `references/definitions.md`: report it |
| step 5: `EXIT=0` and `n_atoms=` equal to step 2 | step 6; `structure.json` is written only by the script |

## Options

| option | default | meaning |
|---|---|---|
| `--max-ring-size <n>` | 7 | `describe_molecule.py`: the largest ring the search finds |
| `--raw` | off | `describe_molecule.py`: add the atoms of every ring, ring system, backbone bond, junction and arm |
| `--json` | off | `describe_molecule.py`: print the JSON report; the warning lines go to stderr |
| `<anchor_a> <anchor_b>` | none | `auto_detect.py`: the two ends of the periodic bond; with fewer than two the count leaves it out |

## Outputs

| file | content |
|---|---|
| `<outdir>/structure_report.txt` | the text report of step 2 |
| `<outdir>/structure_report_ring<max_ring_size>.txt` | the report with the raised ring cap (step 3) |
| `<outdir>/auto_detect_pbc.txt` | the full report with the periodic bond (step 4) |
| `<outdir>/structure.json` | `input` and `structure`: `n_atoms`, `n_bonds`, `rings_total`, `rings_aromatic`, `rings_nonaromatic`, `ring_sizes`, `ring_systems` (atoms per system), `n_backbone_bonds`, `backbone_dihedrals`, `n_junctions`, `n_sidechain_arms`, `sidechain_arm_sizes`, `heavy_atom_backbone_dihedrals`, `n_heavy_atom_backbone_dihedrals` |

The molecule file is only read.

## Limits

| cannot do | use instead |
|---|---|
| polymerization HEAD and TAIL atoms | the user gives two atom ids |
| find a ring of more than `--max-ring-size` atoms (default 7) | step 3 with the size of the largest ring |
| count the periodic bond (step 4) of a molecule with a ring of more than 7 atoms: `auto_detect.py` finds rings of 3 to 7 atoms only, so it counts the bonds of a larger ring as chain bonds (a periodic chain of two 8-membered rings: 17 backbone dihedrals, where the cap-8 report has 1 backbone bond) | none; report the counts of step 3's report and tell the user that the periodic bond is not counted |
| a packed box or a file of several molecules | extract-molecules, then one molecule per run |
| a `.pdb`, `.xyz` or `.sdf`, or bonds guessed from distances | the user gives a `.mol2` with its bonds, or a data file |
| a true SSSR, or aromaticity from electron counts | RDKit or OpenBabel |
| a force field | forcefield-opls |
| build or extend a chain | polymer-builder |
| fit torsions or set up Gaussian scans | dihedral-fit-pipeline |
| check a Gaussian output geometry | gaussian-structure-check |
