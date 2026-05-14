---
description: Load a past-incident lesson file into the conversation.
argument-hint: "<slug: installs-and-login | lammps-gotchas | verify-discipline | plot-discipline>"
---
Use the `read` tool to load `$MOLAGENT_PKG_ROOT/steering/lessons/$1.md` and apply its lessons to the current task.

Available slugs:
- `installs-and-login` — incidents behind RULE #0 (login-node compute) and RULE #1 (no installs)
- `lammps-gotchas` — LAMMPS / Colvars / PLUMED debugging incidents
- `verify-discipline` — Analysis Discipline operational tactics
- `plot-discipline` — figure conventions, audience-friendly names, comparison parity

If `$1` does not match one of the slugs above, list the available slugs and ask the user which one to load.
