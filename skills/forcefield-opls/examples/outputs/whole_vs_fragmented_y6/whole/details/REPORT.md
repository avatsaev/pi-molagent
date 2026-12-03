# OPLS-AA force field — y6

**STATE: DONE** — final.lmp passed every check

Generated 2026-12-03 18:48 UTC by the `forcefield-opls` skill.

## What was asked for

| | |
|---|---|
| input | `$MOLAGENT_PKG_ROOT/skills/forcefield-opls/examples/inputs/y6.mol2` |
| input size | 187 atoms (101 heavy), C82H86F4N8O2S5 |
| input sha256 | `46985fafc22926a4…` |
| mode | AS-IS — the input file was parameterized exactly as given |
| route | WHOLE — 187 atoms; designer said: whole-molecule LigParGen (atoms <= 200) |
| charge model | CM1A-LBCC (molagent.json) |
| improper style | cvff — LigParGen's impropers: K [1 + d cos(n phi)], d = -1, n = 2, LigParGen's K (improper_style cvff) |
| improper terms | 42 impropers on C and N in LigParGen's order (first atom 5), VMD's on other centres left out: none; option cvff |
| BOSS opt level | 0 |

## Net formal charge

The identity check read a net formal charge of **0** from the structure.

Confirm this matches the protonation state you intended before trusting the parameters — the charge comes from the structure alone and nothing downstream questions it.

## Verification

```
VERDICT: PASS
  atom count                ok    187 in final.lmp, 187 in the structure
  sections                  ok    all 11 present
  improper count            ok    42 present, 42 implied by the topology
  masses                    ok    no isotope-rounded values
  charges: charges present  ok    187 of 187 atoms carry a charge
  charges: molecule totals  ok    all 1 molecule(s) add up to a whole number within 0.001 e
  charges: system total     ok    the whole system carries -0.0000 e (expected 0 e)
  charges: signs            ok    86 H positive, 2 O negative, 4 F negative
  no missed instances       ok    no MISSES file
  box contains atoms        ok    all atoms inside the declared box
  improper centres          ok    all 42 have their central atom at position 2 (LigParGen's order)
  no duplicate impropers    ok    none
  matches LigParGen         ok    identical to LigParGen's own output, 1344 instances
  LigParGen's dihedrals     ok    dihedrals 552 of 552 (LigParGen 552): max |dE| 6.7e-16 kcal/mol at final.lmp's coordinates, 8.9e-16 moved 0.05 A (E_dih 21.602308 against 21.602308; moved 26.920783 against 26.920783)
  LigParGen's impropers     ok    impropers 42 of 42 on LigParGen's hinge (0 not in LigParGen's file, 0 of LigParGen's not in final.lmp): max |dE| 0.0e+00, 0.0e+00 moved; E_imp 0.473703 against LigParGen's 0.473703, moved 2.536100 against 2.536100
```

## Files

| path | size | status |
|---|---:|---|
| `<OUTDIR>/final.lmp` | 49.9 KB | ok |
| `<OUTDIR>/details/final.mol2` | 20.8 KB | ok |
| `<OUTDIR>/details/final.FF.txt` | 14.0 KB | ok |

### Using it

```
read_data <OUTDIR>/final.lmp
```

Its coefficients are for pair_style lj/cut/coul/long, bond_style harmonic, angle_style harmonic, dihedral_style nharmonic and improper_style cvff (the option cvff; `settings.lammps` beside final.lmp gives lammps-run that improper_style). The charges are CM1A-LBCC. DFT (CM5) charges come from the `dft-charges-v2` skill.

## Logs

- `<OUTDIR>/details/logs/apply_ff.log` (740 B)
- `<OUTDIR>/details/logs/carve.log` (44 B)
- `<OUTDIR>/details/logs/dedupe_imp.log` (59 B)
- `<OUTDIR>/details/logs/design.log` (370 B)
- `<OUTDIR>/details/logs/export_ff.log` (344 B)
- `<OUTDIR>/details/logs/final.data.vmd.log` (8.7 KB)
- `<OUTDIR>/details/logs/finalize.log` (440 B)
- `<OUTDIR>/details/logs/fix_charges.log` (277 B)
- `<OUTDIR>/details/logs/fix_imp.log` (138 B)
- `<OUTDIR>/details/logs/fix_masses.log` (167 B)
- `<OUTDIR>/details/logs/identity.txt` (257 B)
- `<OUTDIR>/details/logs/imp_harmonic.log` (234 B)
- `<OUTDIR>/details/logs/job.log` (2.5 KB)
- `<OUTDIR>/details/logs/ligpargen_whole.log` (95 B)
- `<OUTDIR>/details/logs/named_mol2.log` (162 B)
- `<OUTDIR>/details/logs/preflight_cuts.log` (566 B)
- `<OUTDIR>/details/logs/rdkit_env.log` (0 B)
- `<OUTDIR>/details/logs/sanitize.log` (51 B)
- `<OUTDIR>/details/logs/verify.log` (1.4 KB)
- `<OUTDIR>/details/logs/vmd.log` (159 B)
- `<OUTDIR>/details/logs/whole.validate.log` (332 B)

