# LAMMPS

Classical molecular dynamics with LAMMPS. The skills of this pack write the inputs, submit the runs and read their results. This file holds the LAMMPS knowledge for what no skill does: whether LAMMPS is set up, an input deck by hand, a crash, special runs.

Several skills in a row, also with skills of other packs (a polymer in a solvent box): `references/workflows.md`.

## Is LAMMPS set up

Tell whether LAMMPS is set up, from the list of skills at the end of this file:
- lammps-run not under `NOT ready`: LAMMPS was found.
- `lammps-run: missing lammps` under `NOT ready`: LAMMPS was found neither in molagent.json nor on PATH. Tell the user, name the config keys and the routes of `$MOLAGENT_PKG_ROOT/tools/lammps.md` (sections Find, Install and Config), and wait for the answer.

`/molagent:doctor` shows the same, with the path found. To see that LAMMPS starts, run the `check:` line of that file, `{exe} -h | grep -m1 Simulator`, with `{exe}` replaced by `binaries.lammps` after the module of `binaries.lammps_module` is loaded. It runs where that module loads: on this machine, or, when the module system exists only on the compute nodes, as a short batch job after the user's yes.

## An input deck by hand

For an input deck written or changed by hand: start from the user's own input of the same kind that ran, copy it under a new name, and change only the lines the task needs. Check every line with `references/inputs.md`: the order of the commands, the styles of the data file, the checklist. Show the user the changed lines and wait for a yes before any run. A relax, NVT or NPT run of the result goes through lammps-run. Report the files changed and the lines changed in each; then stop.

## A crashed or stopped run

For a crashed or stopped run: lammps-diagnose, then lammps-restart for its continuation. An input lammps-restart refuses (`jump`, `include`, `if`, loops): read the first line that starts with `ERROR`, the `WARNING` lines and the last thermo lines before it, find the message in `references/crashes.md`, tell the user its cause and its fix, and wait for the answer; the continuation follows the checklist there.

## GPU, KOKKOS, PLUMED, Colvars

For GPU, KOKKOS, PLUMED or Colvars, and the command-line switches: `references/running.md`.

## Messages

| printed | next action |
|---|---|
| lammps-run not under `NOT ready` | LAMMPS was found |
| `lammps-run: missing lammps` under `NOT ready` | the keys and the guide of `tools/lammps.md`; wait for the user |
| `Large-scale Atomic/Molecular Massively Parallel Simulator - <release>` (Is LAMMPS set up) | LAMMPS starts; read the documentation of that release |
| `command not found` or `error while loading shared libraries` (Is LAMMPS set up) | the usual failures of the Check section of `tools/lammps.md`; tell the user and wait |
| `ERROR: Unrecognized … style` | this build lacks the style's package; `lmp -h` lists the packages built in; tell the user (`references/running.md`) |
| an `ERROR` line of a run (A crashed or stopped run) | `references/crashes.md` |
| `WARNING` lines | show them to the user with the report |

## Not covered

| cannot do | use instead |
|---|---|
| a force field of a molecule or a polymer chain | forcefield-opls |
| build a polymer chain | polymer-builder |
| wrap or unwrap a structure in its box | wrap-unwrap |
| install or build LAMMPS | the routes of `tools/lammps.md`, by the user |
| run production jobs | the user's own job scripts |

<the skills of this pack, with what each does, added by molagent when this file is read>
