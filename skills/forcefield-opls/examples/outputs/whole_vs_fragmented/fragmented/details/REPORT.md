# OPLS-AA force field — pm6

**STATE: DONE** — final.lmp passed every check (charge leftover spread on the user's request)

Generated 2026-12-03 18:48 UTC by the `forcefield-opls` skill.

## What was asked for

| | |
|---|---|
| input | `$MOLAGENT_PKG_ROOT/skills/forcefield-opls/examples/inputs/pm6.mol2` |
| input size | 158 atoms (80 heavy), C68H78F2O2S8 |
| input sha256 | `7c5ba6e16323648e…` |
| mode | AS-IS — the input file was parameterized exactly as given |
| route | FRAGMENTED — --force-fragment was given, fragment cap 120; designer said: fragment + bridge |
| charge model | CM1A-LBCC (molagent.json) |
| improper style | cvff — LigParGen's impropers: K [1 + d cos(n phi)], d = -1, n = 2, LigParGen's K (improper_style cvff) |
| improper terms | 36 impropers on C and N in LigParGen's order (first atom 22), VMD's on other centres left out: none; option cvff |
| BOSS opt level | 0 |

### Fragments

| fragment | atoms | cuts | resname | LigParGen output |
|---|---:|---:|---|---|
| fragK1 | 80 | 1 | P00 | stitched in, intermediate removed |
| fragK2 | 80 | 1 | P01 | stitched in, intermediate removed |
| fragJ1 | 134 | 24 | P02 | stitched in, intermediate removed |

## Net formal charge

The identity check read a net formal charge of **0** from the structure.

Confirm this matches the protonation state you intended before trusting the parameters — the charge comes from the structure alone and nothing downstream questions it.

## Verification

```
VERDICT: PASS
  atom count                ok    158 in final.lmp, 158 in the structure
  sections                  ok    all 11 present
  improper count            ok    36 present, 36 implied by the topology
  masses                    ok    no isotope-rounded values
  charges: charges present  ok    158 of 158 atoms carry a charge
  charges: molecule totals  ok    all 1 molecule(s) add up to a whole number within 0.001 e
  charges: system total     ok    the whole system carries +0.0000 e (expected 0 e)
  charges: signs            ok    78 H positive, 2 O negative, 2 F negative
  no missed instances       ok    no MISSES file
  box contains atoms        ok    all atoms inside the declared box
  improper centres          ok    all 36 have their central atom at position 2 (LigParGen's order)
  no duplicate impropers    ok    none
```

## Charge leftover spread on the user's request

```
SPREAD  atoms 1-158 (158 atoms): total -0.0214 e -> 0 e, +0.000135 e added to every atom
SPREAD  written: <OUTDIR>/work/final.lmp, <OUTDIR>/work/final.mol2
```

## Files

| path | size | status |
|---|---:|---|
| `<OUTDIR>/final.lmp` | 45.0 KB | ok |
| `<OUTDIR>/details/final.mol2` | 17.6 KB | ok |
| `<OUTDIR>/details/final.FF.txt` | 19.3 KB | ok |

### Using it

```
read_data <OUTDIR>/final.lmp
```

Its coefficients are for pair_style lj/cut/coul/long, bond_style harmonic, angle_style harmonic, dihedral_style nharmonic and improper_style cvff (the option cvff; `settings.lammps` beside final.lmp gives lammps-run that improper_style). The charges are CM1A-LBCC computed per fragment, with the leftover spread evenly on the user's request. DFT (CM5) charges come from the `dft-charges-v2` skill.

## Logs

- `<OUTDIR>/details/logs/carve.log` (113 B)
- `<OUTDIR>/details/logs/charge_fragJ1.txt` (80 B)
- `<OUTDIR>/details/logs/charge_fragK1.txt` (80 B)
- `<OUTDIR>/details/logs/charge_fragK2.txt` (80 B)
- `<OUTDIR>/details/logs/dedupe_imp.log` (59 B)
- `<OUTDIR>/details/logs/design.log` (598 B)
- `<OUTDIR>/details/logs/expand.log` (115 B)
- `<OUTDIR>/details/logs/finalize.log` (526 B)
- `<OUTDIR>/details/logs/fix_imp.log` (139 B)
- `<OUTDIR>/details/logs/fragJ1.validate.log` (272 B)
- `<OUTDIR>/details/logs/fragK1.validate.log` (238 B)
- `<OUTDIR>/details/logs/fragK2.validate.log` (238 B)
- `<OUTDIR>/details/logs/identity.txt` (230 B)
- `<OUTDIR>/details/logs/imp_harmonic.log` (236 B)
- `<OUTDIR>/details/logs/job.log` (2.8 KB)
- `<OUTDIR>/details/logs/ligpargen_fragJ1.log` (95 B)
- `<OUTDIR>/details/logs/ligpargen_fragK1.log` (95 B)
- `<OUTDIR>/details/logs/ligpargen_fragK2.log` (95 B)
- `<OUTDIR>/details/logs/named_mol2.log` (164 B)
- `<OUTDIR>/details/logs/neutralize.log` (368 B)
- `<OUTDIR>/details/logs/preflight_cuts.log` (924 B)
- `<OUTDIR>/details/logs/rdkit_env.log` (0 B)
- `<OUTDIR>/details/logs/sanitize.log` (51 B)
- `<OUTDIR>/details/logs/skeleton.data.vmd.log` (8.7 KB)
- `<OUTDIR>/details/logs/stitch.log` (729 B)
- `<OUTDIR>/details/logs/verify.log` (842 B)
- `<OUTDIR>/details/logs/vmd.log` (163 B)

