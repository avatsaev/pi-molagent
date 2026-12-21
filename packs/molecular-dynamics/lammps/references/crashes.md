# lammps: crashed and stopped runs

## Error messages

The explanations of LAMMPS's run-time errors are in `https://docs.lammps.org/Errors_details.html`; a message with a link in the log points to its own paragraph there.

| message | cause | fix |
|---|---|---|
| `Out of range atoms - cannot compute PPPM` | atoms move too fast, the neighbor skin is too small, or the neighbor lists are not rebuilt often enough; the charges then cannot be put on the PPPM grid (`Errors_details.html`) | minimise first; remove overlapping atoms; a shorter timestep; a larger skin (`neighbor`) or more frequent rebuilds (`neigh_modify`) |
| `Bond atoms missing` (or angle, dihedral, improper atoms) | the bonded atoms are too far apart for the communication cutoff of the ghost atoms: the bond has blown apart, or the cutoff is short (`Errors_details.html`) | minimise and a shorter timestep; a C–H stretch near 3000 cm⁻¹ has a period of about 11 fs, so 2 fs gives 5.5 points per period; `comm_modify cutoff` only for a long bond that is real |
| `Must redefine kspace_style after changing to triclinic box` | `kspace_style` came before `read_data` of a triclinic box | `kspace_style` after `read_data` (`references/inputs.md`) |
| `Unrecognized … style` | the style's package is not in this build | `references/running.md`, Packages |
| `Must use kspace_modify gewald for uncharged system` | a long-range coulomb style on a system without charges | `kspace_style none` and a pair style without long-range coulomb, such as `pair_style lj/cut 12.0` (lammps-run's Results) |

A run of lammps-run that failed: lammps-run's step 4 (`lammps.sh status`) names the file to read.

## Continue a stopped run

1. Read the original input of this run.
2. Count the frames of the trajectory; the last whole frame is the starting point:

   ```bash
   grep -c "ITEM: TIMESTEP" traj.lammpstrj
   ```

3. Copy the original input as the start, under a new name; change as few lines as possible.
4. Without a restart file: `read_restart` becomes `read_data` and `read_dump … x y z box yes replace yes`. `read_dump` sets the current step to the step of the snapshot (its `timestep` keyword, default yes; `read_dump.html`).
5. A step count other than the snapshot's (phases with different timesteps) is set with `reset_timestep` after `read_dump`, counted phase by phase.
6. Set the timestep of the phase; a smaller one after a blow-up.
7. A dump without the fields `vx vy vz` gives no velocities: `velocity all create T_RECOVERY seed dist gaussian` (`read_dump.html`, `velocity.html`).
8. Keep every compute, fix, variable and dump line as in the original.
9. Append to the outputs: `dump_modify … append yes`, and `fix print` with `append <name>` (`references/inputs.md`).
10. Compute the remaining phases from the step of the crash.
11. Write every output under a new name, so that no existing file is overwritten.
