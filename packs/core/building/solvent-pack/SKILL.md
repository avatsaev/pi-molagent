---
name: solvent-pack
description: Pack copies of one molecule, or a blend of several, into an orthorhombic box from two of a count, a density and a box; every copy whole and checked, in the format of the input. LAMMPS atom_style full data files give a data file with their force fields, optionally packed from conformers of a LAMMPS run. A mol2, pdb or xyz gives the same format, geometry only. Use when the user says build a solvent box, pack 500 DME at 0.87 g/cm3, make a bulk box, mix polymer and acceptor 80 to 20, a loose box of chains to compress with NPT. Not for a solute put into a finished box (use merge-data).
metadata:
  requires: numpy
  optional: lammps
---

# solvent-pack

Writes `<output>`: `<count>` copies of the molecule of each `<input>`, whole, at random positions and orientations in an orthorhombic box from the origin, no atom of one copy closer than `<min_dist>` to an atom of another.

## Inputs

| input | from | default |
|---|---|---|
| `<input>`: one molecule, a LAMMPS data file atom_style full (`.data`, `.lmp`), a `.mol2`, `.pdb` or `.xyz`; its atoms in any order; for a blend one file per species, all of one format | file | — |
| two of: `<count>` copies (or `<atoms>`, about so many atoms in all), `<density>` in g/cm³, `<box>` (`<l>` Å cubic, or `<lx>,<ly>,<lz>`) | user | — |
| a blend: `<count>` per species, or the share of each and `<ratio_by>`: `weight`, `volume` or `number` | user | — |
| `<molecule_charge>`: the whole-number charge of the molecule (LAMMPS data input) | user | 0 |
| `<output>`: the file to write | default | `<stem>_packed/<stem>_packed<input extension>` in the folder of the first `<input>`; `<stem>` its name without the extension, for a blend the names joined by `_` |
| where the packing runs | config | `runner.mode`: `slurm` submits a batch job with `runner.slurm.submitter`, `runner.slurm.default_partition`, `runner.slurm.account`, `runner.slurm.qos`, after the commands of `cluster.preflight`; the job loads `cluster.extra_modules` and `binaries.lammps_module` with `cluster.module_load_cmd`; `local` packs in the shell |
| the LAMMPS of the conformer run | config | `binaries.lammps`, else `binaries.lammps_fallback`, under `runner.local.mpirun` |

## Steps

1. Get two of `<count>` (or `<atoms>`), `<density>`, `<box>` from the user, and for a blend the amounts. The user gave one: ask "You gave <the one given>. I need one more: a count, a target density in g/cm^3, or a box edge in Angstrom. Which?" and wait. The user gave none: ask for two. Take every other value from Options.
2. Pack one molecule with the first command, a blend with the second. With a box, give `--box-cubic <l>` or `--box "<lx>,<ly>,<lz>"` in place of the missing number; add `--conformers` only when the user asks for conformers, and `--molecule-charge` or `--min-h-charge` only after the user answered the NEED question that names it (Results).

   ```bash
   python3 $MOLAGENT_SKILLS/solvent-pack/scripts/pack.py --input "<input>" --count <count> --density <density> --yes
   ```

   ```bash
   python3 $MOLAGENT_SKILLS/solvent-pack/scripts/pack.py --input "<input_1>" --input "<input_2>" --ratio <share_1>,<share_2> --ratio-by <ratio_by> --atoms <atoms> --density <density> --yes
   ```

   It prints the feasibility of the request (`FEASIBLE`, `SLOW`, `WILL STALL` or `IMPOSSIBLE`) and the audit of the run, then packs (`runner.mode` `local`) or submits the batch job (`slurm`).
3. `Submitted batch job <jobid>`: wait until `squeue -h -j <jobid>` prints nothing, then read `<run_folder>/details/pack_<jobid>.log` as the output of step 2; `<run_folder>` is the folder of `<output>`.
4. Check the output: `[OK]  No inter-molecular contacts below 1.50 Ang`, `[OK]  Every copy is whole` with the molecules asked for, `VERDICT=PASS` after each `CHARGE CHECK` (LAMMPS data), then `Done.  Outputs:` and the path of each file. Act on any other line as Results says.
5. Report `<output>`, the counts, for a blend the `share` lines, the box and the `Density (actual)` line of the audit. Without `--conformers`, add: "Packed without conformer harvest: every copy is the same geometry, rotated. Add `--conformers` to sample shapes first." With `interactions     : chain` in the audit, add: "The chains start more extended than in a melt; follow their radius of gyration (traj-rg) in the MD until it is steady."

## Results

| printed | next action |
|---|---|
| `Done.  Outputs:` and the paths (exit 0) | step 4 |
| `Submitted batch job <jobid>` (exit 0) | step 3 |
| `FEASIBLE`, `SLOW` or `Start <k> of 5` | packing goes on |
| `WILL STALL` or `IMPOSSIBLE`, then `min_dist <a> -> <b> Ang` | packing goes on with `<b>`; report `<b>` as the spacing used |
| `[STOP] <n> molecules will not fit at this density without atoms overlapping` (exit 1) | ask the user for a lower density or a smaller count; `--allow-dense` only when the user asks for it |
| `[STOP] the molecule is <l> Ang across and the shortest box side is <s> Ang` (exit 1) | ask the user for one of the three options it prints |
| `[ERR] you gave a count but no box and no density`, another `[ERR] you gave`, `nothing to pack from` or `a blend needs the amount of each species` (exit 1) | step 1 |
| `[ERR] --count`, `--atoms`, `--ratio`, `--densities`, `--molecule-charge` or `--conformers` with what is wrong (exit 1) | correct the option: one number per `--input` |
| `[ERR] the --input files are of different formats` (exit 1) | bring them to one format: structure-convert, or forcefield-opls for LAMMPS data |
| `[STOP] <section>: '<a>' is written for <style>, '<b>' for <style>` (exit 1) | STOP: the force fields do not go into one box; tell the user |
| `[STOP] <input>: <n> bond(s) are cut by the walls of the file's own box` (exit 1) | wrap-unwrap `unwrap.py` on `<input>`, then step 2 with its output |
| `[STOP] the box is too full: in 5 starts, copy <k> of <n> … found no free place` (exit 1) | nothing was written: ask the user for a lower density, a larger box, fewer molecules or a smaller `--min-dist` |
| `[STOP] the input molecule stopped at the charge check above (exit 10)` after `VERDICT=NEED` (exit 1) | ask the user each NEED question as printed: the molecule carries a whole-number charge, or some H carry a negative charge; yes: step 2 with the option it names, `--molecule-charge <charge>` or `--min-h-charge <value>`; no: stop |
| `[STOP] the input molecule stopped at the charge check above (exit 3)` after `VERDICT=FAIL` (exit 1) | STOP: the charges of `<input>` are not usable; report the FAIL lines as printed |
| `[STOP] <n> packed file(s) failed and were renamed <file>.QUARANTINE` (exit 1) | STOP: the file is not usable; report the `[FAIL]` lines, or the FAIL lines of its `CHARGE CHECK`, as printed |
| `NOTE: <text>` | tell the user: elements read from atom names, atom lines read by their fields, bonds left out, or what the writer changed |
| `SPREAD  atoms 1-<n> (<n> atoms): total <q> e -> <z> e, <d> e added to every atom` | the molecule's rounding leftover was spread over its atoms in `details/<stem>_spread<ext>`, which was packed; report `<q>` and `<d>` |
| `[STOP] spread_charge.py stopped (exit <n>)` (exit 1) | STOP: report the `SPREAD` line above it |
| `[!]  WARNING: '<label>' longest dim` | the molecule is longer than 0.9 of the shortest box side; report it |
| `--min-dist <d> allows them: minimise the box` | tell the user to minimise `<output>` (lammps-run) before MD |
| `left out <n> frame(s)` | conformers that were not sound were not used; the rest are |
| `[ERR] --input not found` (exit 1) | ask the user for the path |
| `[ERR] <input>: unrecognised format` (exit 1) | convert `<input>` to mol2, pdb, xyz or LAMMPS data with structure-convert, then step 2 |
| `[ERR] <input>: <n> molecules or frames in one file` (exit 1) | ask the user which; write it into its own file with structure-convert |
| `[ERR] <input>: Triclinic input box detected` or `cell angles are` (exit 1) | STOP: the input has a tilted cell; tell the user |
| `[ERR] <input>: <section> section` or `type '<t>' is a label` (exit 1) | STOP: the data file holds what the packer cannot carry; tell the user |
| another `[ERR] <input>: <message>` (exit 1) | STOP: report the message; the file does not read as its format |
| `[ERR] no atomic mass known for element` (exit 1) | ask the user for a box instead of the density |
| `[ERR] input is <format>, which carries no force field` (exit 1) | the molecule needs a force field first: forcefield-opls, then step 2 with its `.lmp` |
| `[ERR] input is a LAMMPS data file but --output is` or `[ERR] input is <format> but --output is` (exit 1) | give `--output` the extension of `<input>` |
| `[ERR] the conformer harvest runs LAMMPS NVT in vacuum, which needs a force field` (exit 1) | step 2 without `--conformers`, or forcefield-opls first |
| `[ERR] --box must be 'X,Y,Z' floats` (exit 1) | fix the `--box` value |
| `[ERR] neither binaries.lammps nor binaries.lammps_fallback`, `[ERR] --conformers needs LAMMPS` or `[ERR] the settings that name LAMMPS cannot be read` (exit 1) | ask the user to set `binaries.lammps` and `binaries.lammps_module` in molagent.json, or run `/molagent:doctor` |
| `RuntimeError: [conformer_gen] LAMMPS returned error code`, `none of the <n> frames`, `dump produced 0 frames`, `Dump file not found` or `timed out` (exit 1) | report the `ERROR` lines of `conformer.log` and `lammps_screen.log` it names; the conformer run takes the styles of `references/packing.md` |
| `ValueError: [conformer_gen] Requested T_max` (exit 1) | ask the user for a `--conformer-temp` below 1000 K |
| `[WARN] unknown YAML key '<key>'` | fix the key of the YAML (`references/packing.md`); its value was not used |
| `[STOP] the output directory has a space in its path` (exit 1) | ask the user for a folder without spaces, or step 2 with `--no-submit` on a compute node |
| `ERROR: no SLURM partition` (exit 1) | ask the user to set `runner.slurm.default_partition`, or run `/molagent:doctor` |
| `[ERR] sbatch rc=<n>: <message>` or `[ERR] sbatch: <message>` (exit 1, or the submitter's exit code) | report the message; the user corrects `runner.slurm` |
| `Aborted` (exit 2) | step 2 with `--yes` |

## Options

| option | default | meaning |
|---|---|---|
| `--input <input>` | — | the molecule; once per species for a blend |
| `--atoms <atoms>` | — | about so many atoms in all, in place of `--count` |
| `--ratio <r1>,<r2>`, `--ratio-by weight\|volume\|number` | —, `weight` | a blend: the share of each `--input`, with `--atoms`, or with a box and a density; in place of `--count <n1>,<n2>` |
| `--densities <d1>,<d2>` | van der Waals volumes | `--ratio-by volume`: the density of each pure species in g/cm³ |
| `--count <count>`, `--density <density>`, `--box-cubic <l>`, `--box "<lx>,<ly>,<lz>"` | — | two of count, density and box; `--box` wins over `--box-cubic` |
| `--mode` | from the two given | `box-count`, `count-density` or `box-density` |
| `--output <output>` | Inputs | the file to write; its folder becomes the run folder |
| `--num-structures <n>` | 1 | `<n>` packed files, structure `i` with seed `<seed> + i - 1` |
| `--min-dist <d>` | 2.0 | the least distance in Å between atoms of two copies |
| `--dispersion-k <k>` | 2 | each copy goes to the farthest of `<k>` valid positions |
| `--max-attempts <n>` | 300000 | placement trials per copy |
| `--allow-dense` | off | pack a request the feasibility estimate stops; only when the user asks |
| `--no-randomize` | off | a blend: place the species in input order instead of the largest first |
| `--seed <seed>` | 20260817 | the random seed |
| `--molecule-charge <charge>`, `--min-h-charge <value>` | 0, — | only after the NEED question that names them; a blend: one charge per `--input` (`--molecule-charge=-1,1`) |
| `--conformers [<places>]` | off | pack copies of conformers from an NVT run of the single molecule (LAMMPS data input); `2` or `1,2`: only of these `--input` files |
| `--conformer-mode auto\|vacuum\|chain` | `auto` | `vacuum`: the full force field; `chain`: its Lennard-Jones terms only repel, so a long chain does not collapse onto itself; `auto`: `chain` from a backbone of 50 bonds (`references/packing.md`) |
| `--conformer-temp <t>`, `--conformer-count <n>`, `--conformer-timeout <s>` | `min(500, 200 + 50 sqrt(n_heavy))` K, `min(count x num-structures, 100)`, 7200 | the conformer run: production temperature, frames, wall-clock limit |
| `--allow-extreme-temp`, `--allow-conformer-fallback` | off | only when the user asks: a conformer temperature of 1000 K or more; the input geometry when LAMMPS gives no frame |
| `--lammps-cmd "<cmd>"`, `--ntasks <n>` | Inputs, 8 with `--conformers` else 1 | the LAMMPS command and its MPI ranks; the cores of the batch job |
| `--submit`, `--no-submit` | `runner.mode` | submit a batch job, or pack in the shell |
| `--mem`, `--walltime` | `8gb`, 1 h and `--conformer-timeout` per species with `--conformers` | the batch job |
| `--yes` | off | pack or submit without the confirmation prompt |
| `--config <yaml>` | — | the options as a flat YAML (`references/packing.md`); options on the command line win |

## Outputs

| file | content |
|---|---|
| `<output>`; `<stem>_1<ext>` … `<stem>_<n><ext>` with `--num-structures` | the packed box from the origin, in the format of `<input>`, a molecule id or residue per copy (rows below) |
| `<output>` of a LAMMPS data file | the box as `xlo xhi` …; the force field, the style comments after its Coeffs headers (`Improper Coeffs  # cvff`), atom comments and charges of `<input>` (of `details/<stem>_spread<ext>` after a `SPREAD` line), every copy adding up to a whole number; a blend: the molecules and types of the species one after the other, in input order; positions with 6 decimals; Bonds, Angles, Dihedrals, Impropers; no Velocities, no image flags |
| `<output>` of a mol2 | the box as `CRYSIN`; the names, types and charges of `<input>`; `BOND` with orders |
| `<output>` of a pdb | the box as `CRYST1`; the names, residue names and chains of `<input>`; `CONECT` up to atom 99999 |
| `<output>` of an xyz | the box as `Lattice`; the elements; no bonds |
| `<output>.QUARANTINE` | a packed file that failed the charge check or the check against its molecules |
| `<run_folder>/details/<stem>_spread<ext>` | `<input>` with its leftover from a whole-number charge spread evenly over its atoms (`lib/spread_charge.py`), when it had one |
| `<run_folder>/details/pack_<label>_compute.yaml`, `submit_pack_<label>.slurm`, `config.json`, `pack_<jobid>.log`, `pack_<jobid>.err` | the batch job: its options, script, settings and output |
| `<run_folder>/details/conformer_<label>/molecule.data`, `conformer.in`, `conformer.log`, `lammps_screen.log`, `conformers.dump` | the conformer run |

## Limits

| cannot do | use instead |
|---|---|
| put a solute into a finished box and delete what it overlaps | merge-data |
| write another format than the input's, or read gro, sdf, cif and others | structure-convert |
| a LAMMPS data file from a mol2, pdb or xyz | forcefield-opls, then pack its `.lmp` |
| a tilted box; a data file of another atom style, or with Type Labels, PairIJ or class2 Coeffs | — |
| a conformer run of a force field with other styles than those of `references/packing.md` | pack without `--conformers` |
