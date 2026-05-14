---
name: dft-charges
description: Replace LigParGen CM1A-LBCC charges with DFT-derived (M06-2X / 6-31G** / Hirshfeld-CM5, gas phase, SP) charges in OPLS-AA `final.mol2` + `final.lmp` files produced by the opls-pipeline skill. Pure stdlib on login; SLURM for the actual Gaussian job.
---

# DFT-CM5 Charges Pipeline

## What it does

Patches charges (and only charges — no other coefficients touched) in:
- `final.mol2` (USER_CHARGES column 9, `:12.6f`)
- `final.lmp` (Atoms-section column 4, `:.6f`)

Replacing the CM1A-LBCC values that LigParGen emits with **CM5 charges from a Gaussian SP at the M06-2X / 6-31G\*\* level**.

## Two paths

### Cached-shortcut path (preferred when match exists)

Reuse an existing Gaussian `.log` from a previous DFT run on the same molecule.

Required: a `.com` file with `geom=connectivity` block (for atom-graph reconstruction) and the corresponding `.log` file with the `Hirshfeld charges, spin densities, dipoles, and CM5 charges` block.

Atom-graph isomorphism (Weisfeiler–Lehman canonical labeling on connectivity + bond orders) maps cached atom IDs to our `final.mol2` atom IDs. Required because cached structures may have permuted / inverted ordering.

### Fresh-DFT path

Generate `.com` from `final.mol2`, submit to SLURM (Puma high_priority), wait, then run the cached-shortcut path on the produced `.log`.

## Scripts

| File | Purpose | Where to run |
|---|---|---|
| `00_make_gaussian_com.py` | mol2 → `.com` (M06-2X/6-31G**, SP, `pop=Hirshfeld`, `geom=connectivity`) | login (stdlib) |
| `01_run_dft.slurm` | Gaussian G16 SLURM template | SLURM only |
| `02_extract_cm5.py` | log → charges file (`atom_id elem q`) | login (stdlib) |
| `03_map_atoms.py` | WL atom-graph isomorphism cached ↔ ours | login (stdlib) |
| `04_apply_to_mol2.py` | patch `final.mol2` USER_CHARGES (atomic stage) | login (stdlib) |
| `05_apply_to_lmp.py` | patch `final.lmp` Atoms charge col (atomic stage) | login (stdlib) |
| `06_verify_neutrality.py` | sum-q check + mol2↔lmp consistency | login (stdlib) |
| `run.sh` | driver: orchestrate above | login |

## Atomic-stage convention

Patcher writes `final.dft.mol2` and `final.dft.lmp` first. Driver promotes
`mv final.dft.* final.*` only after `06_verify_neutrality.py` passes.

A pre-run snapshot is preserved as `final.cm1a-lbcc.mol2` / `final.cm1a-lbcc.lmp`
for trivial rollback. If anything fails partway, the live `final.*` stays at the
LigParGen state.

## Constraints

- **Login-node Rule #0**: all scripts pure stdlib. No numpy/rdkit/networkx/openbabel.
- DFT itself runs on Puma via SLURM (`high_priority` partition, `jlbredas` account).
- Driver runs `va && job-limits jlbredas` before `sbatch`.
- Charges are CM5 (Q-CM5 column from `pop=Hirshfeld` in G16). Total charge enforced to ≈ 0 by even residual distribution (preserves symmetry).

## Failure modes the design protects against

- Tautomer mismatch between cached and our structure: WL uses element + bond-order
  labels + post-mapping H-count-per-heavy-atom check. Aborts on mismatch.
- Symmetry-breaking from neutralization: residual distributed evenly, not dumped on last atom.
- Half-patched files on partial failure: atomic staging.
- Charge precision drift: matches existing column formats (`:.6f` lmp, `:12.6f` mol2).

## Usage

```bash
# Cached-shortcut path
~/.claude/skills/dft-charges/scripts/run.sh \
    --workdir /xdisk/.../New_FH/polymers/y6 \
    --cached-com /xdisk/.../charges_calculate/y6_m062x_singlet_step1_opt.com \
    --cached-log /xdisk/.../charges_calculate/y6_m062x_singlet_step1_opt.log

# Fresh-DFT path (when no cache exists)
~/.claude/skills/dft-charges/scripts/run.sh \
    --workdir /xdisk/.../New_FH/polymers/<NEW> \
    --fresh
```
