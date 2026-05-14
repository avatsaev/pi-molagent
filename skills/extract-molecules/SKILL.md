---
name: extract-molecules
description: Extract specific molecules (by mol_id) from a LAMMPS atom_style full data file. Renumbers atom IDs chain-grouped (mol1 = 1..N, mol2 = N+1..2N, ...) and mol IDs sequentially (1..K). Filters bonds/angles/dihedrals/impropers to the selected atoms and remaps their atom references. Preserves all Coeffs sections, box dimensions, image flags, and inline atom-label comments. Pure stdlib, no per-invocation thinking. Output is a clean polymer-only (or any-subset) data file ready for downstream merging / equilibration.
---

# extract-molecules

## When to use

- Extract N chains from an M-chain bulk polymer system (e.g., 5 from 10).
- Drop solvent atoms while keeping polymer atoms.
- Build a clean subset whose mol IDs are 1..K with atom IDs chain-grouped contiguous — required by Colvars `atomNumbersRange` blocks.
- Pair with `wrap-unwrap` (run wrap-unwrap first if image flags are suspect) and `merge-data` (merge the extracted polymer with solvent next).

## Inputs

- `<input.data>` — LAMMPS atom_style full data file (orthorhombic box). Must have Atoms section with id, mol, type, q, x, y, z [, ix, iy, iz].
- `-m M1,M2,...` — comma-separated mol IDs to extract, in selection order.
- `-o <output.data>` — output path.
- `--keep-original-ids` (optional) — keep original atom + mol IDs, only filter (no renumbering).

## CLI

```bash
python3 ~/.claude/skills/extract-molecules/scripts/extract.py <input.data> \
    -m 2,3,6,7,10 -o polymer_5chains.data
```

## What it does (pipeline)

1. Parse input data (header, box, all Coeffs sections, Atoms, Bonds, Angles, Dihedrals, Impropers, Velocities).
2. Filter atoms with `mol_id ∈ {selected}`.
3. Default: renumber atom IDs sequentially, grouped by selected mol order — first selected mol becomes atoms 1..N_atoms_in_mol, second 2*N_atoms+1..3*N_atoms, etc. Atoms within a mol are ordered by their original atom ID.
4. Default: renumber mol IDs to 1, 2, ..., K matching the input order.
5. Filter Bonds, Angles, Dihedrals, Impropers to entries where ALL atom refs are in the selected set. Remap atom refs and assign new contiguous topology IDs.
6. Preserve all Coeffs (Pair, Bond, Angle, Dihedral, Improper) and Masses sections verbatim — unused type IDs are harmless for LAMMPS.
7. Preserve box dimensions, image flags, atom charges, and inline `#` comments on Atoms lines.

## Verification protocol (mandatory before using extracted file in production)

1. Skill prints `EXTRACT done` summary; eyeball atom/bond/angle counts vs expected (per_mol × K).
2. Run two LAMMPS single-point energies and compare:
   - SP on the file extracted with `--keep-original-ids` (filtered but not renumbered).
   - SP on the file extracted with default (filtered + renumbered).
   - Energies MUST be bit-identical. Mismatch indicates a topology-remap bug.
3. Optionally: use the `wrap-unwrap` skill to unwrap the extracted file and verify per-chain Rg matches the source-file Rg for the selected chains.

## Limitations / edge cases

- Triclinic boxes: not explicitly rejected; check via `wrap-unwrap`'s `validate_box.py` if unsure.
- Velocities section: NOT preserved (atom IDs renumbered).
- Selection of mols whose atoms are scattered in the input file works correctly because atoms are accessed by `mol` field, not by ID-range assumption.
- Bonds/angles/dihedrals/impropers crossing between SELECTED and UNSELECTED mols are dropped (consistent with extracting an isolated subset).

## Files

- `scripts/extract.py` — CLI + library functions (`parse`, `extract`, `write`).
