# dihedral-fit-pipeline — inputs, stages, defaults

Source of every value: the stage scripts in `scripts/` (named per row) and the DME run of
`test_folder/dihedral-fit-pipeline` (4 DFT scans, OCCO and COCC families, stages 00 to 05).

## DFT scan CSV

`<mol_dir>/dft_scans_raw/<scan>_pes.csv`, the header 00c writes:
`step,constraint_angle_deg,actual_phi_deg,E_Hartree,E_kcal_per_mol_rel_global`

| column | use |
|---|---|
| `step` | the scan-step index: the order the LAMMPS scans replay the angles in, and the map of drift zones onto the angle-sorted arrays |
| `actual_phi_deg` | the angle of every stage (the Gaussian constraint can differ in sign from the measured dihedral); fallbacks `constraint_angle_deg`, then `angle_deg` |
| `E_kcal_per_mol_rel_global` | the energy, every path of a family on one reference (stage 05 compares paths); fallback `E_kcal_per_mol` |

A CSV with other column names reads as zero rows and its scan is skipped. Any start angle and step work:
each LAMMPS scan replays exactly the `actual_phi_deg` values of its DFT scan.

## paths_meta.json

```json
{"<scan>_pes": {"scanned_atoms": [1, 2, 5, 6], "xyz_path": "/abs/scan_optimized.xyz",
                "family": "COCC", "conformer": "TXT (t,g+,t)"}}
```

| key | use |
|---|---|
| `scanned_atoms` | 1-based ids of the scanned quartet in `molecule.data` |
| `xyz_path` | multi-frame xyz, one frame per scan step, the atom order of `molecule.data`; frame 1 is the start structure of every LAMMPS scan of the path |
| `family` | the coefficient set the scan belongs to; at most 2 values |
| `conformer` | `"(D1,D2,D3)"`; D1 and D3 of the same class (`t`, `g`) mark a symmetric path, repaired by mirror in stage 01 |

The key is the CSV stem with or without `_pes`. A missing key leaves its stage without that input.

## Stages

| stage | script | what it decides |
|---|---|---|
| 00a | `00a_topology_report.py` | proposed scans: structure-analyze's (`describe_molecule.py --json`) heavy-atom backbone dihedrals of a ring-free molecule; none for a molecule with rings |
| 00b | `00b_gaussian_setup.py` | each quartet a-b-c-d: the b side of bond b-c (structure-analyze's bond graph) turned about b->c until the dihedral is 0.00 deg; `start.com` = the template's lines and these coordinates; gaussian-scan writes `D a b c d S 36 10.0` (37 points) with NoSymm and the user's `%mem` / `%nprocshared`; the job asks for `--ntasks` = `%nprocshared` and `--mem` = `%mem` + 15 %; a bond in a ring cannot be turned |
| 00c | `00c_gaussian_submit.py` | per scan, through gaussian-scan-analysis: the geometry (as given: Input orientation) and SCF energy before each `Optimization completed`; `constraint_angle_deg` = step x 10 mod 360, `actual_phi_deg` measured on the geometry |
| 00 | `00_topology.py` | the run root: data file, topology, DFT scans, key and hold quartets, paths_meta, in `MANIFEST.json` |
| 01 | `01_dft_outlier_audit.py` | outliers by local curvature: candidates `i-1, i, i+1`; repair from the original energies, mirror `E(360-phi)` on a symmetric path, neighbour mean otherwise; drift of the non-scanned key dihedrals (above 30 deg from step 0) flags a rearranged DFT geometry |
| 02 | `02_lammps_initial_scan.py` | the `LAMMPS_zero` baseline: every dihedral type through each key central bond zeroed, coordinates from frame 1 of each path, the non-scanned backbone and `--hold-dihedrals` quartets restrained at their frame-1 angle; one job per (path, T_init, K_max); best = lowest cyclic RMS d2E, tie lowest max abs d2E |
| 03 | `03_fit.py` | residual DFT(repaired) - LAMMPS_zero(best T, K); `E = sum A_n cos^n(phi)` is mirror-symmetric about 180 deg, so half A (fitted on [0,180]) and half B ([180,360]) are both kept; N from 4 up to the first N whose gain is below 0.02 kcal/mol, at most 15 |
| 04 phase 1 | `04_verification.py --phase 1` | terminal family = the key dihedral whose end atoms have the lowest heavy-atom degree; each terminal candidate in the zeroed baseline over every terminal path; rank by `max_rmse` (worst path); winners within 0.10 kcal/mol of the best |
| 04 phase 2 | `--phase 2` | rank-1 terminal held; each internal candidate over every internal path; same tolerance |
| 04 phase 3 | `--phase 3` | rank-1 terminal plus each phase-2 winner over the terminal paths; `max_diff_vs_phase1` above 0.5 kcal/mol = coupled |
| 05 | `05_ordering_test.py` | every terminal winner x internal winner over all paths of both families (phase 2 and 3 scans reused when the terminal index is rank 1); each family's paths ranked by minimum PE, against the DFT ranking |

`winners.json` and `04_verification/REPORT.md` are written only when one interactive run of 04 passes every
gate; `phase1/ranking.json` and `phase2/ranking.json` are the winner records stage 05 reads.

## LAMMPS scan protocol (`scripts/lib/lammps_runner.py`)

| item | value |
|---|---|
| system | one molecule in vacuum: `boundary s s s`, `lj/cut/coul/cut 12.5 30.0` (`LJ_CUTOFF_A`, `COUL_CUTOFF_A`), `pair_modify mix geometric`, `special_bonds lj/coul 0.0 0.0 0.5`, `dihedral_style nharmonic`, `improper_style` the style the base force field names after `Improper Coeffs` (`Improper Coeffs  # cvff`), else by its improper coefficient lines (3 values cvff, 2 harmonic), else `cvff`; the molecule's largest atom distance below 30 A (`COUL_CUTOFF_A`) |
| box | a scan's data file whose atoms lie outside its box gets each edge at the atoms' extent plus 10 A (non-periodic LAMMPS reads only the atoms inside the box); `check.mjs` 5 |
| per angle | velocities at T_init, Langevin T_init->0 with the scan restraint ramped 0->K_max (30000 steps), Langevin 0->0 at K_max (20000 steps), minimize 1e-9, restraint removed, `run 0`, `final_result <angle> <PE>` |
| other restraints | ramped with the scan restraint; `--restraint-mode always-on` (default) holds them through the T=0 hold and the minimize, `fit-only` removes them at T=0 |
| restraint target | `fix restrain dihedral` has its minimum at `d + 180`, so the input writes `d = ((target_deg + 180 + 180) mod 360) - 180` |
| verification (04, 05) | T_init 20 K, K_max 500 |
| job | 1 node, 1 task, 4 GB, 02:00:00; module from `binaries.lammps_module`, binary `lmp_mpi`, `lmp`, then `binaries.lammps_fallback` |
| analysis job (`on_node.sh`) | 1 task, 4 GB, 00:30:00, `binaries.python` through `lib/resolve_binary.sh python` |
| waiting (`--mode auto`) | squeue every 30 s (stages 02, 04, 05), 60 s (stage 00c) |
| partition | `runner.slurm.default_partition` with account and qos; `LAMMPS_PIPELINE_PARTITION=<name>` takes that partition with the account and no qos |

These are compiled into the scripts; `lammps_defaults.*` and `skills.dihedral_fit_pipeline.outlier_*` (`skills.dihedral_fit_pipeline.outlier_mad_factor`,
`.outlier_min_kcal`) of molagent.json are not read. The coefficients go into production runs with PPPM: charges, LJ, mixing rule and `special_bonds` must
match production; the Coulomb method may differ.

## Stage-01 thresholds (`01_dft_outlier_audit.py` CONFIG)

| item | value |
|---|---|
| curvature outlier | above `max(5.0 * MAD, 1.0)` kcal/mol |
| extrapolation residual flag | above 3.0 kcal/mol |
| drift zone | a non-scanned key dihedral above 30 deg from step 0 |
| closure 0/360 | aligned when the path is symmetric and the gap is below 0.3 kcal/mol; never above 1.0 |

## Example: DME

Key dihedrals `1-2-5-6` (COCC, terminal: C1 has one heavy neighbour) and `2-5-6-9` (OCCO, internal); 9
dihedrals pass through the CH2-CH2 bond and are zeroed for the baseline; scans torsion3, torsion3_2, torsion3_3
(OCCO) and torsion4 (COCC), 37 points each.

## When the fit cannot be good

A 1-D `nharmonic` term cannot carry coupling between two torsions (an OCCO x COCC gauche effect). When
stage 04 `max_rmse` stays above about 4 kcal/mol for every candidate, a 2-D cross term or CMAP is needed.
