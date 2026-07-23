# polymer-builder

Construct a polymer structure (mol2 + LAMMPS data) from a monomer given the user-supplied HEAD and TAIL atom IDs. No force field generation — for that, pipe the output through `opls-pipeline`.

## Scope

- **Input:** monomer as `.mol2` OR LAMMPS `.data` / `.lmp`
- **Output:** `polymer.mol2` + `polymer.data` (atoms + bonds only, element-based atom types)
- **Controls:**
  - `--n-monomers N` — chain length
  - `--n-chains M` — number of parallel chains
  - `--regio {ht, alt, random}` — regioregularity (see below)
  - `--tacticity {iso, syn, atac}` — rigid-body rotation at each junction
  - `--junction-dihedral DEG` — target dihedral A–B–C–D at each junction (default 0° = coplanar rings; typical 30–40° for conjugated polymers)
  - `--bond-length` — Å, junction bond (default 1.54)
  - `--inter-chain-spacing` — Å, lateral offset (default 12)
  - `--seed` — RNG seed for atactic tacticity and regio=random

## Regio modes

For asymmetric monomers (HEAD ≠ TAIL chemically), the way adjacent monomers point relative to each other defines the **regiochemistry**.

- `ht` — all monomers point the same way: `→ → → → →`. Every junction is head-to-tail (HT). This is the **regioregular** polymer — e.g. rr-P3HT, the textbook case.
- `alt` — every other monomer flipped: `→ ← → ← →`. Junctions **alternate TT-HH-TT-HH**. This is the only regular non-HT option. Pure HH or pure TT is physically impossible — after one junction the remaining free ends at each side determine what kind of junction the next connection can be.
- `random` — each monomer independently flipped 50/50 → junctions are a mix of HT, TT, HH. This is the **regiorandom** polymer, representing synthetic imperfection.

The script prints the exact junction tally per chain, e.g.:

```
# regio=alt; junctions per chain: TT=2, HH=2
```

- **Sanity:**
  - expected vs actual atom/bond counts
  - pairwise atom overlap report (warns below threshold)

## Dependencies

Python 3 standard library only. No numpy, no RDKit, nothing to install.

## Install

Drop the folder under `polymer-builder/`. No build step.

## Algorithm

```
             monomer.mol2  (or .data)
                    │
                    ▼
      resolve head / tail heavy parent + dangling H
                    │
                    ▼
        center + align head→tail along +z
                    │
                    ▼
   for each of N monomers: translate by |head→tail|+bond_length along +z
                    │
                    ▼
   remove internal junction Hs; add junction C–C bonds
                    │
                    ▼
   apply tacticity rotation around each junction bond axis
                    │
                    ▼
   replicate into M chains, offset along +x by inter_chain_spacing
                    │
                    ▼
             overlap check + sanity
                    │
                    ▼
       polymer.mol2  +  polymer.data
```

### Why align to +z

Without rotating the monomer first, the chain extends along whatever direction the head→tail vector happens to point in the input. Offsetting chains in +x is only orthogonal to the chain if we first align the chain axis. Pre-rotation to +z makes the +x offset always lateral.

### Tacticity

At each junction (monomer k, k ≥ 1) we rotate the whole k-th monomer around the bond axis going from tail-parent(k−1) to head-parent(k):

- `iso` — θ = 0 (no rotation, all monomers identical orientation)
- `syn` — θ = π for odd k, 0 for even k (alternate flipping)
- `atac` — θ = uniform random on [0, 2π)

For vinyl polymers (polystyrene, polypropylene), this rigid-body rotation matches classical tacticity. For conjugated polymers with bulky side chains (e.g. PM6, PBDB-T), `syn` and `atac` can swing alkyl arms into neighboring monomers → the overlap check will flag this. The script does not attempt to resolve; it warns.

## Usage

```bash
python3 scripts/build_polymer.py <monomer> \
    --head <id> --tail <id> \
    --n-monomers 5 \
    --n-chains 2 \
    --tacticity iso \
    --bond-length 1.54 \
    --inter-chain-spacing 12 \
    --output-prefix work/my_polymer
```

HEAD and TAIL can be either the dangling terminal H or its heavy-atom parent — either works (the script detects and resolves).

**Example (PM6 monomer, head-H=106, tail-H=1):**

```bash
python3 scripts/build_polymer.py examples/inputs/pm6.mol2 \
    --head 106 --tail 1 --n-monomers 5 --n-chains 1 \
    --tacticity iso --output-prefix out/pm6_5mer
```

## Output formats

### `polymer.mol2`

Standard SYBYL mol2. Atoms are 1..N globally unique. Each atom carries:

- `resid` — monomer index (1..N)
- `resname` — `M###` (monomer number, e.g. `M003`)
- SYBYL type copied from the input monomer (one per atom)

### `polymer.data`

Minimal LAMMPS `atom_style full` data file. Atom types are one per element class (1=C, 2=H, 3=N, …), bond types per (elem1, elem2) pair. Box is auto-sized with 20 Å padding. Masses are standard atomic weights.

**No force-field coefficients.** This file is meant as input to the `opls-pipeline` skill, which applies OPLS-AA parameters. Alternatively run through LigParGen directly.

## Sanity outputs

On every run, the script prints:

```
# input: pm6.mol2  atoms=158  bonds=167
# head: heavy parent=98, dangling H=106
# tail: heavy parent=2, dangling H=1
# building: 5-mer × 1 chain(s), tacticity=iso
# sanity: atoms=782/782  bonds=831/831  ok=True
# overlap check: no atoms closer than 0.9 Å
# wrote out/pm6_5mer.mol2 + out/pm6_5mer.data
```

If counts don't match: script reports WARNING and continues (investigate the input).
If any two atoms are < 0.9 Å apart: WARNING with list of offending pairs.

## Examples

See `examples/` for PM6 builds:

| Case              | N   | Chains | Tacticity | Atoms | Overlaps                 |
| ----------------- | --- | ------ | --------- | ----- | ------------------------ |
| pm6_3mer_1ch_iso  | 3   | 1      | iso       | 470   | 0                        |
| pm6_5mer_1ch_iso  | 5   | 1      | iso       | 782   | 0                        |
| pm6_8mer_1ch_iso  | 8   | 1      | iso       | 1250  | 0                        |
| pm6_5mer_1ch_syn  | 5   | 1      | syn       | 782   | 16 (PM6 C10 side chains) |
| pm6_5mer_3ch_syn  | 5   | 3      | syn       | 2346  | 41 (expect overlaps)     |
| pm6_4mer_2ch_atac | 4   | 2      | atac      | 1244  | 3 (seed-dependent)       |

Isotactic 1-chain is always clean; `syn`/`atac` depend on the monomer's conformation (as explicitly flagged to the user).

## Integration

This skill produces **geometry only**. To assign OPLS-AA force field:

```bash
# 1. Build polymer
python3 polymer-builder/scripts/build_polymer.py \
    monomer.mol2 --head 106 --tail 1 --n-monomers 3 --n-chains 1 \
    --tacticity iso --output-prefix work/pm6_trimer

# 2. Parameterize with opls-pipeline (treat the polymer as a single molecule)
bash opls-pipeline/scripts/09_run_pipeline.sh \
    work/pm6_trimer.mol2 work/pm6_trimer_ff --partition hp --resname-prefix pm6
# (wait for SLURM)
bash opls-pipeline/scripts/09b_finalize.sh \
    work/pm6_trimer_ff --R 2 --best-available
```

## Known limits

- **Rigid-body tacticity** — for bulky-sidechain polymers, `syn` may overlap. Use `iso` + downstream MD to anneal, OR supply a monomer conformation where side chains don't point along the chain axis.
- **Inter-chain offset is linear along +x only.** For 2D packing / crystal builds, use a wrapping script.
- **No minimization.** Output is purely constructed geometry; relax with LAMMPS before production.
- **Bond length is hardcoded to a single value** for all junctions. If your head/tail junction is e.g. C–N or C–S, pass `--bond-length` accordingly.

## Credits

Written for the Brédas group (University of Arizona) polymer parameterization workflow.
