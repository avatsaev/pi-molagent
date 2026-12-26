# solvent-pack: the feasibility estimate, blends, the checks, the conformer run, the YAML form

## The feasibility estimate

`pack.py` judges a request before it places a copy (`scripts/packer_core.py`, FEASIBILITY):

| quantity | value |
|---|---|
| `phi` | count × the volume of the union of spheres of radius `min_dist / 2` on the atoms of one copy (Monte Carlo, seed 20260817) / the box volume |
| `FEASIBLE` | `phi` ≤ 0.20 |
| `SLOW` | 0.20 < `phi` ≤ 0.30 |
| `WILL STALL` | 0.30 < `phi` ≤ 0.38 |
| `IMPOSSIBLE` | `phi` > 0.38, the jamming limit of random sequential addition |

The bands come from 100 water at 1.0 g/cm³: `min_dist` 1.6 Å, `phi` 0.185, packed in 1.2 s; 1.8 Å, 0.249, 10.7 s; 2.0 Å, 0.325, not packed in 120 s. A blend: `phi` is the sum over its species.

`WILL STALL` and `IMPOSSIBLE`: `min_dist` becomes the largest value with `phi` ≤ 0.20, when that value is 1.5 Å or more, and packing goes on (`min_dist <a> -> <b> Ang`); below 1.5 Å the run stops (`[STOP] <n> molecules will not fit`). `--allow-dense` packs the request as given.

The default `min_dist` of 2.0 Å fits DME at 0.87 g/cm³ (172 Å³ per molecule); water at 1.0 g/cm³ (29.9 Å³ per molecule) packs at about 1.66 Å.

A copy without a free place after `--max-attempts` trials starts the box again with other random numbers; after 5 starts the run stops (`[STOP] the box is too full`), and no file is written.

## The amounts of a blend

| `--ratio-by` | molecules of a species in proportion to |
|---|---|
| `weight` | share / molar mass |
| `volume` | share / volume of one molecule: molar mass over its `--densities` value, else the volume inside the van der Waals spheres of its atoms (Bondi radii of `lib/check_contacts.py`, grid 0.2 Å), which takes both species as equally well packed |
| `number` | share |

The numbers are rounded to whole molecules, at least one of each, for `--atoms` atoms in all or for the mass of the box at `--density`; the audit prints the shares they give. The species are placed largest first and written in the order of the `--input` options, each with its own atom, bond, angle, dihedral and improper types. The Coeffs sections of all species must be written for the same styles: the style named after the header, else the improper style by its number of values and `nharmonic` by its lines.

## The checks after packing

The written file is read again and compared with the molecules it was made from; a file that fails is renamed `<file>.QUARANTINE`.

| check | rule |
|---|---|
| whole copies | the atoms and bonds asked for; every bond as long as in its molecule (or its conformer), by minimum image, and every copy with the distances between atoms that follow each other, within 0.0001 Å (LAMMPS data, xyz), 0.001 Å (mol2) or 0.005 Å (pdb); the atom types of the molecule |
| close contacts | no atoms of two copies closer than 1.5 Å, by minimum image; with a `--min-dist` below 1.5 Å a message only |
| charges (LAMMPS data) | `lib/check_charges.py` on each `<input>` with net charge `--molecule-charge`, and on each packed file with the sum of count × charge: whole-number totals, H positive, O and F negative |
| charge leftover (LAMMPS data) | a molecule within 0.001 e of a whole number passes the check; `lib/spread_charge.py` spreads that leftover evenly over its atoms in `details/<stem>_spread<ext>`, which is packed, so the box adds up to a whole number for any count (case `L3_dmso_box_density`: 68 DMSO of +0.0003 e each gave +0.0204 e, above the 0.01 e the check allows a system) |

## The conformer run

`scripts/conformer_gen.py` runs one molecule in vacuum with LAMMPS and takes a conformer from each dump frame:

| setting | value |
|---|---|
| styles | `units real`, `atom_style full`, `pair_style lj/cut/coul/cut 12.5 12.5`, `pair_modify mix geometric tail yes`, `bond_style harmonic`, `angle_style harmonic`, `dihedral_style nharmonic`, `improper_style` the style the input names after `Improper Coeffs` (`Improper Coeffs  # cvff`), else by its improper coefficient lines (3 values cvff, 2 harmonic), else `cvff`, `special_bonds lj/coul 0.0 0.0 0.5`, no kspace |
| box | a cube of half-edge max(span + 12.5 + 5, 1.6 × 12.5) Å around the centred molecule |
| minimisation | `min_style cg`, `minimize 1.0e-6 1.0e-6 10000 100000` |
| equilibration | NVT 500 → 500 K 30 ps, 500 → 500 K 30 ps, 500 → 300 K 40 ps; damping 100 × timestep |
| production | NVT at `--conformer-temp` for 50 ps × the frames, a frame every 50 ps; default min(500, 200 + 50 √n_heavy) K, n_heavy the atoms heavier than 4 u |
| timestep | 2 fs; 1 fs when a temperature is 600 K or more; 800 K or more prints `[WARN]`; 1000 K or more stops without `--allow-extreme-temp` |
| frames | `--conformer-count`, default min(count × num-structures, 100), at most 100 |
| conformers | each frame centred; each copy takes one at random |

### A long chain

A chain alone in vacuum collapses onto itself by its own attraction; in a melt the chains around it balance that attraction (Flory, Principles of Polymer Chemistry, 1953). `--conformer-mode chain`, which `auto` takes for a backbone (the longest shortest path through the bonds) of 50 bonds or more, cuts the Lennard-Jones term of each pair of types at its minimum, 2^(1/6) σ, and shifts it to zero there, so that it only repels. Bonds, angles, dihedrals, impropers and the Coulomb terms within 12.5 Å stay.

These are starting shapes, not melt shapes: without attraction a chain is more extended than in a melt. Measured on a polystyrene 40-mer (4170 g/mol, 500 K, 93 frames; mass-weighted radius of gyration): `chain` 18.0 Å, `vacuum` 10.5 Å; polystyrene melts of 3 and 5 kg/mol have √118 = 10.9 and √205 = 14.3 Å (Harmandaris and Kremer, Macromolecules 2009, 42, 791, Table 2), about 13 Å at this length. The MD of the packed box has to bring the chains to their melt size: follow it with traj-rg until it is steady.

### Which frames are used

A frame is left out when a bond differs by more than 0.4 Å from the input's. The seed of the run comes from `--seed`.

These styles read the data files of forcefield-opls (cases `C3_ffo_conformers`, `C4_dioxane_conformers`). LigParGen data files with `opls` dihedrals stop LAMMPS with `Expected integer parameter` (cases `C1_hex_conformers`, `C2_cb_conformers`).

## The YAML form

`--config <yaml>` reads flat `key: value` lines; a key is an option name with dashes or underscores: `input`, `output`, `mode`, `count`, `atoms`, `ratio`, `ratio_by`, `densities`, `density`, `box_cubic`, `box`, `num_structures`, `min_dist`, `dispersion_k`, `max_attempts`, `allow_dense`, `randomize`, `seed`, `molecule_charge`, `min_h_charge`, `conformers`, `conformer_mode`, `conformer_temp`, `conformer_count`, `conformer_timeout`, `allow_extreme_temp`, `allow_conformer_fallback`, `submit`, `lammps_cmd`, `ntasks`, `mem`, `walltime`. `input: [a.lmp, b.lmp]` is a blend. An option on the command line wins over its key; `--yes` goes on the command line. Examples: `examples/solvent_box_dme.yaml`, `examples/pure_polymer_bulk.yaml`. The batch job reads the same form from `details/pack_<label>_compute.yaml`.

## Tested on

Five LigParGen solvents, chlorobenzene, toluene, DMSO, chloroform and hexane as LAMMPS data, mol2, pdb and xyz; two forcefield-opls data files; every mode; `--num-structures 2`; a tilted box, a gro file, a mol2 named `.gro`, a pdb off its columns; the batch route with a recording submitter; the YAML form; four conformer runs.
