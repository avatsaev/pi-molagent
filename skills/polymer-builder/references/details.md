# polymer-builder: details

## Geometry

| item | value |
|---|---|
| chain axis | the monomer is centred and turned so that HEAD parent → TAIL parent lies along +z |
| chains | chain c is offset by c × `--inter-chain-spacing` along +x; replication is 1-D only |
| junction | the next unit's HEAD parent sits `--bond-length` from the previous unit's TAIL parent; the two junction H are removed |
| tacticity | rigid-body rotation of each unit about the junction bond |
| `.data` box | bounding box of the atoms plus 20 Å on each side |

## Regiochemistry and tacticity

| setting | result |
|---|---|
| `--regio ht` | `→ → → → →`: N − 1 HT junctions |
| `--regio alt` | `→ ← → ← →`: junctions alternate TT and HH. A chain of only HH or only TT junctions does not exist: the free ends left after one junction fix what the next one can be |
| `--regio random` | each unit flipped with 50 % probability: a mix of HT, TT and HH |
| `--tacticity iso` | every junction at `--junction-dihedral` |
| `--tacticity syn` | alternately `--junction-dihedral` and `--junction-dihedral` + 180° |
| `--tacticity atac` | uniform random in [0, 360°); `--junction-dihedral` has no effect |

The log prints the junction tally per chain (`# regio=… junctions per chain`), and each chain separately when they differ. With `--n-chains` > 1 and `atac` or `random`, the chains differ because the random sequence continues from chain to chain; with `iso` and `ht` all chains are identical copies. `--seed` changes only `atac` and `random`.

The log line `# polymer type:` reads the SYBYL types of the junction atoms:

| polymer type | meaning |
|---|---|
| `CONJUGATED` | both junction atoms sp2: no stereocentre, so iso, syn and atac give conformers, not stereoisomers |
| `VINYL-like` | both sp3: classical tacticity |
| `MIXED` | one of each: tacticity partly defined |

For bulky side chains (for example C10 alkyls on a conjugated backbone), `syn` and `atac` can swing arms into the previous unit; the script reports the overlaps and writes the file.

## Output format

| file | format |
|---|---|
| `<prefix>.mol2` | atoms renumbered 1..N; `resid` = repeat unit; `resname` = `M001`, `M002`, …; SYBYL types and charges copied from the monomer |
| `<prefix>.data` | LAMMPS `atom_style full`; one atom type per element, one bond type per element pair; no Pair, Bond, Angle or Dihedral Coeffs |

Without `--write-data` the script still writes the `.data` file to a temporary path, uses it for the cross-check of the two files (`# post-write sanity check`) and deletes it.

## Elements

The script knows H, C, N, O, F, P, S, Cl, Br, I, Si and B. In a `.data` file the element comes from the `Masses` comment, else from the mass within 0.1 amu; a mass that matches none becomes type `X` with mass 12.0. In a `.mol2` file a symbol outside the list is cut to its first letter: `Zn` → `Z` (mass 12.0), `Fe` → `F` (fluorine, 18.998). Step 1 of SKILL.md finds such atoms before the build.

## Run time

The overlap check compares every atom pair. Above 10000 atoms in total, (A × N − 2 × (N − 1)) × M with A the monomer's atom count, it becomes slow: work out the number before the build.

## Requirements

The script reads no configuration, submits no job and needs no network. Step 4 of SKILL.md uses structure-analyze; without it, keep the spacing at 12.0.
