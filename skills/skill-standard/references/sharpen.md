# skill-standard: test a skill

A skill is ready when a full test run over varied inputs finds no new problem in it, and the new version gives the old version's results except where a logged fix changes them.

## The test folder

Everything of one skill's tests lives in `<task_dir>/test_folder/<name>/`:

| path | content |
|---|---|
| `inputs/` | the test files: copies of the users' files, and files made on purpose |
| `harness/` | the test scripts |
| `runs/reference/` | the old skill's outputs (step 5) |
| `runs/run1/`, `runs/run2/`, … | the output of each full test run |
| `runs/old_SKILL.md` | the old SKILL.md (step 5) |
| `report.md` | one page: what changes, the tests and their results, what testing found |
| `declined.diff` | a change the user declined (`references/variants.md`) |

`<task_dir>/test_folder/common/` holds what all skills share, such as the batch-job scripts. After delivery, only `inputs/`, `harness/` and `report.md` stay.

## Inputs to test with

| kind | examples |
|---|---|
| the users' own files | the project's structures, logs and data files the skill will meet |
| the package's examples | `skills/<name>/examples/` and the examples of the skills that call it |
| made on purpose | every option value; small, large and empty inputs; every element, charge and isotope the skill claims; files written by other programs; the limits of the formats (field widths, counts, frames) |

## Reference outputs

Before any change, run the old skill on every input: its scripts at `HEAD`, called the way the old SKILL.md calls them. Keep the outputs in `runs/reference/`. After the change, run the new skill the way the new SKILL.md calls it, with `MOLAGENT_PKG_ROOT` as step 7 says, on the same inputs, and compare: files byte for byte, or field by field where a file holds a time or a path. Every difference is the effect of a logged fix, named in `report.md`, or a problem of the change.

## Old and new behaviour

A script changes for one of two reasons:

| reason | proof |
|---|---|
| a logged problem that a real input shows and an independent check confirms | the old and the new script run on the same inputs; every difference comes from the fix; a second independent check shows the new result is right |
| Reuse (`references/standard.md`): a step moves to its owner skill, scripts that always run together become one, a copied reader becomes `molio` | the old and the new code give the same output files, or the same numbers where a file holds a time or a path, on every input of the test set |

When the new result of a fix is not clearly better, the old behaviour stays: close the problem as `not-a-problem`, with the reason as its proof. A Reuse change that alters an output is a problem of the change: find the cause and fix it.

## What to compare with

Every claim of the skill gets an independent check: a second program that reads or computes the same thing (OpenBabel, RDKit, ASE, MDAnalysis, pymatgen, LAMMPS, Gaussian), a value worked out by hand, or the skill's own output read back by a separate script. A check that uses the skill's own code to judge the skill proves nothing.

## The test script

One script runs every input through every case, compares, and writes one line per result: input, case, pass or fail, the difference. Its first line is `#!` and the interpreter; it takes one word per argument and writes into the run folder it is given. It runs again in full after each round of fixes, into a new `runs/run<n>/`. With `runner.mode` `slurm` it runs as a batch job with the values of step 4:

```bash
mkdir -p <test_dir>/runs/run<n> && cp $MOLAGENT_EFFECTIVE_CONFIG <test_dir>/runs/run<n>/config.json && cd <test_dir>/harness && MOLAGENT_EFFECTIVE_CONFIG=<test_dir>/runs/run<n>/config.json <submitter> --wait --account=<account> --partition=<partition> --qos=<qos> --time=02:00:00 --output=<test_dir>/runs/run<n>/job.out <test_dir>/harness/<test_script> <test_dir>/runs/run<n>
```

With `runner.mode` `local`:

```bash
mkdir -p <test_dir>/runs/run<n> && chmod +x <test_dir>/harness/<test_script> && cd <test_dir>/harness && <test_dir>/harness/<test_script> <test_dir>/runs/run<n> > <test_dir>/runs/run<n>/job.out 2>&1
```

## Each failure

| the failure is | then |
|---|---|
| a problem of the skill: a script fails, gives a wrong result, or the SKILL.md says something false or unclear | log it with skill-feedback at once (`--found test` while the change is not live), fix it, run the test again |
| a limit of the program compared with (it cannot read a valid file, it reorders atoms) | note it in the report; the skill stays as it is |
| a mistake of the test script | fix the test script |
| an input that is itself broken | keep it when the skill must refuse it clearly; else drop it |

## Permanent checks

Each fixed problem of a script gets a check in `test/skills/<name>/check.mjs`: a short test that fails on the old behaviour and passes with the fix, with the problem's id in its description. It uses `test/skills/lib.mjs` (`check`, `assert`, `run`, `tempDir`, `report`), writes only into temporary folders and removes them. A check gives the same result on any day: it writes no fixed date that the script compares with today's. `node test/skills/run.mjs` runs the checks of every skill, `node test/skills/run.mjs <name>` those of one. The proof of a verified problem names its check; for a problem of the SKILL.md text, the step that now says it right.

A new check fails on the old code: run it once in a copy of `HEAD`, before the change is committed, with the new `check.mjs` in it. Its lines in `old_copy.txt` read `FAIL`; in `<work_dir>` they read `PASS`. Make the copy:

```bash
git -C <work_dir> worktree add --detach <test_dir>/runs/old_copy HEAD && mkdir -p <test_dir>/runs/old_copy/test/skills/<name> && cp <work_dir>/test/skills/<name>/check.mjs <test_dir>/runs/old_copy/test/skills/<name>/
```

Run the skill's checks there as a batch job, as in step 4, then remove the copy:

```bash
cp $MOLAGENT_EFFECTIVE_CONFIG <test_dir>/runs/config.json && MOLAGENT_EFFECTIVE_CONFIG=<test_dir>/runs/config.json <submitter> --wait --account=<account> --partition=<partition> --qos=<qos> --time=00:30:00 --output=<test_dir>/runs/old_copy.job.out $MOLAGENT_PKG_ROOT/skills/skill-standard/scripts/pkgtests.sh <test_dir>/runs/old_copy <test_dir>/runs/old_copy.txt <name>; git -C <work_dir> worktree remove --force <test_dir>/runs/old_copy
```

With `runner.mode` `local`:

```bash
bash $MOLAGENT_PKG_ROOT/skills/skill-standard/scripts/pkgtests.sh <test_dir>/runs/old_copy <test_dir>/runs/old_copy.txt <name>; git -C <work_dir> worktree remove --force <test_dir>/runs/old_copy
```
