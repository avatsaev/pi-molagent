---
name: merge-data
description: Merge two LAMMPS atom_style full data files into one, keeping the first system whole and deleting each molecule of the second that comes within a cutoff of it; the second's types follow the first's and the Coeffs sections are joined. Use when the user says merge or combine two data files, put a polymer or solute into a solvent box, solvate a system, add a third species to a merged file, or finish a chi or Flory-Huggins setup. Not for making a solvent box (use solvent-pack), taking molecules out of a file (use extract-molecules), or wrapping or unwrapping one file (use wrap-unwrap).
---

# merge-data

Writes `<output>`, one LAMMPS data file (atom_style full, orthorhombic box) with every atom of A and each molecule of B that has no atom within the cutoff of an A atom.

## Inputs

| input | from | default |
|---|---|---|
| `<file_a>`: the system kept whole: a polymer, a solute, or a file merged before | file | — |
| `<file_b>`: the system that loses its overlapping molecules: a solvent | file | — |
| `<output>`: the merged file | default | `merged.data` in the current folder |
| overlap cutoff | default | 3.0 Å |
| merged box | default | B's box, when A's box lies inside it and is not longer in any axis, within 1e-3 Å (the per-axis union of the two) |
| `<net_charge>`: the whole number of e the merged system carries | user | 0 |

## Steps

1. Merge. Of the two files, the one with more atoms per molecule becomes A, in either order.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/merge-data/scripts/merge.py <file_a> <file_b> -o <output>; echo "EXIT=$?"
   ```

   A run prints the `A = ` and `B = ` lines, `overlap check: <n> B mol(s) to delete`, `merged: …`, `types: …`, the `CHARGE SUMMARY:` lines, `wrote <output>` and the charge check; act on each line as Results say. With a `WARN: atoms/mol ratio` line, check that the `A = ` line names the file to keep whole; when it names the other one, run the command again with the file to keep first and `--no-autoswap`.
2. Check the deletion: `<n_b>` from the `B = <file> (N=<n_b>, …)` line, `<n_kept>` from `merged: N=<n> (<n_a> A + <n_kept> B kept)`. When `(<n_b> − <n_kept>) / <n_b>` is 0.50 or more, tell the user the number and ask "Lower `--overlap-cutoff`? (a number in Å, or keep)"; on a number, run step 1 again with `--overlap-cutoff <number>`.
3. Check the charges: the `CHARGE SUMMARY:` lines give the charge of A, of B, of the kept and the deleted B molecules and of the merged file; the block from `CHARGE CHECK` to `VERDICT=` decides (Results). Pass `--net-charge <net_charge>` only after the user confirmed that the system carries that charge.
4. Check the written file: the counts of its header equal the `merged:` and `types:` lines, and its box lines are the box wanted.

   ```bash
   head -20 <output>
   ```

5. A third species: merge `<output>` with it, `<output>` first, then steps 2 to 4 for it.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/merge-data/scripts/merge.py <output> <file_c> -o <output_2> --no-autoswap; echo "EXIT=$?"
   ```

6. Report `<output>`, the counts of step 2, the box, and the `types:` line: A's types come first, B's after them (Outputs).

## Results

| printed | next action |
|---|---|
| `VERDICT=PASS` (`EXIT=0`) | step 2 |
| `VERDICT=NEED` and `NEED:` lines (`EXIT=10`) | ask the user each NEED question as printed; on yes, run step 1 again with the option it names: `--net-charge <net_charge>` for a net charge, `--min-h-charge <value>` for negative H charges |
| `VERDICT=FAIL` (`EXIT=3`) | `<output>` was renamed `<output>.QUARANTINE`; report the `FAIL` lines to the user; `python3 $MOLAGENT_PKG_ROOT/lib/check_charges.py <file>` on each input shows which input they come from |
| `!! WARNING: deleted B carries net charge <q> e` | the deleted molecules carried charge; step 3 decides |
| `WARN: atoms/mol ratio is <r> (close)` | step 1 |
| `WARN: <n> atom pair(s) closer than 0.5 A, as in the input already` | tell the user the input holds atoms on top of each other; the merged file keeps them as they are |
| `WARN: <n> of <m> contacts under 5.0 A between molecules of <A or B> across its box walls are not kept in the longer merged box` | ask the user "<n> of <m> contacts between molecules of <file> are lost in the longer box. Must they stay together? (yes / no)"; on yes, unwrap that file first (Limits) and run step 1 again with the unwrapped file |
| `WARN: <t> of <m> contacts under 5.0 A between molecules of <A or B> pass through the walls of its own periodic box; <n> of them are not kept in the longer merged box` | tell the user these <t> contacts exist only in a box of that file's lengths, and <n> of them are lost here (Limits); on the user's word, pack the solvent at those lengths with solvent-pack and run step 1 again with `--box <those lengths>` |
| `WARN: small box vs cutoff …` | go on: the search visits every pair, with the same result |
| `B mols deleted: 0` | tell the user that no molecule of B came within the cutoff of A |
| `ValueError: Polymer (A) box not inside solvent (B) box in axis <axes>` (`EXIT=1`) | ask the user "The polymer box is not inside the solvent box in axis <axes>. Is the polymer inside the solvent (the first `--box` printed: the solvent's lengths, the polymer wrapped into them, the solvent around it deleted) or beside it (the second `--box`: the union of the two boxes, the two systems side by side)? (inside / beside)"; run step 1 again with the `--box` of the answer |
| `ValueError: Solvent (B) box smaller than polymer (A) box in axis <axes>` (`EXIT=1`) | ask the user "The solvent box is smaller than the polymer box in axis <axis> (<l_b> < <l_a>). Re-run solvent-pack with a box at least <l_a> in that axis? (yes / no)"; on yes, pack the solvent again with solvent-pack at that size |
| `ValueError: --box shorter than an input box in axis <axes>` (`EXIT=1`) | give a `--box` at least as long as both boxes in each axis |
| `ValueError: <n> atom pair(s) closer than 0.5 A in the merged structure, nothing written; two atoms of A: …` (`EXIT=1`) | molecules of A that cross the walls of its box meet across the walls of the longer merged box: ask the user "Pack the solvent again in a box of the polymer's lengths, <l_x,l_y,l_z>? (yes / no)"; on yes, ask for the solvent molecule file and its density if not known, run `python3 $MOLAGENT_PKG_ROOT/skills/solvent-pack/scripts/pack.py --input <solvent_molecule> --box "<l_x>,<l_y>,<l_z>" --density <rho> --yes --output <solvent_box>` (solvent-pack's steps), then step 1 again with `<solvent_box>` as `<file_b>` |
| `… nothing written; an atom of A and one of B: …` (`EXIT=1`) | the cutoff is below 0.5 Å: run step 1 again with `--overlap-cutoff` 0.5 or more |
| `… nothing written; two atoms of B: …` (`EXIT=1`) | molecules of B that cross the walls of its box meet across the walls of a longer `--box`: run step 1 again with a `--box` of B's lengths |
| `ValueError: <n> bond(s) change length in the merged box, nothing written; bond <k> of A: …` or `… of B: …` (`EXIT=1`) | a molecule of that file is bonded to its own image through the walls of its box, which is shorter than the merged box: for A, act as the row `two atoms of A` says; for B, run step 1 again with a `--box` of B's lengths |
| `NotImplementedError: <section> section in <file>: the merged file would lack it` (`EXIT=1`) | tell the user the file holds PairIJ or class2 Coeffs, which this skill does not join; a PairIJ file is written again with Pair Coeffs, one line per atom type |
| `ValueError: the impropers of <file_a> (<style>) and <file_b> (<style>) are for different improper styles` (`EXIT=1`) | tell the user the two files' impropers are written for different LAMMPS improper styles (cvff, harmonic, or their number of values); one of them is built again with the other's improper option (forcefield-opls `--improper-style`) |
| `NotImplementedError: triclinic box not supported` (`EXIT=1`) | stop: tell the user the box is triclinic, and this skill takes only boxes with right angles |
| `NotImplementedError: Only atom_style full is supported` (`EXIT=1`) | tell the user the Atoms lines must have 7 or 10 columns, `id mol type q x y z` and maybe `ix iy iz`; atomic (5) and molecular (6 or 9) files are converted first |
| `ValueError: Bond references atom ID not in Atoms section` or `… entry id=<n> type=<t> references atom <i> not in Atoms section` (`EXIT=1`) | tell the user the input names atoms that its Atoms section lacks; the program that made it writes it again |
| `ValueError: empty file: <path>` (`EXIT=1`) | tell the user the file is empty; check the step that wrote it |
| `ValueError: failed to parse Atoms line: …` (`EXIT=1`) | tell the user that line of the input cannot be read |
| `FileNotFoundError` (`EXIT=1`) | ask the user for the right path |
| `ModuleNotFoundError: No module named 'pbc_core'` or `'molio'` (`EXIT=1`) | `merge_core.py` reads `pbc_core.py` of the wrap-unwrap skill, `io_lammps_ext.py` structure-convert's `molio`: tell the user the package is incomplete |
| `error: …` from the option parser (`EXIT=2`) | fix the command (Options) |
| another traceback (`EXIT=1`) | report its last line |

## Options

| option | default | meaning |
|---|---|---|
| `-o <output>` | — | the file to write; required |
| `--overlap-cutoff <d>` | 3.0 | Å, above 0; a B molecule with an atom closer than this to an A atom (minimum image, merged box) is deleted; below 0.5, an A and a B atom left closer than 0.5 Å stop the run |
| `--box <l_x,l_y,l_z>` | the union of the two boxes | the merged box, from 0 to each length, at least as long as both boxes; longer leaves vacuum |
| `--no-wrap` | off | keep positions and image flags as read, without making molecules whole: a molecule cut by the wall of a box shorter than the merged box stays cut, and its flags count that box's lengths |
| `--no-autoswap` | off | keep the files' order: the first is A |
| `--net-charge <n>` | 0 | the whole-number charge the charge check expects |
| `--min-h-charge <x>` | — | the lowest H charge the user confirmed as intended, as the NEED question names it; H charges down to it pass the charge check |

## Outputs

| file | content |
|---|---|
| `<output>` | atoms 1 to N_A: A, in the order of its Atoms section; then the kept atoms of B in their order. Molecule ids: A's 1 to M_A, then B's, each in the order of first appearance; molecule id 0 stays 0, and in the deletion each atom with it is a molecule of its own. Types: each input's types numbered again from 1 in the order of first appearance, B's after A's; a type that no atom, bond, angle, dihedral or improper uses is dropped with its Masses and Coeffs lines. Pair, Bond, Angle, Dihedral and Improper Coeffs joined, each line's numbers and comment kept; Masses joined, values only; section headers without their style comments, except `Improper Coeffs`, which keeps the style its inputs name. Bonds, angles, dihedrals and impropers: A's, then B's kept ones, numbered from 1. Charges as read; positions and box with 10 decimals; inline comments of Atoms lines kept. Each molecule made whole along its bonds in its own box, from its first atom at `x + ix·L`, or at `x` as written when its box has other lengths than the merged box, then wrapped into the merged box: image flags count the merged box's lengths. No two atoms closer than 0.5 Å, except pairs an input already holds; each bond as long as in its input, except with `--no-wrap`; no Velocities; title `merged via python merge skill` |
| `<output>.QUARANTINE` | the merged file, when the charge check failed |

## Limits

| cannot do | use instead |
|---|---|
| a triclinic box | — |
| atom styles other than full | — |
| PairIJ or class2 Coeffs | inputs with Pair Coeffs and class1 styles |
| inputs whose Pair Coeffs need different mixing rules | — : the merged file holds one Pair Coeffs line per type, mixed by one `pair_modify mix` |
| keep, in a merged box longer than an input's box, contacts that image flags join across that box's walls | unwrap that input with wrap-unwrap first, `python3 $MOLAGENT_PKG_ROOT/skills/wrap-unwrap/scripts/unwrap.py <input> -o <unwrapped>`, and merge `<unwrapped>` |
| keep, in a merged box longer than an input's box, contacts that pass through the walls of that input's own periodic box: they are lost or change length, unwrapped or not | a solvent packed at that input's lengths with solvent-pack, merged with `--box <those lengths>` |
| keep whole a chain bonded to its own image through the wall, in a merged box longer than its own: the run stops (Results) | a merged box of that input's lengths |
| more than two files in one run | step 5, one file at a time |
| delete atoms of A | the other file first, with `--no-autoswap` |
| make the merged system neutral | — |
| keep Velocities | equilibrate the merged file |
