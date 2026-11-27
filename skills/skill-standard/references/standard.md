# Skill standard

Every skill in `skills/` follows this file. `skills/skill-standard/scripts/skill_check.py` checks it.

## Folder

| path | content |
|---|---|
| `skills/<name>/SKILL.md` | the instructions, in the form below |
| `skills/<name>/scripts/` | the code the instructions run |
| `skills/<name>/references/<topic>.md` | details needed only in some runs |
| `skills/<name>/fixes.md` | the logged problems the skill's changes fixed; written by `skill_feedback.py fixed` |
| `skills/<name>/examples/`, `skills/<name>/data/` | example inputs and outputs; reference data |
| `test/skills/<name>/check.mjs` | the permanent checks of the skill, one per fixed problem (`references/sharpen.md` of skill-standard) |

Register every skill in `extension/env-check.ts` → `SKILL_REQUIREMENTS`, with the programs it needs.

## SKILL.md form

````markdown
---
name: <name>
description: <What it does>. Use when <trigger phrases>. Not for <case> (use <skill>).
---

# <name>

<One sentence: what the skill produces.>

## Inputs

| input | from | default |
|---|---|---|

## Steps

1. <One action: its command in a code block, what to check, the next step.>

## Results

| printed | next action |
|---|---|

## Options

| option | default | meaning |
|---|---|---|

## Outputs

| file | content |
|---|---|

## Limits

| cannot do | use instead |
|---|---|
````

| part | rule |
|---|---|
| `name` | the folder name; lowercase letters, digits and single hyphens; at most 64 characters |
| `description` | one line; at most 600 characters; starts with a letter; contains `Use when`; no `: ` or ` #` inside; `Not for` only when another skill covers the case |
| other keys | only `disable-model-invocation: true`, for a skill that only other skills run |
| sections | the six above, in this order, no others; `###` subheadings allowed; an empty section reads `None.`; Steps and Results are never empty |
| Inputs `from` | `user`: ask, never infer · `config`: a `molagent.json` key · `file`: a file from the user or an earlier step · `run`: the command just run or its output · `default`: the value in the default column |
| Results | every STATE, VERDICT and NEED value the scripts print, and every exit code they return |
| length | at most 150 lines |

## Writing rules

1. Write each fact once, as an instruction: what to do, not what to avoid.
2. Leave out history, reasons, past runs and comparisons with earlier versions.
3. Every command, script, option and default exists in the scripts.
4. Write paths to a skill's files in full in every command: `$MOLAGENT_PKG_ROOT/skills/<name>/scripts/<file>`. Each code block runs on its own, so it defines every variable it uses.
5. Placeholders in commands are `<lowercase_name>`; replace every one before running the command.
6. Site values (account, partition, qos, program paths) stay in `molagent.json`; the scripts read them.
7. The step that needs a `user` input asks for it and waits for the answer.
8. A `NEED:` from a script goes to the user with exactly the options it lists. `STOP` ends the run.
9. More than two items go in a table or a numbered list.
10. A detail needed only in some runs goes to `references/`; the step that needs it names the file.

## Check

```bash
python3 $MOLAGENT_PKG_ROOT/skills/skill-standard/scripts/skill_check.py <skill_dir>
python3 $MOLAGENT_PKG_ROOT/skills/skill-standard/scripts/skill_check.py <skill_dir> --against <old_skill_md>
```

The first command checks the form and that every script and option it names exists. The second lists every option, file name, status word, exit code, number and default of the old file that the new one lacks; `--accept=<token>,<token>` marks one as dropped on purpose, and the user approves that list. A skill is finished when both print `VERDICT=PASS`.
