# dft-charges-v2: the charges, the oligomer, the atom matching, Gaussian runs

## The charges

`dft_charges.py` takes the last `Hirshfeld charges, spin densities, dipoles, and CM5 charges` block of the log (gaussian-parse-output's `cm5_rows`: rows of index, symbol, Q-H, S-H, Dx, Dy, Dz, Q-CM5). Their total is spread evenly over the atoms; each charge is rounded to 6 decimals and the rounding remainder goes, one unit of 1e-6 at a time, to atoms at an even stride, so the written charges add up to exactly 0.

## The polymer sets

| item | value |
|---|---|
| oligomer length | the largest odd n ≥ 3 with n × N − 2(n − 1) ≤ 250 atoms (N the monomer's atoms), preferring a total of 150–200; `--n-units` forces n |
| units, `--regio ht` | unit 1 keeps the HEAD-H (N − 1 atoms), units 2..n−1 lose both cap H (N − 2), unit n keeps the TAIL-H (N − 1); inside a unit the atoms keep the monomer's order |
| sets | interior = unit (n+1)/2; head-terminal = unit 1; tail-terminal = unit n; each by monomer atom id |
| normalization | interior: every atom shifted by the same amount to a sum of 0, the 6-decimal remainder on its largest charge; head and tail: shifted together to a joint sum of 0, so their difference stays; a chain head + k × interior + tail adds up to 0 for any k |

The sidecar `<monomer>.charges.json`: `monomer_mol2`, `monomer_atoms`, `head`, `tail`, `regio`, `tacticity`, `oligomer_n`, `oligomer_atoms`, `middle_unit`, `level`, `source_log`, `charge_model`, `normalization`, and the maps `interior` (without both cap H), `head_terminal` (without the TAIL-H) and `tail_terminal` (without the HEAD-H), keyed by monomer atom id. The sidecar and its monomer mol2 travel together. Test: `test_folder/dft-charges-v2` case `P_pm6` gives the user's PM6 sidecar and monomer mol2 again from their 3-mer log.

## The oligomer before Gaussian

polymer-builder places rigid units, so a built chain can hold contacts near 1.3 Å (its log lists them as FUSED and CLASH pairs), and Gaussian's SCF then ends with `SCF has not converged. Gradients and post-SCF results would be GARBAGE!!` and `Error termination via Lnk1e in l701.exe`. lammps-run's `--mode relax` cleans the geometry with a generic field and writes `results/relaxed.mol2`, the oligomer with its residues, types and bonds and the relaxed positions. On a polystyrene 11-mer the relax moved the shortest non-bonded contact from 1.363 Å to 2.174 Å and cut the contacts under 2.2 Å from 50 to 1; the Opt then finished in 51 steps (the user's run, 2026-11).

## Matching atoms

| case | match |
|---|---|
| the log of the mol2 sent to Gaussian | position by position; each element must agree |
| `--com`: a log run from another numbering | the `.com` (geom=connectivity) onto the mol2 by the bond graph |
| `--target` | the mol2 onto each target by the bond graph |

The graph match: Weisfeiler-Lehman classes; when that map breaks a bond, or when atoms only the geometry tells apart share a class (the H of a methyl group, an axial and an equatorial H) and both files have coordinates, a search by individualization and refinement that orders candidates by how well their distances fit; for a molecule without an atom alone in its class, one search per start atom, the best geometric fit kept. Elements and the H count of every heavy atom are checked after. Tests (`test_folder/dft-charges-v2`): 2 recharges equal to the user's own files (1,3-dioxane, di-PDI); 14 renumbered copies of 7 force fields carry the charges of the unrenumbered file on every atom; 4 renumbered solvents through their `.com`.

## Gaussian runs

| case | what to do |
|---|---|
| the CM5 block before `Optimization completed` | `check` measures the shift between the geometry of the block and the final one; 0.0000 Å: valid (the user's 470-atom PM6 3-mer: CM5 at line 6313, convergence at 10614, shift 0.0000 Å) |
| a stalled optimisation: `Maximum Force` YES, `Maximum Displacement` NO for hundreds of steps, the last SCF energies equal to 1e-9 Hartree | the geometry is a minimum the tight criterion cannot reach (floppy side chains). Show the user `grep -E "Maximum Force|Maximum Displacement" <log> \| tail -12` and the last `SCF Done` lines; the user decides. On a restart: the last geometry with `python3 $MOLAGENT_PKG_ROOT/skills/gaussian-parse-output/scripts/parse_output.py <log> --write-geometry --geometry-format xyz --geometry-output <last.xyz> --no-summary-file --quiet`, its element order checked against the oligomer, the stalled log kept under another name, then `com` with that geometry and `--route "<method>/<basis> Opt=Loose pop=Hirshfeld"`. The user's PM6 3-mer: 510 steps in 6 d 22 h, `Maximum Force` 13 times below its threshold, the energy flat to 1e-10 Hartree, `Maximum Displacement` between 0.004 and 0.010 against 0.0018; then the loose restart converged in 1 step and 21 minutes, geometry change 0.0000 Å |
| `--route` | written as given: no route, basis or functional check |
| resources | the job takes `%nprocshared` as `--ntasks` and `%mem` as `--mem` of the `.com` |

## The force field of a polymer

forcefield-opls compares molecular identity through InChI, which refuses molecules above about 1024 atoms; a long chain then fails with an InChI mismatch that is no bond-order problem, and its `identity.txt` starts with `ERROR: Too many atoms` (a 1094-atom PM6 7-mer, formula `C476H534F14O14S56` in both toolkits). Build the chain's force field from the monomer with `--head`, `--tail` and `--n-monomers`, then charge it with `sidecar`.
