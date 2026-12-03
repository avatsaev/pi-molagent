# forcefield-opls examples

Every output was made by forcefield-opls with these commands:

```bash
S="$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh"
bash "$S" prep <input> <outdir>                                      # pdb input only
bash "$S" plan <input> <outdir> --improper-style harmonic-optimized <options>
bash "$S" run <outdir>
bash "$S" neutralize <outdir>                                        # runs that ended NEEDS_DECISION
```

Each folder keeps `final.lmp`, `settings.lammps`, `details/final.mol2` and `details/REPORT.md` of its run, and `prep.json` for the pdb input; paths are written as `<OUTDIR>`, `$MOLAGENT_PKG_ROOT` and `$HOME`. The inputs are in `inputs/`.

| folder | input | options | route | leftover spread |
|---|---|---|---|---|
| `whole_vs_fragmented/whole` | `pm6.mol2`, 158 atoms | — | WHOLE | — |
| `whole_vs_fragmented/fragmented` | `pm6.mol2` | `--force-fragment --max-fragment-atoms 120` | FRAGMENTED, bridge radius 7: 80, 80, 134 atoms | −0.0214 e |
| `improper_styles/harmonic-optimized` | `pm6.mol2` | — | WHOLE | — |
| `improper_styles/harmonic-converted` | `pm6.mol2` | `--improper-style harmonic-converted` | WHOLE | — |
| `improper_styles/cvff` | `pm6.mol2` | `--improper-style cvff` | WHOLE | — |
| `input_formats/from_mol2` | `pm6.mol2` | — | WHOLE | — |
| `input_formats/from_pdb` | `inputs/pm6_derived.pdb` | `prep`, then `--confirm-perceived` | WHOLE | — |
| `chain_scaling/n1` | `pm6.mol2` | `--head 106 --tail 1 --n-monomers 1` | WHOLE: 158 atoms | — |
| `chain_scaling/n2` | `pm6.mol2` | `--n-monomers 2`, 314 atoms | STANDIN: 158, 146 atoms | +0.0158 e |
| `chain_scaling/n3` | `pm6.mol2` | `--n-monomers 3`, 470 atoms | STANDIN: 158, 146 atoms | +0.0278 e |
| `chain_scaling/n5` | `pm6.mol2` | `--n-monomers 5`, 782 atoms | STANDIN: 158, 146 atoms | +0.0514 e |
| `above_the_limit/208_atoms` | `bo.mol2`, 208 atoms | — | FRAGMENTED, bridge radius 8: 142, 35, 35, 172, 172 atoms | −0.0301 e |
| `above_the_limit/244_atoms` | `IEICO-4F.mol2`, 244 atoms | — | FRAGMENTED, several bridges: 140, 54, 54, 170, 145 atoms | −0.0579 e |
| `above_the_limit/273_atoms` | `SF-PDI2.mol2`, 273 atoms | — | FRAGMENTED, bridge radius 4: 118, 157, 153 atoms | −0.0770 e |
| `whole_vs_fragmented_y6/whole` | `y6.mol2`, 187 atoms | — | WHOLE | — |
| `whole_vs_fragmented_y6/fragmented` | `y6.mol2` | `--force-fragment --max-fragment-atoms 160` | FRAGMENTED, bridge radius 8: 157, 32, 169 atoms | −0.0036 e |

Every `final.lmp` passes the verification shown in its `REPORT.md`.

## What the examples show

| comparison | result |
|---|---|
| whole vs fragmented route | every atom, bond, angle, dihedral and improper instance has the same parameters (`TOTAL_INSTANCE_MISMATCHES=0` from `scripts/finish.py bench`, pm6 and y6); charges differ by up to 0.05 e, as they are computed per fragment; single points with `whole_vs_fragmented/sp.in` (`lmp -in sp.in -var datafile <final.lmp> -var logtag <tag>`) differ in E_coul only: pm6 9.78154653 vs 9.36447482, y6 10.70694323 vs 10.45488533 kcal/mol |
| chain length 1, 2, 3, 5 | the same coefficient sets as the whole run of the monomer: 24 atom, 41 bond, 82 angle, 141 dihedral, 22 improper types |
| mol2 vs pdb input | the same atoms, types, charges, coefficients, bonds, angles and dihedrals; the coordinates and the box agree to the pdb's 3 decimals; 5 of the 36 impropers list their atoms in another order (VMD's order, which harmonic-optimized keeps); the type names start with `PM_` and `IN_`; OpenBabel perceived the pdb's bond orders, the user confirmed them with `--confirm-perceived`, and `prep.json` records `"bond_orders": "perceived"` |
| `cvff`, `harmonic-converted`, `harmonic-optimized` impropers | `cvff`: LigParGen's impropers, its order and K, d, n, E_imp 0.583999 kcal/mol, as LigParGen's own file at these coordinates; `harmonic-converted`: the same atoms and order, K = 2 K, χ0 = 180°, E_imp 0.585887; `harmonic-optimized`, the custom optimized parametrization (unpublished; reference to follow): VMD's impropers with the centre exchanged with position 1, K = 86.6, or 136.4 when one of the four atoms is O, χ0 = 0, E_imp 2.328495 (LAMMPS run 0 of each `final.lmp`, `references/impropers.md`) |

## Bridge radius

On the fragmented route, bridge radii 8 down to 3 are tried and the largest that passes preflight is used: every atom, bond and angle covered, every fragment within the size limit. When none passes, several smaller bridges cover the molecule (IEICO-4F). `--bridge-radius` pins one radius. A fragment option that cannot be met stops the plan with `NEEDS_INPUT` and the reason for every radius; on a chain that the job relaxes first (DEFERRED), the job checks it after the relaxation and ends `FAILED`, with the reasons in `logs/redesign.log`.

## Charges

CM1A-LBCC. On the fragmented and stand-in routes the total can miss the net formal charge: up to 0.5 e the run ends `NEEDS_DECISION`, and `neutralize` spreads the leftover evenly over all atoms after the user agrees; more than 0.5 e fails. DFT (CM5) charges come from dft-charges-v2.
