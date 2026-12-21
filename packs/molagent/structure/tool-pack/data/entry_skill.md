---
name: {{id}}
description: Entry point of {{name}} in the user's own pack {{field}}/{{pack}} - which skill of the pack does what, whether {{name}} is set up, and work with {{name}} no skill covers yet. Use when the user asks to {{task}}, asks whether {{name}} is installed or set up, or names {{name}} or {{commands}}. Not for a program a shipped pack covers (use its entry skill) or a change of a shipped skill (use skill-standard).
metadata:
  requires: {{id}}
---

# {{id}}

Sends a {{name}} request to the skill of the pack that does it, tells whether {{name}} is set up, and helps with the work no skill of the pack does yet.

## Inputs

| input | from | default |
|---|---|---|
| the user's request | user | — |
| the session's readiness lines and `/molagent:doctor`'s part "Your own packs" | run | — |
| {{name}}: {{keys}} | config | — |
| the program's guide, `{{guide}}` | file | — |

## Steps

1. Find the task in this table, read that skill's SKILL.md and follow it. Go on to step 2 only for a task no skill does, or for a question about {{name}} itself.

   | task | skill |
   |---|---|
   | a task done again and again with {{name}}, to make into a skill of this pack | tool-pack, its step for a new skill |

2. Tell whether {{name}} is set up: `/molagent:doctor` names its state, where it was found and the skills that need it. Found by tool-pack at {{place}}, version {{version}}. A state of missing or broken: name the keys {{keys}} and the guide's sections Find, Install and Config, and wait for the answer. molagent installs nothing; an install needs the user's own yes.
3. To see that it starts, run the guide's check line, `{{check}}`, with `{exe}` the command of the config after its module is loaded. On a login node of a cluster the check and every run of {{name}} go inside a batch job after the user's yes, as `/molagent:init` does, never on the login node.
4. For a task no skill does: work from the user's own input or job script of the same kind that ran; copy it under a new name and change only the lines the task needs; show the user the changed lines and wait for a yes before any run. A task the user does a second time: offer to make it a skill of this pack with tool-pack.
5. Report the files changed and the lines changed in each; then stop.

## Results

| printed | next action |
|---|---|
| {{id}} found or configured in `/molagent:doctor` | {{name}} is set up; step 1 |
| {{id}} missing or broken in `/molagent:doctor` | step 2: the keys and the guide; wait for the user |
| the version line of the check (step 3) | {{name}} starts; read the documentation of that version |
| `command not found` or `module load` failing (step 3) | the place in the config moved or the module is gone; tell the user, and find it again with tool-pack |

## Options

None.

## Outputs

| file | content |
|---|---|
| `<new_input>`: the copy of the user's input, under a new name in its folder | the input with the changed lines |

## Limits

| cannot do | use instead |
|---|---|
| install or build {{name}} | the guide's Install section, by the user |
| change a shipped skill | skill-standard, make it mine |
| run production jobs | the user's own job scripts |
