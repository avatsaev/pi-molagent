---
name: extract-molecules
description: Write a LAMMPS atom_style full data file that holds only the molecules chosen by molecule id, with atom ids renumbered molecule by molecule, molecule ids 1..K in the order chosen and the bonds, angles, dihedrals and impropers inside them remapped; Masses, every Coeffs section, box, image flags and atom comments kept. Use when the user says extract chains, keep only molecules 2,3,6, pull 5 chains out of the bulk system, drop the solvent and keep the polymer, make a polymer-only data file, take a subset of a LAMMPS data file, or needs contiguous atom ids per chain for Colvars atomNumbersRange.
---

# extract-molecules

Writes `<output>`: the molecules of `<input>` listed in `<mols>`, with atom ids 1..N molecule by molecule and molecule ids 1..K in the order of `<mols>`.

## Inputs

| input | from | default |
|---|---|---|
| `<input>`: a LAMMPS data file, atom_style full (`id mol type q x y z`, with or without `ix iy iz`) | file | — |
| `<mols>`: the molecule ids to keep, comma-separated, each once, in the order that numbers them 1..K | user | — |
| `<output>`: the file to write | user | — |
| drop the Velocities section of `<input>` | user | — |
| `<net_charge>`: the whole-number charge the chosen molecules carry | user | 0 |
| `<lammps_input>`: the LAMMPS input script of the production run | user | — |
| `<origids_output>`: the copy with the ids of `<input>` (step 5) | default | `<output>` with `.data` replaced by `_origids.data` |
| `<check_dir>`: an empty folder for the files of step 5 | default | `energy_check` next to `<output>` |
| the LAMMPS binary and module, and the job of step 5 | config | `binaries.lammps` (`binaries.lammps_fallback` when it is empty), `binaries.lammps_module`, `runner.mode`, `runner.slurm.submitter`, `runner.slurm.default_partition`, `runner.slurm.account`, `runner.slurm.qos`; the step 5 command reads them |

## Steps

1. List the molecules of `<input>`: each run of consecutive molecule ids with the same atom count, then the atom total, the columns of the Atoms lines, the Velocities section and a tilted box.

   ```bash
   awk '/^[ \t]*[0-9]+[ \t]+atoms[ \t\r]*(#.*)?$/ && !f {h = $1}
   /xy[ \t]+xz[ \t]+yz/ {tl = ($1 != 0 || $2 != 0 || $3 != 0)}
   /^Atoms/ {f = 1; next}
   /^Velocities/ {v = 1}
   /^[A-Za-z]/ {f = 0}
   f {sub(/#.*/, ""); if (NF >= 7) {n[$2]++; t++; k = NF; if (!t0 || $2 < lo) lo = $2; if (!t0 || $2 > hi) hi = $2; t0 = 1}}
   END {for (m = lo; t0 && m <= hi + 1; m++) {if ((m in n) && n[m] == c && m == p + 1) {p = m; continue}
          if (c != "") print "mols " s "-" p ": " c " atoms each"; if (m in n) {s = m; p = m; c = n[m]} else c = ""}
        print "atoms " t + 0 " of " h + 0 " in the header, columns " k + 0 (v ? ", Velocities section" : ", no Velocities section") (tl ? ", tilted box" : "")}' "<input>"
   ```

   The user gave explicit ids: use them. Otherwise show the list and ask "Which molecule ids should I extract? Give a comma-separated list in the order you want them numbered 1..K (e.g. `2,3,6,7,10`)." and wait. Each id must be in the list, each once; otherwise show the list and ask again. Then act on the last line:

   | last line shows | then |
   |---|---|
   | two different atom numbers, or columns other than 7 and 10 | STOP: the Atoms lines are not `id mol type q x y z [ix iy iz]`; tell the user |
   | equal atom numbers, columns 10 | step 3; the image flags are kept as they are |
   | equal atom numbers, columns 7, `tilted box` | step 3; the output gets the image flags `0 0 0`, which give LAMMPS the same energy (each bond by its shortest image); step 2 takes no tilted box (Limits): tell the user that a molecule across a box wall stays cut in a viewer |
   | equal atom numbers, columns 7, no `tilted box`, a chosen molecule may cross a box wall | step 2 |
   | equal atom numbers, columns 7, no `tilted box`, no chosen molecule across a box wall | step 3; the output gets the image flags `0 0 0` |
2. Make the molecules whole and give them image flags with wrap-unwrap, then use `<unwrapped>` as `<input>` from step 1 on:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/wrap-unwrap/scripts/unwrap.py "<input>" -o "<unwrapped>"
   ```

   `UNWRAP done:` (exit 0): step 1 with `<unwrapped>`. Any other line: act as the Results of wrap-unwrap say.
3. Extract. Step 1 printed `Velocities section`: before the command, ask the user the question of the Velocities row of Results and wait; yes: add `--drop-velocities`; no: stop. Add `--net-charge <net_charge>` only after the user confirmed that charge (Results).

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/extract-molecules/scripts/extract.py "<input>" -m "<mols>" -o "<output>"
   ```

   The command reads no config and needs no batch job. Check `EXTRACT done:`, the line `renumbered: atoms 1..<N>, mols 1..<K>` with `<K>` the number of ids in `<mols>`, and `VERDICT=PASS` at the end of the charge check (`CHARGE CHECK` …): every molecule and the selection add up to a whole number, the selection to `<net_charge>`, H positive, O and F negative. Go to step 4.
4. Check the counts of the `atoms: … bonds: … angles: … dihedrals: … impropers: …` line.

   | counts | then |
   |---|---|
   | `bonds: 0`, the header of `<input>` has bonds, and a chosen molecule has more than one atom (step 1) | STOP: the Bonds section names atom ids that are not in Atoms; tell the user |
   | any other counts, one species chosen: atoms `<K>` times those of one molecule (step 1), every other count a multiple of `<K>` | step 5 |
   | any other counts, one species chosen, and a count that is not so | stop: a wrong id was chosen, or the input has bonds between molecules; show the step 1 list and confirm the ids with the user |
   | any other counts, several species chosen | step 5 |

   Bonds, angles, dihedrals and impropers between a chosen and an unchosen molecule are left out: when they explain a shortfall, tell the user so before going on.
5. Check the energy before `<output>` goes into a production run; the user says the file is only for viewing: skip this step. No `<lammps_input>`: ask the user "I need a LAMMPS input script (pair/bond/angle/dihedral/improper styles + `run 0`) to verify the extraction. Provide the path, or answer `skip` to accept the file without the energy check." and wait for a path or `skip`. Write the copy with the input's ids, with the options of step 3:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/extract-molecules/scripts/extract.py "<input>" -m "<mols>" -o "<origids_output>" --keep-original-ids
   ```

   In `<check_dir>`, write `in.output.lmp` and `in.origids.lmp`: the `units`, `atom_style`, styles and `special_bonds` lines of `<lammps_input>`, then `read_data` of `<output>` or of `<origids_output>`, `thermo_style custom step pe`, `thermo_modify format float %.12g` and `run 0`; for a `tilted box`, `kspace_style` after `read_data`. Then run both, in one batch job with `runner.mode` `slurm`, in the shell with `runner.mode` `local`:

   ```bash
   cd "<check_dir>" && RUN=$(python3 -c 'import json, os, sys; c = json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])); b, r = c.get("binaries") or {}, c.get("runner") or {}; s = r.get("slurm") or {}; lmp = b.get("lammps") or b.get("lammps_fallback") or sys.exit("ERROR: set binaries.lammps in molagent.json"); job = ["#!/bin/bash", "set -e"] + (["module load " + b["lammps_module"]] if b.get("lammps_module") else []) + ["%s -in in.%s.lmp -log log.%s.lammps" % (lmp, t, t) for t in ("output", "origids")]; open("sp.sh", "w").write("\n".join(job) + "\n"); opts = ["--%s=%s" % (o, s[k]) for k, o in (("default_partition", "partition"), ("account", "account"), ("qos", "qos")) if s.get(k)]; print("bash sp.sh" if r.get("mode") == "local" else " ".join([s.get("submitter") or "sbatch", "--wait", "--ntasks=1", "--time=00:30:00", "--output=sp.job.out"] + opts + ["sp.sh"]))') && $RUN; echo "EXIT=$?"; grep -h -A1 PotEng log.output.lammps log.origids.lammps
   ```

## Results

| printed | next action |
|---|---|
| `mols <a>-<b>: <n> atoms each` and `atoms <t> of <h> in the header, columns <k>, …` (step 1) | as the table of step 1 says |
| `EXTRACT done: …` and `VERDICT=PASS` (exit 0) | step 4 |
| `VERDICT=NEED` and `NEED:` lines (exit 10) | ask the user each NEED question as printed: the chosen molecules carry a whole-number charge (an ion was chosen), or some H carry a negative charge; yes: run step 3 again with the option it names, `--net-charge <net_charge>` or `--min-h-charge <value>`; no: stop |
| `NEED: The input has a Velocities section; the output will have no velocities.` and `NEED: Proceed? (yes = re-run with --drop-velocities / no = stop)` (exit 10, no file written) | the Velocities question: ask it as printed; yes: run step 3 again with `--drop-velocities`; no: stop |
| `VERDICT=FAIL` (exit 3) | `<output>` was renamed `<output>.QUARANTINE`: the charges of `<input>` are not usable; report the FAIL lines as printed and STOP |
| `error: -m lists a molecule id more than once` (exit 2) | show the step 1 list and ask the user for the ids again, each once |
| `ValueError: selected mol_id <m> has no atoms` or `no atoms found with mol_id in […]` (exit 1) | `<m>` is not a molecule of `<input>`: show the step 1 list and ask the user again |
| `ValueError: invalid literal for int()` (exit 1) | `<mols>` holds something other than integers and commas: ask the user again |
| `ValueError: failed to parse Atoms line …` (exit 1) | STOP: the Atoms lines are of another atom style, or give a type label in place of the type number; tell the user |
| `ValueError: failed to parse Bonds line …`, or of an `Angles`, `Dihedrals` or `Impropers` line (exit 1) | STOP: that line gives a type label in place of the type number, fewer atom ids than its section needs, or another word that is not a whole number; tell the user |
| `ValueError: empty file: …` (exit 1) | wrong path: ask the user for the file |
| `FileNotFoundError` (exit 1) | `<input>` or the folder of `<output>` does not exist: ask the user for the right path |
| `error: -o names the input file` (exit 2) | ask the user for another `<output>` |
| another `error:` of the option parser (exit 2) | fix the command: `-m` and `-o` are required |
| another traceback (exit 1) | report its last line to the user |
| `EXIT=0` and two equal `PotEng` values (step 5) | hand `<output>` on: to merge-data for merging, to wrap-unwrap for wrapping or unwrapping, except a `tilted box` (Limits) |
| `EXIT=0` and two different `PotEng` values (step 5) | STOP: the remapped bonded terms are wrong; report both values and `<lammps_input>`, and keep `<output>` out of use |
| `ERROR: set binaries.lammps in molagent.json` and `EXIT=1` (step 5) | ask the user to set `binaries.lammps`, or run `/molagent:doctor`; then step 5 again |
| another `EXIT=` above 0 (step 5) | report the `ERROR` line of `sp.job.out` (slurm), of the shell output (local) or of the two logs; a refused job: show the submitter's error, which the user corrects in `runner.slurm` |
| step 5: LAMMPS warns `Inconsistent image flags` | the image flags came from `<input>` as they are, and the energy does not depend on them; for whole molecules with consistent flags: step 2 on `<input>` |

## Options

| option | default | meaning |
|---|---|---|
| `-m <mols>` | — | the molecule ids to keep, comma-separated, each once; the k-th id becomes molecule k |
| `-o <output>` | — | the file to write |
| `--drop-velocities` | off | write `<output>` without the Velocities section of `<input>`; only after the user said yes |
| `--net-charge <net_charge>` | 0 | the whole-number charge the chosen molecules carry; only after the user confirmed it |
| `--min-h-charge <value>` | — | the lowest H charge the user confirmed as intended, as the NEED question names it |
| `--keep-original-ids` | off | keep the atom, molecule, bond, angle, dihedral and improper ids of `<input>`; only the filter runs |

## Outputs

| file | content |
|---|---|
| `<output>` | the atoms of the chosen molecules, ids 1..N molecule by molecule in the order of `<mols>` and by input id inside a molecule, molecule ids 1..K; each charge, coordinate, box bound and tilt as the same number (6 decimals for a charge, 10 for the others, when they give it exactly, else the shortest exact form); image flags as in `<input>` (`0 0 0` for an input without); atom comments kept; the bonds, angles, dihedrals and impropers with all their atoms chosen, renumbered from 1; the header's type counts, and the lines of the Masses, every Coeffs and every Type Labels section, as in `<input>` (section names without their style comment); no Velocities section |
| `<output>.QUARANTINE` | `<output>` when the charge check failed |
| `<origids_output>` (step 5) | the same atoms and terms with the ids of `<input>` |
| `<check_dir>/sp.sh`, `log.output.lammps`, `log.origids.lammps`, `sp.job.out` (step 5) | the job script, the two LAMMPS logs, the job's output (slurm) |

## Limits

| cannot do | use instead |
|---|---|
| choose atoms by atom id, type, element or region, or keep part of a molecule | ask the user for whole molecule ids |
| combine two data files, or delete molecules by overlap | merge-data |
| make molecules whole, wrap them into the box, fix image flags | wrap-unwrap |
| merge, wrap or unwrap a `tilted box`: merge-data and wrap-unwrap refuse a nonzero `xy xz yz` line | — |
| pack new copies of a molecule | solvent-pack |
| read a trajectory (`.lammpstrj`) | extract from the matching data file |
| other atom styles, or type labels in place of type numbers in Atoms, Bonds, Angles, Dihedrals or Impropers | — |
| keep velocities, or terms between a chosen and an unchosen molecule | — |
| reduce the type counts to the types used: unused types stay, and LAMMPS reads them | — |
