# OPLS-AA force field — pm6_derived

**STATE: DONE** — final.lmp passed every check

Generated 2026-12-03 18:48 UTC by the `forcefield-opls` skill.

## What was asked for

| | |
|---|---|
| input | `$MOLAGENT_PKG_ROOT/skills/forcefield-opls/examples/inputs/pm6_derived.pdb` |
| input size | 158 atoms (80 heavy), C68H78F2O2S8 |
| input sha256 | `e62e11b3b3ea7919…` |
| mode | AS-IS — the input file was parameterized exactly as given |
| route | WHOLE — 158 atoms; designer said: whole-molecule LigParGen (atoms <= 200) |
| charge model | CM1A-LBCC (molagent.json) |
| improper style | cvff — LigParGen's impropers: K [1 + d cos(n phi)], d = -1, n = 2, LigParGen's K (improper_style cvff) |
| improper terms | 36 impropers on C and N in LigParGen's order (first atom 22), VMD's on other centres left out: none; option cvff |
| BOSS opt level | 0 |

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
  matches LigParGen         ok    identical to LigParGen's own output, 1125 instances
  LigParGen's dihedrals     ok    dihedrals 456 of 456 (LigParGen 456): max |dE| 8.0e-16 kcal/mol at final.lmp's coordinates, 8.9e-16 moved 0.05 A (E_dih 55.406441 against 55.406441; moved 57.795741 against 57.795741)
  LigParGen's impropers     ok    impropers 36 of 36 on LigParGen's hinge (0 not in LigParGen's file, 0 of LigParGen's not in final.lmp): max |dE| 0.0e+00, 0.0e+00 moved; E_imp 0.588759 against LigParGen's 0.588759, moved 1.698966 against 1.698966
```

## Files

| path | size | status |
|---|---:|---|
| `<OUTDIR>/final.lmp` | 44.1 KB | ok |
| `<OUTDIR>/details/final.mol2` | 17.6 KB | ok |
| `<OUTDIR>/details/final.FF.txt` | 14.1 KB | ok |

### Using it

```
read_data <OUTDIR>/final.lmp
```

Its coefficients are for pair_style lj/cut/coul/long, bond_style harmonic, angle_style harmonic, dihedral_style nharmonic and improper_style cvff (the option cvff; `settings.lammps` beside final.lmp gives lammps-run that improper_style). The charges are CM1A-LBCC. DFT (CM5) charges come from the `dft-charges-v2` skill.

## Logs

- `<OUTDIR>/details/logs/apply_ff.log` (722 B)
- `<OUTDIR>/details/logs/carve.log` (44 B)
- `<OUTDIR>/details/logs/dedupe_imp.log` (59 B)
- `<OUTDIR>/details/logs/design.log` (365 B)
- `<OUTDIR>/details/logs/export_ff.log` (332 B)
- `<OUTDIR>/details/logs/final.data.vmd.log` (8.7 KB)
- `<OUTDIR>/details/logs/finalize.log` (461 B)
- `<OUTDIR>/details/logs/fix_charges.log` (269 B)
- `<OUTDIR>/details/logs/fix_imp.log` (139 B)
- `<OUTDIR>/details/logs/fix_masses.log` (161 B)
- `<OUTDIR>/details/logs/identity.txt` (2.2 KB)
- `<OUTDIR>/details/logs/imp_harmonic.log` (225 B)
- `<OUTDIR>/details/logs/job.log` (5.4 KB)
- `<OUTDIR>/details/logs/ligpargen_whole.log` (95 B)
- `<OUTDIR>/details/logs/named_mol2.log` (156 B)
- `<OUTDIR>/details/logs/obabel.log` (98 B)
- `<OUTDIR>/details/logs/preflight_cuts.log` (570 B)
- `<OUTDIR>/details/logs/prep.log` (3.1 KB)
- `<OUTDIR>/details/logs/sanitize.log` (51 B)
- `<OUTDIR>/details/logs/verify.log` (1.4 KB)
- `<OUTDIR>/details/logs/vmd.log` (153 B)
- `<OUTDIR>/details/logs/whole.validate.log` (272 B)

