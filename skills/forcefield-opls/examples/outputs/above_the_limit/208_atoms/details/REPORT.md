# OPLS-AA force field — bo

**STATE: DONE** — final.lmp passed every check (charge leftover spread on the user's request)

Generated 2026-12-03 14:10 UTC by the `forcefield-opls` skill.

## What was asked for

| | |
|---|---|
| input | `$MOLAGENT_PKG_ROOT/skills/forcefield-opls/examples/inputs/bo.mol2` |
| input size | 208 atoms (109 heavy), C88H99Cl5N8O2S6 |
| input sha256 | `6a6c8159cc18a56a…` |
| mode | AS-IS — the input file was parameterized exactly as given |
| route | FRAGMENTED — 208 atoms; designer said: fragment + bridge |
| charge model | CM1A-LBCC (molagent.json) |
| improper style | harmonic-optimized — custom optimized parametrization (unpublished; reference to follow) (improper_style harmonic) |
| improper terms | 40 impropers, 7 reordered, 0 ambiguous (left as-is) |
| BOSS opt level | 0 |

NOTE: harmonic-optimized puts K = 86.6 or 136.4 on every improper: 2 of 40 have K = 0 in LigParGen's output and are held flat (chi0 = 0) here:  
NOTE:   12-5-39-14 (WHO_N2-WHO_C4-WHO_C17-WHO_C4): LigParGen K 0, written K 86.6  
NOTE:   13-3-58-49 (WHO_N2-WHO_C4-WHO_C17-WHO_C4): LigParGen K 0, written K 86.6  

### Fragments

| fragment | atoms | cuts | resname | LigParGen output |
|---|---:|---:|---|---|
| fragK1 | 142 | 2 | B00 | stitched in, intermediate removed |
| fragK2 | 35 | 1 | B01 | stitched in, intermediate removed |
| fragK3 | 35 | 1 | B02 | stitched in, intermediate removed |
| fragJ1 | 172 | 12 | B03 | stitched in, intermediate removed |
| fragJ2 | 172 | 12 | B04 | stitched in, intermediate removed |

## Net formal charge

The identity check read a net formal charge of **0** from the structure.

Confirm this matches the protonation state you intended before trusting the parameters — the charge comes from the structure alone and nothing downstream questions it.

## Verification

```
VERDICT: PASS
  atom count                ok    208 in final.lmp, 208 in the structure
  sections                  ok    all 11 present
  improper count            ok    40 present, 40 implied by the topology
  masses                    ok    no isotope-rounded values
  charges: charges present  ok    208 of 208 atoms carry a charge
  charges: molecule totals  ok    all 1 molecule(s) add up to a whole number within 0.001 e
  charges: system total     ok    the whole system carries +0.0000 e (expected 0 e)
  charges: signs            ok    99 H positive, 2 O negative
  no missed instances       ok    no MISSES file
  box contains atoms        ok    all atoms inside the declared box
  improper centres          ok    all 40 have the central atom at position 1
  no duplicate impropers    ok    none
```

## Charge leftover spread on the user's request

```
SPREAD  atoms 1-208 (208 atoms): total -0.0301 e -> 0 e, +0.000145 e added to every atom
SPREAD  written: <OUTDIR>/work/final.lmp, <OUTDIR>/work/final.mol2
```

## Files

| path | size | status |
|---|---:|---|
| `<OUTDIR>/final.lmp` | 59.2 KB | ok |
| `<OUTDIR>/details/final.mol2` | 23.1 KB | ok |
| `<OUTDIR>/details/final.FF.txt` | 23.8 KB | ok |

### Using it

```
read_data <OUTDIR>/final.lmp
```

Its coefficients are for pair_style lj/cut/coul/long, bond_style harmonic, angle_style harmonic, dihedral_style nharmonic and improper_style harmonic (the option harmonic-optimized; `settings.lammps` beside final.lmp gives lammps-run that improper_style). The charges are CM1A-LBCC computed per fragment, with the leftover spread evenly on the user's request. DFT (CM5) charges come from the `dft-charges-v2` skill.

## Logs

- `<OUTDIR>/details/logs/carve.log` (190 B)
- `<OUTDIR>/details/logs/charge_fragJ1.txt` (80 B)
- `<OUTDIR>/details/logs/charge_fragJ2.txt` (80 B)
- `<OUTDIR>/details/logs/charge_fragK1.txt` (80 B)
- `<OUTDIR>/details/logs/charge_fragK2.txt` (80 B)
- `<OUTDIR>/details/logs/charge_fragK3.txt` (80 B)
- `<OUTDIR>/details/logs/dedupe_imp.log` (59 B)
- `<OUTDIR>/details/logs/design.log` (685 B)
- `<OUTDIR>/details/logs/expand.log` (115 B)
- `<OUTDIR>/details/logs/finalize.log` (761 B)
- `<OUTDIR>/details/logs/fix_imp.log` (79 B)
- `<OUTDIR>/details/logs/fragJ1.validate.log` (336 B)
- `<OUTDIR>/details/logs/fragJ2.validate.log` (336 B)
- `<OUTDIR>/details/logs/fragK1.validate.log` (336 B)
- `<OUTDIR>/details/logs/fragK2.validate.log` (178 B)
- `<OUTDIR>/details/logs/fragK3.validate.log` (178 B)
- `<OUTDIR>/details/logs/identity.txt` (275 B)
- `<OUTDIR>/details/logs/imp_harmonic.log` (231 B)
- `<OUTDIR>/details/logs/imp_notes.log` (305 B)
- `<OUTDIR>/details/logs/job.log` (3.0 KB)
- `<OUTDIR>/details/logs/ligpargen_fragJ1.log` (95 B)
- `<OUTDIR>/details/logs/ligpargen_fragJ2.log` (95 B)
- `<OUTDIR>/details/logs/ligpargen_fragK1.log` (95 B)
- `<OUTDIR>/details/logs/ligpargen_fragK2.log` (95 B)
- `<OUTDIR>/details/logs/ligpargen_fragK3.log` (95 B)
- `<OUTDIR>/details/logs/named_mol2.log` (157 B)
- `<OUTDIR>/details/logs/neutralize.log` (354 B)
- `<OUTDIR>/details/logs/preflight_cuts.log` (1.9 KB)
- `<OUTDIR>/details/logs/rdkit_env.log` (0 B)
- `<OUTDIR>/details/logs/sanitize.log` (51 B)
- `<OUTDIR>/details/logs/skeleton.data.vmd.log` (8.8 KB)
- `<OUTDIR>/details/logs/stitch.log` (816 B)
- `<OUTDIR>/details/logs/verify.log` (806 B)
- `<OUTDIR>/details/logs/vmd.log` (157 B)

