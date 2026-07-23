# `wrap-unwrap` — PBC wrap / unwrap across molecular formats

> Wrap or unwrap molecular structures under orthorhombic PBC across LAMMPS
> data, mol2, xyz, pdb formats. **Unwrap** keeps molecules whole (no bond
> crosses PBC). **Triclinic is hard-rejected.** Pure script-driven — no
> per-invocation thinking required.

**Layer**: 3 — Pack & Merge. Foundational I/O building block for other
skills.

**Inputs**: `.data`/`.lmp`, `.mol2`, `.xyz`, or `.pdb`.

**Outputs**: same format, wrapped or unwrapped.

**Dependencies**: Python 3 stdlib only.

---

## When to use

- **Wrap**: collapse atoms back into the simulation box (e.g. after MD
  output with `unwrap yes`).
- **Unwrap**: make every molecule contiguous (no bond crosses PBC),
  required for visualization, COM analysis, gyration radius, etc.
- **Convert** between wrapped and unwrapped LAMMPS data representations.

---

## Workflow

### Step 1 — Validate the box (mandatory first step)

```bash
python3 wrap-unwrap/scripts/validate_box.py <input_file>
```

Exit codes:

- `0` + `OK ...` on stdout: orthorhombic (or no box info — caller must
  supply `--box` at step 2). Proceed.
- `1` + `TRICLINIC ...` on stderr: stop. The skill does not support
  triclinic.

### Step 2 — Run wrap or unwrap

```bash
# Wrap: all atoms into [box_lo, box_hi). Image flags accumulate.
python3 wrap-unwrap/scripts/wrap.py <input> -o <output> \
    [--box Lx,Ly,Lz | --box-lo a,b,c --box-hi a,b,c]

# Unwrap: every molecule becomes contiguous. Image flags zeroed in output.
python3 wrap-unwrap/scripts/unwrap.py <input> -o <output> \
    [--box ...] [--bonds <file>] [--no-strict]
```

Format is auto-detected from extension (`.data`/`.lmp`, `.xyz`, `.mol2`,
`.pdb`). Output format = same as input.

| Flag             | Effect                                                                                                                                              |
| ---------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--box`          | Only needed when input has no box info (mol2 always; xyz without `Lattice="..."`; pdb without `CRYST1`).                                            |
| `--bonds <file>` | Unwrap only: override auto-detected bonds with explicit i j pairs (0-based atom indices, one pair per line).                                        |
| `--no-strict`    | Unwrap only: allow output bonds longer than L/2 (use for crystalline / infinite polymers where the chain wraps around the box and bonds to itself). |

---

## Guarantees

1. **Wrap output**: every atom satisfies `box_lo[d] ≤ x[d] < box_hi[d]`
   for each dim.
2. **Unwrap output**: every bond satisfies `|r_i[d] − r_j[d]| < L[d]/2`
   for each dim (unless `--no-strict`).
3. **Physics preserved**: LAMMPS single-point energy is identical between
   wrapped and unwrapped representations of the same physical system **to
   machine precision** (verified on 58 k-atom systems).
4. **Hard-fail on edge cases** (never silent corruption):
   - Triclinic box → `NotImplementedError`.
   - LAMMPS `atom_style` not `full` → `NotImplementedError`.
   - Bonds section references atom ID not in Atoms (catches `reset_atoms
id` mismatch) → `ValueError`.
   - PDB serial ≥ 100 000 (HYBRID36 not supported) → `ValueError`.

---

## Examples

```bash
# 1. LAMMPS data straight in/out — box read from file
python3 .../wrap.py system.data -o system_wrapped.data
python3 .../unwrap.py system.data -o system_unwrapped.data

# 2. xyz with extended-Lattice — box embedded
python3 .../wrap.py mol.xyz -o mol_wrapped.xyz

# 3. mol2 — box must be supplied
python3 .../wrap.py mol.mol2 --box 50,50,50 -o mol_wrapped.mol2

# 4. PDB without CONECT — auto-detect bonds via covalent radii (cell-list, O(N))
python3 .../unwrap.py traj.pdb -o traj_unwrapped.pdb

# 5. Periodic polymer (chain bonds across PBC) — disable strict check
python3 .../unwrap.py crystal_polymer.data --no-strict -o crystal_unwrapped.data
```

---

## Limitations (v1)

- **Orthorhombic only** — triclinic hard-rejected.
- LAMMPS data must use `atom_style full` (`id mol type q x y z [ix iy
iz]`).
- PDB serials < 100 000 (HYBRID36 not supported).
- mol2 sections must appear in standard order (ATOM before BOND).
- Auto-bond detection uses cell-list with covalent radii × 1.2 slack
  (heavy-atom bonds reliable; very weak H–H bonds may be missed).

---

## Files

```
wrap-unwrap/
├── SKILL.md
└── scripts/
    ├── validate_box.py   ← step 1 — call first
    ├── wrap.py           ← step 2 — CLI
    ├── unwrap.py         ← step 2 — CLI
    ├── pbc_core.py       ← algorithms
    ├── io_lammps.py
    ├── io_mol2.py
    ├── io_xyz.py
    └── io_pdb.py
```

---

## Used by

- [`merge-data`](merge-data.md) imports `pbc_core.wrap_atoms` and
  `io_lammps.read_lammps_data`.
- [`extract-molecules`](extract-molecules.md) recommends a wrap-unwrap
  step before extracting if image flags are suspect.
- [`solvent-pack`](solvent-pack.md) uses `validate_box.py` to reject
  triclinic boxes at parse time.
