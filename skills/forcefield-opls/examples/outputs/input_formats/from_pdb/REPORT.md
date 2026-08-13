# OPLS-AA force field — pm6_derived

**STATE: DONE** — final.lmp passed every check

Generated 2026-08-13 11:37 UTC by the `forcefield-opls` skill.

## What was asked for

| | |
|---|---|
| input | `$MOLAGENT_PKG_ROOT/skills/forcefield-opls/examples/inputs/pm6_derived.pdb` |
| input size | 158 atoms (80 heavy), C68H78F2O2S8 |
| input sha256 | `e62e11b3b3ea7919…` |
| mode | AS-IS — the input file was parameterized exactly as given |
| route | WHOLE — 158 atoms; designer said: whole-molecule LigParGen (atoms <= 200) |
| charge model | CM1A-LBCC (molagent.json) |
| improper style | harmonic — OPLS override, K=86.6 or 136.4 when any of the four atoms is O, chi0=0 |
| BOSS opt level | 0 |

## Net formal charge

The identity check read a net formal charge of **0** from the structure.

Confirm this matches the protonation state you intended before trusting the parameters — the charge comes from the structure alone and nothing downstream questions it.

## Verification

```
VERDICT: PASS
  atom count              ok    158 in final.lmp, 158 in the structure
  sections                ok    all 11 present
  masses                  ok    no isotope-rounded values
  charge sum              ok    SUM_Q=+0.0000 over 158 atoms (tolerance +/-0.5)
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
- `<OUTDIR>/logs/design.log` (271 B)
- `<OUTDIR>/logs/finalize.log` (867 B)
- `<OUTDIR>/logs/identity.txt` (2.2 KB)
- `<OUTDIR>/logs/job.log` (4.2 KB)
- `<OUTDIR>/logs/ligpargen_whole.log` (119 B)
- `<OUTDIR>/logs/obabel.log` (21 B)
- `<OUTDIR>/logs/preflight_cuts.log` (523 B)
- `<OUTDIR>/logs/prep.log` (2.9 KB)
- `<OUTDIR>/logs/sanitize.log` (51 B)
- `<OUTDIR>/logs/verify.log` (495 B)

