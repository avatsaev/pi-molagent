# forcefield-opls: water

`opls.sh water <outdir> [--model tip4p|tip4p-2005]` (SKILL.md step 1), and `plan` of a water `.mol2` (`--water-model`), copy a ready water model and its own LAMMPS settings, as `settings.lammps`, from `data/water/` into `<outdir>`; nothing is parameterized. LigParGen's oxygen parameters were fitted for oxygen inside larger molecules, not for bulk water, whose density and dielectric they miss. TIP4P is the water model OPLS-AA was parameterized alongside: the consistent choice for a solute with an OPLS-AA force field.

| file in `data/water/` | model | for |
|---|---|---|
| `tip4p.data` | TIP4P, Jorgensen 1983 (default) | water with an OPLS-AA solute |
| `tip4p-2005.data` | TIP4P/2005, Abascal & Vega 2005 (`--model tip4p-2005`) | runs where bulk density and phase behaviour matter most |
| `settings.lammps` | the styles and the constraint TIP4P requires, `qdist` 0.1500 | every TIP4P run |
| `settings_tip4p-2005.lammps` | the same for TIP4P/2005, `qdist` 0.1546 | every TIP4P/2005 run, delivered as `settings.lammps` |

Each data file holds one molecule in a 30 Å box. For a filled box, replicate it or pack it with solvent-pack; the parameters are the same for any number of molecules. lammps-run reads `settings.lammps` from beside the data file, so a run needs no flags.

## What the settings carry

| line | why |
|---|---|
| `fix rigidwater all shake 0.0001 20 100 b 1 a 1` | the models are rigid; a flexible copy is another, unvalidated model. The `100` is how often SHAKE prints its statistics; `0` segfaults a minimisation in LAMMPS 22Jul2025 before its update3 |
| `pair_style lj/cut/tip4p/long 1 2 1 1 <qdist> 12.0 12.0`, `kspace_style pppm/tip4p 1.0e-4` | the negative charge sits on a massless M site that LAMMPS places from `qdist`, so each data file puts the whole negative charge on O |
| `qdist` 0.1500 (TIP4P) or 0.1546 (TIP4P/2005) | the O-to-M distance the charges were fitted with; each model's own settings file has its value in the active `pair_style` line (`test/skills/forcefield-opls/check.mjs`, forcefield-opls-27) |

## Numbers

Both models: r(OH) 0.9572 Å, HOH 104.52°.

| model | q(H) | q(M) | sigma(O) | epsilon(O) | qdist |
|---|---|---|---|---|---|
| TIP4P | +0.52 | -1.04 | 3.15365 Å | 0.1550 kcal/mol | 0.1500 Å |
| TIP4P/2005 | +0.5564 | -1.1128 | 3.15890 Å | 0.1852 kcal/mol | 0.1546 Å |

These charges and geometries give the published dipole moments, 2.18 D and 2.305 D, and the epsilons equal the published kJ/mol values.
