# `merge-data` — Python-native LAMMPS data merge

> Merge two LAMMPS `atom_style full` data files **in pure Python** (no
> LAMMPS subprocess). A is preserved (polymer-like, low IDs); B has
> overlapping molecules deleted. Auto-swaps so the system with bigger
> molecules is A. Wraps both into a common box, runs cell-list overlap
> check (default cutoff 3.0 Å, PBC min-image), offsets B atom/mol/type IDs
> after A, and writes a single merged file with inline atom comments
> preserved. Cross-checked against `read_data add merge`: identical
> atom/bond counts, SP energy within 3 × 10⁻⁵ relative. **Triclinic boxes
> hard-rejected.**

**Layer**: 3 — Pack & Merge.

**Inputs**: two `.data` files (`atom_style full`).

**Outputs**: one merged `.data` file.

**Dependencies**: Python 3 stdlib + the [`wrap-unwrap`](wrap-unwrap.md)
skill (`pbc_core.wrap_atoms`, `io_lammps.read_lammps_data`).

---

## When to use

- Merge a polymer system with a solvent box (most common: TPT-TT-style χ
  calculations).
- Combine two prepared LAMMPS data files without spinning up LAMMPS.
- Need atom IDs in a logical chain-grouped order (polymer 1..N_A, solvent
  N_A+1..N).
- Need inline atom-label comments (`# HA C56` etc.) preserved through the
  merge.

Compared to LAMMPS `read_data add merge`: **~10× faster** (no subprocess +
minimization), full control over ID layout, no `reset_atoms id` surprise
(see [`claude_config.md`](../claude_config.md) for the
`reset_atoms id` gotcha).

---

## Invocation

```bash
python3 merge-data/scripts/merge.py A.data B.data -o merged.data \
    [--overlap-cutoff 3.0] [--box Lx,Ly,Lz] [--no-wrap] [--no-autoswap]
```

Output `merged.data`:

- Atoms 1..N_A (A unshifted) + N_A+1..N (B shifted by N_A, N_mol_A,
  N_type_A in each category).
- Inline atom-label comments preserved verbatim.
- Combined coeffs: A's first, then B's with type offset.
- Box: union of A and B unless `--box` overrides.

---

## Defaults

| Setting            | Default                                                                                                                                                                                               |
| ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--overlap-cutoff` | 3.0 Å (delete any B molecule with any atom within 3.0 Å of any A atom, PBC min-image)                                                                                                                 |
| Auto-swap          | If B has more atoms-per-molecule than A → swap so polymer becomes A                                                                                                                                   |
| Auto-replicate B   | `ceil(L_A[d] / L_B[d])` per axis so B (solvent) covers A's box. **Hard error if any replication factor > 4** (solvent box too small)                                                                  |
| Wrap               | After replication, merged box is the per-axis union of A and tiled-B; BOTH are wrapped into the merged box (so image flags are consistent with merged-box dims — required by LAMMPS bond-image check) |
| Triclinic          | Hard reject via `wrap-unwrap`'s `validate_box.py`                                                                                                                                                     |

The replication step is critical: without it, when polymer box > solvent
box on some axis, the union box leaves vacuum slabs that wreck χ
calculations (the "silent vacuum slab" gotcha, 2026-05). Every merge
invocation surfaces a short box-fit summary:

```
polymer box: 60.00 × 60.00 × 60.00
solvent box: 25.00 × 25.00 × 25.00
per-axis tile: 3 × 3 × 3 (27 replicas)
merged box:  75.00 × 75.00 × 75.00
fit: polymer fits within merged box ✓
```

---

## Pipeline (`merge_core.py`)

```mermaid
flowchart TD
    A1[parse A via io_lammps_ext.read] --> C[canonicalize: renumber 1..N, 1..M, 1..T per file]
    A2[parse B via io_lammps_ext.read] --> C
    C --> W[wrap: image-flag-aware wrap into each file's box]
    W --> R[replicate B if needed to cover A's box]
    R --> U[box union: per-dim max of A and B, or user --box]
    U --> O[overlap check: cell-list, PBC min-image, O of N, delete B mols where any atom is within cutoff of any A atom]
    O --> S[assemble: A unshifted; B offsets +N_A id, +M_A mol, +T_A_* types; bonds/angles/dihedrals/impropers offset; coeffs concatenated]
    S --> X[write single LAMMPS data file]
```

The parser (`io_lammps_ext.py`) extends the `wrap-unwrap` reader with
structured Angles/Dihedrals/Impropers/Masses/Coeffs sections plus inline
atom comment preservation.

---

## Verification

`$MOLAGENT_PKG_ROOT/skills/merge-data/tests/run_crosscheck.slurm` (when
present locally) runs side-by-side LAMMPS merge vs. this script on a
58 k-atom TPT-TT system and prints SP energies. Reference run
(2026-05-10, job 22242461):

| Quantity                          | LAMMPS          | Python          | Δ                                                 |
| --------------------------------- | --------------- | --------------- | ------------------------------------------------- |
| Atoms                             | 58 676          | 58 676          | ✓                                                 |
| Bonds                             | 58 866          | 58 866          | ✓                                                 |
| Atom types                        | 15              | 15              | ✓                                                 |
| Total PE (kcal/mol)               | 149 331.599 673 | 149 331.595 572 | 4 (~3 × 10⁻⁵ rel)                                 |
| EBOND, EANGLE, EIMP, ECOUL, ELONG | —               | —               | identical to 10 sig figs                          |
| EVDWL, EDIHED                     | —               | —               | small drift from atom-order rounding (acceptable) |

---

## Limitations

- **Triclinic boxes**: hard-rejected.
- **Velocities**: always dropped (atom IDs renumbered during
  canonicalize, can't keep verbatim text). Re-equilibrate post-merge.
- **No charge-balance check** after deleting overlapping B molecules. If
  solvent is charged, net system charge can shift; user must verify with:
  ```bash
  awk '/^Atoms/{f=1;next}/^[A-Z]/{f=0}f&&NF>=4{s+=$4}END{print s}' merged.data
  ```
- **Auto-swap with similar atoms/mol** prints a WARN; pass `--no-autoswap`
  for deterministic positional order.
- **Cell list falls back to single-cell scan** if box dim < 3 × cutoff
  (correct but O(N²) for that pair).

---

## Files

```
merge-data/
├── SKILL.md
└── scripts/
    ├── merge.py            ← CLI
    ├── merge_core.py       ← pipeline
    └── io_lammps_ext.py    ← extends wrap-unwrap I/O with Angles/Dihedrals/Impropers/Masses/Coeffs
```

---

## Related skills

- [`solvent-pack`](solvent-pack.md) — packs each species separately;
  chain through `merge-data` for polymer + solvent.
- [`wrap-unwrap`](wrap-unwrap.md) — `merge-data` depends on its
  `pbc_core` and `io_lammps`.
- [`extract-molecules`](extract-molecules.md) — drop unwanted mol IDs
  before/after merge.
