# opls-pipeline examples

Four validated molecules + a whole-vs-fragmented regression test.

## `inputs/`

Four non-fullerene acceptors used in organic solar cells. All have atom coordinates from experimental crystal structures or DFT optimizations.

| File | Atoms | Notes |
|---|---|---|
| `y6.mol2` | 187 | Y6 (BTP-4F). Fits whole. Two C10 + two C5 + two C3 alkyl arms on a 3-ring-system A-D-A core. |
| `bo.mol2` | 208 | Similar A-D-A to Y6 but with Cl instead of F and longer C7 arms. Fragmented (1 bridge + 3 keeps). |
| `IEICO-4F.mol2` | 244 | IEICO-4F. Fragmented (1 bridge + 3 keeps). |
| `SF-PDI2.mol2` | 273 | Spiro-fluorene-linked PDI dimer. Fragmented (1 bridge + 2 keeps). |
| `pm6.mol2` | 158 | PM6 repeat unit (treated as a single molecule). Fits whole. |

> **These `final.lmp` files carry `improper_style cvff`.** `09b_finalize.sh`
> now defaults to `improper_style harmonic` (K = 86.6, or 136.4 when any of the
> four atoms is oxygen, chi0 = 0), so a fresh run differs from these files in
> the `Improper Coeffs` section and in the improper type count. Every other
> coefficient — pair, bond, angle, dihedral — is unchanged, and the improper
> *quadruplets* are identical. Pass `--improper-style cvff` to reproduce these
> exactly. They are otherwise current: all five pass the central-atom-at-
> position-1 check.

## `outputs/<molecule>/`

- `final.lmp` — LAMMPS data file (the force field). Directly usable by LAMMPS with `atom_style full`.
- `final.mol2` — same geometry with chem-env atom names (e.g. `Y6_C1`, `Y6_C10`, `Y6_H3`) in place of generic `C`/`H`. Open in Materials Studio / VMD / Avogadro to see which OPLS-AA type each atom carries without cross-referencing `final.lmp`.

## `tests/`

Two whole-vs-fragmented regression tests. Same protocol in each — force-fragment a molecule that would otherwise go through the whole path, then compare LAMMPS single-point energies term-by-term.

### `tests/y6_whole_vs_fragmented/`

Y6 is small enough to go through the whole path. Force-fragmenting it (by lowering the hardcap to 160 for a one-off) and comparing the two final outputs is the gold-standard regression: identical molecule, identical geometry, parameterized two completely different ways.

### Contents

- `whole/final.lmp` — output of the whole path
- `fragmented/final.lmp` — output of the fragmented path (5 fragments: 3 keeps + 2 bridges)
- `sp_whole.log`, `sp_frag.log` — LAMMPS single-point energy log for each
- `sp.in` — the LAMMPS input script (same styles for both runs)

Single-point result (kcal/mol):

| Term | Whole | Fragmented | Δ |
|---|---|---|---|
| E_bond | 31.83183864 | 31.83183864 | **0** |
| E_angle | 330.56737473 | 330.56737473 | **0** |
| E_dihed | 21.60230824 | 21.60230824 | **0** |
| E_improper | 0.12707661 | 0.12707661 | **0** |
| E_vdwl | 36.78567940 | 36.78567940 | **0** |
| E_mol (bonded) | 384.12859822 | 384.12859822 | **0** |
| E_coul | 8.82115 | 15.10855 | 6.29 |
| **PotEng** | 429.73543 | 436.02283 | 6.29 |

### `tests/pm6_whole_vs_fragmented/`

Same protocol on PM6 (158 atoms, also auto-goes-whole). Forced 4-fragment (3 keeps + 1 bridge) path via `FRAG_HARDCAP=120`.

Single-point result (kcal/mol):

| Term | Whole | Fragmented | Δ |
|---|---|---|---|
| E_bond | 42.77849028 | 42.77849028 | **0** |
| E_angle | 133.78464190 | 133.78464190 | **0** |
| E_dihed | 55.39884411 | 55.39884411 | **0** |
| E_improper | 0.19313640 | 0.19313640 | **0** |
| E_vdwl | -1.99240795 | -1.99240795 | **0** |
| E_mol (bonded) | 232.15511269 | 232.15511269 | **0** |
| E_coul | 3.52559 | 9.99553 | 6.47 |
| **PotEng** | 233.68829 | 240.15823 | 6.47 |

Both tests show the same pattern: bonded terms + LJ bit-identical, Coulomb differs by ~6 kcal/mol from CM1A-LBCC's per-fragment charge normalization (fixable via DFT CM5 through `07_charges_from_log.py`).

### LAMMPS styles used

Identical for both paths:

```
units real
atom_style full
pair_style      lj/cut/coul/cut 14.0
pair_modify     mix geometric
special_bonds   lj/coul 0.0 0.0 0.5
bond_style      harmonic
angle_style     harmonic
dihedral_style  nharmonic
improper_style  cvff
```

The `nharmonic` dihedral style takes 5 parameters (number-of-terms + 4 coefficients); matches LigParGen's Fourier series form.

## Reproducing the comparison

From this skill's root:

```bash
# Whole path on Y6
bash scripts/09_run_pipeline.sh examples/inputs/y6.mol2 work/y6_whole --partition hp --resname-prefix y6
bash scripts/09b_finalize.sh work/y6_whole --R 2 --best-available

# Force-fragmented path on Y6 (temporary FRAG_HARDCAP=160)
cp scripts/08_auto_design.py /tmp/ && \
  sed -i 's/FRAG_HARDCAP = 200/FRAG_HARDCAP = 160/; s|HERE = Path(__file__).parent.resolve()|HERE = Path("'$(pwd)'/scripts").resolve()|' /tmp/08_auto_design.py
python3 /tmp/08_auto_design.py examples/inputs/y6.mol2 work/y6_frag/design.json
# (manual carving + SLURM LigParGen + finalize — see tests/ sp.in for SP input)
```

## Interpretation notes

- **Atom types:** chem-env names (e.g. `WHO_C1`) are assigned by the compressor (`06_index_merge.py`) based on each atom's local environment. Atoms with the same chem-env name share all force-field parameters.
- **Trust zone (`R`):** in the fragmented path, atoms within `R` bonds of any cap H are marked "untrusted" and their coefficients are taken from a fragment where they are deep inside. With `R = 2` and OPLS, this is enough for alkyl cuts to produce bit-identical bonded terms.
- **Impropers:** LAMMPS needs the central atom at position 1 (the I in I-J-K-L) for `improper_style harmonic` or `class2`. The pipeline enforces this through `17_fix_improper_centers.py` (runs in both whole and fragmented paths of `09b_finalize.sh`) — for every improper it identifies the true central atom via the original mol2 bond topology and reorders if needed. All four example molecules: **100%** (Y6 42/42, BO 40/40, IEICO-4F 68/68, SF-PDI2 76/76).
- **Masses:** unified to LigParGen atomic weights (C=12.011, N=14.007, S=32.067, etc.) — standard atomic weights, not VMD's element-table isotope-rounded values (C=12.000).
