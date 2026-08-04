# `extract-molecules` — Pull selected mol IDs out of a LAMMPS data file

> Extract specific molecules (by `mol_id`) from a LAMMPS `atom_style full`
> data file. Renumbers atom IDs **chain-grouped** (mol1 = 1..N, mol2 =
> N+1..2N, …) and mol IDs sequentially (1..K). Filters bonds, angles,
> dihedrals, impropers to the selected atoms and remaps their atom
> references. Preserves all Coeffs sections, box dimensions, image flags,
> and inline atom-label comments. Pure stdlib. Output is a clean polymer-
> only (or any-subset) data file ready for downstream merging /
> equilibration.

**Layer**: 3 — Pack & Merge.

**Inputs**: LAMMPS `atom_style full` `.data` file + comma-separated
`mol_id` list.

**Outputs**: a filtered LAMMPS `.data` file.

**Dependencies**: Python 3 stdlib only.

---

## When to use

- Extract N chains from an M-chain bulk polymer system (e.g., 5 from 10).
- Drop solvent atoms while keeping polymer atoms.
- Build a clean subset whose mol IDs are 1..K with **atom IDs chain-
  grouped contiguous** — required by Colvars `atomNumbersRange` blocks.
- Pair with [`wrap-unwrap`](wrap-unwrap.md) (run wrap-unwrap first if
  image flags are suspect) and [`merge-data`](merge-data.md) (merge the
  extracted polymer with solvent next).

---

## CLI

```bash
python3 extract-molecules/scripts/extract.py <input.data> \
    -m 2,3,6,7,10 -o polymer_5chains.data
```

| Flag                  | Meaning                                                    |
| --------------------- | ---------------------------------------------------------- |
| `-m M1,M2,...`        | Comma-separated mol IDs to extract, **in selection order** |
| `-o <out>`            | Output path                                                |
| `--keep-original-ids` | Keep original atom + mol IDs; only filter (no renumbering) |

---

## Pipeline

1. **Parse** input data (header, box, all Coeffs sections, Atoms, Bonds,
   Angles, Dihedrals, Impropers, Velocities).
2. **Filter** atoms with `mol_id ∈ {selected}`.
3. **Default — chain-grouped renumber**: atom IDs sequential, grouped by
   selected mol order. First selected mol becomes atoms 1..N_atoms_in_mol,
   second 2·N_atoms+1..3·N_atoms, etc. Atoms within a mol are ordered by
   their original atom ID.
4. **Default — sequential mol IDs**: 1, 2, …, K matching input order.
5. **Filter topology** (Bonds/Angles/Dihedrals/Impropers) to entries where
   ALL atom refs are in the selected set. Remap atom refs and assign new
   contiguous topology IDs.
6. **Preserve all Coeffs** (Pair, Bond, Angle, Dihedral, Improper) and
   Masses sections verbatim — unused type IDs are harmless for LAMMPS.
7. **Preserve** box dimensions, image flags, atom charges, and inline `#`
   comments on Atoms lines.

---

## Verification protocol

(mandatory before using the extracted file in production)

1. Skill prints `EXTRACT done` summary; eyeball atom/bond/angle counts
   vs. expected (`per_mol × K`).
2. Run two LAMMPS single-point energies and compare:
   - SP on the file extracted with `--keep-original-ids` (filtered but
     not renumbered).
   - SP on the file extracted with default (filtered + renumbered).
   - **Energies MUST be bit-identical.** Mismatch indicates a topology-
     remap bug.
3. Optionally: use `wrap-unwrap` to unwrap the extracted file and verify
   per-chain Rg matches the source-file Rg for the selected chains.

---

## Limitations / edge cases

- **Triclinic boxes**: not explicitly rejected; check via `wrap-unwrap`'s
  `validate_box.py` if unsure.
- **Velocities section**: NOT preserved (atom IDs renumbered).
- **Selection of mols whose atoms are scattered** in the input file works
  correctly because atoms are accessed by `mol` field, not by ID-range
  assumption.
- **Bonds/angles/dihedrals/impropers crossing between SELECTED and
  UNSELECTED mols are dropped** (consistent with extracting an isolated
  subset).

---

## Files

```
extract-molecules/
├── SKILL.md
└── scripts/
    └── extract.py   ← CLI + library functions (parse, extract, write)
```

---

## Related skills

- [`wrap-unwrap`](wrap-unwrap.md) — recommended first if image flags are
  suspect.
- [`merge-data`](merge-data.md) — natural next step: merge the extracted
  polymer with a fresh solvent box.
