# skill-standard: other forms of some steps

## A change that starts from another skill's branch (step 3)

The working copy starts from `skill/<other_name>`; step 13 delivers the two changes in that order.

```bash
git -C $MOLAGENT_PKG_ROOT worktree add <work_dir> -b skill/<name> skill/<other_name> && ln -s $MOLAGENT_PKG_ROOT/node_modules <work_dir>/node_modules
```

## The package tests with `runner.mode` `local` (steps 4 and 10)

The same script in the shell. It runs `node --experimental-strip-types test/acceptance.mjs` and `node test/skills/run.mjs` in `<work_dir>`; step 10 writes `after.txt` in place of `baseline.txt`.

```bash
mkdir -p <test_dir>/runs && bash $MOLAGENT_PKG_ROOT/skills/skill-standard/scripts/pkgtests.sh <work_dir> <test_dir>/runs/baseline.txt; echo "EXIT=$?"
```

## A pull request or a patch (step 13)

Push the branch to your own fork and open a pull request on GitHub, or write a patch file and send it to the maintainers:

```bash
git -C <work_dir> format-patch -1 -o <work_dir>/..
```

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
