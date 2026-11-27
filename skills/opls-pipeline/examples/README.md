# opls-pipeline examples

Every output was made by forcefield-opls from the input beside it, with this package's pipeline:

```bash
S="$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh"
bash "$S" plan <input> <outdir> --improper-style harmonic
bash "$S" run <outdir>
bash "$S" neutralize <outdir>
```

`neutralize` ran for the fragmented outputs: it spreads the leftover of the per-fragment CM1A-LBCC charges evenly, the step a user agrees to in forcefield-opls.

## `inputs/` and `outputs/`

| molecule | atoms | route | fragments (atoms) | leftover spread |
|---|---|---|---|---|
| `y6` (BTP-4F) | 187 | whole | 1 | — |
| `pm6` (PM6 repeat unit as a molecule) | 158 | whole | 1 | — |
| `bo` (A-D-A like Y6, Cl, C7 arms) | 208 | fragmented, bridge radius 8 | fragK1 142, fragK2 35, fragK3 35, fragJ1 172, fragJ2 172 | −0.0301 e |
| `IEICO-4F` | 244 | fragmented, several bridges | fragK1 140, fragK2 54, fragK3 54, fragM1 173, fragM2 170 | −0.1378 e |
| `SF-PDI2` (spiro-fluorene-linked PDI dimer) | 273 | fragmented, bridge radius 4 | fragK1 118, fragK2 157, fragJ1 153 | −0.0770 e |

Each output folder holds `final.lmp` (LAMMPS `atom_style full`, harmonic impropers: K = 86.6, or 136.4 when one of the four atoms is O, chi0 = 0) and `final.mol2` (the same atoms with chem-env names). Every `final.lmp` passes forcefield-opls's `verify_final.py`: charges sum to 0, every H is positive, every O and F negative. In `pm6.mol2` and `bo.mol2` the bonds inside aromatic rings are labelled `ar`, and the bonds between aromatic-typed atoms outside rings `1`.

## `tests/`: the whole and the fragmented route give the same force field

`pm6` and `y6` fit the whole route. Forced fragmentation runs the same molecule through fragments: `--force-fragment --max-fragment-atoms 120` for pm6 (fragK1 80, fragK2 80, fragJ1 134; radius 7) and `--max-fragment-atoms 160` for y6 (fragK1 157, fragK2 32, fragJ1 169; radius 8). `whole/` and `fragmented/` hold the two outputs.

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts/bench_whole_vs_fragmented.py" --whole whole/final.lmp --fragmented fragmented/final.lmp
```

prints `TOTAL_INSTANCE_MISMATCHES=0` for both: every atom, bond, angle, dihedral and improper instance has the same parameters.

Single points with `sp.in` (`lmp -in sp.in -var datafile <final.lmp> -var logtag <tag>`), kcal/mol:

| term | pm6 whole | pm6 fragmented | y6 whole | y6 fragmented |
|---|---|---|---|---|
| E_bond | 42.77849028 | 42.77849028 | 31.83183864 | 31.83183864 |
| E_angle | 133.78464190 | 133.78464190 | 330.56737473 | 330.56737473 |
| E_dihed | 55.39884411 | 55.39884411 | 21.60230824 | 21.60230824 |
| E_improper | 2.01293985 | 2.01293985 | 11.65594354 | 11.65594354 |
| E_vdwl | −1.99240795 | −1.99240795 | 36.78567940 | 36.78567940 |
| E_coul | 9.78154653 | 9.36447482 | 10.70694323 | 10.45488533 |
| PotEng | 241.76405471 | 241.34698301 | 443.15008779 | 442.89802988 |

Only E_coul differs, by the per-fragment CM1A-LBCC charges. DFT charges for production come from dft-charges-v2.

## Reading the outputs

- **Atom types**: chem-env names (such as `Y6_C1`) are assigned by the compressor (`06_index_merge.py`) from each atom's local environment; atoms with the same name share every parameter.
- **Trust zone `R`**: on the fragmented route, atoms within `R` bonds of a cap H are untrusted, and their coefficients come from a fragment in which they lie deep inside. With `R = 2`, alkyl cuts give bonded terms identical to the whole route.
- **Impropers**: the central atom is at position 1, as `improper_style harmonic` and `class2` require; `17_fix_improper_centers.py` finds it from the original bond topology on both routes.
- **Masses**: LigParGen's atomic weights (C 12.011, N 14.007, S 32.067), not VMD's isotope-rounded values (C 12.000).
