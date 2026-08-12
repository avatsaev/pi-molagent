# OPLS-AA force field — IEICO-4F

**STATE: DONE** — final.lmp passed every check

Generated 2026-08-12 13:56 UTC by the `forcefield-opls` skill.

## What was asked for

| | |
|---|---|
| input | `$MOLAGENT_PKG_ROOT/skills/opls-pipeline/examples/inputs/IEICO-4F.mol2` |
| input size | 244 atoms (130 heavy), C114H114F4N4O4S4 |
| input sha256 | `c6c6c4edf5c07240…` |
| mode | AS-IS — the input file was parameterized exactly as given |
| route | FRAGMENTED — 244 atoms > 200, BOSS fails silently above it |
| charge model | CM1A-LBCC (molagent.json) |
| improper style | harmonic — OPLS override, K=86.6 or 136.4 when any of the four atoms is O, chi0=0 |
| BOSS opt level | 0 |
| formats | lammps |

### Fragments

| fragment | atoms | cuts | resname | LigParGen output |
|---|---:|---:|---|---|
| fragK1 | 140 | 2 | I00 | 82.7 KB |
| fragK2 | 54 | 1 | I01 | 29.9 KB |
| fragK3 | 54 | 1 | I02 | 29.9 KB |
| fragJ1 | 118 | 22 | I03 | 68.1 KB |
| fragJ2 | 118 | 22 | I04 | 68.1 KB |

## Net formal charge

The identity check read a net formal charge of **0** from the structure.

Confirm this matches the protonation state you intended before trusting the parameters — the charge comes from the structure alone and nothing downstream questions it.

## Verification

```
VERDICT: PASS
  atom count              ok    244 in final.lmp, 244 in the structure
  sections                ok    all 11 present
  masses                  ok    no isotope-rounded values
  charge sum              ok    SUM_Q=+0.1228 over 244 atoms (tolerance +/-0.5)
  no missed instances     ok    no MISSES file
  box contains atoms      ok    all atoms inside the declared box
  improper centres        ok    all 68 have the central atom at position 1
  no duplicate impropers  ok    none
```

## Files

| path | size | status |
|---|---:|---|
| `<OUTDIR>/work/final.lmp` | 59.8 KB | ok |
| `<OUTDIR>/work/final.mol2` | 25.3 KB | ok |
| `<OUTDIR>/work/final.data` | 40.6 KB | ok |
| `<OUTDIR>/work/final.FF.txt` | 22.2 KB | ok |

### Using it

```
read_data <OUTDIR>/work/final.lmp
```

Pair/bond/angle/dihedral/improper styles come from `lammps_defaults` in molagent.json. The charges are CM1A-LBCC computed per fragment, so the total need not be an exact integer. For production-accuracy charges run the `dft-charges` skill on this `final.mol2` + `final.lmp` pair.

## Logs

- `<OUTDIR>/logs/carve.log` (190 B)
- `<OUTDIR>/logs/design.log` (592 B)
- `<OUTDIR>/logs/finalize.log` (877 B)
- `<OUTDIR>/logs/identity.txt` (3.1 KB)
- `<OUTDIR>/logs/job.log` (5.2 KB)
- `<OUTDIR>/logs/ligpargen_fragJ1.log` (119 B)
- `<OUTDIR>/logs/ligpargen_fragJ2.log` (119 B)
- `<OUTDIR>/logs/ligpargen_fragK1.log` (119 B)
- `<OUTDIR>/logs/ligpargen_fragK2.log` (119 B)
- `<OUTDIR>/logs/ligpargen_fragK3.log` (119 B)
- `<OUTDIR>/logs/preflight_cuts.log` (1.8 KB)
- `<OUTDIR>/logs/sanitize.log` (51 B)
- `<OUTDIR>/logs/verify.log` (495 B)

