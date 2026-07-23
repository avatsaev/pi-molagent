# `polymer-builder` — Build polymer geometry from a monomer

> Build an N-monomer, M-chain polymer structure from a monomer (mol2 or
> LAMMPS data) given user-supplied HEAD and TAIL atom IDs. Supports regio
> modes (HT, alt, random), tacticity (iso/syn/atac), tunable junction
> dihedral, overlap check. Outputs mol2 + LAMMPS data. **No force field** —
> pair with `opls-pipeline` downstream.

**Layer**: 2 — Build & Parameterize.

**Inputs**: `.mol2` or LAMMPS `.data`/`.lmp` monomer, HEAD and TAIL atom
IDs.

**Outputs**: `<prefix>.mol2` + `<prefix>.data` (element-typed, no FF).

**Dependencies**: Python 3 standard library only.

---

## When to use

- Build a polymer chain from a monomer for downstream OPLS-AA
  parameterization (via `opls-pipeline`).
- Build a multi-chain bulk for solvation studies (replicate with M ≥ 2).
- Construct a trimer for OPLS-pipeline's trimer-construction sub-step
  (polymers with `backbone_bonds > 0`).

---

## CLI

```bash
python3 polymer-builder/scripts/build_polymer.py \
    <monomer.mol2|monomer.data> \
    --head <atom_id> --tail <atom_id> \
    --n-monomers N \
    --n-chains M \
    --regio {ht,alt,random} \
    --tacticity {iso,syn,atac} \
    --junction-dihedral 0 \
    --bond-length 1.54 \
    --inter-chain-spacing 12.0 \
    --output-prefix <path/stem>
```

HEAD / TAIL can be either the dangling terminal H **or** its heavy-atom
parent — the script resolves either form.

---

## Regio modes

For asymmetric monomers (HEAD ≠ TAIL chemically), the way adjacent monomers
point relative to each other defines the **regiochemistry**.

- `ht` — all monomers point the same way: `→ → → → →`. Every junction is
  head-to-tail (HT). This is the **regioregular** polymer (e.g. rr-P3HT,
  textbook case).
- `alt` — every other monomer flipped: `→ ← → ← →`. Junctions **alternate
  TT-HH-TT-HH**. This is the only regular non-HT option. _Pure HH or pure
  TT is physically impossible_ — after one junction the remaining free ends
  determine what kind of junction the next connection can be.
- `random` — each monomer independently flipped 50/50 → junctions are a mix
  of HT, TT, HH. This is the **regiorandom** polymer.

The script prints the exact junction tally per chain, e.g.

```
# regio=alt; junctions per chain: TT=2, HH=2
```

---

## Tacticity

At each junction (monomer k, k ≥ 1) the whole k-th monomer is rotated
around the bond axis going from tail-parent(k − 1) to head-parent(k):

- `iso` — θ = 0 (no rotation, all monomers identical orientation).
- `syn` — θ = π for odd k, 0 for even k (alternating flip).
- `atac` — θ = uniform random on [0, 2π).

**For vinyl polymers** (PS, PP), this rigid-body rotation matches classical
tacticity. **For conjugated polymers with bulky side chains** (e.g. PM6's
C10 alkyls), `syn` and `atac` can swing alkyl arms into neighbouring
monomers → the overlap check flags this. The script does not attempt to
resolve; it warns.

---

## Algorithm

```mermaid
flowchart TD
    A[monomer .mol2 or .data] --> B[resolve head/tail heavy parent + dangling H]
    B --> C[center + align head to tail along +z]
    C --> D[for each of N monomers: translate by head-to-tail + bond_length along +z]
    D --> E[remove internal junction H's; add junction C–C bonds]
    E --> F[apply tacticity rotation around each junction bond axis]
    F --> G[replicate into M chains, offset along +x by inter_chain_spacing]
    G --> H[overlap check + sanity]
    H --> I[polymer .mol2 + polymer .data]
```

**Why align to +z?** Without rotating the monomer first, the chain extends
along whatever direction the head→tail vector happens to point. Offsetting
chains along +x is only orthogonal to the chain if the chain axis is
aligned first.

---

## Monomer audit (printed on every run)

Stable for any input — printed before building:

- Atom count, heavy/H split, element composition.
- Junction-atom hybridizations.
- Polymer-type diagnosis (conjugated / vinyl / mixed).
- Tacticity-meaning line tailored to the monomer (e.g. for sp2–sp2 junctions
  it notes that iso/syn/atac are conformers, not stereoisomers).

---

## Sanity checks

- Atom count: `N_monomer × N − 2·(N − 1)` per chain, × M chains.
- Bond count: `B_monomer × N − 2·(N − 1) + (N − 1)` per chain, × M chains.
- Overlap: pairwise distance scan, warns below `overlap_threshold` (default
  0.9 Å) with list of offending pairs.

Example printed sanity:

```
# input: pm6.mol2  atoms=158  bonds=167
# head: heavy parent=98, dangling H=106
# tail: heavy parent=2, dangling H=1
# building: 5-mer × 1 chain(s), tacticity=iso
# sanity: atoms=782/782  bonds=831/831  ok=True
# overlap check: no atoms closer than 0.9 Å
# wrote out/pm6_5mer.mol2 + out/pm6_5mer.data
```

---

## Output formats

### `polymer.mol2`

Standard SYBYL mol2. Atoms 1..N globally unique. Each atom carries:

- `resid` — monomer index (1..N).
- `resname` — `M###` (monomer number, e.g. `M003`).
- SYBYL type copied from the input monomer.

### `polymer.data`

Minimal LAMMPS `atom_style full` data file. Atom types are one per element
class (1 = C, 2 = H, 3 = N, …), bond types per (elem1, elem2) pair. Box
auto-sized with 20 Å padding. Masses are standard atomic weights.
**No force-field coefficients** — feed to `opls-pipeline` next.

---

## Validated examples

| Case              | N   | Chains | Tacticity | Atoms | Overlaps                 |
| ----------------- | --- | ------ | --------- | ----- | ------------------------ |
| pm6_3mer_1ch_iso  | 3   | 1      | iso       | 470   | 0                        |
| pm6_5mer_1ch_iso  | 5   | 1      | iso       | 782   | 0                        |
| pm6_8mer_1ch_iso  | 8   | 1      | iso       | 1250  | 0                        |
| pm6_5mer_1ch_syn  | 5   | 1      | syn       | 782   | 16 (PM6 C10 side chains) |
| pm6_5mer_3ch_syn  | 5   | 3      | syn       | 2346  | 41 (expected)            |
| pm6_4mer_2ch_atac | 4   | 2      | atac      | 1244  | 3 (seed-dependent)       |

Isotactic 1-chain is always clean; `syn`/`atac` depend on the monomer's
conformation.

---

## Integration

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

---

## Known limits

- **Rigid-body tacticity** — `syn` may overlap on bulky-side-chain polymers.
  Use `iso` + downstream MD to anneal, or supply a monomer conformation
  where side chains don't point along the chain axis.
- **Inter-chain offset is linear along +x only**. For 2D packing / crystal
  builds, use a wrapping script.
- **No minimization** — output is purely constructive geometry; relax with
  LAMMPS before production.
- **`--bond-length` is a single value** for all junctions. Adjust if the
  HEAD–TAIL junction is C–N, C–S, etc.
- **`atac` depends on `--seed`** — retry with a different seed or increase
  `--inter-chain-spacing` if overlaps are unacceptable.

---

## Related skills

- [`structure-analyze`](structure-analyze.md) — produces HEAD/TAIL IDs.
- [`opls-pipeline`](opls-pipeline.md) — applies OPLS-AA to the geometry.
- [`solvent-pack`](solvent-pack.md) — replicate finished single-chain into
  a multi-chain bulk.
