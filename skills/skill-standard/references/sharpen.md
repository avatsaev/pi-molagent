# skill-standard: test a skill

A skill is ready when a full test run over varied inputs finds no new problem in it, and the new version gives the old version's results except where a logged fix changes them.

## The test folder

Everything of one skill's tests lives in `<task_dir>/test_folder/<name>/`:

| path | content |
|---|---|
| `inputs/` | the test files: copies, never the user's originals |
| `harness/` | the test scripts |
| `runs/reference/` | the old skill's outputs (step 5) |
| `runs/run1/`, `runs/run2/`, … | the output of each full test run |
| `runs/old_SKILL.md` | the old SKILL.md (step 5) |
| `report.md` | one page: what changes, the tests and their results, what testing found |

`<task_dir>/test_folder/common/` holds what all skills share, such as the batch-job scripts. After delivery, only `inputs/`, `harness/` and `report.md` stay.

## Inputs to test with

| kind | examples |
|---|---|
| the users' own files | the project's structures, logs and data files the skill will meet |
| the package's examples | `skills/<name>/examples/` and the examples of the skills that call it |
| made on purpose | every option value; small, large and empty inputs; every element, charge and isotope the skill claims; files written by other programs; the limits of the formats (field widths, counts, frames) |

## Reference outputs

Before any change, run the old skill on every input: its scripts at `HEAD`, called the way the old SKILL.md calls them. Keep the outputs in `runs/reference/`. After the change, run the new skill the way the new SKILL.md calls it, on the same inputs, and compare: files byte for byte, or field by field where a file holds a time or a path. Every difference is the effect of a logged fix, named in `report.md`, or a problem of the change.

## Old and new behaviour

1. A script changes only for a logged problem that a real input shows and an independent check confirms.
2. The old and the new script run on the same inputs; every difference in their results comes from the fix.
3. A second independent check shows that the new result is right.
4. When the new result is not clearly better, the old behaviour stays: close the problem as `not-a-problem`, with the reason as its proof.

## What to compare with

Every claim of the skill gets an independent check: a second program that reads or computes the same thing (OpenBabel, RDKit, ASE, MDAnalysis, pymatgen, LAMMPS, Gaussian), a value worked out by hand, or the skill's own output read back by a separate script. A check that uses the skill's own code to judge the skill proves nothing.

## The test script

One script runs every input through every case, compares, and writes one line per result: input, case, pass or fail, the difference. It runs as a batch job and is run again in full after each round of fixes.

## Each failure

| the failure is | then |
|---|---|
| a problem of the skill: a script fails, gives a wrong result, or the SKILL.md says something false or unclear | log it with skill-feedback at once (`--found test` while the change is not live), fix it, run the test again |
| a limit of the program compared with (it cannot read a valid file, it reorders atoms) | note it in the report; the skill stays as it is |
| a mistake of the test script | fix the test script |
| an input that is itself broken | keep it when the skill must refuse it clearly; else drop it |

Stop when a full run finds no new problem of the skill.

## Permanent checks

Each fixed problem of a script gets a check in `test/skills/<name>/check.mjs`: a short test that fails on the old behaviour and passes with the fix, with the problem's id in its description. It uses `test/skills/lib.mjs` (`check`, `assert`, `run`, `tempDir`, `report`), writes only into temporary folders and removes them. `node test/skills/run.mjs` runs the checks of every skill, `node test/skills/run.mjs <name>` those of one. The proof of a verified problem names its check; for a problem of the SKILL.md text, the step that now says it right.
