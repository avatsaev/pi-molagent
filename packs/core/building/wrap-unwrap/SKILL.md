---
name: wrap-unwrap
description: Wrap the atoms of a structure or a trajectory into its orthorhombic periodic box, or unwrap them so that each molecule is whole across the box walls along the bonds, and in a trajectory without jumps from frame to frame, for LAMMPS data (atom_style full), xyz, mol2, pdb, LAMMPS text dumps, extended xyz and gro. Use when the user says wrap, unwrap, make the molecules whole, fold the atoms into the box, remove the jumps across the box, fix or add image flags, or prepare a structure or trajectory for viewing or analysis. Not for another output format (use structure-convert).
---

# wrap-unwrap

Writes `<output>`, the input with every atom folded into the box (wrap) or with each molecule whole across the box walls along the bonds used (unwrap): a structure in the input's format, a trajectory as a LAMMPS dump or extended xyz.

## Inputs

| input | from | default |
|---|---|---|
| `<input>`: `.data`, `.lmp` or `.lammps` (LAMMPS, atom_style full), `.xyz`, `.mol2` or `.pdb`; a trajectory: `.lammpstrj` or `.dump` (LAMMPS text dump), `.gro`, `.extxyz`, or an `.xyz` or `.pdb` of several frames, gzipped or not | file | — |
| `<output>`: the file to write | user | — |
| wrap or unwrap | user | — |
| the box, when the file has none (mol2, xyz without `Lattice=`, pdb without `CRYST1`) | user | — |
| `<bonds_file>`: bonds for an xyz, a mol2, or a pdb without `CONECT` | file | the bonds of `<input>` (`references/formats.md`) |
| `<topology>`: a trajectory's bonds, the LAMMPS data file of the run, or a mol2 or pdb with the atoms in the trajectory's order | file | bonds from the distances of frame 1, kept within each molecule id of a dump |

## Steps

1. A trajectory: step 5. A structure, check the box:

   ```bash
   python3 $MOLAGENT_SKILLS/wrap-unwrap/scripts/validate_box.py <input>
   ```

   `OK` → step 2. Any other line: act as Results say. For a pdb, also count the atom lines with an empty element column (columns 77–78):

   ```bash
   awk '/^(ATOM|HETATM)/ && substr($0, 77, 2) !~ /[A-Za-z]/ {n++} END {print n + 0}' <input>
   ```

   Above 0: tell the user that these atoms get elements guessed from their names (`references/formats.md`).
2. Choose. The user asks to unwrap, to make the molecules whole, to remove the jumps across the box, or for centre-of-mass analysis: step 4. The user asks to wrap or to fold the atoms into the box: step 3. A LAMMPS file without image flags, or with wrong ones, that needs them: step 4, then step 3 on its output. Neither or both asked: ask the user "wrap or unwrap?" and wait. Ask for `<output>` when the request names none. What each format reads and writes: `references/formats.md`.
3. Wrap:

   ```bash
   python3 $MOLAGENT_SKILLS/wrap-unwrap/scripts/wrap.py <input> -o <output>
   ```

   A file without a box (step 1 printed `caller must supply --box`): ask the user for the box and add `--box <lx,ly,lz>`, or `--box-lo=<ax,ay,az> --box-hi=<bx,by,bz>`. Report `<output>`.
4. Unwrap:

   ```bash
   python3 $MOLAGENT_SKILLS/wrap-unwrap/scripts/unwrap.py <input> -o <output>
   ```

   Add the box as in step 3. Bonds from another source: add `--bonds <bonds_file>` (Options). Compare the printed bond count with the input's: the `<n> bonds` line of a LAMMPS header, the second number on the second line of a mol2's `@<TRIPOS>MOLECULE`. Fewer printed: bonds were dropped; give `--bonds <bonds_file>`. Report `<output>` and the count.
5. A trajectory. Choose wrap or unwrap as in step 2, then:

   ```bash
   python3 $MOLAGENT_SKILLS/wrap-unwrap/scripts/wrap.py <input> -o <output>
   python3 $MOLAGENT_SKILLS/wrap-unwrap/scripts/unwrap.py <input> -o <output> --topology <topology>
   ```

   Unwrap: give the run's LAMMPS data file as `<topology>` when there is one; without it the file must name the elements (an `element` or `mass` column of a dump, the symbols of an xyz). Each atom is followed from frame to frame; add `--per-frame` when the user wants each frame's molecules whole on their own. Frames without a box take `--box` as in step 3. Report `<output>`, the frames and the molecules printed.

## Results

| printed | next action |
|---|---|
| `OK orthorhombic …` (exit 0) | step 2 |
| `OK … caller must supply --box …` (exit 0) | step 2; steps 3 and 4 need the box from the user |
| `TRICLINIC: …` (exit 1) | stop: tell the user the box is triclinic, and this skill takes only boxes with right angles |
| `ERROR: unknown file extension` (exit 1) | check the path: the input ends in `.data`, `.lmp`, `.lammps`, `.xyz`, `.mol2` or `.pdb` |
| `ERROR: empty xyz` (exit 1) | tell the user the xyz file has fewer than two lines |
| `WARN: could not parse tilt factors` (exit 1) | tell the user the `xy xz yz` line of the LAMMPS header cannot be read |
| `usage: python3 validate_box.py <file>` (exit 2) | run step 1 with exactly one file |
| `WRAP done: <input> -> <output> (<format>)` (exit 0) | report `<output>` |
| `UNWRAP done: <input> -> <output> (LAMMPS, <n> bonds, <m> bonded atoms)` or `(<format>, <n> bonds)` (exit 0) | check `<n>` as step 4 says, then report |
| `WRAP done: <input> -> <output> (trajectory, <n> frames)` (exit 0) | report `<output>` and `<n>` |
| `UNWRAP done: <input> -> <output> (trajectory, <n> frames, <a> atoms, <m> molecules, <source of the bonds>, <mode>)` (exit 0) | report; `<m>` other than the molecules the user expects: the bonds are wrong, give `--topology <topology>` |
| `STATE=NEEDS_INPUT` and `NEED: the trajectory names no elements …` (exit 10) | ask the user for `<topology>`; rerun step 5 with `--topology` |
| `WARNING: an atom moved <f> of the box between two frames …` (exit 0) | tell the user the frames are too far apart to follow the atoms, so `<output>` may hold jumps; offer `--per-frame` |
| `ERROR: frame <k>: TRICLINIC: …` (exit 1) | as `TRICLINIC` |
| `ERROR: frame <k>: frame <k> has no box` (exit 1) | ask the user for the box; rerun step 5 with `--box` |
| `ERROR: frame <k>: unwrap I2 violation …` (exit 1) | as `unwrap I2 violation` |
| `ERROR: … has <n> atoms, the trajectory <m> …` or `ERROR: <topology> holds no bonds` (exit 1) | tell the user `<topology>` does not match the trajectory; ask for the right file |
| another `ERROR: …` (exit 1) | report it: the trajectory cannot be read (`frame 1 has no ITEM: ATOMS block` is a dump of computed values, not of atoms) |
| `0 bonds` in that line | nothing was made whole: a LAMMPS file without `Bonds`, single atoms, or mol2 `BOND` lines that name absent atoms; for an xyz or pdb give `--bonds <bonds_file>` |
| `NOTE: <n> bonds name atoms that are not in the file; they are left out` | tell the user these mol2 `BOND` lines were left out, so their atoms are not joined |
| `NOTE: elements of <n> atoms guessed from their names …` or `… read from labels that are not plain element symbols` | tell the user the elements, used by the bond search, come from the names or labels (`references/formats.md`) |
| `NOTE: NEED_ELEMENTS: names read as one element but also an element of their own: <names>` | tell the user these names were read as the two-letter element (`FE1` as Fe); a wrong reading changes the bonds found: give the file with its element column filled |
| another `NOTE: …` (exit 0) | report it with `<output>` |
| `box required for <format>` (exit 1) | ask the user for the box; rerun the step with `--box` |
| `unwrap I2 violation: bond (<i>,<j>) dim=<d> …` (exit 1) | the bond of the atoms at positions `<i>` and `<j>` (counted from 0 in the file's atom order) stays longer than half the box along axis `<d>` (0 is x): ask the user whether the structure is a crystal or a chain bonded to its own periodic image, and wait; yes: rerun step 4 with `--no-strict`; no: tell the user the bonds or the positions are wrong |
| `NotImplementedError: triclinic …` (exit 1) | as `TRICLINIC` |
| `DataError: Atoms line with <n> values; atom_style full has 7, or 10 with image flags` or `DataError: atom_style <style>; this reader takes atom_style full` (exit 1) | tell the user the Atoms lines must read `id mol type q x y z` with or without `ix iy iz` |
| `DataError: Bonds line <n> names atom <m>, which is not in Atoms` (exit 1) | tell the user the Bonds section names atoms that are not in Atoms |
| `error: argument --box-lo: expected one argument` (exit 2) | write the corners with `=`: `--box-lo=<ax,ay,az> --box-hi=<bx,by,bz>` |
| another `error:` from the option parser (exit 2) | fix the command: `-o <output>` is required, and `wrap.py` takes no `--bonds` |
| another traceback (exit 1) | report its last line |

## Options

| option | default | meaning |
|---|---|---|
| `-o <output>` | — | the file to write; it holds the input's format whatever its extension |
| `--box <lx,ly,lz>` | — | the box lengths, with its corner at `0,0,0`; read only when the file has no box |
| `--box-lo=<ax,ay,az>`, `--box-hi=<bx,by,bz>` | — | the two corners of the box, given together; read only when the file has no box; they take the place of `--box` |
| `--bonds <bonds_file>` | — | unwrap: one bond per line, two atom positions in the file's atom order, counted from 0; replaces the bonds of an xyz or a mol2 and of a pdb without `CONECT`; a LAMMPS file and a pdb with `CONECT` keep their own |
| `--no-strict` | off | unwrap: accept bonds that stay longer than half the box |
| `--topology <topology>` | — | unwrap a trajectory: its bonds from a LAMMPS data file (atoms matched by id, molecules by its molecule ids) or a mol2 or pdb (atoms in the same order); `--bonds` takes their place when given |
| `--per-frame` | off | unwrap a trajectory: each frame whole on its own, not followed across frames |
| `--bond-cutoff <f>` | — | unwrap: accepted and ignored; the bond search always uses the radii of `references/formats.md` |

## Outputs

| file | content |
|---|---|
| `<output>` of wrap | every atom inside the box, `lo <= x < hi`, before the position is rounded to the decimals written, so an atom closer to `hi` than half the last digit reads as `hi`; LAMMPS image flags set so that `x + ix·Lx` (and y, z) is the input's |
| `<output>` of unwrap | every bond used shorter than half the box in x, y and z; atoms moved by whole box lengths only, to the decimals written; LAMMPS image flags `0 0 0`, positions may lie outside the box |
| `<output>` of a trajectory | every frame, with its timestep and box; a dump gives a dump (`id`, `mol` when the input has it, `type`, and `xu yu zu` from unwrap, `x y z` from wrap), any other format extended xyz; unwrapped positions follow the true path from frame 1 (image flags or `xu` columns read when the file has them) |

A structure output keeps the atoms in their order with their ids, names, types and charges, the box to the decimals written, and the bonds; a LAMMPS output gives the input's single-point energy. The decimals written, and what else each format keeps, drops or fills in: `references/formats.md`.

## Limits

| cannot do | use instead |
|---|---|
| a triclinic box (`xy xz yz` not zero, angles not 90°) | — |
| a binary trajectory (`.xtc`, `.trr`, `.dcd`) | a text dump or extended xyz written from it (`tools/mdanalysis.md`) |
| keep a dump's other columns (velocities, forces, charges) in a trajectory output | — |
| write another format (a PDB or mol2 with elements, for a viewer) | structure-convert on `<output>` |
| keep molecules that touch next to each other (a stack of chains); each molecule is made whole on its own | — |
| LAMMPS atom styles other than full | — |
| change the bonds of a LAMMPS file | its Bonds section |
| pick, merge or pack molecules | extract-molecules, merge-data, solvent-pack |
