---
name: skill-standard
description: Create a new skill or change an existing one so that it follows the package's skill standard, gives the old version's results unless a logged fix changes them, passes the checker and loses nothing of the old version. Use when the user says make a new skill, make a skill from this chat or from the work of a chat, change a skill, fix a skill, standardize or rewrite a SKILL.md, improve a skill from its problem log, or check a skill. Not for logging a problem with a skill (use skill-feedback).
metadata:
  requires: git
---

# skill-standard

Writes or changes one skill in a separate git working copy, tested against the old version and checked against the standard, ready to merge or to send for review.

## Inputs

| input | from | default |
|---|---|---|
| `<name>`: the skill to create or change | user | — |
| the change wanted | user | — |
| `<task_dir>`: the folder of this work, outside the installed package | user | — |
| `<work_dir>`: the working copy | default | `<task_dir>/work/<name>` |
| `<test_dir>`: the tests of this skill | default | `<task_dir>/test_folder/<name>` |
| scheduler, and `<submitter>`, `<account>`, `<partition>`, `<qos>` of a batch job | config | `runner.mode`, `runner.slurm.submitter` (`sbatch` when empty), `runner.slurm.account`, `runner.slurm.default_partition`, `runner.slurm.qos` |
| delivery: merge and push (package maintainers), pull request (everyone else), or an own version of a shipped skill, for this user only | user | — |

## Steps

1. Read `references/standard.md`. Every rule in it applies to the new SKILL.md.
2. A skill from the work of a chat: write its brief first, show it and wait for the answer (`references/from_chat.md`). Ask the user for `<name>`, the change wanted and `<task_dir>`, as far as the brief leaves them open, and wait for the answer. A new skill of the user's own takes the own-skill route (`references/variants.md`), whose table names the steps it runs. Read the problems logged for the skill; the change fixes the open ones the user wants fixed.

   ```bash
   python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py summary <name>
   ```
3. Make the working copy on its own branch, with the installed `node_modules` linked in for the tests (the own-skill route has none). All later work happens in the copy. A change that needs another skill's change that is not merged yet starts from that skill's branch (`references/variants.md`).

   ```bash
   git -C $MOLAGENT_PKG_ROOT worktree add <work_dir> -b skill/<name> && ln -s $MOLAGENT_PKG_ROOT/node_modules <work_dir>/node_modules
   ```
4. Run the package tests once before any change, into `<test_dir>/runs/baseline.txt`, and wait for the run to end before step 5. With `runner.mode` `slurm`, as a batch job that reads a copy of the session's config; leave out `--qos` when `runner.slurm.qos` is empty. With `runner.mode` `local`: `references/variants.md`. With `runner.mode` `dry-run`, ask "runner.mode is dry-run, which runs no job: run the tests of this change as batch jobs or in this shell?" and wait; then run them, here and in steps 7 and 10, as for `slurm` or as for `local`.

   ```bash
   mkdir -p <test_dir>/runs && cp $MOLAGENT_EFFECTIVE_CONFIG <test_dir>/runs/config.json && MOLAGENT_EFFECTIVE_CONFIG=<test_dir>/runs/config.json <submitter> --wait --account=<account> --partition=<partition> --qos=<qos> --time=00:30:00 --output=<test_dir>/runs/baseline.job.out $MOLAGENT_SKILLS/skill-standard/scripts/pkgtests.sh <work_dir> <test_dir>/runs/baseline.txt; echo "EXIT=$?"; tail -1 <test_dir>/runs/baseline.txt
   ```
5. For a change to an existing skill, keep the old version for the comparisons in `<test_dir>/runs/`: the old SKILL.md, and the old skill's outputs on the test set in `runs/reference/` (`references/sharpen.md`). A new skill skips this step and step 9.

   ```bash
   git -C <work_dir> show HEAD:packs/<field>/<pack>/<name>/SKILL.md > <test_dir>/runs/old_SKILL.md
   ```
6. Write `<work_dir>/packs/<field>/<pack>/<name>/SKILL.md` in the form of the standard; details needed only in some runs go to `references/`. Make the scripts follow Reuse in `references/standard.md`: each step another skill owns calls that skill's script, and the skill has one script per job. A job of its own (watching jobs, a check, a conversion) is a skill of its own: propose it as one, name the skills whose scripts it calls, and join it to an existing skill or to a pack only when the user asks. Show the user the planned script changes and wait for the answer; then change them as `references/sharpen.md` describes. A new skill names the outside programs it needs in its frontmatter (`metadata`: `requires`, and `optional` for one that only some of its modes start); its name, and a new skill of the user's own: `references/variants.md`.
7. Test until a full run finds no new problem, as `references/sharpen.md` describes. The old skill runs with the session's `MOLAGENT_PKG_ROOT` and `MOLAGENT_SKILLS`, the installed package; each command of the new skill starts with `export MOLAGENT_PKG_ROOT=<work_dir> MOLAGENT_SKILLS=<test_dir>/runs/skills;`, the view of `<work_dir>` that `node <work_dir>/lib/skills_view.mjs build <test_dir>/runs/skills` writes.
8. Check the form:

   ```bash
   python3 $MOLAGENT_SKILLS/skill-standard/scripts/skill_check.py <work_dir>/packs/<field>/<pack>/<name>
   ```
9. For a change, check that nothing is lost, then read the old Steps, Results and Options rows next to the new ones: each instruction, row and default the new text lacks is a `lost` item too.

   ```bash
   python3 $MOLAGENT_SKILLS/skill-standard/scripts/skill_check.py <work_dir>/packs/<field>/<pack>/<name> --against <test_dir>/runs/old_SKILL.md
   ```
10. Run the package tests again as in step 4, with `after` in place of `baseline` in its file names, and compare the failing tests:

    ```bash
    diff <(grep FAIL <test_dir>/runs/baseline.txt) <(grep FAIL <test_dir>/runs/after.txt)
    ```
11. Write `<test_dir>/report.md` (`references/sharpen.md`). Show it to the user with the whole change, new files too; ask whether to deliver by merge and push or by pull request, and wait for the answer.

    ```bash
    git -C <work_dir> add -A && git -C <work_dir> diff --cached
    ```
12. Record the logged problems the change fixes (skip when it fixes none; an own version, `<name>-local`, records them in its own `FIXES.md` after step 13: `references/variants.md`), then commit:

    ```bash
    python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py fixed <name> --package <work_dir> --ids <id>,<id> --error "<error_text>" --change "<change_text>"
    ```

    ```bash
    git -C <work_dir> add -A && git -C <work_dir> commit -m "<name>: <change_text>"
    ```
13. Deliver the change the user chose. Merge and push (maintainers); a pull request, a patch, or an own version (make it mine): `references/variants.md`.

    ```bash
    git -C $MOLAGENT_PKG_ROOT merge --ff-only skill/<name> && git -C $MOLAGENT_PKG_ROOT push
    ```
14. Maintainers, once the change is live: close each problem the change fixed, with the proof that its `FIXES.md` row is in the installed package, then check the skill's log.

    ```bash
    python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py sweep <name>
    ```

    ```bash
    python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py check <name>
    ```
15. Remove the working copy, the branch and the test runs:

    ```bash
    git -C $MOLAGENT_PKG_ROOT worktree remove <work_dir> && git -C $MOLAGENT_PKG_ROOT branch -D skill/<name> && rm -rf <test_dir>/runs
    ```

## Results

| printed | next action |
|---|---|
| `STATE=SUMMARY …` (step 2) | the totals of the problem lines above it; step 3 |
| `USER`, `RAN`, `TYPED` and `CUT` lines and `STATE=FACTS …`, or `STATE=NO_SESSION` (exit 3, step 2) | the facts of the chat for its brief: `references/from_chat.md` |
| `EXIT=0` and `STATE=DONE` (steps 4, 10) | the `FAIL` lines of the file are the failing tests; go on |
| `EXIT=3` and `STATE=INCOMPLETE`, or a file whose last line is not `STATE=DONE` (steps 4, 10) | a test suite stopped before its totals, or the job ended early: read the file and the job's output, fix the cause, run the step again |
| `EXIT=1`, the submitter's error and `tail: cannot open` (no file; steps 4, 10) | the job was refused: show the error to the user, who corrects `runner.slurm`; run the step again |
| `EXIT=2` and `tail: cannot open` (no file; steps 4, 10) | `pkgtests.sh` found no folder or no `node`: fix what the `ERROR:` line of the job's output names, run the step again |
| `VERDICT=PASS` (exit 0) | go to the next step |
| `VERDICT=FAIL` and `FAIL` lines (exit 1) | fix each line, then run the check again |
| `lost` lines | put each item back, or ask the user whether to drop it and add the dropped ones to `--accept=` |
| `stale` lines | nothing: the item is in no script |
| `changed default` lines | ask the user; keep the old default unless the scripts changed it; one the user lets change goes to `--accept=default:<option>` |
| `accepted` lines | show the list to the user with the change in step 11 |
| a new output differs from the reference (step 7) | find the cause: a difference no logged fix explains is a problem of the change; log it and fix it |
| a `>` line from the diff of step 10: a test fails that passed in step 4 | find the cause in the change and fix it before step 11 |
| the user asks for changes (step 11) | step 6 |
| the user declines the change (step 11) | `references/variants.md` |
| `STATE=FIX_ADDED FIX=… FILE=…` (step 12) | commit |
| `fatal: Not possible to fast-forward` (exit 128, step 13) | the installed package moved since step 3: `references/variants.md` |
| `STATE=MINE …`, `STATE=ALREADY_MINE …` (exit 4) or `STATE=NO_SKILL …` (exit 3, step 13) | `references/variants.md`, make it mine |
| `CLOSED …` lines and `STATE=SWEPT …` (step 14) | each `CLOSED` line is a problem the change fixed, now closed; check the log |
| `STATE=CLEAN` (step 14) | step 15 |
| `STALE …` lines (exit 6, step 14) | act on each as skill-feedback's Results say, then check again |
| `STATE=OLD_LAYOUT … NEXT=…` (exit 7) | run the `migrate` command it names, then the step again |
| exit 2 and a usage line or `ERROR:` | fix the command, the path or the file as the line says |

## Options

| option | default | meaning |
|---|---|---|
| `--against <old_skill_md>` | — | also list what of the old SKILL.md the new one and its references lack: options, file names, status words, exit codes, numbers outside step numbers, `molagent.json` keys, capital words of code, capital phrases a script prints, the defaults of options both have, Results rows by their status words and exit codes, and conditions that open a step |
| `--accept=<token>,<token>` | — | items the user agreed to drop; may be given more than once |

## Outputs

| file | content |
|---|---|
| `<work_dir>/packs/<field>/<pack>/<name>/SKILL.md` | the instructions |
| `<work_dir>/packs/<field>/<pack>/<name>/references/<topic>.md` | details needed only in some runs |
| `<work_dir>/FIXES.md` | the logged problems this and earlier changes fixed, one row per fix |
| `<work_dir>/test/skills/<name>/check.mjs` | the permanent checks, one per fixed problem of a script |
| `<test_dir>/inputs/`, `harness/`, `report.md` | the test files, the test scripts and the one-page report |
| the commit on branch `skill/<name>` | the change, ready to merge or to send |

## Limits

| cannot do | use instead |
|---|---|
| log a problem with a skill | skill-feedback |
| run the skill being changed | that skill itself |
