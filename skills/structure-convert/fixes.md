# Fixes: structure-convert

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261126-a8e4 | 2026-11-26 | 20261126-ssaiev-1c35, 20261126-ssaiev-8cf8 |  | Built-in readers and writers for mol2, sdf, mol, pdb, mmCIF, CIF, xyz, extxyz, gro, LAMMPS data and dump and POSCAR, readers for Gaussian and ORCA files, each result read back and checked; --template, --frame, --bonds, --fill-cell; OpenBabel only for other formats, here when quick |
| F-20261128-7b8e | 2026-11-28 | 20261127-ssaiev-feaf, 20261127-ssaiev-fc35, 20261127-ssaiev-91c3, 20261127-ssaiev-22de, 20261127-ssaiev-b257, 20261127-ssaiev-449b, 20261127-ssaiev-0228, 20261127-ssaiev-1687, 20261127-ssaiev-481f, 20261127-ssaiev-8878, 20261127-ssaiev-5852, 20261128-ssaiev-0b9f |  | charges are written exactly and must read back equal; a united-atom CH2 or CH4 mass in a data or dump file asks the user; an empty mol2 name line is read; a mol2 from bonds without orders says so; a mol2 with ids other than 1..N says so; --bonds guess keeps the input's bonds; SKILL.md and formats.md corrected; permanent checks |
| F-20261201-63f0 | 2026-12-01 | 20261201-ssaiev-f4b9 |  | molio reads a Gaussian input's unmistakable connectivity table without geom=connectivity, with a note; molio.elements.COVALENT |
| F-20261202-cceb | 2026-12-02 | 20261202-ssaiev-e5d6 |  | fmt_qc.read_gaussian_input skips the line after the title only when it is a charge and multiplicity line |
| F-20261202-9b26 | 2026-12-02 | 20261202-ssaiev-67c5 |  | fmt_qc.read_gaussian_input reads a Gaussian atom with two options, H(Iso=2,Fragment=1): only commas outside parentheses separate its fields |
| F-20261202-7842 | 2026-12-02 | 20261202-ssaiev-a8fb |  | an input format without 3D positions (SMILES, InChI, NO_POSITIONS) gives VERDICT=UNCHECKED and no KEPT positions |
