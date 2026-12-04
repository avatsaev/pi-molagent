---
name: skill-feedback
description: Keep the user's own log of problems with skills, one file per problem in a fixed format, follow each problem from open to fixed to closed with a proof, and list stale entries. Use when a skill's script fails, its SKILL.md is wrong or unclear, a step needs a workaround, a test of a change finds a problem, or the user says log this problem, what problems does this skill have, review the skill logs, or send the problems to the developers. Not for changing a skill (use skill-standard).
---

# skill-feedback

Writes and reads the user's problem log: one file per problem in `~/.pi/agent/skill-feedback/<skill>/`, and an `INDEX.md` of each folder and of the log, rewritten after every change.

## Inputs

| input | from | default |
|---|---|---|
| `<skill>`: the skill that had the problem | run | — |
| `<type>`, `<found>`, `<problem>`, `<fix>`, `<command>`, `<error>`, `<model>`: see Options | run | — |
| `<export_file>`: file to write for the developers | user | — |
| log folder | default | `~/.pi/agent/skill-feedback`, or `$MOLAGENT_FEEDBACK_DIR` when set |

## Steps

1. Log a problem the moment it happens, before the work goes on: a skill's script fails or gives a wrong result, its SKILL.md is wrong, unclear or incomplete, a step has to be done by hand, the user corrects what a skill did, or a test of a change finds a problem (add `--found test`). A `NEED:` question or a wrong input from the user is part of normal work, not a problem of the skill.
2. Look for the same problem in the log:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/scripts/skill_feedback.py summary <skill>
   ```

3. The same problem is listed: count it again with `seen`. It is not listed: add it.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/scripts/skill_feedback.py seen <id>
   ```

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/scripts/skill_feedback.py add <skill> --type <type> --found <found> --problem "<problem>" --fix "<fix>" --command "<command>" --error "<error>" --model <model>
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

8. Close a problem, with one sentence of proof. A problem is `fixed` once a `fixes.md` row of the installed package names its id or its error and the problem was last seen on a version without that row; `summary` and `close` mark it.

   | reason | when | proof |
   |---|---|---|
   | `verified` | a fixed problem's fix has been checked: a test passes, or the user saw it work | the permanent check that passes, or the step that now says it right |
   | `not-a-problem` | the skill works as it should | why |
   | `duplicate` | another record holds the same problem | the other record's id |

   An open problem the user reports working: when a delivered change fixed it, the developers record that change with `fixed` (skill-standard), then close it `verified`; otherwise close it `not-a-problem`, with what the user saw.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/scripts/skill_feedback.py close <id> --reason <reason> --proof "<proof>"
   ```

9. Keep the log clean: list stale or broken entries, of one skill or of all, and repair the mechanical ones. After a skill change (skill-standard), `check <skill>` prints `STATE=CLEAN`.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/scripts/skill_feedback.py check <skill> --repair
   ```

   Leave out `<skill>` to check the whole log.

## Results

| printed | next action |
|---|---|
| `STATE=LOGGED ID=… FILE=…` | step 4 |
| `STATE=SEEN ID=… SEEN=…` | step 4, with the count; `ID` is the record counted, for a record closed as `duplicate` the record its proof names; a problem closed as `not-a-problem` is open again |
| `STATE=CAME_BACK ID=… FIXED_BY=…` | tell the user the problem happened again after its fix; step 4 |
| `STATE=DUPLICATE ID=…` (exit 3) | the problem is already logged, open or closed: run `seen` with that id |
| `STATE=NOT_FOUND` (exit 4) | run `summary` and use an id it lists |
| `SKILL …` and problem lines | report them; status `open`: not fixed · `fixed`: the installed version fixes it (`fixed by` names the fix) · `came-back`: it happened again after its fix · `not readable`: a broken record, which `check` lists |
| `STATE=SUMMARY …` | the totals; report them |
| `STATE=EXPORTED COUNT=… FILE=…` | give the user the file path |
| `STATE=IMPORTED NEW=… UPDATED=…` | report the counts |
| `STATE=CLOSED ID=…` | done |
| `STATE=CLEAN` | the log has no stale entry |
| `OLD …`, `INDEX …` and `TMP …` lines | step 9: `--repair` repairs them |
| `REPAIRED …` lines | report them: fields added to old records, INDEX.md rewritten; no value changed |
| `STALE …` lines and `STATE=STALE COUNT=… FIXABLE=…` (exit 6) | act on each `STALE` line as the rows below say |
| `STALE` `fixed …, not verified` | step 8 once the fix is checked |
| `STALE` `open for … days` | fix it or close it |
| `STALE` `same problem as …` | close one as `duplicate` |
| `STALE` `open, but check … names it and no fixes.md row does` (or `commit …`) | a delivered change fixed it without its `fixes.md` row: report it to the user, for the developers to record with `fixed`; when the change fixed only a part, they log the part that stays with `add`, record this id with `fixed` and close it `verified` |
| `STALE` `… records have this id: …` | report it to the user; until one of them has a new id, `seen` and `close` of that id take `--skill` |
| any other `STALE` line | a folder, file, field, line or proof of the log is wrong: report the line to the user |
| `STATE=FIX_ADDED FIX=… FILE=…` | commit `fixes.md` with the change (skill-standard) |
| `WARNING: … runs without the lock` | go on; tell the user once that commands run at the same time can lose updates |
| `WARNING: cannot open the lock file …` or `WARNING: cannot write the log …` | report it to the user |
| `ERROR: … records have the id …` (exit 2) | run the command again with `--skill` and the skill of the record meant |
| `ERROR: another command has held …` (exit 2) | run the command again |
| `ERROR: the lock file … was removed …` (exit 2) | look at the record the command changes; run the command again only when the record lacks the change |
| any other exit 2 and `ERROR:` | a value, file or record is missing, wrong or too long, or a file cannot be written: correct it as the message says |

## Options

| option | default | meaning |
|---|---|---|
| `--type` | — | `bug`: a script fails or gives a wrong result · `wrong`: SKILL.md says something false · `unclear`: SKILL.md is unclear or incomplete · `missing`: a needed feature does not exist · `workaround`: a step had to be done by hand · `idea`: an improvement |
| `--found` | `use` | `use`: found in real work · `test`: found while testing a change before its release |
| `--problem` | — | one sentence, at most 400 characters: what went wrong, as observed |
| `--fix` | — | one sentence, at most 300 characters: what to change in the skill |
| `--command` | empty | the exact command that failed, at most 500 characters |
| `--error` | empty | the last error line, word for word, at most 300 characters |
| `--project` | current folder | the project folder |
| `--model` | `$PI_MODEL` | the AI model that ran the skill |
| `--reason` | — | `verified`: the fix of a fixed problem was checked (`confirmed` is the same) · `not-a-problem` · `duplicate` |
| `--proof` | empty | one sentence, at most 300 characters, as step 8 says; required; a check written after the word check or checks (`check <skill>-3`, `checks <skill>-2 and -3`) exists in the package and, for `verified`, names the problem's id; a commit written `(abc1234)` or after the word commit exists in the package |
| `--skill` | — | `seen`, `close`: the skill of the record, when two records have the id |
| `--repair` | off | `check`: add missing fields to old records, rewrite INDEX.md, remove temporary files of stopped commands; no value changes |
| `--out` | — | file that `export` writes |
| `--all` | off | `export` also writes fixed and closed problems |
| `--package` | the installed package | `summary`, `check`, `close`: package whose skills and `fixes.md` files are read · `fixed`: package copy that holds the change |
| `--ids`, `--error`, `--change` | — | `fixed` (developers): ids of the logged problems the change fixes (required, each a logged problem of that skill), the error text it removes, one sentence of at most 400 characters on what changed |

## Outputs

| file | content |
|---|---|
| `~/.pi/agent/skill-feedback/<skill>/<id>.md` | one problem: id, skill, type, found, status, seen, first, last, user, model, version, project, command, error, problem, fix, fixed_by, closed, proof; times as `2026-11-27T10:15-0700`; a command that changes a record rewrites only the lines of the fields it sets, and adds a line for each field the record lacks |
| `~/.pi/agent/skill-feedback.lock` | held by each command while it runs, and by a hand edit of a record: `flock ~/.pi/agent/skill-feedback.lock <edit_command>`; remove it only while no command runs; when it cannot be opened or the log cannot be written, `check` without `--repair`, `export`, `summary` and `fixed` run without it and write nothing to the log |
| `~/.pi/agent/skill-feedback/<skill>/INDEX.md` | one line per problem of the skill, open ones first; written by the script |
| `~/.pi/agent/skill-feedback/INDEX.md` | the counts per skill; written by the script |
| `<export_file>` | the open problems, for the developers |
| `$MOLAGENT_PKG_ROOT/skills/<skill>/fixes.md` | the fixes shipped with the skill (step 8) |

## Limits

| cannot do | use instead |
|---|---|
| change a skill | skill-standard |
| read other users' logs | they run `export`; import their file |
