---
name: skill-standard
description: Create a new skill or change an existing one so that it follows the package's skill standard, gives the old version's results unless a logged fix changes them, passes the checker and loses nothing of the old version. Use when the user says make a new skill, change a skill, fix a skill, standardize or rewrite a SKILL.md, improve a skill from its problem log, or check a skill. Not for logging a problem with a skill (use skill-feedback).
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
| delivery: merge and push (package maintainers) or pull request (everyone else) | user | — |

## Steps

1. Read `references/standard.md`. Every rule in it applies to the new SKILL.md.
2. Read the problems logged for the skill; the change fixes the open ones the user wants fixed.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/scripts/skill_feedback.py summary <name>
   ```

3. Make the working copy on its own branch, with the installed `node_modules` linked in for the tests. `pi update` resets the installed package, so all work happens in the copy.

   ```bash
   git -C $MOLAGENT_PKG_ROOT worktree add <work_dir> -b skill/<name> && ln -s $MOLAGENT_PKG_ROOT/node_modules <work_dir>/node_modules
   ```

   A change that needs another skill's change that is not merged yet starts from that skill's branch: add `skill/<other_name>` at the end of the `worktree add` command, and deliver the two in that order in step 13.
4. Run the package tests once before any change and keep the list of failing tests. They take about two minutes: on a cluster, run them as a batch job, and wait for it to finish before step 5, since the tests read the working copy.

   ```bash
   cd <work_dir> && node --experimental-strip-types test/acceptance.mjs; node test/skills/run.mjs
   ```

5. Keep the old version for the comparisons, in `<test_dir>/runs/`: the old SKILL.md, and the old skill's outputs on the test set in `runs/reference/` (`references/sharpen.md`).

   ```bash
   mkdir -p <test_dir>/runs && git -C <work_dir> show HEAD:skills/<name>/SKILL.md > <test_dir>/runs/old_SKILL.md
   ```

6. Write `<work_dir>/skills/<name>/SKILL.md` in the form of the standard; details needed only in some runs go to `references/`. Change a script only for a logged problem, after the user agrees, and keep the old behaviour unless the new one is shown to be better (`references/sharpen.md`). A new skill also gets its line in `<work_dir>/extension/env-check.ts` → `SKILL_REQUIREMENTS`.
7. Test until a full run finds no new problem, as `references/sharpen.md` describes: the new skill's outputs equal the reference except where a logged fix changes them; log each problem found at once, with `--found test`; give each fixed problem of a script a permanent check in `<work_dir>/test/skills/<name>/check.mjs`.
8. Check the form:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/skill-standard/scripts/skill_check.py <work_dir>/skills/<name>
   ```

9. For a change, check that nothing is lost. Pass a token to `--accept=` only after the user agreed to drop it.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/skill-standard/scripts/skill_check.py <work_dir>/skills/<name> --against <test_dir>/runs/old_SKILL.md
   ```

10. Run the package tests again as in step 4. The failing tests must be the same as before, or fewer.
11. Write `<test_dir>/report.md`, one page: what changes, the tests and their results, what testing found. Show it to the user with the change, and wait for the answer:

    ```bash
    git -C <work_dir> diff
    ```

12. Record the logged problems the change fixes (skip when it fixes none), then commit:

    ```bash
    python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/scripts/skill_feedback.py fixed <name> --package <work_dir> --ids <id>,<id> --error "<error_text>" --change "<change_text>"
    ```

    ```bash
    git -C <work_dir> add -A && git -C <work_dir> commit -m "<name>: <change_text>"
    ```

13. Deliver the change. Maintainers merge it into the installed package and push:

    ```bash
    git -C $MOLAGENT_PKG_ROOT merge --ff-only skill/<name> && git -C $MOLAGENT_PKG_ROOT push
    ```

    Everyone else pushes the branch to their own fork and opens a pull request on GitHub, or writes a patch file and sends it to the maintainers:

    ```bash
    git -C <work_dir> format-patch -1 -o <work_dir>/..
    ```

14. Maintainers, once the change is live: run `summary <name>`, which marks the problems fixed; close each with its proof: its permanent check, or for a SKILL.md problem the step that now says it right; then check the skill's log.

    ```bash
    python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/scripts/skill_feedback.py close <id> --reason verified --proof "<proof>"
    ```

    ```bash
    python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/scripts/skill_feedback.py check <name>
    ```

15. Remove the working copy, the branch and the test runs; `<test_dir>/inputs/`, `harness/` and `report.md` stay:

    ```bash
    git -C $MOLAGENT_PKG_ROOT worktree remove <work_dir> && git -C $MOLAGENT_PKG_ROOT branch -D skill/<name> && rm -rf <test_dir>/runs
    ```

## Results

| printed | next action |
|---|---|
| `VERDICT=PASS` | go to the next step |
| `VERDICT=FAIL` and `FAIL` lines | fix each line, then run the check again |
| `lost` lines | put each item back, or ask the user whether to drop it and add the dropped ones to `--accept=` |
| `stale` lines | nothing: the item is in no script, so dropping it is right |
| `changed default` lines | ask the user; keep the old default unless the scripts changed it |
| `accepted` lines | show the list to the user with the change in step 11 |
| a new output differs from the reference (step 7) | find the cause: a difference no logged fix explains is a problem of the change; log it and fix it |
| a package test fails that passed in step 4 | find the cause in the change and fix it before step 11 |
| `STATE=CLEAN` (step 14) | step 15 |
| `STALE …` lines (exit 6, step 14) | act on each as skill-feedback's Results say, then check again |
| exit 2 | a path in the command is wrong: fix it |

## Options

| option | default | meaning |
|---|---|---|
| `--against <old_skill_md>` | — | also list what the new SKILL.md lacks compared with the old one |
| `--accept=<token>,<token>` | — | items the user agreed to drop; may be given more than once |

## Outputs

| file | content |
|---|---|
| `<work_dir>/skills/<name>/SKILL.md` | the instructions |
| `<work_dir>/skills/<name>/references/<topic>.md` | details needed only in some runs |
| `<work_dir>/skills/<name>/fixes.md` | the logged problems this and earlier changes fixed |
| `<work_dir>/test/skills/<name>/check.mjs` | the permanent checks, one per fixed problem of a script |
| `<test_dir>/inputs/`, `harness/`, `report.md` | the test files, the test scripts and the one-page report |
| the commit on branch `skill/<name>` | the change, ready to merge or to send |

## Limits

| cannot do | use instead |
|---|---|
| log a problem with a skill | skill-feedback |
| rewrite a working script beyond a logged problem | ask the user; add a driver script on top |
| run the skill being changed | that skill itself |
