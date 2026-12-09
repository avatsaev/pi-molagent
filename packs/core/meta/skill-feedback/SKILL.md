---
name: skill-feedback
description: Keep the user's own log of problems with skills and of misses of the rules, open ones in open/, closed ones with their proof in done/, ideas in ideas.md; close each problem a package update fixes, list stale entries. Use when a skill's script fails, its SKILL.md is wrong or unclear, a step needs a workaround, a test finds a problem, the user corrects what the AI did or proposed or types an answer of their own, or the user says log this problem, what problems does this skill have, review the skill logs, or send the problems to the developers. Not for changing a skill (use skill-standard).
---

# skill-feedback

Writes and reads the user's problem log in `<agent folder>/molagent/feedback/<skill>/`, the misses of the rules in `rules/`: each open problem in `open/<id>.md`, each closed one in `done/<id>.md`, ideas as lines of `ideas.md`, each time a skill did what the user needed as a line of `worked.md`, each run of a skill's script as a line of `runs.md`, and an `INDEX.md` of the open problems in each skill folder and in the log.

## Inputs

| input | from | default |
|---|---|---|
| `<skill>`: the skill that had the problem, or `rules` for a miss of a rule file or of no text (`references/misses.md`); while the user's local version `<agent folder>/skills/<name>-local/` is in use, `add`, `worked` and `run` of `<name>` write to `<name>-local` | run | — |
| `<type>`, `<found>`, `<problem>`, `<fix>`, `<command>`, `<error>`, `<text>`, `<model>`: see Options | run | — |
| `<export_file>`: file to write for the developers | user | — |
| log folder | default | `$MOLAGENT_FEEDBACK_DIR` when set, an absolute path (a relative one is refused), else `<agent folder>/molagent/feedback`, the agent folder being `$PI_CODING_AGENT_DIR`, else `~/.pi/agent`; `<agent folder>/skill-feedback` while the log is still there (`move` moves it once, not while `$MOLAGENT_FEEDBACK_DIR` is set) |

## Steps

1. Each time this skill is used, first close the problems the installed package has fixed. A problem is closed as `verified` when a row of the package's `FIXES.md`, or of the `FIXES.md` of a pack of the user's (`<agent folder>/molagent/packs/<field>/<pack>/`) or a local version (`<agent folder>/skills/<name>-local/`), names its id or its error and the problem was last seen on a version without that row (for an own row: on an earlier day); its file moves to `done/` with the proof `fixed by <fix> in the installed package` (an own row: `in <folder>`). `summary` does the same.

   ```bash
   python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py sweep
   ```

2. Log a problem the moment it happens, before the work goes on: a skill's script fails or gives a wrong result, its SKILL.md is wrong, unclear or incomplete, a step has to be done by hand, the user corrects what a skill did, or a test of a change finds a problem (add `--found test`). A correction of the user, or molagent's note of an answer the user typed, is a miss: log it as `references/misses.md` says. A `NEED:` question or a wrong input from the user is part of normal work, not a problem of the skill.
3. Look for the same problem in the log:

   ```bash
   python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py summary <skill>
   ```

4. The same problem is listed: count it again with `seen`; a closed problem that happens again moves back to `open/`. It is not listed: add it. An idea for a skill is no problem: `add <skill> --type idea --problem "<problem>"` writes it as one line of `ideas.md`, and no record. A problem molagent opened from the user's No to its question after a skill's work holds the user's words and a placeholder fix: complete it at once with what failed in the run, `complete <id> --type <type> --fix "<fix>" --command "<command>" --error "<error>"`.

   ```bash
   python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py seen <id>
   ```

   ```bash
   python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py add <skill> --type <type> --found <found> --problem "<problem>" --fix "<fix>" --command "<command>" --error "<error>" --model <model>
   ```

5. Tell the user in one line the id and the problem, then go on with the work.
6. The user asks for the problems of one skill or of all skills: run `summary <skill>` or `summary` and report its lines; for the times a skill worked and failed and its runs, ok and failed, by package version: `history <skill>`. Before changing a skill, skill-standard runs the same command.
7. The user wants to send the problems to the developers: write one file of the open problems, then give the user its path, to read before attaching it to a GitHub issue of the package or sending it to them. In the file the user name of each id and of `user` is a short hash, and each absolute path reads `<path>`.

   ```bash
   python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py export --out <export_file>
   ```

8. A developer received such a file: add its problems to the local log.

   ```bash
   python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py import <export_file>
   ```

9. Close a problem by hand, with one sentence of proof, and its file moves to `done/`: `--reason not-a-problem` when the skill works as it should, with why; `--reason duplicate` when another record holds the same problem, with the other record's id. Under `rules`, `--reason fixed` when a line of the user's or a project's rule file changed, with the file and the new line. An open problem the user reports working: when a delivered change fixed it, the developers record that change with `fixed` (skill-standard; a change of the user's own pack or local version: `fixed --own <folder>`), and `sweep` closes it after the update; otherwise close it `not-a-problem`, with what the user saw.

   ```bash
   python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py close <id> --reason <reason> --proof "<proof>"
   ```

10. Keep the log clean: list stale or broken entries, of one skill (`<skill>`) or of the whole log (no `<skill>`), and repair the mechanical ones. After a skill change (skill-standard), `check <skill>` prints `STATE=CLEAN`.

    ```bash
    python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py check <skill> --repair
    ```

11. A command printed `STATE=OLD_LAYOUT`: the log holds records as `<skill>/<id>.md`. Move them once, then run the command again. Closed records go to `done/` as they are, open and fixed ones to `open/` and then through `sweep`, ideas to `ideas.md`.

    ```bash
    python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py migrate
    ```

## Results

| printed | next action |
|---|---|
| `CLOSED …` lines and `STATE=SWEPT CLOSED=… OPEN=…` | report the `CLOSED` lines: problems the installed package fixed, now in `done/` |
| `STATE=LOGGED ID=… FILE=…`, `STATE=IDEA FILE=…` or `STATE=COMPLETED ID=… FILE=…` | step 5 |
| `STATE=SEEN ID=… SEEN=…` or `STATE=CAME_BACK ID=… FIXED_BY=…` | step 5, with the count; `ID` is the record counted, for a record closed as `duplicate` the record its proof names; a problem closed as `not-a-problem` is open again; `CAME_BACK`, a problem closed as `verified` or an entry of `rules` closed as `fixed`: tell the user the problem happened again after its fix, `FIXED_BY`, which the record keeps in `fixed_by` |
| `STATE=DUPLICATE ID=…` (exit 3) | the problem is already logged, open or closed: run `seen` with that id |
| `STATE=NOT_FOUND` (exit 4) | run `summary` and use an id it lists |
| `SKILL …` and problem lines, and `STATE=SUMMARY …` | report them: the open problems and the totals; `summary rules` lists after them each entry closed as `fixed`, with its text and its `fix:` (the file and the line it wrote); `not readable`: a broken record, which `check` lists |
| `RUN RECORDS=… SHARING=…`, `WORKED RECORDS=… SHARING=…` and `STATE=EXPORTED COUNT=… FILE=…` | give the user the file path, as step 7 says; the file holds the `runs.md` and `worked.md` lines only with `sharing.feedback` true in `molagent.json` |
| `WORKED …`, `HISTORY …` and `REGRESSION …` lines, and `STATE=HISTORY SKILLS=… WORKED=… FAILED=… REGRESSIONS=… RUNS=… RUNS_OK=… RUNS_FAILED=…` | report them: per skill and package version the Yes answers (`worked`), the problems (`failed`) and the runs, ok and failed; `REGRESSION`: a Yes or an ok run on `WORKED`, and on `FAILED` an open problem or at least 2 failed runs and neither a Yes nor an ok run; likely broken by the update |
| `STATE=IMPORTED NEW=… UPDATED=… IDEAS=…` | report the counts |
| `STATE=CLOSED ID=…`, `STATE=WORKED SKILL=… VERSION=… COPY=… FILE=…`, `STATE=RUN SKILL=… RESULT=… HOW=… VERSION=… COPY=… FILE=…` (one run counted: `run`, which molagent calls after each run of a skill's script unless `feedback.count_runs` is false), or `STATE=CLEAN`: the log has no stale entry | done |
| `OLD …`, `INDEX …` and `TMP …` lines | step 10: `--repair` repairs them |
| `REPAIRED …` lines | report them: fields added to old records, INDEX.md rewritten; no value changed |
| `STALE …` lines and `STATE=STALE COUNT=… FIXABLE=…` (exit 6) | act on each `STALE` line as the rows below say |
| `STALE` `open, but FIXES.md row … fixes it: run sweep` | step 1 |
| `STALE` `open for … days` or `same problem as …` | fix it or close it; the same problem twice: close one as `duplicate` |
| `STALE` `opened by the user's No and not completed` | complete it as step 4 says |
| `STALE` `open, but check … names it and no FIXES.md row does` (or `commit …`) | a delivered change fixed it without its `FIXES.md` row: report it to the user, for the developers to record with `fixed`; when the change fixed only a part, they log the part that stays with `add` and record this id with `fixed` |
| `STALE` `… records have this id: …` | report it to the user; until one of them has a new id, `seen` and `close` of that id take `--skill` |
| any other `STALE` line | a folder, file, field, line or proof of the log is wrong: report the line to the user |
| `STATE=OLD_LAYOUT COUNT=… LOG=… NEXT=…` (exit 7) | step 11: run the `migrate` command it names |
| `BEFORE RECORDS=…`, `MOVED OPEN=… DONE=… IDEAS=…` and `STATE=MIGRATED …` | report the counts: `RECORDS` equals the sum of the three `MOVED` numbers |
| `STATE=FIX_ADDED FIX=… FILE=…` | commit `FIXES.md` with the change (skill-standard) |
| `CHECKED FILES=…`, `STATE=MOVED FROM=… TO=… BACKUP=…` or `STATE=NOTHING_TO_MOVE …` (`move`, which the session start runs once) | report the counts and the backup: the log is in its new place |
| `WARNING: … runs without the lock`, `WARNING: cannot open the lock file …` or `WARNING: cannot write the log …` | report it to the user once and go on: without the lock, commands run at the same time can lose updates |
| `ERROR: another command has held …` or `ERROR: … records have the id …` (exit 2) | run the command again; for the second, with `--skill` and the skill of the record meant |
| `ERROR: the lock file … was removed …` (exit 2) | look at the record the command changes; run the command again only when the record lacks the change |
| `ERROR: … is there already …` (exit 2) | one record has two files: report both paths to the user |
| any other exit 2 and `ERROR:` | a value, file or record is missing, wrong or too long, or a file cannot be written: correct it as the message says |

## Options

| option | default | meaning |
|---|---|---|
| `--type` | — | `bug`: a script fails or gives a wrong result · `wrong`: the text (SKILL.md, a rule line) says something false · `unclear`: the text is unclear or incomplete · `missing`: a needed feature or rule does not exist · `ignored`: the text is right and was not followed · `workaround`: a step had to be done by hand · `idea`: an improvement, a line of `ideas.md`; `rules` takes `wrong`, `unclear`, `missing`, `ignored` and `idea` |
| `--found` | `use` | `use`: found in real work · `test`: found while testing a change before its release |
| `--problem` | — | one sentence, at most 400 characters: what went wrong, as observed; for an idea, the idea |
| `--fix` | — | one sentence, at most 300 characters: what to change in the skill, or for `rules` the line to change, its file and how; required for a problem |
| `--command` | empty | the exact command that failed, at most 500 characters |
| `--error`, `--text` | empty, empty | the last error line, word for word, at most 300 characters · `--text`: the line that led there, word for word, and its file, at most 400 characters; required for `rules` with `wrong`, `unclear` and `ignored`; none with `missing` and `idea` |
| `--project` | current folder | the project folder |
| `--model` | `$PI_MODEL` | the AI model that ran the skill |
| `--reason` | — | `not-a-problem`, `duplicate`, or `fixed` (`rules` only) (step 9) |
| `--proof` | empty | one sentence, at most 300 characters, as step 9 says; required; a check written after the word check or checks (`check <skill>-3`, `checks <skill>-2 and -3`) exists in the package; a commit written `(abc1234)` or after the word commit exists in the package |
| `--skill` | — | `seen`, `close`, `complete`: the skill of the record, when two records have the id |
| `--comment`, `--answer-no`, `--script`, `--exit`, `--job` | empty, off, —, —, — | `worked`: the user's comment, at most 300 characters · `add`: the user's No to molagent's question; the fix waits for `complete` · `run` (molagent): the script's file name, and the call's exit code or the end state of the job it submitted |
| `--repair` | off | `check`: add missing fields to old records, rewrite INDEX.md, remove temporary files of stopped commands; no value changes |
| `--out`, `--all` | —, off | `export`: the file it writes; with `--all` it also writes the closed problems |
| `--lock-wait` | 120 | `sweep`, `run`, `move`: seconds to wait for the log's lock (`move`: the locks of both folders together) before `ERROR: another command has held …` (the session start waits 3) |
| `--package` | the installed package | `sweep`, `summary`, `migrate`, `check`, `close`: package whose skills, checks, commits and `FIXES.md` are read · `fixed`: package copy that holds the change |
| `--ids`, `--error`, `--change`, `--own` | — | `fixed` (developers): ids of the logged problems the change fixes (required, each a logged problem of that skill), the error text it removes, one sentence of at most 400 characters on what changed; `--own`: a pack of the user's, a local version, or a skill of the user's in no pack (required for it), whose `FIXES.md` gets the row in place of the package's |

## Outputs

| file | content |
|---|---|
| `<agent folder>/molagent/feedback/<skill>/open/<id>.md` | one open problem: id, skill, type, found, status, seen, first, last, user, model, version, project, command, error, text, problem, fix, fixed_by, closed, proof; times as `2026-11-27T10:15-0700`; a command that changes a record rewrites only the lines of the fields it sets, and adds a line for each field the record lacks |
| `<agent folder>/molagent/feedback/<skill>/done/<id>.md` | one closed problem, the same fields: `closed` holds the reason and the time, `proof` the proof, `fixed_by` the fix of a `verified` one |
| `<agent folder>/molagent/feedback/<skill>/ideas.md` | one line per idea: `- <date>: <text>` |
| `<agent folder>/molagent/feedback/<skill>/worked.md` | one line per Yes to molagent's question after a skill's work (`worked`): `- <time> \| <version>+<commit> \| shipped or own@<base commit> \| <comment>`; `sweep` never closes it |
| `<agent folder>/molagent/feedback/<skill>/runs.md` | one line per run of the skill's script, written by molagent with no question (`run`): `- <time> \| <version>+<commit> \| shipped or own@<base commit> \| ok or failed \| exit <code> or job <state> \| <script file name>`; no argument, no path; `sweep` never closes it |
| `<agent folder>/molagent/feedback/<skill>/INDEX.md`, `<agent folder>/molagent/feedback/INDEX.md` | the open problems of the skill, or of every skill, and one line with the count in `done/`, or in the `done/` folders; written by the script |
| `<agent folder>/molagent/feedback.lock` | held by each command while it runs, and by a hand edit of a record: `flock <agent folder>/molagent/feedback.lock <edit_command>`; remove it only while no command runs; when it cannot be opened or the log cannot be written, `check` without `--repair`, `export`, `summary`, `sweep` and `fixed` run without it and write nothing to the log |
| `<export_file>` | the open problems, for the developers |
| `$MOLAGENT_PKG_ROOT/FIXES.md`, and `FIXES.md` and `tests/*.mjs` of each own pack and local version | the fixes shipped with the package, and the user's own, one row each: fix, date, skill, problem ids, error removed, change; read by `sweep` (step 1), the checks `<skill>-<n>` read by `check`; `fixed` writes the user name in each id as its short hash, as `export` does, and `sweep` matches an id in either form |

## Limits

| cannot do | use instead |
|---|---|
| change a skill | skill-standard |
| read other users' logs | they run `export`; import their file |
