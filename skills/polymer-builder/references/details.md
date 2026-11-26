# polymer-builder: details

## Geometry

| item | value |
|---|---|
| chain axis | the monomer is centred and turned so that HEAD parent → TAIL parent lies along +z |
| junction | the next unit's HEAD parent sits `--bond-length` from the previous unit's TAIL parent; the two junction H are removed |
| tacticity | rigid-body rotation of each unit about the junction bond |

## Regiochemistry and tacticity

| setting | result |
|---|---|
| `--regio ht` | `→ → → → →`: N − 1 HT junctions |
| `--regio alt` | `→ ← → ← →`: junctions alternate TT and HH. A chain of only HH or only TT junctions does not exist: the free ends left after one junction fix what the next one can be |
| `--regio random` | each unit flipped with 50 % probability: a mix of HT, TT and HH |
| `--tacticity iso` | every junction at `--junction-dihedral` |
| `--tacticity syn` | alternately `--junction-dihedral` and `--junction-dihedral` + 180° |
| `--tacticity atac` | uniform random in [0, 360°); `--junction-dihedral` has no effect |

The log prints the junction tally (`# regio=…; junctions:`). `--seed` changes only `atac` and `random`.

The log line `# polymer type:` reads the SYBYL types of the junction atoms:

| polymer type | meaning |
|---|---|
| `CONJUGATED` | both junction atoms sp2: no stereocentre, so iso, syn and atac give conformers, not stereoisomers |
| `VINYL-like` | both sp3: classical tacticity |
| `MIXED` | one of each, or a type without hybridization: tacticity partly defined |

For bulky side chains (for example C10 alkyls on a conjugated backbone), `syn` and `atac` can swing arms into the previous unit; the script reports the overlaps and writes the file.

## Output format

`<prefix>.mol2`: atoms renumbered 1..N; `resid` = repeat unit; `resname` = `M001`, `M002`, …; SYBYL types and charges copied from the monomer. The script reads the file back and checks its atom count, bond count and that it forms one connected chain (`# post-write sanity check`).

## Elements

The script knows H, C, N, O, F, P, S, Cl, Br, I, Si and B. A SYBYL symbol outside the list is cut to its first letter: `Zn` → `Z` (mass 12.0), `Fe` → `F` (fluorine, 18.998). Step 1 of SKILL.md finds such atoms before the build.

## Run time

The overlap check compares every atom pair. Above 10000 atoms, A × N − 2 × (N − 1) with A the monomer's atom count, it becomes slow: work out the number before the build.

## Requirements

The script reads no configuration, submits no job and needs no network. Formats other than `.mol2` go through structure-convert.
