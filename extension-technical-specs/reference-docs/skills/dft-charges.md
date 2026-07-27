# `dft-charges` — Upgrade LigParGen charges to DFT CM5

> Replace LigParGen CM1A-LBCC charges with **DFT-derived (M06-2X /
> 6-31G\*\* / Hirshfeld-CM5, gas phase, single-point) charges** in
> OPLS-AA `final.mol2` + `final.lmp` files produced by the
> [`opls-pipeline`](opls-pipeline.md) skill. Pure stdlib on login; SLURM
> for the actual Gaussian job.

**Layer**: 5 — Tune & Refit.

**Inputs**:

- `final.mol2` + `final.lmp` from `opls-pipeline`.
- Either a **cached** Gaussian `.com` + `.log` pair on the same molecule,
  OR no cache (skill submits a fresh Gaussian SP).

**Outputs**: `final.mol2` and `final.lmp` with column-4 charges replaced
by CM5; a snapshot of the LigParGen state is kept as
`final.cm1a-lbcc.{mol2,lmp}`.

**Dependencies**: Python 3 stdlib (login); Gaussian g16 (SLURM Puma
`high_priority`).

---

## What it does

Patches charges (and **only** charges — no other coefficients touched) in:

- `final.mol2` (USER_CHARGES column 9, `:12.6f`)
- `final.lmp` (Atoms section column 4, `:.6f`)

Replacing the CM1A-LBCC values that LigParGen emits with **CM5 charges
from a Gaussian SP at the M06-2X / 6-31G\*\* level**.

---

## Two paths

### A. Cached-shortcut path (preferred when match exists)

Reuse an existing Gaussian `.log` from a previous DFT run on the same
molecule.

**Required**:

- a `.com` file with `geom=connectivity` block (for atom-graph
  reconstruction).
- the corresponding `.log` file with the `Hirshfeld charges, spin
densities, dipoles, and CM5 charges` block.

Atom-graph isomorphism (**Weisfeiler–Lehman canonical labeling** on
connectivity + bond orders) maps cached atom IDs to our `final.mol2` atom
IDs. Required because cached structures may have permuted / inverted
ordering relative to the pipeline output.

### B. Fresh-DFT path

Generate `.com` from `final.mol2`, submit to SLURM (Puma `high_priority`),
wait, then run the cached-shortcut path on the produced `.log`.

```bash
# Cached-shortcut path
dft-charges/scripts/run.sh \
    --workdir /xdisk/.../New_FH/polymers/y6 \
    --cached-com /xdisk/.../charges_calculate/y6_m062x_singlet_step1_opt.com \
    --cached-log /xdisk/.../charges_calculate/y6_m062x_singlet_step1_opt.log

# Fresh-DFT path (when no cache exists)
dft-charges/scripts/run.sh \
    --workdir /xdisk/.../New_FH/polymers/<NEW> \
    --fresh
```

---

## Scripts

| File                      | Purpose                                                                    | Where to run   |
| ------------------------- | -------------------------------------------------------------------------- | -------------- |
| `00_make_gaussian_com.py` | mol2 → `.com` (M06-2X/6-31G\*\*, SP, `pop=Hirshfeld`, `geom=connectivity`) | login (stdlib) |
| `01_run_dft.slurm`        | Gaussian G16 SLURM template                                                | SLURM only     |
| `02_extract_cm5.py`       | log → charges file (`atom_id elem q`)                                      | login (stdlib) |
| `03_map_atoms.py`         | WL atom-graph isomorphism cached ↔ ours                                    | login (stdlib) |
| `04_apply_to_mol2.py`     | Patch `final.mol2` USER_CHARGES (atomic stage)                             | login (stdlib) |
| `05_apply_to_lmp.py`      | Patch `final.lmp` Atoms charge col (atomic stage)                          | login (stdlib) |
| `06_verify_neutrality.py` | Sum-q check + mol2↔lmp consistency                                         | login (stdlib) |
| `run.sh`                  | Driver: orchestrate above                                                  | login          |

---

## Atomic-stage convention

The patcher writes `final.dft.mol2` and `final.dft.lmp` **first**. The
driver promotes `mv final.dft.* final.*` only after
`06_verify_neutrality.py` passes.

A pre-run snapshot is preserved as `final.cm1a-lbcc.mol2` /
`final.cm1a-lbcc.lmp` for trivial rollback. If anything fails partway,
the live `final.*` stays at the LigParGen state.

---

## Constraints

- **Login-node Rule #0**: all scripts pure stdlib. No numpy / rdkit /
  networkx / openbabel.
- **DFT itself** runs on Puma via SLURM (`high_priority` partition,
  `jlbredas` account).
- Driver runs `va && job-limits jlbredas` before `sbatch`.
- Charges are **CM5** (Q-CM5 column from `pop=Hirshfeld` in G16). Total
  charge enforced to ≈ 0 by **even residual distribution** (preserves
  symmetry; never dumped on the last atom).

---

## Failure modes the design protects against

- **Tautomer mismatch** between cached and our structure: WL uses element
  - bond-order labels + post-mapping H-count-per-heavy-atom check.
    Aborts on mismatch.
- **Symmetry-breaking from neutralization**: residual distributed evenly,
  not dumped on last atom.
- **Half-patched files on partial failure**: atomic staging (write
  `.dft.*`, verify, then atomic `mv`).
- **Charge precision drift**: matches existing column formats (`:.6f` lmp,
  `:12.6f` mol2).

---

## Pipeline

```mermaid
flowchart TD
    A1[final.mol2 from opls-pipeline] --> M[map atoms WL isomorphism]
    A2[cached or fresh DFT .com + .log] --> EX[extract CM5 from log]
    EX --> M
    M -. fail .-> ABORT[abort with tautomer mismatch]
    M --> N[neutralize: evenly distribute residual]
    N --> P1[patch final.dft.mol2 column 9]
    N --> P2[patch final.dft.lmp column 4]
    P1 --> V[verify neutrality and mol2 vs lmp consistency]
    P2 --> V
    V -. fail .-> KEEP[keep final.* at LigParGen state]
    V --> PR[atomic mv final.dft.* final.*]
```

---

## Related skills

- [`opls-pipeline`](opls-pipeline.md) — produces the `final.mol2` +
  `final.lmp` this skill patches. Its
  [Charge upgrade path](opls-pipeline.md#charge-upgrade-path) section
  points here.
- [`structure-analyze`](structure-analyze.md) — for verifying the
  cached molecule is actually the same structure before WL mapping.
