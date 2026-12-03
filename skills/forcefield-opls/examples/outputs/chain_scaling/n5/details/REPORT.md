# OPLS-AA force field — pm6

**STATE: DONE** — final.lmp passed every check (charge leftover spread on the user's request)

Generated 2026-12-03 14:10 UTC by the `forcefield-opls` skill.

## What was asked for

| | |
|---|---|
| input | `$MOLAGENT_PKG_ROOT/skills/forcefield-opls/examples/inputs/pm6.mol2` |
| input size | 158 atoms (80 heavy), C68H78F2O2S8 |
| input sha256 | `7c5ba6e16323648e…` |
| mode | POLYMER — 5-mer built from HEAD=106 TAIL=1 (both supplied by the user) |
| geometry | regio=ht, tacticity=iso, junction dihedral=180°, seed=42 |
| parameterized | 782 atoms, C340H382F10O10S40 |
| route | STANDIN — 782 atoms; 2 whole-molecule stand-ins match every term to 3 bonds |
| charge model | CM1A-LBCC (molagent.json) |
| improper style | harmonic-optimized — custom optimized parametrization (unpublished; reference to follow) (improper_style harmonic) |
| improper terms | 180 impropers, 75 reordered, 0 ambiguous (left as-is) |
| BOSS opt level | 0 |

### Stand-ins

| stand-in | units | atoms | real side chains | LigParGen output |
|---|---|---:|---|---|
| S1 | 1 | 158 | C20, C23, C101, C104 | assembled in, intermediate removed |
| S2 | 1-2 | 146 | none | assembled in, intermediate removed |

## Net formal charge

The identity check read a net formal charge of **0** from the structure.

Confirm this matches the protonation state you intended before trusting the parameters — the charge comes from the structure alone and nothing downstream questions it.

## Verification

```
VERDICT: PASS
  atom count                ok    782 in final.lmp, 782 in the structure
  sections                  ok    all 11 present
  improper count            ok    180 present, 180 implied by the topology
  masses                    ok    no isotope-rounded values
  charges: charges present  ok    782 of 782 atoms carry a charge
  charges: molecule totals  ok    all 1 molecule(s) add up to a whole number within 0.001 e
  charges: system total     ok    the whole system carries -0.0000 e (expected 0 e)
  charges: signs            ok    382 H positive, 10 O negative, 10 F negative
  no missed instances       ok    no MISSES file
  box contains atoms        ok    all atoms inside the declared box
  improper centres          ok    all 180 have the central atom at position 1
  no duplicate impropers    ok    none
```

## Charge leftover spread on the user's request

```
SPREAD  atoms 1-782 (782 atoms): total +0.0514 e -> 0 e, -0.000066 e added to every atom
SPREAD  written: <OUTDIR>/work/final.lmp, <OUTDIR>/work/final.mol2
```

## Files

| path | size | status |
|---|---:|---|
| `<OUTDIR>/final.lmp` | 168.1 KB | ok |
| `<OUTDIR>/details/final.mol2` | 86.8 KB | ok |
| `<OUTDIR>/details/final.FF.txt` | 19.3 KB | ok |

### Using it

```
read_data <OUTDIR>/final.lmp
```

Its coefficients are for pair_style lj/cut/coul/long, bond_style harmonic, angle_style harmonic, dihedral_style nharmonic and improper_style harmonic (the option harmonic-optimized; `settings.lammps` beside final.lmp gives lammps-run that improper_style). The charges are CM1A-LBCC from the stand-ins, with the leftover spread evenly on the user's request. DFT (CM5) charges come from the `dft-charges-v2` skill.

## Logs

- `<OUTDIR>/details/logs/assemble.log` (516 B)
- `<OUTDIR>/details/logs/carve.log` (68 B)
- `<OUTDIR>/details/logs/charge_S1.txt` (76 B)
- `<OUTDIR>/details/logs/charge_S2.txt` (76 B)
- `<OUTDIR>/details/logs/dedupe_imp.log` (60 B)
- `<OUTDIR>/details/logs/expand.log` (118 B)
- `<OUTDIR>/details/logs/finalize.log` (285 B)
- `<OUTDIR>/details/logs/finalize_S1.log` (275 B)
- `<OUTDIR>/details/logs/finalize_S2.log` (275 B)
- `<OUTDIR>/details/logs/fix_imp.log` (81 B)
- `<OUTDIR>/details/logs/identity.txt` (230 B)
- `<OUTDIR>/details/logs/identity_S1.txt` (273 B)
- `<OUTDIR>/details/logs/identity_S2.txt` (347 B)
- `<OUTDIR>/details/logs/imp_harmonic.log` (222 B)
- `<OUTDIR>/details/logs/imp_notes.log` (0 B)
- `<OUTDIR>/details/logs/job.log` (2.8 KB)
- `<OUTDIR>/details/logs/ligpargen_S1.log` (391 B)
- `<OUTDIR>/details/logs/ligpargen_S2.log` (391 B)
- `<OUTDIR>/details/logs/named_mol2.log` (148 B)
- `<OUTDIR>/details/logs/neutralize.log` (336 B)
- `<OUTDIR>/details/logs/polymer_build.log` (4.0 KB)
- `<OUTDIR>/details/logs/rdkit_env.log` (0 B)
- `<OUTDIR>/details/logs/relax_target.log` (1.8 KB)
- `<OUTDIR>/details/logs/relax_target.plan.log` (156 B)
- `<OUTDIR>/details/logs/sanitize.log` (51 B)
- `<OUTDIR>/details/logs/skeleton.data.vmd.log` (8.8 KB)
- `<OUTDIR>/details/logs/standin_design.log` (194 B)
- `<OUTDIR>/details/logs/verify.log` (826 B)
- `<OUTDIR>/details/logs/vmd.log` (147 B)

