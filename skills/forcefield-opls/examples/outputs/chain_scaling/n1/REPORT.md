# OPLS-AA force field — pm6

**STATE: DONE** — final.lmp passed every check

Generated 2026-08-12 16:07 UTC by the `forcefield-opls` skill.

## What was asked for

| | |
|---|---|
| input | `$MOLAGENT_PKG_ROOT/skills/opls-pipeline/examples/inputs/pm6.mol2` |
| input size | 158 atoms (80 heavy), C68H78F2O2S8 |
| input sha256 | `a2109d070152402e…` |
| mode | POLYMER — 1-mer built from HEAD=106 TAIL=1 (both supplied by the user) |
| geometry | regio=ht, tacticity=iso, junction dihedral=0°, seed=42 |
| parameterized | 158 atoms, C68H78F2O2S8 |
| route | WHOLE — 158 atoms; designer said: whole-molecule LigParGen (atoms <= 200) |
| charge model | CM1A-LBCC (molagent.json) |
| improper style | harmonic — OPLS override, K=86.6 or 136.4 when any of the four atoms is O, chi0=0 |
| BOSS opt level | 0 |
| formats | lammps |

## Net formal charge

The identity check read a net formal charge of **0** from the structure.

Confirm this matches the protonation state you intended before trusting the parameters — the charge comes from the structure alone and nothing downstream questions it.

## Verification

```
VERDICT: PASS
  atom count              ok    158 in final.lmp, 158 in the structure
  sections                ok    all 11 present
  masses                  ok    no isotope-rounded values
  charge sum              ok    SUM_Q=-0.0000 over 158 atoms (tolerance +/-0.5)
  no missed instances     ok    no MISSES file
  box contains atoms      ok    all atoms inside the declared box
  improper centres        ok    all 36 have the central atom at position 1
  no duplicate impropers  ok    none
```

## Files

| path | size | status |
|---|---:|---|
| `<OUTDIR>/work/final.lmp` | 42.6 KB | ok |
| `<OUTDIR>/work/final.mol2` | 16.5 KB | ok |
| `<OUTDIR>/work/final.data` | 35.0 KB | ok |
| `<OUTDIR>/work/final.FF.txt` | 14.0 KB | ok |

### Using it

```
read_data <OUTDIR>/work/final.lmp
```

Pair/bond/angle/dihedral/improper styles come from `lammps_defaults` in molagent.json. The charges are CM1A-LBCC. For production-accuracy charges run the `dft-charges` skill on this `final.mol2` + `final.lmp` pair.

## Logs

- `<OUTDIR>/logs/carve.log` (44 B)
- `<OUTDIR>/logs/design.log` (256 B)
- `<OUTDIR>/logs/finalize.log` (829 B)
- `<OUTDIR>/logs/identity.txt` (2.3 KB)
- `<OUTDIR>/logs/job.log` (4.2 KB)
- `<OUTDIR>/logs/ligpargen_whole.log` (119 B)
- `<OUTDIR>/logs/polymer_build.log` (1.6 KB)
- `<OUTDIR>/logs/preflight_cuts.log` (512 B)
- `<OUTDIR>/logs/sanitize.log` (51 B)
- `<OUTDIR>/logs/verify.log` (495 B)

