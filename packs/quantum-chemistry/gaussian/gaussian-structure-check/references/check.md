# gaussian-structure-check — what it reads and how it judges

Source: `scripts/check_structure.py`; every rule below ran on the test set of `test_folder/gaussian-structure-check`
(103 of the user's Gaussian inputs, 20 MOL/SDF/PDB files, mol2 and xyz files, metal complexes, ions, SMILES).

## Reading

| input | read by | what it carries |
|---|---|---|
| `.com` `.gjf` `.gau` `.inp` | molio's Gaussian-input reader (the first job) | charge and multiplicity of the file; the connectivity table with `geom=connectivity`, or one line per atom numbered 1..N without it (a `Reader note` says so) |
| `.xyz` | molio (the first frame) | elements and positions |
| `.pdb` `.ent` | molio (the first model) | CONECT bonds, orders not reliable; no total charge |
| `.mol` `.sdf` | molio (the first record) | the file's bond orders and formal charges; their total is the file's charge |
| `.mol2` | molio | bond orders; file charge 0 (mol2 has no formal charges) |
| another extension | Gaussian input, xyz, pdb, mol2, mol/sdf in turn | — |
| `--smiles` | RDKit: hydrogens added, ETKDG v3 embedding (seed 12345; random coordinates when it fails), UFF 500 steps | formal charges and bond orders of the SMILES |

Real elements only (Z = 1–118); `D`, `T`, `13C`, `C-13` are read as their element. A dummy or ghost atom (`X`, `Bq`) and an unknown element stop
the check: `Unknown element '<label>'`. A plain table of `element x y z` lines without the xyz header is no format.

## Judging

| quantity | rule |
|---|---|
| connectivity | explicit bonds of the file when present (`--force-distance` ignores them), else a bond when `d <= tol x (r_i + r_j)` (`--tol` 1.20; `--metal-tol` 1.35 when a metal is in the pair); H-H pairs are never bonded |
| covalent radii | molio's table: Cordero et al. 2008 as RDKit 2025.09 lists them (V 1.52, Ra 2.20, Bk to Lr 1.90), Z 1..103 |
| close contact | `d < 0.40 x (r_i + r_j)`, fixed: REVIEW_REQUIRED |
| coordination ceiling | H 1, B 4, C 4, N 5, O 3, F 1, Si 4, P 6, S 6, Cl Br I 7; other elements 4 (period 1-2) or 6; metals 8 (period up to 5) or 12 |
| valences | H 1; B 3,4; C 4; N 3,4,5; O 1,2,3; F 1; Si 4; P 3,5,6; S 2,4,6; Cl Br I 1,3,5,7; other elements RDKit 2025.09's valence lists (`ELEMENT_VALENCES`); metals none |
| `unusual_valence` | the bond-order sum (reliable orders only) is no allowed valence within 0.25 |
| `possible_missing_hydrogen_or_bond_order`, `unusual_coordination` | without reliable bond orders: a carbon with fewer than 3 neighbours in a structure with explicit H and no short multiple-bond distance; more neighbours than the allowed valences |
| charge | the file's (Gaussian; MOL/SDF formal-charge total; mol2 0), else the sum of SMILES formal charges, else `--state`, else 0 as a candidate |
| multiplicity | the Gaussian file's, else `--state`, else 1 for an even electron count, 2 for an odd one |
| parity | singlet, triplet, quintet need an even electron count; doublet, quartet, sextet an odd one |
| status | PASS: no message; REVIEW_REQUIRED: an isolated atom, too many neighbours, metal overcoordination, a close contact, or a declared state of the wrong parity; else WARNING. A `Reader note` is shown and changes no status |

The summary shows at most 12 warnings, contacts and messages each; `--details` prints all.

## Remedies for REVIEW_REQUIRED (the tolerances are capped)

| issue | one permitted rerun |
|---|---|
| `isolated_atom` | `--tol 1.25`; still isolated: an intended separate species (counter-ion, solvent) or a coordinate error, the user says which |
| `too_many_neighbors` | `--tol 1.10`; still too many: the geometry is corrupted |
| `metal_overcoordination` | `--metal-tol 1.20`; still flagged: the user confirms the coordination number |

A `--tol` above 1.35 (never 1.50) invents bonds in packed donor-acceptor systems, pi-stacks and aggregates.
