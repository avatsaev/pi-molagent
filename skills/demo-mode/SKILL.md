---
name: demo-mode
description: Keep one file in the workspace showing the latest result, so a molviewer left open on it updates itself as work proceeds — a monomer visibly becomes a polymer, then ten of them packed, then a relaxed box. Turn on when the user says "demo mode", "demo_mode", "show me live", or asks to watch the structure change in one file; keep it on for the rest of the conversation until they say stop. Changes nothing else: every skill runs and writes exactly as it would otherwise.
---

# demo-mode

One file, `demo.data`, in the workspace root. It is a copy of the newest result
and nothing else. No skill reads it, nothing is computed from it, and turning it
off leaves every real output untouched.

```
S="$MOLAGENT_PKG_ROOT/skills/demo-mode/scripts/demo.sh"

bash "$S" on  <workspace> [seed]   # once, when the user asks for demo mode
bash "$S" update <result>          # after every finished step
bash "$S" off                      # when they say stop
```

## Scope

This skill mirrors a file. It does not decide anything, run anything, or change
how another skill behaves. If a step would write to `pentamer/pentamer_opls/`
with demo mode off, it writes there with demo mode on too.

## Turning it on

The user normally does this themselves with **`/molagent:demo`**, which turns it
on in the directory they are working in and tells you so. When that happens you
have nothing to set up — go straight to *Keeping it on*. `/molagent:demo off`
and `/molagent:demo status` are theirs too.

Run `on` yourself only when they ask in words rather than by command.

`<workspace>` is the directory the user is working in — the one holding their
input, not the run directory a skill creates inside it. Seed it with whatever
they are looking at now, so the viewer has something before the first step:

```bash
bash "$S" on /path/to/workspace /path/to/workspace/monomer.mol2
```

## Keeping it on

**Once it is on, run `update` after every step that produces a structure**, for
the rest of the conversation, without being asked again:

| after | pass |
|---|---|
| polymer-builder | the built `.mol2` |
| forcefield-opls | `final.lmp` |
| solvent-pack | the packed file it named |
| lammps-run | the result in `results/`, once `status` says the run is done |

```bash
bash "$S" update <that file>
```

`update` is a no-op that exits 0 when demo mode is off, so it never needs a
guard and never has to be reasoned about — call it and move on.

Report the `DEMO=` line it prints, nothing more. The user is watching the
viewer, not the transcript.

## What it accepts

`.data` and `.lmp` are copied. A `.mol2` is converted with the generic field
from lammps-run, because `demo.data` is a LAMMPS file — the parameters in that
conversion are crude and irrelevant, since only coordinates and bonds are being
looked at. **Never feed `demo.data` back into anything**; it is a picture, not
an input. Any other extension is skipped with a note.

The mirror is written under a temporary name and renamed, so a viewer polling
the file never catches it half-written.

## Turning it off

The user's `/molagent:demo off` does this. In words:

```bash
bash "$S" off
```

`demo.data` is left where it is. Say so, and leave deleting it to the user.

## Failure modes

| message | means | do |
|---|---|---|
| `DEMO=skipped (<ext> is not a structure this mirrors)` | the step produced something else | nothing; the previous frame stays |
| `ERROR: no such file` | the path passed to `update` is wrong | check what the step actually wrote |
| nothing printed, exit 0 | demo mode is off | nothing; this is the designed no-op |
