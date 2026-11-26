# skill-standard: sharpen a skill

A skill is sharp when a full test run over varied inputs finds no new problem in it. Test in `<task_dir>/test_folder/<name>/`.

## Inputs to test with

| kind | examples |
|---|---|
| the users' own files | the project's structures, logs and data files the skill will meet |
| the package's examples | `skills/<name>/examples/` and the examples of the skills that call it |
| made on purpose | every option value; small, large and empty inputs; every element, charge and isotope the skill claims; files written by other programs; the limits of the formats (field widths, counts, frames) |

## What to compare with

Every claim of the skill gets an independent check: a second program that reads or computes the same thing (OpenBabel, RDKit, ASE, MDAnalysis, pymatgen, LAMMPS, Gaussian), a value worked out by hand, or the skill's own output read back by a separate script. A check that uses the skill's own code to judge the skill proves nothing.

## The test script

One script runs every input through every case, compares, and writes one line per result: input, case, pass or fail, the difference. It runs as a batch job and is run again in full after each round of fixes.

## Each failure

| the failure is | then |
|---|---|
| a problem of the skill: a script fails, gives a wrong result, or the SKILL.md says something false or unclear | log it with skill-feedback at once, fix it, run the test again |
| a limit of the program compared with (it cannot read a valid file, it reorders atoms) | note it in the test report; the skill stays as it is |
| a mistake of the test script | fix the test script |
| an input that is itself broken | keep it when the skill must refuse it clearly; else drop it |

Stop when a full run finds no new problem of the skill. Keep the last report with the test folder, and record the fixed problems with `skill_feedback.py fixed` when the change is committed (step 12).
