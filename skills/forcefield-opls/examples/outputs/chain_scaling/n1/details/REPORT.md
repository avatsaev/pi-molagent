# OPLS-AA force field — pm6

**STATE: DONE** — final.lmp passed every check

Generated 2026-12-03 00:16 UTC by the `forcefield-opls` skill.

## What was asked for

| | |
|---|---|
| input | `$MOLAGENT_PKG_ROOT/skills/forcefield-opls/examples/inputs/pm6.mol2` |
| input size | 158 atoms (80 heavy), C68H78F2O2S8 |
| input sha256 | `7c5ba6e16323648e…` |
| mode | POLYMER — 1-mer built from HEAD=106 TAIL=1 (both supplied by the user) |
| geometry | regio=ht, tacticity=iso, junction dihedral=0°, seed=42 |
| parameterized | 158 atoms, C68H78F2O2S8 |
| route | STANDIN — 158 atoms; 1 whole-molecule stand-ins match every term to 3 bonds |
| charge model | CM1A-LBCC (molagent.json) |
| improper style | harmonic — OPLS override, K=86.6 or 136.4 when any of the four atoms is O, chi0=0 |
| BOSS opt level | 0 |

### Stand-ins

| stand-in | units | atoms | real side chains | LigParGen output |
|---|---|---:|---|---|
| S1 | 1 | 158 | C21, C24, C102 | assembled in, intermediate removed |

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
  charges: system total     ok    the whole system carries -0.0000 e (expected 0 e)
  charges: signs            ok    78 H positive, 2 O negative, 2 F negative
  no missed instances       ok    no MISSES file
  box contains atoms        ok    all atoms inside the declared box
  improper centres          ok    all 36 have the central atom at position 1
  no duplicate impropers    ok    none
```

## Files

| path | size | status |
|---|---:|---|
| `<OUTDIR>/final.lmp` | 42.6 KB | ok |
| `<OUTDIR>/details/final.mol2` | 16.5 KB | ok |
| `<OUTDIR>/details/final.FF.txt` | 19.3 KB | ok |

### Using it

```
read_data <OUTDIR>/final.lmp
```

Its coefficients are for pair_style lj/cut/coul/long, bond_style harmonic, angle_style harmonic, dihedral_style nharmonic and improper_style harmonic. The charges are CM1A-LBCC from the stand-ins. DFT (CM5) charges come from the `dft-charges-v2` skill.

## Logs

- `<OUTDIR>/details/logs/assemble.log` (513 B)
- `<OUTDIR>/details/logs/carve.log` (41 B)
- `<OUTDIR>/details/logs/dedupe_imp.log` (59 B)
- `<OUTDIR>/details/logs/expand.log` (115 B)
- `<OUTDIR>/details/logs/finalize.log` (1.1 KB)
- `<OUTDIR>/details/logs/finalize_S1.log` (1.1 KB)
- `<OUTDIR>/details/logs/fix_imp.log` (80 B)
- `<OUTDIR>/details/logs/identity.txt` (2.2 KB)
- `<OUTDIR>/details/logs/identity_S1.txt` (2.2 KB)
- `<OUTDIR>/details/logs/imp_harmonic.log` (219 B)
- `<OUTDIR>/details/logs/job.log` (2.1 KB)
- `<OUTDIR>/details/logs/ligpargen_S1.log` (95 B)
- `<OUTDIR>/details/logs/named_mol2.log` (145 B)
- `<OUTDIR>/details/logs/polymer_build.log` (1.5 KB)
- `<OUTDIR>/details/logs/sanitize.log` (51 B)
- `<OUTDIR>/details/logs/skeleton.data.vmd.log` (8.7 KB)
- `<OUTDIR>/details/logs/standin_design.log` (123 B)
- `<OUTDIR>/details/logs/verify.log` (820 B)
- `<OUTDIR>/details/logs/vmd.log` (169 B)

