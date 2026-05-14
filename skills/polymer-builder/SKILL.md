---
name: polymer-builder
description: Build an N-monomer, M-chain polymer structure from a monomer (mol2 or LAMMPS data) given user-supplied HEAD and TAIL atom IDs. Supports regio modes (HT regioregular, alt TT/HH, regiorandom), tacticity (iso/syn/atac), tunable junction dihedral, overlap check. Outputs mol2 + LAMMPS data. No force field — pair with opls-pipeline downstream if needed.
---

# polymer-builder

Given a monomer (mol2 or LAMMPS data) + HEAD and TAIL atom IDs, build a linear polymer chain of N repeat units and replicate into M parallel chains.

## Usage

```bash
python3 scripts/build_polymer.py <monomer.mol2|monomer.data> \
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

**Regio modes** (control the connectivity pattern along the chain):

- `ht` — every junction is head-to-tail. The standard **regioregular** polymer (all monomers point the same way): `→ → → → →`. 4 HT junctions in a 5-mer.
- `alt` — every other monomer flipped. Produces alternating **TT-HH** junctions: `→ ← → ← →`. 2 TT + 2 HH in a 5-mer. This is the only regular non-HT option; **pure HH or pure TT is impossible** because the free ends after one junction determine what's available at the next.
- `random` — each monomer independently flipped with 50% probability. **Regiorandom**. Mix of HT / TT / HH along the chain.

HEAD / TAIL can be either the dangling terminal H or its heavy-atom parent — the script resolves either form.

Writes:
- `<prefix>.mol2`
- `<prefix>.data` — LAMMPS full style, element-based atom types, no force field (use `opls-pipeline` for FF).

## What it does

1. Parse monomer; identify heavy parent + dangling H on each side of the cut.
2. Print a **monomer audit** (stable for any input): atom count, heavy/H split, element composition, junction-atom hybridizations, polymer-type diagnosis (conjugated / vinyl / mixed), and a tacticity-meaning line tailored to the monomer (e.g. for sp2-sp2 junctions it notes that iso/syn/atac are conformers, not stereoisomers).
3. Center monomer, rotate so head→tail axis is along +z (chain axis).
4. For each of N copies: translate along +z by |head→tail| + bond_length.
5. Remove the tail-H of copies 0..N−2 and the head-H of copies 1..N−1.
6. Add a single bond across each junction (heavy-parent to heavy-parent).
7. **Align each junction to a target dihedral** (A–B–C–D, where A is a heavy neighbor of tail-parent(k−1), B is tail-parent(k−1), C is head-parent(k), D is a heavy neighbor of head-parent(k)). Default `--junction-dihedral 0` = coplanar rings. Set 30–40° for conjugated polymers where real inter-ring torsion is non-zero.
8. Apply tacticity:
   - `iso` — dihedral = target (coplanar by default)
   - `syn` — alternate target / target+180°
   - `atac` — random on [0, 2π)
9. Replicate into M chains offset along +x by `inter_chain_spacing`.
10. Overlap check across all atoms; warn if any pair is < `overlap_threshold` (default 0.9 Å).
11. Write mol2 + LAMMPS data + print a sanity report.

## Sanity checks

- Atom count: `N_monomer × N − 2·(N−1)` per chain, × M chains
- Bond count: `B_monomer × N − 2·(N−1) + (N−1)` per chain, × M chains
- Overlap: pairwise distance scan; reports pairs below threshold

## Tacticity — limits

The tacticity is implemented as a rigid-body rotation of the whole next monomer around the junction bond. This gives physically correct isotactic (no rotation) structures for any polymer. For `syn` and `atac` on polymers with bulky side chains (e.g. PM6's C10 alkyls) the rigid rotation can fold side chains into previous monomers → the overlap check will flag this. The script does not try to fix — it warns and leaves conformation to the user.

For vinyl polymers (PE / PP / PS) the rigid rotation matches real tacticity.

## Inputs / outputs

| Input | Accepts |
|---|---|
| `.mol2` | SYBYL-typed, any bond section |
| `.data` / `.lmp` | LAMMPS full style; masses comment → element inferred |

| Output | Contains |
|---|---|
| `.mol2` | renumbered 1..N, resid per monomer (`M001`, `M002`, …), chain index in resname if M > 1 |
| `.data` | atoms + bonds, masses by element, atom type per element, no force field |

## Dependencies

- Python 3 stdlib only. No external packages.

## Limits / known behaviors

- Rigid-body tacticity (see above) — `atac` depends on the random seed and may produce overlaps; retry with a different `--seed` or increase `--inter-chain-spacing`.
- Inter-chain offset is purely lateral along +x. For dense packing or crystal builds, position chains manually in a downstream script.
- No minimization — output geometry is purely constructive. Relax with LAMMPS/MD before production.
- `--bond-length` defaults to 1.54 Å (C–C single). Adjust for C–N, C–S, etc. at the junction.

## Reference example

See `examples/` — PM6 monomer (head=106, tail=1) built as 3-mer / 5-mer / 8-mer (iso, syn, atac) with single and multiple chains.

## See also

- `opls-pipeline` — produces an OPLS-AA LAMMPS file from a mol2. Feed `polymer.mol2` from this skill into it to get full force-field parameters.
- `structure-analyze` — audits the input monomer geometry (rings, junctions, head/tail detection) before polymer build.
