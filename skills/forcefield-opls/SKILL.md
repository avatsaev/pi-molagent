---
name: forcefield-opls
description: OPLS-AA force field for one organic molecule or one polymer chain, delivered as a LAMMPS data file (final.lmp) with CM1A-LBCC charges. Any size, any format OpenBabel reads; builds the N-mer itself from user-given HEAD/TAIL and chain length. Water is `opls.sh water <outdir>`. Use when the user says OPLS, OPLS-AA, LigParGen, parameterize this molecule or polymer, force field for my molecule, or asks for a LAMMPS data file of a molecule.
---

# forcefield-opls

```bash
S="$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh"
```

| command | effect |
|---|---|
| `bash "$S" water <outdir> [--model tip4p\|tip4p-2005]` | copies `<model>.data` + `settings.lammps` into `<outdir>` (default tip4p); finished |
| `bash "$S" prep <input> <outdir>` | short job: converts a non-mol2 input to mol2 and identifies it |
| `bash "$S" plan <input> <outdir> [flags]` | decides the route and every value; submits nothing |
| `bash "$S" run <outdir>` | submits the planned job |
| `bash "$S" status <outdir>` | prints `STATE=`, the result path and `NEXT=` |
| `bash "$S" neutralize <outdir>` | spreads a charge leftover evenly and finishes the run |

`<outdir>` is a new folder inside the input's folder: `pentamer/pentamer.mol2` → `pentamer/pentamer_opls/`.

## Procedure

1. Input not `.mol2`: run `prep`; after its job, `status` must print `STATE=PREPARED`. Pass the original input path to `plan`.
2. Run `plan` and act on its exit code:

   | exit | action |
   |---|---|
   | 0 | print the plan block verbatim, go to 3 |
   | 10 | ask the `NEED:` lines with `ask_user_question`, options as listed; re-run `plan` with the answer as flags |
   | 2 | fix the path, or ask the user for a valid Tripos mol2 |
   | 3 | report the message and the log it names |
   | 4 | report the missing molagent.json key; the user sets it, then `/molagent:doctor` |
   | 5 | report the missing sibling skill |
3. Run `run`. It prints `STATE=SUBMITTED` and a job id; wait for the job.
4. Run `status` and act on `STATE`:

   | STATE | action |
   |---|---|
   | `DONE` | relay `details/REPORT.md`: route, net formal charge (the user confirms it is the intended protonation state), verification table, path of `final.lmp` |
   | `NEEDS_DECISION` | ask the printed NEED (spread a charge leftover ≤ 0.5 e) verbatim; on yes run `neutralize` |
   | `FAILED` | report the failed check and the log named in `REPORT.md`; the outputs are quarantined |
   | `VANISHED` | report the log named by `NEXT=` |
   | `SUBMITTED`, `RUNNING` | wait |

## Polymers

`--head H --tail T --n-monomers N`, all three, builds the N-mer from the monomer and parameterizes it in the same run. HEAD and TAIL come from the user. Ask:

> Give HEAD and TAIL as two 1-based atom ids of this monomer: the terminal H at each polymerization site, or the atom it is bonded to.

## Flags of `plan`

| flag | default | meaning |
|---|---|---|
| `--improper-style cvff\|harmonic` | asked by `plan` | `cvff`: as LigParGen gives them; `harmonic`: K = 86.6 (136.4 if any of the 4 atoms is O), χ0 = 0 |
| `--head --tail --n-monomers` | — | polymer mode |
| `--regio ht\|alt\|random` `--tacticity iso\|syn\|atac` `--junction-dihedral D` `--seed S` | ht, iso, 0, 42 | polymer geometry |
| `--name` `--resname` | input basename; its first 3 letters | file names; 3-character residue code |
| `--charge-model CM1A\|CM1A-LBCC` | `ligpargen.charge_model`, else CM1A-LBCC | |
| `--opt 0\|1\|2\|3` | 0 | BOSS optimization level; 0 = single point at the input geometry |
| `--confirm-perceived` | off | the user confirmed bond orders perceived from a pdb/xyz |
| `--fresh-bundle` | off | parameterize again instead of reusing a stored polymer force field |
| `--accept-contacts` | off | keep a built chain with overlapping atoms instead of relaxing it |
| `--force-fragment` `--max-fragment-atoms N` `--bridge-radius N` | off | force or tune the fragmented route |

## Routes

`plan` picks the route and prints the reason.

| route | used for | method |
|---|---|---|
| WHOLE | ≤ 200 atoms; for a polymer, its basis oligomer (≥ 3 units, ≥ 150 atoms) when that fits | one LigParGen run; a polymer basis is stored and the chain is built from it |
| STANDIN | a polymer whose basis exceeds 200 atoms; a molecule the fragmented design cannot cover | LigParGen runs of whole stand-ins (≤ 175 atoms, ≤ 106 heavy atoms, ≤ 490 AM1 valence orbitals): one unit or two units (a window of up to 5 ring-system blocks only where no unit piece fits), each side chain real or cut to CH3 after its first sp3 carbon. Every term is copied from a stand-in in which its atoms have identical surroundings out to ≥ 3 bonds. One stand-in serves all equivalent units and identical side chains. `plan` proves every term is matched before anything runs |
| FRAGMENTED | a single molecule > 200 atoms | ≤ 170-atom fragments plus one bridge per cut, parameterized separately, stitched |
| REUSE | a polymer stored in `<monomer>.oplsff/` with the same HEAD, TAIL, regio and styles | no LigParGen |

## Verification

Every run checks `final.lmp`: atom count, required sections, one improper per atom with three neighbours, no isotope-rounded masses, charges summing to the net formal charge within 0.001 e with H positive and O, F negative, no unmatched terms, atoms inside the box, improper centre first, no duplicate impropers. The WHOLE route also matches LigParGen's own LAMMPS file instance by instance.

## Outputs

```
<outdir>/final.lmp     force field, atom_style full; styles from lammps_defaults in molagent.json
<outdir>/details/      final.mol2 (chem-env atom names), final.FF.txt, input, logs, REPORT.md
```

Charges are CM1A-LBCC. DFT (CM5) charges come from `dft-charges-v2`.

## Limits

- One molecule per run.
- `plan` is pure Python and login-safe; RDKit, OpenBabel, BOSS and VMD run inside the `prep` and `run` jobs.
- `<outdir>` must be on shared storage.
