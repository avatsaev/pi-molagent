# Fixes: wrap-unwrap

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261127-294d | 2026-11-27 | 20261125-ssaiev-8337, 20261127-ssaiev-7e21, 20261127-ssaiev-4bbd, 20261127-ssaiev-0214, 20261127-ssaiev-ecda, 20261127-ssaiev-ebab, 20261127-ssaiev-7fc2, 20261127-ssaiev-e1ea, 20261127-ssaiev-4ed9, 20261127-ssaiev-170f, 20261127-ssaiev-4848, 20261127-ssaiev-3e13, 20261127-ssaiev-b5e8, 20261127-ssaiev-b333, 20261127-ssaiev-5176, 20261127-ssaiev-a288 | ModuleNotFoundError: No module named 'pbc_core' | wrap.py and unwrap.py run in isolated mode; LAMMPS and mol2 charges are written exactly and the PairIJ and class2 Coeffs kept; the bond search finds atoms just below the box and reads upper-case elements; 4-character pdb names stay in columns 13-16; SKILL.md to the standard; permanent checks |
| F-20261203-fda3 | 2026-12-03 | 20261127-ssaiev-5f41, 20261127-ssaiev-6460 |  | unwrap.py gives each atom of a pdb that is in no CONECT bond the bonds the distance search finds to an atom of its own residue or to another atom in no CONECT bond, so its molecule is made whole; SKILL.md drops the CONECT count of step 4 and its Limits row |
