# lammps-run: a system's own settings

A system that needs its own styles or constraints, such as TIP4P water, carries them in a settings file (`--settings`). Use the file as it is, its constraints such as `fix shake` too, without asking the user about its lines.

| line of the settings file | in the deck |
|---|---|
| `pair_style`, `bond_style`, `angle_style`, `dihedral_style`, `improper_style` | replaces the configured style, and the improper_style of the data file (named after `Improper Coeffs`, else by its improper coefficient lines), before `read_data`; a style set to `none` is left out |
| `pair_modify`, `kspace_style`, `special_bonds` | replaces the configured line, after `read_data` |
| `fix` | kept as written, after `read_data` and before the run |
| `timestep` | left out: the timestep is `--timestep`; nvt and npt print an `ALERT` naming both values when they differ |
| any other line, `read_data` among them | left out: the data file is `<structure>` |

A `.mol2` relax keeps the styles of its generic field.

The package ships TIP4P water with its settings: `$MOLAGENT_SKILLS/forcefield-opls/data/water/tip4p.data` and `$MOLAGENT_SKILLS/forcefield-opls/data/water/settings.lammps` (`lj/cut/tip4p/long`, `pppm/tip4p`, `fix shake`).

The plan prints an `ALERT` when the longest cutoff of the deck is longer than half the shortest box side; the run goes on. A shorter cutoff in the settings file, or a larger box, removes it.
