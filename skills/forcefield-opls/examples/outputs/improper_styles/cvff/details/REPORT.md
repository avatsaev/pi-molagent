# OPLS-AA force field — pm6

**STATE: DONE** — final.lmp passed every check

Generated 2026-12-03 14:10 UTC by the `forcefield-opls` skill.

## What was asked for

| | |
|---|---|
| input | `$MOLAGENT_PKG_ROOT/skills/forcefield-opls/examples/inputs/pm6.mol2` |
| input size | 158 atoms (80 heavy), C68H78F2O2S8 |
| input sha256 | `7c5ba6e16323648e…` |
| mode | AS-IS — the input file was parameterized exactly as given |
| route | WHOLE — 158 atoms; designer said: whole-molecule LigParGen (atoms <= 200) |
| charge model | CM1A-LBCC (molagent.json) |
| improper style | cvff — LigParGen's impropers as LigParGen writes them: its four atoms in its order, its K, d, n (improper_style cvff) |
| improper terms | 36 impropers, 36 in LigParGen's order (LigParGen's own file of the molecule), 0 VMD only (centre moved first), 0 LigParGen only (left out), 0 hinge partner(s) by rule (none needed); option cvff |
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
  improper centres          ok    all 36 have a central atom: 36 on the hinge (position 2 or 3, LigParGen's order), 0 at position 1 or 4
  no duplicate impropers    ok    none
  matches LigParGen         ok    identical to LigParGen's own output, 1125 instances
  LigParGen's dihedrals     ok    dihedrals 456 of 456 (LigParGen 456): max |dE| 8.3e-16 kcal/mol at final.lmp's coordinates, 8.6e-16 moved 0.05 A (E_dih 55.398844 against 55.398844; moved 57.808630 against 57.808630)
  LigParGen's impropers     ok    impropers 36 of 36 on LigParGen's hinge (0 VMD only, 0 LigParGen only): max |dE| 0.0e+00, 0.0e+00 moved; E_imp 0.583999 against LigParGen's 0.583999, moved 1.701094 against 1.701094
```

## Files

| path | size | status |
|---|---:|---|
| `<OUTDIR>/final.lmp` | 44.6 KB | ok |
| `<OUTDIR>/details/final.mol2` | 17.6 KB | ok |
| `<OUTDIR>/details/final.FF.txt` | 14.1 KB | ok |

### Using it

```
read_data <OUTDIR>/final.lmp
```

Its coefficients are for pair_style lj/cut/coul/long, bond_style harmonic, angle_style harmonic, dihedral_style nharmonic and improper_style cvff (the option cvff; `settings.lammps` beside final.lmp gives lammps-run that improper_style). The charges are CM1A-LBCC. DFT (CM5) charges come from the `dft-charges-v2` skill.

## Logs

- `<OUTDIR>/details/logs/apply_ff.log` (710 B)
- `<OUTDIR>/details/logs/carve.log` (44 B)
- `<OUTDIR>/details/logs/dedupe_imp.log` (59 B)
- `<OUTDIR>/details/logs/design.log` (349 B)
- `<OUTDIR>/details/logs/export_ff.log` (324 B)
- `<OUTDIR>/details/logs/final.data.vmd.log` (8.8 KB)
- `<OUTDIR>/details/logs/finalize.log` (292 B)
- `<OUTDIR>/details/logs/fix_charges.log` (266 B)
- `<OUTDIR>/details/logs/fix_imp.log` (220 B)
- `<OUTDIR>/details/logs/fix_masses.log` (157 B)
- `<OUTDIR>/details/logs/identity.txt` (2.2 KB)
- `<OUTDIR>/details/logs/job.log` (5.3 KB)
- `<OUTDIR>/details/logs/ligpargen_whole.log` (95 B)
- `<OUTDIR>/details/logs/named_mol2.log` (152 B)
- `<OUTDIR>/details/logs/preflight_cuts.log` (556 B)
- `<OUTDIR>/details/logs/sanitize.log` (51 B)
- `<OUTDIR>/details/logs/verify.log` (1.4 KB)
- `<OUTDIR>/details/logs/vmd.log` (149 B)
- `<OUTDIR>/details/logs/whole.validate.log` (272 B)

