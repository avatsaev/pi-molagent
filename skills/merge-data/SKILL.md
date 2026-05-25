---
name: merge-data
description: >
  Merge two LAMMPS atom_style full data files in Python (no LAMMPS subprocess). A is preserved (polymer-like, low IDs); B has overlapping molecules deleted. Auto-swaps so the system with bigger molecules is A. Wraps both into a common box, runs cell-list overlap check (default cutoff 3.0 Å, PBC min-image), offsets B atom/mol/type IDs after A, and writes a single merged file with inline atom comments preserved. Cross-checked against `read_data add merge`: identical atom/bond counts, SP energy within 3e-5 relative. Triclinic boxes hard-rejected.
---

# merge-data — Python-native LAMMPS data merge

## When to use

- Merge a polymer system with a solvent box (most common: TPT-TT-style chi calculations).
- Combine two prepared LAMMPS data files without spinning up LAMMPS.
- Need atom IDs to come out in logical chain-grouped order (polymer 1..N_A, solvent N_A+1..N).
- Need inline atom-label comments (`# HA C56` etc.) preserved through merge.

Compared to LAMMPS `read_data add merge`: ~10× faster (no subprocess + minimization), gives full control over ID layout, no `reset_atoms id` surprise.

## Invocation

```bash
python3 ~/.claude/skills/merge-data/scripts/merge.py A.data B.data -o merged.data \
    [--overlap-cutoff 3.0] [--box Lx,Ly,Lz] [--no-wrap] [--no-autoswap]
```

Inputs: two `atom_style full` LAMMPS data files (Masses, Pair/Bond/Angle/Dihedral/Improper Coeffs, Atoms, Bonds, Angles, Dihedrals, Impropers — Velocities are dropped).

Output: one merged data file with:
- Atoms 1..N_A (A unshifted) + N_A+1..N (B shifted by N_A, N_mol_A, N_type_A in each category)
- Inline atom-label comments preserved verbatim
- Combined coeffs: A's first, then B's with type offset
- Box: union of A and B unless `--box` overrides

## Defaults

- `--overlap-cutoff 3.0` — delete any B molecule with at least one atom within 3.0 Å of any A atom (PBC min-image)
- Auto-swap: if B has more atoms-per-molecule than A, swap so polymer becomes A
- **Auto-replicate B (solvent)** by `ceil(L_A[d] / L_B[d])` per axis so it covers A's box. Without this, when polymer box > solvent box in some axis, the union box would leave vacuum slabs that wreck χ calculations. Hard error if any replication factor > 4 (solvent box too small).
- After replication, merged box is decided (per-axis union of A and tiled-B), then BOTH wrapped into the merged box (so image flags are consistent with merged-box dims — required by LAMMPS bond-image check).
- Triclinic → hard reject via wrap-unwrap's `validate_box.py`

## Pipeline (merge_core.py)

1. **parse** A, B via `io_lammps_ext.read` (structured Atoms/Bonds/Angles/Dihedrals/Impropers/Masses/Coeffs + inline comments)
2. **canonicalize** — renumber atoms 1..N, mols 1..M, types 1..T per file (in input order). Keeps Masses/Coeffs consistent.
3. **wrap** — image-flag-aware wrap into each file's box
4. **box union** — final box is per-dim max of A and B (or user `--box`)
5. **overlap check** — cell-list (PBC min-image), O(N), delete B mols where any atom is within cutoff
6. **assemble** — A atoms unshifted; B atoms get `+N_A` (id), `+M_A` (mol), `+T_A_*` (types). Bonds/angles/dihedrals/impropers similarly offset. Coeffs concatenated.
7. **write** — single LAMMPS data file

## Verification

`$MOLAGENT_PKG_ROOT/skills/merge-data/tests/run_crosscheck.slurm` (when present locally) runs side-by-side LAMMPS merge vs. this script on a 58k-atom TPT-TT system and prints SP energies. Reference run (2026-05-10, job 22242461):

- Atoms 58676 vs 58676 ✓
- Bonds 58866 vs 58866 ✓
- Atom types 15 vs 15 ✓
- PE LAMMPS=149331.599673 vs Python=149331.595572 (Δ=4 kcal/mol, ~3e-5 relative)
- EBOND, EANGLE, EIMP, ECOUL, ELONG identical to 10 sig figs
- Small EVDWL/EDIHED drift from atom-order rounding (acceptable)

## Limitations

- Triclinic boxes: hard-rejected.
- Velocities: always dropped (atom IDs renumbered during canonicalize, can't keep verbatim text). Re-equilibrate post-merge.
- No charge-balance check after deleting overlapping B molecules — if solvent is charged, net system charge can shift; user must verify with `awk '/^Atoms/{f=1;next}/^[A-Z]/{f=0}f&&NF>=4{s+=$4}END{print s}' merged.data`.
- Auto-swap with similar atoms/mol prints a WARN; pass `--no-autoswap` for deterministic positional order.
- Cell list falls back to single-cell scan if box dim < 3×cutoff (correct but O(N²) for that pair).

## Files

- `scripts/merge.py` — CLI
- `scripts/merge_core.py` — pipeline
- `scripts/io_lammps_ext.py` — extends wrap-unwrap I/O with structured Angles/Dihedrals/Impropers/Masses/Coeffs

Depends on the `wrap-unwrap` skill (uses `pbc_core.wrap_atoms` and `io_lammps.read_lammps_data`).
