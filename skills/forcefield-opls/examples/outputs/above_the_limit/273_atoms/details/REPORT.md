# OPLS-AA force field — SF-PDI2

**STATE: DONE** — final.lmp passed every check (charge leftover spread on the user's request)

Generated 2026-12-03 14:10 UTC by the `forcefield-opls` skill.

## What was asked for

| | |
|---|---|
| input | `$MOLAGENT_PKG_ROOT/skills/forcefield-opls/examples/inputs/SF-PDI2.mol2` |
| input size | 273 atoms (137 heavy), C125H136N4O8 |
| input sha256 | `bb7701589fc754df…` |
| mode | AS-IS — the input file was parameterized exactly as given |
| route | FRAGMENTED — 273 atoms; designer said: fragment + bridge |
| charge model | CM1A-LBCC (molagent.json) |
| improper style | harmonic-optimized — custom optimized parametrization (unpublished; reference to follow) (improper_style harmonic) |
| improper terms | 76 impropers, 3 reordered, 0 ambiguous (left as-is) |
| BOSS opt level | 0 |

NOTE: harmonic-optimized puts K = 86.6 or 136.4 on every improper: 4 of 76 have K = 0 in LigParGen's output and are held flat (chi0 = 0) here:  
NOTE:   14-15-136-7 (WHO_N1-WHO_C5-WHO_C5-WHO_C3): LigParGen K 0, written K 86.6  
NOTE:   39-37-40-42 (WHO_N1-WHO_C5-WHO_C5-WHO_C3): LigParGen K 0, written K 86.6  
NOTE:   100-98-101-105 (WHO_N1-WHO_C5-WHO_C5-WHO_C3): LigParGen K 0, written K 86.6  
NOTE:   120-118-121-123 (WHO_N1-WHO_C5-WHO_C5-WHO_C3): LigParGen K 0, written K 86.6  

### Fragments

| fragment | atoms | cuts | resname | LigParGen output |
|---|---:|---:|---|---|
| fragK1 | 118 | 1 | S00 | stitched in, intermediate removed |
| fragK2 | 157 | 1 | S01 | stitched in, intermediate removed |
| fragJ1 | 153 | 18 | S02 | stitched in, intermediate removed |

## Net formal charge

The identity check read a net formal charge of **0** from the structure.

Confirm this matches the protonation state you intended before trusting the parameters — the charge comes from the structure alone and nothing downstream questions it.

## Verification

```
VERDICT: PASS
  atom count                ok    273 in final.lmp, 273 in the structure
  sections                  ok    all 11 present
  improper count            ok    76 present, 76 implied by the topology
  masses                    ok    no isotope-rounded values
  charges: charges present  ok    273 of 273 atoms carry a charge
  charges: molecule totals  ok    all 1 molecule(s) add up to a whole number within 0.001 e
  charges: system total     ok    the whole system carries -0.0000 e (expected 0 e)
  charges: signs            ok    136 H positive, 8 O negative
  no missed instances       ok    no MISSES file
  box contains atoms        ok    all atoms inside the declared box
  improper centres          ok    all 76 have the central atom at position 1
  no duplicate impropers    ok    none
```

## Charge leftover spread on the user's request

```
SPREAD  atoms 1-273 (273 atoms): total -0.0770 e -> 0 e, +0.000282 e added to every atom
SPREAD  written: <OUTDIR>/work/final.lmp, <OUTDIR>/work/final.mol2
```

## Files

| path | size | status |
|---|---:|---|
| `<OUTDIR>/final.lmp` | 62.8 KB | ok |
| `<OUTDIR>/details/final.mol2` | 30.4 KB | ok |
| `<OUTDIR>/details/final.FF.txt` | 14.5 KB | ok |

### Using it

```
read_data <OUTDIR>/final.lmp
```

Its coefficients are for pair_style lj/cut/coul/long, bond_style harmonic, angle_style harmonic, dihedral_style nharmonic and improper_style harmonic (the option harmonic-optimized; `settings.lammps` beside final.lmp gives lammps-run that improper_style). The charges are CM1A-LBCC computed per fragment, with the leftover spread evenly on the user's request. DFT (CM5) charges come from the `dft-charges-v2` skill.

## Logs

- `<OUTDIR>/details/logs/carve.log` (115 B)
- `<OUTDIR>/details/logs/charge_fragJ1.txt` (80 B)
- `<OUTDIR>/details/logs/charge_fragK1.txt` (80 B)
- `<OUTDIR>/details/logs/charge_fragK2.txt` (80 B)
- `<OUTDIR>/details/logs/dedupe_imp.log` (59 B)
- `<OUTDIR>/details/logs/design.log` (586 B)
- `<OUTDIR>/details/logs/expand.log` (115 B)
- `<OUTDIR>/details/logs/finalize.log` (870 B)
- `<OUTDIR>/details/logs/fix_imp.log` (79 B)
- `<OUTDIR>/details/logs/fragJ1.validate.log` (242 B)
- `<OUTDIR>/details/logs/fragK1.validate.log` (240 B)
- `<OUTDIR>/details/logs/fragK2.validate.log` (240 B)
- `<OUTDIR>/details/logs/identity.txt` (333 B)
- `<OUTDIR>/details/logs/imp_harmonic.log` (231 B)
- `<OUTDIR>/details/logs/imp_notes.log` (474 B)
- `<OUTDIR>/details/logs/job.log` (2.9 KB)
- `<OUTDIR>/details/logs/ligpargen_fragJ1.log` (95 B)
- `<OUTDIR>/details/logs/ligpargen_fragK1.log` (95 B)
- `<OUTDIR>/details/logs/ligpargen_fragK2.log` (95 B)
- `<OUTDIR>/details/logs/named_mol2.log` (157 B)
- `<OUTDIR>/details/logs/neutralize.log` (354 B)
- `<OUTDIR>/details/logs/preflight_cuts.log` (895 B)
- `<OUTDIR>/details/logs/rdkit_env.log` (0 B)
- `<OUTDIR>/details/logs/sanitize.log` (51 B)
- `<OUTDIR>/details/logs/skeleton.data.vmd.log` (8.8 KB)
- `<OUTDIR>/details/logs/stitch.log` (719 B)
- `<OUTDIR>/details/logs/verify.log` (807 B)
- `<OUTDIR>/details/logs/vmd.log` (156 B)

