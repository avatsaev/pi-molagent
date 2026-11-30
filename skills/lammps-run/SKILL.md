---
name: lammps-run
description: Run LAMMPS on a structure — minimise a geometry, or equilibrate it at fixed volume (NVT) or fixed pressure (NPT). Takes a .mol2 (cleaned up with a generic field, geometry only) or a .data/.lmp carrying its own force field. Use when the user says "relax this", "minimise", "clean up the geometry", "atoms are overlapping", "run NVT", "run NPT", "equilibrate", "run MD", or when a built polymer has atoms too close together to parameterize.
---

# lammps-run

Three commands. The scripts write the deck, submit the job and check the result.
**You choose nothing and write no input file.**

```
S="$MOLAGENT_PKG_ROOT/skills/lammps-run/scripts/lammps.sh"

bash "$S" plan   <structure> <outdir> --mode relax|nvt|npt --cpus N
bash "$S" run    <outdir>
bash "$S" status <outdir>
```

## Scope

Run the scripts. Do not reason about what they would produce, lay out routes and
trade-offs, or offer a menu of options they already decide. When a decision is
genuinely the user's the script stops and prints the question — put that to them
with `ask_user_question` and add nothing. Run only the mode the user named, and stop. Do not chain a second mode
afterwards, do not equilibrate on your own initiative, do not suggest what to run
next.

Report what the script printed — its paths and its verdict — and stop. Do not
open the files it wrote to explain what is in them, and do not carry a fact from
one skill's output into a comment about another.

## When to use

- A built polymer has atoms on top of each other and cannot be parameterized → `--mode relax`.
- A structure needs equilibrating before production → `--mode nvt` or `--mode npt`.
- Do NOT use to produce a force field → `forcefield-opls`.
- Do NOT use to build a polymer geometry → `polymer-builder`.
- Do NOT use to pack a box → `solvent-pack`.

## Modes

| mode | what it does | needs |
|---|---|---|
| `relax` | minimise the geometry | a `.mol2` or a `.data`/`.lmp` |
| `nvt` | equilibrate at fixed volume and temperature | a `.data`/`.lmp` with its force field |
| `npt` | equilibrate at fixed pressure | a `.data`/`.lmp` with its force field |

## Input, and the generic field

A `.data`/`.lmp` carries its own force field and is used as given. Styles come
from `lammps_defaults` in molagent.json.

Before anything is written, `plan` runs the charge check on it
(`lib/check_charges.py`): every molecule and the whole system add up to a whole
number, the system to 0, H is positive, O and F are negative. Wrong signs or a
molecule that does not add up stop the plan (exit 3); nothing is simulated on such
a file. A whole-number net charge, negative H charges, or a file with no charges
at all, is a NEED question: re-run with `--net-charge Q`, `--min-h-charge X` (the
lowest H charge the user confirmed) or `--uncharged` only after the user said yes. The generic `.mol2` cleanup below carries no charges and is not checked.

A `.mol2` carries no force field. For `relax` that is fine: a generic one is
built from the topology — harmonic bonds at the summed covalent radii, harmonic
angles from hybridisation, element-based Lennard-Jones, no charges, no dihedrals.
It exists only to separate atoms.

**Those numbers are never a deliverable.** The relaxed structure still has to be
parameterized properly before anything is simulated. For that reason `nvt` and
`npt` refuse a `.mol2`: a trajectory computed from invented parameters would look
like a real result.

Overlapping atoms cannot be minimised directly — r⁻¹² at 0.45 Å throws the
structure apart on the first step — so a `relax` from a `.mol2` ramps a soft
potential first, then switches to the real one. That is handled; you do not
configure it.

## Styles for one system

Styles come from `lammps_defaults` in molagent.json, which describes a site's
usual organic system. Some systems need their own: TIP4P water needs a tip4p pair
style, `pppm/tip4p`, and `fix shake`, and its pair style names the atom, bond and
angle types of the water — properties of one data file, not of a site. Putting
that in the global config would make every other run wrong.

`settings.lammps` sitting beside the data file is used automatically. Do not ask
the user about anything in it: a constraint like `fix shake` is part of the model,
not a preference — TIP4P without it is a different model. To point elsewhere:

    --settings <file>

Any `pair_style`, `bond_style`, `angle_style`, `dihedral_style`,
`improper_style`, `pair_modify`, `kspace_style`, `special_bonds` or `timestep`
line in that file replaces the configured one, and every `fix` line is kept and
emitted after `read_data`. A style set to `none` is omitted. Nothing else in the
file is read.

Water ships with one: `forcefield-opls/water/settings.lammps`.

A cutoff longer than half the shortest box side is refused before submission,
with the numbers — LAMMPS would otherwise count the same pair twice.

## CPUs

`--cpus N` is required. It is not defaulted, because the right number depends on
system size and on what the queue will give: below a few hundred atoms per rank
the communication costs more than the work, and the job requests exactly this
many, so asking for more than the allocation fails outright. `plan` stops and
suggests a number based on the atom count.

## Procedure

1. `bash "$S" plan <structure> <outdir> --mode <mode> --cpus N`
   - exit 0 → go to 2
   - exit 10 → `NEED:` lines. **Put them to the user with `ask_user_question`**, then re-run.
   - exit 3 → the input's charges failed the charge check. Report the `FAIL` lines verbatim
     and stop; never edit charges.
   - exit 2 → bad input; exit 4 → molagent.json incomplete, the message names the key.
2. Print PLAN.txt verbatim, then go to 3. It is there to be read, not approved.
3. `bash "$S" run <outdir>` — prints one job id, then stop. Do not poll.
4. `bash "$S" status <outdir>` — the `NEXT=` line says what to do.

## Verification

Every run is checked: the result exists, the atom count is unchanged, LAMMPS
reported no errors, the energy and coordinates are finite, and every atom is
inside the box. A `relax` from a `.mol2` also re-checks the contacts that
prompted it — "2 fused before, 0 after" — so a minimisation that did not achieve
anything is not reported as a success.

Any failure renames the result to `*.QUARANTINE` and sets `STATE=FAILED`.

## Outputs

```
<outdir>/
  in.lammps       the deck
  <name>.data     the structure it reads
  job.sh          the job script
  results/        initial_<name>.data — the structure it started from
                  the output .data, log.lammps, the trajectory, REPORT.md
  .job/           bookkeeping; nothing you need to open
```

Three files and `results/`. Put the run directory **inside** the folder the
structure came from — `water/npt/`, not a sibling of `water/`.

## Limits

- **Orthorhombic boxes.** No triclinic handling.
- **One structure per run.** No replicas, no multi-system decks.
- **Equilibration, not production.** Long production runs belong in your own
  project scripts; this exists to get a structure into a usable state.
- The output directory must be on shared storage when a scheduler is used —
  `plan` and `run` refuse a node-local path rather than let the job die silently.
