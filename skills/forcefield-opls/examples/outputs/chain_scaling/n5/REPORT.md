# OPLS-AA force field — pm6

**STATE: DONE** — final.lmp passed every check

Generated 2026-08-12 13:58 UTC by the `forcefield-opls` skill.

## What was asked for

| | |
|---|---|
| input | `$MOLAGENT_PKG_ROOT/skills/opls-pipeline/examples/inputs/pm6.mol2` |
| input size | 158 atoms (80 heavy), C68H78F2O2S8 |
| input sha256 | `a2109d070152402e…` |
| mode | POLYMER — 5-mer built from HEAD=106 TAIL=1 (both supplied by the user) |
| geometry | regio=ht, tacticity=iso, junction dihedral=0°, seed=42 |
| parameterized | 782 atoms, C340H382F10O10S40 |
| route | FRAGMENTED — 782 atoms > 200, BOSS fails silently above it |
| charge model | CM1A-LBCC (molagent.json) |
| improper style | harmonic — OPLS override, K=86.6 or 136.4 when any of the four atoms is O, chi0=0 |
| BOSS opt level | 0 |
| formats | lammps |

### Fragments

| fragment | atoms | cuts | resname | LigParGen output |
|---|---:|---:|---|---|
| fragK1 | 158 | 2 | P00 | 92.0 KB |
| fragK2 | 151 | 1 | P01 | 87.8 KB |
| fragK3 | 158 | 2 | P02 | 92.0 KB |
| fragK4 | 158 | 2 | P03 | 92.0 KB |
| fragK5 | 165 | 1 | P04 | 96.2 KB |
| fragJ1 | 133 | 16 | P05 | 79.8 KB |
| fragJ2 | 133 | 16 | P06 | 79.8 KB |
| fragJ3 | 133 | 16 | P07 | 79.8 KB |
| fragJ4 | 133 | 16 | P08 | 79.8 KB |

## Net formal charge

The identity check read a net formal charge of **0** from the structure.

Confirm this matches the protonation state you intended before trusting the parameters — the charge comes from the structure alone and nothing downstream questions it.

## Verification

```
VERDICT: PASS
  atom count              ok    782 in final.lmp, 782 in the structure
  sections                ok    all 11 present
  masses                  ok    no isotope-rounded values
  charge sum              ok    SUM_Q=+0.1430 over 782 atoms (tolerance +/-0.5)
  no missed instances     ok    no MISSES file
  box contains atoms      ok    all atoms inside the declared box
  improper centres        ok    all 180 have the central atom at position 1
  no duplicate impropers  ok    none
```

## Files

| path | size | status |
|---|---:|---|
| `<OUTDIR>/work/final.lmp` | 158.2 KB | ok |
| `<OUTDIR>/work/final.mol2` | 81.1 KB | ok |
| `<OUTDIR>/work/final.data` | 139.6 KB | ok |
| `<OUTDIR>/work/final.FF.txt` | 19.3 KB | ok |

### Using it

```
read_data <OUTDIR>/work/final.lmp
```

Pair/bond/angle/dihedral/improper styles come from `lammps_defaults` in molagent.json. The charges are CM1A-LBCC computed per fragment, so the total need not be an exact integer. For production-accuracy charges run the `dft-charges` skill on this `final.mol2` + `final.lmp` pair.

## Logs

- `<OUTDIR>/logs/carve.log` (346 B)
- `<OUTDIR>/logs/design.log` (1.0 KB)
- `<OUTDIR>/logs/finalize.log` (1014 B)
- `<OUTDIR>/logs/identity.txt` (9.7 KB)
- `<OUTDIR>/logs/job.log` (12.1 KB)
- `<OUTDIR>/logs/ligpargen_fragJ1.log` (119 B)
- `<OUTDIR>/logs/ligpargen_fragJ2.log` (119 B)
- `<OUTDIR>/logs/ligpargen_fragJ3.log` (119 B)
- `<OUTDIR>/logs/ligpargen_fragJ4.log` (119 B)
- `<OUTDIR>/logs/ligpargen_fragK1.log` (119 B)
- `<OUTDIR>/logs/ligpargen_fragK2.log` (119 B)
- `<OUTDIR>/logs/ligpargen_fragK3.log` (119 B)
- `<OUTDIR>/logs/ligpargen_fragK4.log` (119 B)
- `<OUTDIR>/logs/ligpargen_fragK5.log` (119 B)
- `<OUTDIR>/logs/polymer_build.log` (1.9 KB)
- `<OUTDIR>/logs/preflight_cuts.log` (2.3 KB)
- `<OUTDIR>/logs/sanitize.log` (51 B)
- `<OUTDIR>/logs/verify.log` (496 B)

