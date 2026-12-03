# OPLS-AA force field — pm6

**STATE: DONE** — final.lmp passed every check

Generated 2026-12-03 14:10 UTC by the `forcefield-opls` skill.

## What was asked for

| | |
|---|---|
| input | `$MOLAGENT_PKG_ROOT/skills/forcefield-opls/examples/inputs/pm6.mol2` |
| input size | 158 atoms (80 heavy), C68H78F2O2S8 |
| input sha256 | `7c5ba6e16323648e…` |
| mode | POLYMER — 1-mer built from HEAD=106 TAIL=1 (both supplied by the user) |
| geometry | regio=ht, tacticity=iso, junction dihedral=180°, seed=42 |
| parameterized | 158 atoms, C68H78F2O2S8 |
| route | WHOLE — 158 atoms; designer said: whole-molecule LigParGen (atoms <= 200) |
| charge model | CM1A-LBCC (molagent.json) |
| improper style | harmonic-optimized — custom optimized parametrization (unpublished; reference to follow) (improper_style harmonic) |
| improper terms | 36 impropers, 15 reordered, 0 ambiguous (left as-is) |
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
  improper centres          ok    all 36 have the central atom at position 1
  no duplicate impropers    ok    none
  matches LigParGen         ok    identical to LigParGen's own output, 1089 instances (impropers excluded: custom optimized parametrization)
  LigParGen's dihedrals     ok    dihedrals 456 of 456 (LigParGen 456): max |dE| 8.9e-16 kcal/mol at final.lmp's coordinates, 8.6e-16 moved 0.05 A (E_dih 55.398600 against 55.398600; moved 58.677397 against 58.677397)
```

## Files

| path | size | status |
|---|---:|---|
| `<OUTDIR>/final.lmp` | 44.1 KB | ok |
| `<OUTDIR>/details/final.mol2` | 17.6 KB | ok |
| `<OUTDIR>/details/final.FF.txt` | 14.0 KB | ok |

### Using it

```
read_data <OUTDIR>/final.lmp
```

Its coefficients are for pair_style lj/cut/coul/long, bond_style harmonic, angle_style harmonic, dihedral_style nharmonic and improper_style harmonic (the option harmonic-optimized; `settings.lammps` beside final.lmp gives lammps-run that improper_style). The charges are CM1A-LBCC. DFT (CM5) charges come from the `dft-charges-v2` skill.

## Logs

- `<OUTDIR>/details/logs/apply_ff.log` (698 B)
- `<OUTDIR>/details/logs/carve.log` (44 B)
- `<OUTDIR>/details/logs/dedupe_imp.log` (59 B)
- `<OUTDIR>/details/logs/design.log` (352 B)
- `<OUTDIR>/details/logs/export_ff.log` (316 B)
- `<OUTDIR>/details/logs/final.data.vmd.log` (8.8 KB)
- `<OUTDIR>/details/logs/finalize.log` (298 B)
- `<OUTDIR>/details/logs/fix_charges.log` (262 B)
- `<OUTDIR>/details/logs/fix_imp.log` (80 B)
- `<OUTDIR>/details/logs/fix_masses.log` (153 B)
- `<OUTDIR>/details/logs/identity.txt` (230 B)
- `<OUTDIR>/details/logs/imp_harmonic.log` (222 B)
- `<OUTDIR>/details/logs/imp_notes.log` (0 B)
- `<OUTDIR>/details/logs/job.log` (2.4 KB)
- `<OUTDIR>/details/logs/ligpargen_whole.log` (95 B)
- `<OUTDIR>/details/logs/named_mol2.log` (148 B)
- `<OUTDIR>/details/logs/polymer_build.log` (1.5 KB)
- `<OUTDIR>/details/logs/preflight_cuts.log` (560 B)
- `<OUTDIR>/details/logs/rdkit_env.log` (0 B)
- `<OUTDIR>/details/logs/sanitize.log` (51 B)
- `<OUTDIR>/details/logs/verify.log` (1.2 KB)
- `<OUTDIR>/details/logs/vmd.log` (145 B)
- `<OUTDIR>/details/logs/whole.validate.log` (272 B)

