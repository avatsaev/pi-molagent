---
name: skill-feedback
description: Keep the user's own log of problems with skills, one file per problem in a fixed format, and show which problems later versions fixed. Use when a skill's script fails, its SKILL.md is wrong or unclear, a step needs a workaround, or the user says log this problem, what problems does this skill have, review the skill logs, or send the problems to the developers. Not for changing a skill (use skill-standard).
---

# skill-feedback

Writes and reads the user's problem log, one file per problem in `~/.pi/agent/skill-feedback/<skill>/`.

## Inputs

| input | from | default |
|---|---|---|
| `<skill>`: the skill that had the problem | run | — |
| `<type>`, `<problem>`, `<fix>`, `<command>`, `<error>`: see Options | run | — |
| `<export_file>`: file to write for the developers | user | — |
| log folder | default | `~/.pi/agent/skill-feedback`, or `$MOLAGENT_FEEDBACK_DIR` when set |

## Steps

1. Log a problem the moment it happens, before the work goes on: a skill's script fails or gives a wrong result, its SKILL.md is wrong, unclear or incomplete, a step has to be done by hand, or the user corrects what a skill did. A `NEED:` question or a wrong input from the user is part of normal work, not a problem of the skill.
2. Look for the same problem in the log:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/scripts/skill_feedback.py summary <skill>
   ```

3. The same problem is listed: count it again with `seen`. It is not listed: add it.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/scripts/skill_feedback.py seen <id>
   ```

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/scripts/skill_feedback.py add <skill> --type <type> --problem "<problem>" --fix "<fix>" --command "<command>" --error "<error>"
   ```

4. Tell the user in one line the id and the problem, then go on with the work.
5. The user asks for the problems of one skill or of all skills: run `summary <skill>` or `summary` and report its lines. Before changing a skill, skill-standard runs the same command.
6. The user wants to send the problems to the developers: write one file, then tell the user to attach it to a GitHub issue of the package or to send it to them.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/scripts/skill_feedback.py export --out <export_file>
   ```

7. A developer received such a file: add its problems to the local log.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/scripts/skill_feedback.py import <export_file>
   ```

8. The user confirms a fix works, or a problem is not one of the skill: close it.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/scripts/skill_feedback.py close <id> --reason <reason>
   ```

## Results

| printed | next action |
|---|---|
| `STATE=LOGGED ID=… FILE=…` | step 4 |
| `STATE=SEEN ID=… SEEN=…` | step 4, with the count |
| `STATE=CAME_BACK ID=… FIXED_BY=…` | tell the user the problem happened again after its fix; step 4 |
| `STATE=DUPLICATE ID=…` (exit 3) | the problem is already logged: run `seen` with that id |
| `STATE=NOT_FOUND` (exit 4) | run `summary` and use an id it lists |
| `SKILL …` and problem lines | report them; status `open`: not fixed · `fixed`: the installed version fixes it (`fixed by` names the fix) · `came-back`: it happened again after its fix |
| `STATE=SUMMARY …` | the totals; report them |
| `STATE=EXPORTED COUNT=… FILE=…` | give the user the file path |
| `STATE=IMPORTED NEW=… UPDATED=…` | report the counts |
| `STATE=CLOSED ID=…` | done |
| `STATE=FIX_ADDED FIX=… FILE=…` | commit `fixes.md` with the change (skill-standard) |
| exit 2 and `ERROR:` | a value is missing or wrong: fix the command as the message says |

## Options

| option | default | meaning |
|---|---|---|
| `--type` | — | `bug`: a script fails or gives a wrong result · `wrong`: SKILL.md says something false · `unclear`: SKILL.md is unclear or incomplete · `missing`: a needed feature does not exist · `workaround`: a step had to be done by hand · `idea`: an improvement |
| `--problem` | — | one sentence: what went wrong, as observed |
| `--fix` | — | one sentence: what to change in the skill |
| `--command` | empty | the exact command that failed |
| `--error` | empty | the last error line, word for word |
| `--project` | current folder | the project folder |
| `--model` | `$PI_MODEL` | the AI model that ran the skill |
| `--reason` | — | `confirmed`: the fix works · `not-a-problem` · `duplicate` |
| `--out` | — | file that `export` writes |
| `--all` | off | `export` also writes fixed and closed problems |
| `--package` | the installed package | `summary`: package whose `fixes.md` files are read · `fixed`: package copy that holds the change |
| `--ids`, `--error`, `--change` | — | `fixed` (developers): ids of the logged problems the change fixes, the error text it removes, one sentence on what changed |

## Outputs

| file | content |
|---|---|
| `~/.pi/agent/skill-feedback/<skill>/<id>.md` | one problem: id, skill, type, status, seen, first, last, user, model, version, project, command, error, problem, fix, fixed_by, closed |
| `<export_file>` | the open problems, for the developers |
| `$MOLAGENT_PKG_ROOT/skills/<skill>/fixes.md` | the fixes shipped with the skill; `summary` marks a problem fixed when a fix names its id or its error, and the problem was last seen on a version without that fix |

## Limits

| cannot do | use instead |
|---|---|
| change a skill | skill-standard |
| read other users' logs | they run `export`; import their file |
