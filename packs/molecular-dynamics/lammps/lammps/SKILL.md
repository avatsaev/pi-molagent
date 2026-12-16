---
name: lammps
description: Entry point of the LAMMPS skills - which skill does what, if LAMMPS is set up, and what no skill covers - a deck by hand, a crash and its restart, GPU, KOKKOS, PLUMED and Colvars runs, multi-skill workflows. Use when the user asks which LAMMPS skill to use, is LAMMPS installed, set up LAMMPS for molagent, add LAMMPS to molagent, fix my LAMMPS input, my LAMMPS run crashed, continue a stopped run, or what a LAMMPS error means. Not for minimise, NVT or NPT (use lammps-run), a solvent box (use solvent-pack), merging data files (use merge-data) or extracting molecules (use extract-molecules).
---

# lammps

Sends a LAMMPS request to the skill of the pack that does it, tells whether LAMMPS is set up, and holds the LAMMPS knowledge for inputs and runs that no skill writes.

## Inputs

| input | from | default |
|---|---|---|
| the user's request | user | — |
| the session's readiness lines: the `SKILLS` part and `NOT ready …` | run | — |
| LAMMPS: `binaries.lammps`, `binaries.lammps_module`, `binaries.lammps_fallback` | config | — |
| the input deck, data file, `log.lammps` and job output of a hand-made or crashed run | file | — |

## Steps

1. Find the task in this table, read that skill's SKILL.md and follow it. Go on to step 2 only for a task no skill does, or for a question about LAMMPS itself.

   | task | skill |
   |---|---|
   | minimise one structure (relax), or equilibrate it at fixed volume (NVT) or pressure (NPT); writes the deck and the job script, submits the job and checks the result | lammps-run, `$MOLAGENT_SKILLS/lammps-run/SKILL.md` |
   | bring a packed box to its density: minimise, the 21-step compression and decompression or annealing, an NPT hold | lammps-equilibrate, `$MOLAGENT_SKILLS/lammps-equilibrate/SKILL.md` |
   | why a run crashed or stopped, or whether a finished run is sound, from its log | lammps-diagnose, `$MOLAGENT_SKILLS/lammps-diagnose/SKILL.md` |
   | continue a stopped run from its restart file or last dump frame, in a new run folder | lammps-restart, `$MOLAGENT_SKILLS/lammps-restart/SKILL.md` |
   | the thermo rows of a log as tables, each run and minimisation, with the time of each row | lammps-thermo, `$MOLAGENT_SKILLS/lammps-thermo/SKILL.md` |
   | pack copies of one molecule into an orthorhombic box from two of a count, a density and a box | solvent-pack, `$MOLAGENT_SKILLS/solvent-pack/SKILL.md` |
   | merge two atom_style full data files, the second's molecules within a cutoff of the first deleted | merge-data, `$MOLAGENT_SKILLS/merge-data/SKILL.md` |
   | a data file of the molecules chosen by molecule id, atom ids 1..N molecule by molecule | extract-molecules, `$MOLAGENT_SKILLS/extract-molecules/SKILL.md` |
   | several of these in a row, with the skills of other packs (a polymer in a solvent box) | `references/workflows.md` |

2. Tell whether LAMMPS is set up, from the readiness lines of the session:
   - lammps-run not under `NOT ready`: LAMMPS was found.
   - `lammps-run: missing lammps` under `NOT ready`: LAMMPS was found neither in molagent.json nor on PATH. Tell the user, name the config keys and the routes of `$MOLAGENT_PKG_ROOT/tools/lammps.md` (sections Find, Install and Config), and wait for the answer. molagent installs nothing; an install needs the user's own yes.

   `/molagent:doctor` shows the same, with the path found. To see that LAMMPS starts, run the `check:` line of that file, `{exe} -h | grep -m1 Simulator`, with `{exe}` replaced by `binaries.lammps` after the module of `binaries.lammps_module` is loaded. It runs where that module loads: on this machine, or, when the module system exists only on the compute nodes, as a short batch job after the user's yes.
3. For an input deck written or changed by hand: start from the user's own input of the same kind that ran, copy it under a new name, and change only the lines the task needs. Check every line with `references/inputs.md`: the order of the commands, the styles of the data file, the checklist. Show the user the changed lines and wait for a yes before any run. A relax, NVT or NPT run of the result goes through lammps-run.
4. For a crashed or stopped run: lammps-diagnose, then lammps-restart for its continuation. An input lammps-restart refuses (`jump`, `include`, `if`, loops): read the first line that starts with `ERROR`, the `WARNING` lines and the last thermo lines before it, find the message in `references/crashes.md`, tell the user its cause and its fix, and wait for the answer; the continuation follows the checklist there.
5. For GPU, KOKKOS, PLUMED or Colvars, and the command-line switches: `references/running.md`.
6. Report the files changed and the lines changed in each; then stop.

## Results

| printed | next action |
|---|---|
| lammps-run not under `NOT ready` | LAMMPS was found; step 1 |
| `lammps-run: missing lammps` under `NOT ready` | step 2: the keys and the guide of `tools/lammps.md`; wait for the user |
| `Large-scale Atomic/Molecular Massively Parallel Simulator - <release>` (step 2) | LAMMPS starts; read the documentation of that release |
| `command not found` or `error while loading shared libraries` (step 2) | the usual failures of the Check section of `tools/lammps.md`; tell the user and wait |
| `ERROR: Unrecognized … style` | this build lacks the style's package; `lmp -h` lists the packages built in; tell the user (`references/running.md`) |
| an `ERROR` line of a run (step 4) | `references/crashes.md` |
| `WARNING` lines | show them to the user with the report |

## Options

None.

## Outputs

| file | content |
|---|---|
| `<new_input>`: the copy of the user's input, under a new name in its folder | the input with the changed lines |

## Limits

| cannot do | use instead |
|---|---|
| a force field of a molecule or a polymer chain | forcefield-opls |
| build a polymer chain | polymer-builder |
| wrap or unwrap a structure in its box | wrap-unwrap |
| install or build LAMMPS | the routes of `tools/lammps.md`, by the user |
| run production jobs | the user's own job scripts |
