# skill-standard: other forms of some steps

## A change that starts from another skill's branch (step 3)

The working copy starts from `skill/<other_name>`; step 13 delivers the two changes in that order.

```bash
git -C $MOLAGENT_PKG_ROOT worktree add <work_dir> -b skill/<name> skill/<other_name> && ln -s $MOLAGENT_PKG_ROOT/node_modules <work_dir>/node_modules
```

## The package tests with `runner.mode` `local` (steps 4 and 10)

The same script in the shell. It runs `node --experimental-strip-types test/acceptance.mjs` and `node test/skills/run.mjs` in `<work_dir>`; step 10 writes `after.txt` in place of `baseline.txt`.

```bash
mkdir -p <test_dir>/runs && bash $MOLAGENT_SKILLS/skill-standard/scripts/pkgtests.sh <work_dir> <test_dir>/runs/baseline.txt; echo "EXIT=$?"
```

## A pull request or a patch (step 13)

Push the branch to your own fork and open a pull request on GitHub, or write a patch file and send it to the maintainers:

```bash
git -C <work_dir> format-patch -1 -o <work_dir>/..
```

## An own version, for this user only: make it mine (step 13)

The changed skill becomes the user's local version, `<agent folder>/skills/<name>-local/` (the agent folder is `$PI_CODING_AGENT_DIR`, else `~/.pi/agent`), its SKILL.md named `<name>-local`, with `.molagent-base.json`: the package version and commit, the hash of the shipped folder, the date. The shipped skill stays as it is. pi uses the local version in place of the shipped skill after `/reload`, and other skills reach it at `$MOLAGENT_SKILLS/<name>` and `$MOLAGENT_SKILLS/<name>-local`. Its log is `<log>/<name>-local/`, empty at the start: every later problem, run and Yes of the skill goes there. After a package update that changes the shipped skill, yours stays in use and the first session names the switch command (`node $MOLAGENT_PKG_ROOT/lib/user_skills.mjs use <name> package` for the shipped skill, `use <name> local` for yours; `ours` and `mine` are the same words). Without `--from` the local version is a copy of the shipped folder, for the user to change by hand.

```bash
node $MOLAGENT_PKG_ROOT/lib/user_skills.mjs mine <name> --from <work_dir>/packs/<field>/<pack>/<name>
```

Then record the logged problems of `<name>` the change fixes in the local version's own `FIXES.md`, and close them: each moves to `done/` of `<log>/<name>/`, its `fixed_by` the row of `<agent folder>/skills/<name>-local/FIXES.md`.

```bash
python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py fixed <name> --own <agent_folder>/skills/<name>-local --ids <id>,<id> --error "<error_text>" --change "<change_text>" && python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py sweep <name>
```

| printed | next action |
|---|---|
| `STATE=MINE NAME=… DIR=… HASH=…` | tell the user the folder `DIR` and to run `/reload`; then the fixes above; then step 15 |
| `STATE=FIX_ADDED FIX=… FILE=…`, `CLOSED …` lines and `STATE=SWEPT …` | report the closed problems; step 15 |
| `STATE=ALREADY_MINE NAME=… DIR=… BASE=…` (exit 4) | the user has an own version already (`BASE=unknown`: copied by hand); ask whether to put the change into `DIR` by hand or to stop |
| `STATE=NO_SKILL NAME=… PACKAGE=…` (exit 3) | the package ships no skill of that name: a new skill of the user's own takes the own-skill route |
| `ERROR: …` (exit 1) | show the message to the user; nothing was made |

## A new skill of the user's own: the own-skill route

A new skill of the user's own is written into `<agent folder>/skills/<name>/`, tested on real cases (the chat's, the user's files) and checked by the form check, with no working copy of the package, no package tests and no merge. The steps of SKILL.md on this route:

| step | on this route |
|---|---|
| 1, 2 | as written; `<task_dir>` holds the tests in `<test_dir>` |
| 3, 4, 5 | skipped |
| 6 | check the name (below), then write `<agent folder>/skills/<name>/SKILL.md` and its `scripts/` |
| 7 | test on the real cases as `references/sharpen.md` describes; each command of the new skill starts with `export MOLAGENT_SKILLS=<test_dir>/runs/skills;`, the view that `node $MOLAGENT_PKG_ROOT/lib/skills_view.mjs build <test_dir>/runs/skills --agent <agent folder>` writes, which links the new skill |
| 8 | as written, on `<agent folder>/skills/<name>` |
| 9, 10 | skipped |
| 11 | write `report.md`; show it with the skill's files and wait for a yes |
| 12 | skipped: a new skill has no logged problems |
| 13 | a skill tied to a program of the user's pack goes into that pack (below); any other needs no pack and is live after `/reload` |
| 14 | skipped |
| 15 | `rm -rf <test_dir>/runs` |

A new skill takes no name of a shipped skill; a change of a shipped skill is an own version (make it mine, step 13). Check the name first:

```bash
node $MOLAGENT_SKILLS/tool-pack/scripts/tool_pack.mjs name <name>
```

| printed | next action |
|---|---|
| `STATE=FREE NAME=…` | go on with step 6 |
| `STATE=SHIPPED NAME=…` (exit 4) | a shipped skill has this name: ask whether to change that skill (make it mine) or to take another name |
| `STATE=TAKEN NAME=…` (exit 5) | `<agent folder>/skills/<name>/` exists, or the name is `rules`, the problem log's name for the misses of the rules: ask for another name |
| `STATE=BAD_NAME NAME=…` (exit 2) | lowercase letters, digits and single hyphens, at most 64 characters: ask for another name |

A skill tied to a program of the user's own pack (tool-pack's pack of a program no pack covers) calls the core skills' scripts for the steps they own, and after step 8 goes into the pack:

```bash
node $MOLAGENT_SKILLS/tool-pack/scripts/tool_pack.mjs add-skill --pack <field>/<pack> --name <name> --task "<task>"
```

| printed | next action |
|---|---|
| `STATE=ADDED NAME=… PACK=…` | the pack's `pack.json` and its entry skill name the skill: tell the user to run `/reload` |
| `STATE=NO_PACK`, `STATE=NO_SKILL` (exit 3) or `STATE=BAD_SKILL` (exit 1) | the pack or the skill is not there, or the skill fails the check of step 8: fix it, run the command again |

## The installed package moved since step 3 (step 13)

Put the change on top of the installed package's branch. Then test the new base for a new baseline: run step 4 with `<test_dir>/runs/base` in place of `<work_dir>`, remove that copy, run steps 8 to 10 again, then step 13.

```bash
git -C <work_dir> rebase $(git -C $MOLAGENT_PKG_ROOT branch --show-current)
```

The new base, without the change, in a copy of its own:

```bash
git -C <work_dir> worktree add --detach <test_dir>/runs/base $(git -C $MOLAGENT_PKG_ROOT branch --show-current) && ln -s $MOLAGENT_PKG_ROOT/node_modules <test_dir>/runs/base/node_modules
```

```bash
git -C <work_dir> worktree remove --force <test_dir>/runs/base
```

A rebase that stops on a conflict names the files. Edit each so that it holds both changes, then go on:

```bash
git -C <work_dir> add -A && GIT_EDITOR=true git -C <work_dir> rebase --continue
```

To leave the change as it was before the rebase, stop it and ask the user:

```bash
git -C <work_dir> rebase --abort
```

## The user declines the change (step 11)

This keeps the whole change in `<test_dir>/declined.diff`, then deletes the working copy with every uncommitted file of the change, the branch `skill/<name>` and `<test_dir>/runs/` with the reference outputs:

```bash
git -C <work_dir> add -A && git -C <work_dir> diff --cached > <test_dir>/declined.diff && git -C $MOLAGENT_PKG_ROOT worktree remove --force <work_dir> && git -C $MOLAGENT_PKG_ROOT branch -D skill/<name> && rm -rf <test_dir>/runs
```
