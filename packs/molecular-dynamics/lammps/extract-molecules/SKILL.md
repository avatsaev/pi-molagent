---
name: extract-molecules
description: Write a LAMMPS atom_style full data file holding only the molecules chosen by molecule id, with atom ids 1..N molecule by molecule, molecule ids 1..K in the order chosen, their bonds, angles, dihedrals, impropers and velocities remapped, every other section kept; checked against LAMMPS's own extraction. Use when the user says extract chains, keep only molecules 2,3,6, pull 5 chains out of the bulk system, drop the solvent and keep the polymer, make a polymer-only data file, take a subset of a LAMMPS data file, or needs contiguous atom ids per chain for Colvars atomNumbersRange.
---

# extract-molecules

Writes `<output>`: the molecules of `<input>` listed in `<mols>`, with atom ids 1..N molecule by molecule and molecule ids 1..K in the order of `<mols>`.

## Inputs

| input | from | default |
|---|---|---|
| `<input>`: a LAMMPS data file, atom_style full (`id mol type q x y z`, with or without `ix iy iz`) | file | — |
| `<mols>`: the molecule ids to keep, comma-separated, each once, in the order that numbers them 1..K | user | — |
| `<output>`: the file to write | user | — |
| `<net_charge>`: the whole-number charge the chosen molecules carry | user | 0 |
| `<lammps_input>`: the LAMMPS input script of the production run | user | — |
| `<check_dir>`: an empty folder for the files of step 5 | default | `energy_check` next to `<output>` |
| the LAMMPS binary and module, and the job of step 5 | config | `binaries.lammps` (`binaries.lammps_fallback` when it is empty), `binaries.lammps_module`, `runner.mode`, `runner.slurm.default_partition`, `runner.slurm.account`, `runner.slurm.qos`, `runner.slurm.submitter`; the step 5 command reads them |

## Steps

1. List the molecules of `<input>`: each run of consecutive molecule ids with the same atom count and formula, with their charge, then the atom total, the image flags, the Velocities section and a tilted box.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/extract-molecules/scripts/extract.py list "<input>"
   ```

   The user gave explicit ids: use them. Otherwise show the list and ask "Which molecule ids should I extract? Give a comma-separated list in the order you want them numbered 1..K (e.g. `2,3,6,7,10`)." and wait. Each id must be in the list, each once; otherwise show the list and ask again. Then act on the last line:

   | last line shows | then |
   |---|---|
   | two different atom numbers | STOP: the header's atom count is not the number of Atoms lines; tell the user |
   | `image flags` | step 3; the image flags are kept as they are |
   | `no image flags`, `tilted box` | step 3; the output gets the image flags `0 0 0`, which give LAMMPS the same energy (each bond by its shortest image); step 2 takes no tilted box (Limits): tell the user that a molecule across a box wall stays cut in a viewer |
   | `no image flags` or `image flags on <n> of <m> atoms`, no `tilted box`, a chosen molecule may cross a box wall | step 2 |
   | `no image flags`, no `tilted box`, no chosen molecule across a box wall | step 3; the output gets the image flags `0 0 0` |
2. Make the molecules whole and give them image flags with wrap-unwrap, then use `<unwrapped>` as `<input>` from step 1 on:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/wrap-unwrap/scripts/unwrap.py "<input>" -o "<unwrapped>"
   ```

   `UNWRAP done:` (exit 0): step 1 with `<unwrapped>`. Any other line: act as the Results of wrap-unwrap say.
3. Extract. Add `--net-charge <net_charge>` or `--min-h-charge <value>` only after the user answered the NEED question that names it (Results).

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/extract-molecules/scripts/extract.py "<input>" -m "<mols>" -o "<output>"
   ```

   The command reads no config and needs no batch job. Check `EXTRACT done:`, the line `renumbered: atoms 1..<N>, mols 1..<K>` with `<K>` the number of ids in `<mols>`, and `VERDICT=PASS` at the end of the charge check (`CHARGE CHECK` …): every molecule and the selection add up to a whole number, the selection to `<net_charge>`, H positive, O and F negative. Go to step 4.
4. Check the counts of the `atoms: … bonds: … angles: … dihedrals: … impropers: …` line.

   | counts | then |
   |---|---|
   | one species chosen: atoms `<K>` times those of one molecule (step 1), every other count a multiple of `<K>` | step 5 |
   | one species chosen, and a count that is not so | stop: a wrong id was chosen, or the input has bonds between molecules; show the step 1 list and confirm the ids with the user |
   | several species chosen | step 5 |

   Bonds, angles, dihedrals and impropers between a chosen and an unchosen molecule are left out: when they explain a shortfall, tell the user so before going on.
5. Check the energy against LAMMPS's own extraction before `<output>` goes into a production run; the user says the file is only for viewing: skip this step. No `<lammps_input>`: ask the user "I need a LAMMPS input script (pair/bond/angle/dihedral/improper styles) to verify the extraction. Provide the path, or answer `skip` to accept the file without the energy check." and wait for a path or `skip`. Then:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/extract-molecules/scripts/extract.py check "<input>" "<output>" -m "<mols>" --lammps-input "<lammps_input>" --dir "<check_dir>"
   ```

   It waits for its batch job (`runner.mode` `slurm`) or runs in the shell (`local`), then prints each energy term of both and `ENERGY CHECK: …`.

## Results

| printed | next action |
|---|---|
| `mols <a>-<b>: <n> x <atoms> atoms, <formula>, <charge> e each` and `atoms <t> of <h> in the header, …` (step 1) | as the table of step 1 says; name each group by its formula when you show the list |
| `EXTRACT done: …` and `VERDICT=PASS` (exit 0) | step 4 |
| `VERDICT=NEED` and `NEED:` lines (exit 10) | ask the user each NEED question as printed: the chosen molecules carry a whole-number charge (an ion was chosen), or some H carry a negative charge; yes: run step 3 again with the option it names, `--net-charge <net_charge>` or `--min-h-charge <value>`; no: stop |
| `VERDICT=FAIL` (exit 3) | `<output>` was renamed `<output>.QUARANTINE`: the charges of `<input>` are not usable; report the FAIL lines as printed and STOP |
| `error: -m lists a molecule id more than once` or `error: -m takes molecule ids, comma-separated` (exit 2) | show the step 1 list and ask the user for the ids again, each once |
| `ValueError: selected mol_id <m> has no atoms` or `no atoms found with mol_id in […]` (exit 1) | `<m>` is not a molecule of `<input>`: show the step 1 list and ask the user again |
| `DataError: Atoms line with <n> values; atom_style full has 7, or 10 with image flags` or `DataError: atom_style <style>; this reader takes atom_style full` (exit 1) | STOP: the Atoms lines are of another atom style; tell the user |
| `DataError: <section> line with <n> values, <m> needed` (exit 1) | STOP: that Bonds, Angles, Dihedrals or Impropers line has fewer atom ids than its section needs; tell the user |
| `DataError: <section> line <n> names atom <m>, which is not in Atoms` (exit 1) | STOP: the input's terms name atoms it does not hold; tell the user |
| `DataError: empty file` (exit 1) | wrong path: ask the user for the file |
| `FileNotFoundError` (exit 1) | `<input>` or the folder of `<output>` does not exist: ask the user for the right path |
| `error: -o names the input file` (exit 2) | ask the user for another `<output>` |
| another `error:` of the option parser (exit 2) | fix the command: `-m` and `-o` are required; `check` also needs `--lammps-input` and `--dir` |
| another traceback (exit 1) | report its last line to the user |
| `ENERGY CHECK: MATCH` (exit 0, step 5) | hand `<output>` on: to merge-data for merging, to wrap-unwrap for wrapping or unwrapping, except a `tilted box` (Limits) |
| `ENERGY CHECK: DIFFER` (exit 1, step 5) | STOP: `<output>` does not give the energy of LAMMPS's own extraction; report the terms marked `DIFFER` and `<lammps_input>`, and keep `<output>` out of use |
| `ERROR: LAMMPS gave no energy; see <log> and <screen>` (exit 3, step 5) | report the `ERROR` lines of the two files named; a refused job: also `<check_dir>/job.out` and the `job:` line, which the user corrects in `runner.slurm` |
| `ERROR: set binaries.lammps in molagent.json` (exit 4, step 5) | ask the user to set `binaries.lammps`, or run `/molagent:doctor`; then step 5 again |
| step 5: LAMMPS warns `Inconsistent image flags` | the image flags came from `<input>` as they are, and the energy does not depend on them; for whole molecules with consistent flags: step 2 on `<input>` |

## Options

| option | default | meaning |
|---|---|---|
| `-m <mols>` | — | the molecule ids to keep, comma-separated, each once; the k-th id becomes molecule k |
| `-o <output>` | — | the file to write |
| `--net-charge <net_charge>` | 0 | the whole-number charge the chosen molecules carry; only after the user confirmed it |
| `--min-h-charge <value>` | — | the lowest H charge the user confirmed as intended, as the NEED question names it |
| `--keep-original-ids` | off | keep the atom, molecule, bond, angle, dihedral and improper ids of `<input>`; only the filter runs |
| `--lammps-input <lammps_input>`, `--dir <check_dir>` (check) | — | the production input whose units, atom_style, boundary, styles, `pair_modify`, `special_bonds` and kspace lines the energy check uses; the folder for its files |

## Outputs

| file | content |
|---|---|
| `<output>` | the atoms of the chosen molecules, ids 1..N molecule by molecule in the order of `<mols>` and by input id inside a molecule, molecule ids 1..K; each charge, coordinate, box bound and tilt as the input's number exactly; image flags as in `<input>` (`0 0 0` for an input without); atom and term comments kept; the bonds, angles, dihedrals and impropers with all their atoms chosen, renumbered from 1; the velocities of the chosen atoms; the header's type counts, and every other section (Type Labels, Masses, every Coeffs) as in `<input>`, in the order LAMMPS writes them |
| `<output>.QUARANTINE` | `<output>` when the charge check failed |
| `<check_dir>/in.lammps.lmp`, `in.output.lmp`, `job.sh`, `log.lammps.lammps`, `log.output.lammps`, `screen.*.txt`, `job.out` (step 5) | LAMMPS's own extraction and the output's run, the job script, the logs, the job's output (slurm) |

## Limits

| cannot do | use instead |
|---|---|
| choose atoms by atom id, type, element or region, or keep part of a molecule | ask the user for whole molecule ids |
| extract from a pdb, mol2, xyz, gro or another format than LAMMPS data, or from a GROMACS topology | — |
| combine two data files, or delete molecules by overlap | merge-data |
| make molecules whole, wrap them into the box, fix image flags | wrap-unwrap |
| merge, wrap or unwrap a `tilted box`: merge-data and wrap-unwrap refuse a nonzero `xy xz yz` line | — |
| pack new copies of a molecule | solvent-pack |
| read a trajectory (`.lammpstrj`) | extract from the matching data file |
| other atom styles | — |
