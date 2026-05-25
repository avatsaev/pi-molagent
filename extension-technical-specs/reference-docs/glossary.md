# Glossary

Short definitions of the terms used throughout this documentation. Many
of the skills here are deliberately terse because they assume the reader
recognises this vocabulary.

---

## Force fields & charges

- **OPLS-AA** — Optimized Potentials for Liquid Simulations, All-Atom. A
  classical force field family from the Jorgensen group (Yale). Standard
  conventions baked into every skill: `pair_style lj/cut/coul/long 12.0`,
  `pair_modify mix geometric tail yes`, `kspace_style pppm 1.0e-4`,
  `dihedral_style nharmonic`, `special_bonds lj/coul 0.0 0.0 0.5`.
- **LigParGen** — Web service + standalone tool from the Jorgensen group
  that generates OPLS-AA parameters for a small organic molecule. v2.1
  is the version used here, bundled with BOSS 5.1 inside an apptainer
  container.
- **BOSS** — Biochemical and Organic Simulation System (Yale). Underlies
  LigParGen. Known to silently die above ~200 heavy atoms; see
  [`ligpargen-from-mol`](skills/ligpargen-from-mol.md).
- **CM1A-LBCC** — Class-IV partial-charge model used by LigParGen by
  default. "Cheap and cheerful" — fine for hydrocarbons, weak for
  conjugated systems.
- **CM5** — Class-V partial-charge model derived from a DFT Hirshfeld
  population analysis. Gold-standard for OPLS-AA in conjugated polymers.
  Computed via Gaussian g16 with `pop=Hirshfeld` at M06-2X / 6-31G** in
  this workflow.
- **`nharmonic`** — LAMMPS dihedral style: `E(φ) = Σ A_n cos^n(φ)`. The
  generalization of the OPLS dihedral form. Mirror-symmetric around
  180° — this is the central insight behind the
  [`dihedral-fit-pipeline`](skills/dihedral-fit-pipeline.md)'s half-range
  fitting.

---

## Molecular file formats

- **`.mol2`** — SYBYL Tripos format. Carries explicit bond orders
  (`1`/`2`/`ar`) and SYBYL atom types (`C.ar`, `S.3`, `N.am`).
  Authoritative source of connectivity; preferred input to
  [`opls-pipeline`](skills/opls-pipeline.md) and
  [`structure-analyze`](skills/structure-analyze.md).
- **`.data` / `.lmp`** — LAMMPS data file (`atom_style full` here:
  `id mol type q x y z [ix iy iz]`). Contains Masses, Pair/Bond/Angle/
  Dihedral/Improper Coeffs, Atoms, Bonds, Angles, Dihedrals, Impropers.
- **`.xyz`** — Plain Cartesian coordinates. May embed a periodic box via
  `Lattice="..."` in the comment line (extended XYZ).
- **`.pdb`** — Protein Data Bank format. Periodic box via `CRYST1` line.
  HYBRID36 (serials ≥ 100 000) is not supported in this toolchain.
- **`.gjf` / `.com`** — Gaussian input file. Carries `%chk=...`,
  `%nprocshared`, `%mem`, route line (method + basis), title, charge +
  multiplicity, coordinates, ModRedundant / NBO blocks.
- **`.log`** — Gaussian output. Contains `SCF Done:`, `Optimization
  completed`, `Standard orientation:` blocks, and (with `pop=Hirshfeld`)
  the `Hirshfeld charges, spin densities, dipoles, and CM5 charges`
  block.

---

## Topology / structural terms

- **Aromatic ring** — In `structure-analyze`'s graph-only check, a ring
  where every atom is a correctly-valent sp2 species (C with 3 bonds, S
  with 2 bonds for thiophene, N with 2 or 3 bonds for pyridine/pyrrole,
  O with 2 bonds + sp2 adjacency for furan).
- **Ring system** — Connected component over rings-sharing-atoms. Fused
  cores cannot be cut through during fragmentation.
- **Backbone bond** — Single bond between two different ring systems,
  not inside any ring. The connector in conjugated polymers (e.g.
  inter-thiophene bond in P3HT).
- **Junction atom** — sp3 C bonded to at least one ring atom and at
  least one non-ring atom — the branching point where a side chain
  attaches to a ring system.
- **Sidechain arm** — Heavy-atom chain growing from a junction, traced
  by DFS through non-ring bonds.
- **HEAD / TAIL** — The two aromatic C atoms (each with exactly 1 H and
  2 aromatic ring-neighbours) at maximum graph distance. The
  polymerization sites for the next monomer.
- **Trimer** — Three monomers linked at HEAD/TAIL. Used internally by
  [`opls-pipeline`](skills/opls-pipeline.md) to give each fragment a
  bonded environment representative of the bulk polymer.

---

## Polymer building

- **Regiochemistry** — How adjacent (asymmetric) monomers point relative
  to each other:
  - **HT** (head-to-tail): all monomers point the same way → regioregular.
  - **TT/HH** alternating: `→ ← → ← →` → the only regular non-HT option.
  - **Random** (HT + TT + HH mix): regiorandom.
- **Tacticity** — At each junction, the rotation around the bond axis:
  - **iso**: no rotation (θ = 0).
  - **syn**: alternating θ = 0 / π.
  - **atac**: random θ ∈ [0, 2π).
  Strictly meaningful only for sp3 stereocentres; for sp2-sp2 junctions
  (conjugated polymers) the three are conformers, not stereoisomers —
  `polymer-builder` flags this in its monomer audit.

---

## Molecular dynamics

- **PBC** — Periodic Boundary Conditions. Atoms can hop across the box;
  image flags (`ix iy iz`) track which periodic image each atom
  currently lives in.
- **Wrap** — Move all atoms back into the primary cell `[box_lo,
  box_hi)`. Image flags accumulate.
- **Unwrap** — Move atoms so each molecule is contiguous (no bond
  crosses a periodic boundary). Image flags zeroed.
- **NVT** — Constant N, V, T ensemble. Thermostat only.
- **NPT** — Constant N, P, T ensemble. Thermostat + barostat.
- **PPPM** — Particle-Particle Particle-Mesh Ewald solver for long-range
  electrostatics. Default `kspace_style pppm 1.0e-4` in OPLS-AA.
- **Ewald** — Slower-but-stable kspace solver. Used in this toolchain
  ONLY for initial compression below 0.7 g/cm³ where PPPM crashes.
- **Triclinic box** — Non-orthorhombic simulation cell. Hard-rejected by
  every skill in this toolchain. Convert with `lattice change-box` in
  LAMMPS or use `wrap-unwrap`'s `validate_box.py` to detect.
- **Rg** — Radius of gyration. `compute gyration/chunk` (note: NOT
  `gyration/molecule`, common typo).
- **MSD** — Mean Squared Displacement. `compute msd_all all msd com yes`.
- **χ (chi)** — Flory-Huggins interaction parameter. Quantifies polymer-
  solvent miscibility. Calculated from per-mol interaction energies in
  the mixed system vs. pure components.
- **Colvars** — Collective Variables module. Used here for `harmonicWalls`
  anti-aggregation constraints in dilute polymer-solvent systems. Built
  into all `lammps/7Feb2024+` modules.
- **PLUMED** — Free-energy enhancement plugin. Requires the user-build
  `/home/u20/ssaiev/lammps/bin/lmp` (system module does not include
  PLUMED).

---

## HPC

- **Puma** — UArizona cluster. 94 CPUs/node (AMD EPYC 7642), 512 GB
  RAM/node, V100S GPUs. Rocky Linux 9.
- **Ocelote** — UArizona cluster. 28 CPUs/node (Intel Xeon E5-2695),
  192 GB RAM/node, P100 GPUs. CentOS 7.
- **`jlbredas`** — Primary buy-in allocation (Brédas group) on both
  clusters. Partition `high_priority` requires
  `--qos=user_qos_jlbredas`.
- **`windfall`** — Free, preemptible Puma partition; no allocation
  consumed.
- **`va` / `job-limits`** — Live resource queries used before every
  submission (see `knowledge/hpc.md`).
- **Login node** — Shared head node; under RULE #0 may only run pure-
  stdlib Python or shell binaries. Everything heavy goes to SLURM.

---

## DFT (Gaussian)

- **M06-2X** — Hybrid meta-GGA functional from the Truhlar group; good
  for non-covalent interactions and torsion profiles. Default in this
  toolchain for charge SPs.
- **6-31G\*\*** — Pople-style basis set with d/p polarization. Standard
  for CM5 charge derivation.
- **ωB97X-D** — Range-separated hybrid with dispersion; used for some
  torsion scans where M06-2X is less reliable.
- **`pop=Hirshfeld`** — Activates the Hirshfeld population analysis,
  which produces the `Q-CM5` column in the log file.
- **`geom=connectivity`** — Forces Gaussian to write the explicit bond
  list at the bottom of the `.com` file. Required by
  [`dft-charges`](skills/dft-charges.md) to do Weisfeiler–Lehman atom-graph
  isomorphism on cached structures.
- **ModRedundant** — Gaussian's relaxed scan syntax: `D 2 5 6 9 S 36
  10.000` performs a 36-step dihedral scan in 10° increments.

---

## Software / tools

- **VMD** — Visual Molecular Dynamics (UIUC). Used here for topology
  perception (TopoTools' `guessimpropers`, `topo retypebonds`) — NOT for
  visualisation in this toolchain.
- **TopoTools** — VMD plugin for topology manipulation. Used by
  [`opls-pipeline`](skills/opls-pipeline.md) to read mol2 and emit
  LAMMPS data with bonded topology.
- **apptainer / Singularity** — Container runtime. The
  `/home/u20/ssaiev/boss_runtime.sif` image bundles LigParGen + BOSS 5.1
  + Python 3.7 + RDKit 2020.09.1 + OpenBabel 3.1.1.
- **RDKit** — Cheminformatics library. Used for canonical SMILES, InChI,
  cross-validation.
- **OpenBabel / pybel** — Chemistry I/O library. Used alongside RDKit
  for InChI cross-validation. Known weakness: pybel re-perceives bonds
  from geometry → spurious bonds in strained heterocycles, which is
  why `opls-pipeline` requires mol2 input, never SMILES.

---

## Pipeline-specific terms

- **Compressor** (`06_index_merge.py`, `22_compress_nharmonic.py`) —
  Collapses LigParGen's per-atom-unique types down to "chem-env" classes
  (atoms with the same local bonding environment share a type/coeff).
  Critical for reducing 187 atom types → ~30 in Y6.
- **Trusted zone** (`R = 2` for alkyl, `R = 3` for ring-adjacent) — The
  graph-distance radius around a cut bond within which a fragment's
  parameters are considered "exposed" to the cut and should be replaced
  by a deeper-trusted fragment's value in `12_stitch_v2.py`.
- **2R + 1 cap separation** — Preflight check that no two cuts are
  closer than `2R + 1` bonds apart; otherwise the trusted zones overlap
  and no fragment owns those parameters cleanly.
- **Atomic stage** — Pattern where a long-running skill writes a tagged
  output first (e.g. `final.dft.mol2`) and only `mv`s into the live name
  after verification passes. See [`dft-charges`](skills/dft-charges.md).
- **Variant B** (restraint mode in `dihedral-fit-pipeline`) — Phase-1
  restraints on OTHER backbone dihedrals are kept through `T = 0` hold +
  minimize. Prevents conformer drift in the unrestrained minimize step.
  Validated on DME in 2026-05.
- **Half-range winner** (in `dihedral-fit-pipeline`) — Fit `nharmonic`
  separately on `[0, 180°]` and `[180°, 360°]`, apply each to the full
  range, take the lower `RMSE_full`. Necessary because `nharmonic` is
  mirror-symmetric around 180° but DFT scans usually are not.
