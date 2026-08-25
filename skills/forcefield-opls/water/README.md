# Water — use these, not LigParGen

LigParGen will happily type water, and the file will pass every check. It is
still not a water model: those parameters were fitted for oxygen inside larger
molecules, never for bulk water, and the liquid comes out with the wrong density
and dielectric.

Water gets a model of its own. **TIP4P is the one OPLS-AA was parameterized
alongside**, so it is the consistent choice for a solute with an OPLS force
field.

| file | model | when |
|---|---|---|
| `tip4p.data` | TIP4P, Jorgensen 1983 | with an OPLS-AA solute |
| `tip4p-2005.data` | TIP4P/2005, Abascal & Vega 2005 | when bulk density and phase behaviour matter more |
| `settings.lammps` | the styles both require | always — the model is not itself without them |

## Use

Copy the data file and the settings. Nothing needs generating.

    cp <skill>/water/tip4p.data      .
    cp <skill>/water/settings.lammps .

`lammps-run` picks the settings up from beside the data file, so a run needs no
flags and asks nothing.

One molecule, in a 30 A box. For a filled box, replicate it or use
`solvent-pack`; the parameters do not change with the number of molecules.

## Three things that are not optional

- **`fix shake`.** The model is rigid. Without the constraint it is a different,
  unvalidated flexible model, and its published properties no longer apply.
- **A `tip4p` pair style and `pppm/tip4p`.** The negative charge sits on a
  massless M site off the oxygen. LAMMPS places it itself from `qdist` — which
  is why the data file puts the whole charge on O.
- **`qdist` must match the model**: 0.1500 for TIP4P, 0.1546 for TIP4P/2005.
  It is the O-to-M distance, and it is what the charges were fitted with.

## Numbers

Geometry is the same for both: r(OH) 0.9572 A, HOH 104.52 deg.

| | q(H) | q(M) | sigma(O) | epsilon(O) | qdist |
|---|---|---|---|---|---|
| TIP4P | +0.52 | -1.04 | 3.15365 A | 0.1550 kcal/mol | 0.1500 A |
| TIP4P/2005 | +0.5564 | -1.1128 | 3.15890 A | 0.1852 kcal/mol | 0.1546 A |

Checked, not copied from memory: these charges and geometries reproduce the
published dipole moments, 2.18 D and 2.305 D, and the epsilons match the
published kJ/mol values through the unit conversion.
