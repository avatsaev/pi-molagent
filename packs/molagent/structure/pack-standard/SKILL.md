---
name: pack-standard
description: Add or change a field or a pack, and check the structure of fields and packs - the user's own pack for a program no pack covers (find it as init does, check that it starts where the jobs run, write its tools file, config key and README), an own pack for a group of the user's skills, a skill joining an own pack, a field or pack of the package in a development copy. Use when the user says make a pack, add my program to molagent, add this skill to my pack, add a field, or check the packs. Not for a program a pack covers (read that pack's README) or a change of a skill (use skill-standard).
---

# pack-standard

Writes the user's own pack into the agent folder, where no package update touches it, after the user's yes at each step, and checks the structure of the fields and packs.

## Inputs

| input | from | default |
|---|---|---|
| the program, or the kind of work, the pack is for | user | — |
| `<id>`: the program's id, lowercase letters, digits and single hyphens | user | the program's name in lowercase |
| the program's commands, module names, check command, version line and install routes, from its official documentation | user | — |
| `<licence>`: `free`, `free-registration` or `commercial` | user | — |
| `<field>`/`<pack>`: where the pack goes | user | `<field>` picked from the `fields` list, `<pack>` the `<id>` |
| `<about>`: one line saying what the pack covers, the first line of its README | user | — |
| account, partition and qos of the check job | config | `runner.slurm.account`, `runner.slurm.default_partition`, `runner.slurm.qos` |

## Steps

1. Ask the user what the pack is for, and wait for the answer. A program: step 2. A group of the user's skills with no program: step 9. A skill to add to an own pack: step 10. A field or a pack of the package: step 11. A check of the structure: step 12. For a program, check that no pack covers it:

   ```bash
   node $MOLAGENT_SKILLS/pack-standard/scripts/pack_standard.mjs covered <program>
   ```
2. Read the program's official documentation for its command names, its version command and the line that prints the version, and its install routes. Write the install routes into `<agent_dir>/molagent/pack-standard/<id>/install.md`: each route with its page, its commands and the key it sets, for the user to follow. Ask the user for what the documentation does not give. Then write the tools file:

   ```bash
   node $MOLAGENT_SKILLS/pack-standard/scripts/pack_standard.mjs draft --id <id> --name "<program_name>" --licence <licence> --commands <cmd>,<cmd> --modules <prefix> --check "{exe} <version_args>" --version "<regex>" --install <agent_dir>/molagent/pack-standard/<id>/install.md
   ```
3. Find the program: the config, PATH, the modules, the conda environments and the job scripts of `<agent_dir>/molagent/site/`. Ask the user before reading the job scripts under the home folder (`--home`) or a folder the user names (`--folder <dir>`).

   ```bash
   node $MOLAGENT_SKILLS/pack-standard/scripts/pack_standard.mjs find --id <id>
   ```
4. Check that it starts. With `STATE=ASK_JOB`, ask "May molagent submit one batch job (<REQUEST>) that only runs the check line `<CHECK_LINE>` of <program_name>?", with the whole `CHECK_LINE`, and wait; after a yes, run the command again with `--submit`.

   ```bash
   node $MOLAGENT_SKILLS/pack-standard/scripts/pack_standard.mjs check --id <id>
   ```
5. Ask the user the pack's field with ask_user_question: the `FIELD` lines in their order (the shipped fields first, then the user's own), then a new field, and wait for the answer.

   ```bash
   node $MOLAGENT_SKILLS/pack-standard/scripts/pack_standard.mjs fields
   ```
6. Ask the user for `<about>`. Show the `CHECK` lines and what goes where: the tools file `<agent_dir>/molagent/packs/<field>/<pack>/tools/<id>.md`, the manifest `pack.json` and the `README.md` next to `tools/`, and the config key of the check that passed. Ask which passing check to keep and wait for a yes; then write the pack:

   ```bash
   node $MOLAGENT_SKILLS/pack-standard/scripts/pack_standard.mjs write --id <id> --field <field> --pack <pack> --about "<about>" --place <n>
   ```
7. For each `CONFIG <key>=<value>` line, write the key with the tool molagent_config_write: the question asked in step 6, the user's answer, and the `SOURCE` of the line as its source. The user confirms each in molagent's dialog.
8. Tell the user to run `/reload`: the session then names the pack under its field, and `/molagent:doctor` shows the program under "Your own packs". Report the files written and the keys set; then stop.
9. A pack with no program: ask the field (step 5), the pack's name and `<about>`, and wait for a yes; then write it, and go on as step 8 says:

   ```bash
   node $MOLAGENT_SKILLS/pack-standard/scripts/pack_standard.mjs pack --field <field> --pack <pack> --about "<about>" --title "<title>"
   ```
10. A skill joins an own pack: the skill is in `<agent_dir>/skills/<name>/` and passes skill-standard's checker; a new one is written with skill-standard first. Check the name, then add it; molagent lists the pack's skills when its README is read.

    ```bash
    node $MOLAGENT_SKILLS/pack-standard/scripts/pack_standard.mjs name <name>
    ```

    ```bash
    node $MOLAGENT_SKILLS/pack-standard/scripts/pack_standard.mjs add-skill --pack <field>/<pack> --name <name>
    ```
11. A field or a pack of the package changes only in a development copy of the package (`<copy>`), as skill-standard changes a skill. A field is an entry of `<copy>/catalog.json` (`id`, `title`, `folder`) and the folder `<copy>/packs/<field>/`. A pack is a folder `<copy>/packs/<field>/<pack>/` with a `README.md`: a `# <title>` line, one line saying what the pack covers, the pack's rules, and the line `<the skills of this pack, with what each does, added by molagent when this file is read>`; its skills are folders in it. Show the user the changes and wait for a yes; then check the copy (step 12, with `--root <copy>`).
12. Check the structure: the package molagent runs from and the user's own packs, or a development copy with `--root`. Report each `PROBLEM` line; fix one only after the user's yes.

    ```bash
    node $MOLAGENT_SKILLS/pack-standard/scripts/pack_standard.mjs structure
    ```

## Results

| printed | next action |
|---|---|
| `STATE=NOT_COVERED` (step 1) | step 2 |
| `STATE=COVERED ID=… GUIDE=…` or `STATE=COVERED SKILL=…` (exit 3, step 1) | a shipped pack has it: read that pack's README, and stop here |
| `STATE=MINE ID=… PACK=…` (exit 5, steps 1, 2, 6) | the user's own pack has it: its README; stop here |
| `STATE=SHIPPED ID=…` (exit 4, steps 2, 6) | the package has a tools file of this id: the README of its pack; stop here |
| `STATE=SHIPPED PACK=…` (exit 4, steps 6, 9, 10) | the package has this pack: the user's own rules for it go into its own README through rules-standard; ask for another pack name for a pack of the user's |
| `STATE=DRAFTED FILE=… KEYS=…` | step 3 |
| `PROBLEM` lines and `STATE=BAD_DRAFT` (exit 1) | fix the value each line names, run step 2 again |
| `STATE=NO_DRAFT` (exit 3) | step 2 first |
| `PLACE` lines and `STATE=FOUND` | show the places; step 4 |
| `STATE=LOOK_IN_JOB` | nothing on this machine; the check job looks on a compute node; step 4 |
| `STATE=NOT_FOUND` (exit 3) | tell the user the places looked at and the install routes of `install.md`; ask for the path, and stop until the user has it |
| `STATE=NO_PLACES` (exit 3) | step 3 first |
| `STATE=ASK_JOB REQUEST=…` and `CHECK_LINE=…` | ask the question of step 4 |
| `CHECK` lines and `STATE=PASSED N=…` | step 5 |
| `STATE=FAILED` (exit 3) | show each `WHY`; ask the user for another place, and run steps 3 and 4 again |
| `STATE=NO_CHECK WHY=…` (exit 3) | tell the user the reason; a check needs a machine where the jobs run or a partition in `runner.slurm.default_partition` |
| `JOB=… DIR=…` then `STATE=WAITING JOB=…` (exit 6) | the job is queued; later run `result --id <id>` and read it as step 4 |
| `FIELD <field> SHIPPED <title>`, `FIELD <field> MINE`, `FIELD_NEW` and `STATE=FIELDS` (step 5) | the options of the field question, in this order |
| `STATE=NOT_CHECKED` (exit 3, step 6) | no passing check with that number: step 4 |
| `PROBLEM` lines and `STATE=BAD_PACK` (exit 1, steps 6, 9) | nothing was written: fix the value each line names (`--about`, `--title`, or the draft in step 2), run the step again |
| `TOOLS=`, `PACK=`, `README=`, `CONFIG` lines and `STATE=WRITTEN` (step 6) | step 7 |
| `PACK=`, `README=` and `STATE=WRITTEN` (step 9) | step 8 |
| `STATE=EXISTS DIR=…` (exit 5, step 9) | the pack is there: its README; ask for another name, or add to it (step 10) |
| `STATE=WRITE_FAILED WHY=…` (exit 1) | nothing stays written: tell the user the reason, run the step again |
| `PROBLEM` lines or `VERDICT=FAIL` and `STATE=WRITTEN_WITH_PROBLEMS` (exit 1) | fix each line in the file it names, then `/reload` |
| `STATE=FREE` (step 10) | `add-skill` |
| `STATE=TAKEN NAME=…` (exit 5) | `<agent_dir>/skills/<name>` exists: for a new skill ask the user for another name; for that skill, `add-skill` |
| `STATE=SHIPPED NAME=…` (exit 4, step 10) | a shipped skill has this name; a change of a shipped skill goes through skill-standard, make it mine |
| `STATE=BAD_NAME` (exit 2, step 10) | lowercase letters, digits and single hyphens: ask for another name |
| `STATE=ADDED NAME=… PACK=…` (step 10) | the skill is in the pack; `/reload` |
| `STATE=NO_PACK`, `STATE=NO_SKILL` (exit 3) or `STATE=BAD_SKILL` (exit 1, step 10) | the pack or the skill folder is not there, or the skill fails skill-standard's checker: fix it, run step 10 again |
| `PROBLEM` lines and `STATE=PROBLEMS N=…` (exit 1, step 12) | report each; fix one after the user's yes, then run step 12 again |
| `STATE=OK` (step 12) | the structure is as it should be |
| exit 2 and `ERROR:` with a usage line | fix the command as the line says |

## Options

| option | default | meaning |
|---|---|---|
| `--runs job\|here` | `job` | `job`: the program runs inside batch jobs, so on a login node it need not be there |
| `--modules <prefix>,<prefix>` | none | the module names it comes in; leave out when it has no module |
| `--home` | — | also read the job scripts under the home folder, after the user's yes |
| `--folder <dir>` | — | also read the job scripts of this folder; may be given more than once |
| `--submit` | — | submit the check job, after the user's yes |
| `--wait <s>` | `180` | seconds to wait for the check job |
| `--place <n>` | `1` | the passing check whose place goes into the config |
| `--title <text>` | the pack's name | the title of a pack's README (step 9) |
| `--root <dir>` | the package molagent runs from | the development copy of the package to check (step 12); the user's own packs are checked only without it |
| `--agent <dir>` | `$PI_CODING_AGENT_DIR`, else `~/.pi/agent` | the agent folder |

## Outputs

| file | content |
|---|---|
| `<agent_dir>/molagent/packs/<field>/<pack>/README.md` | what the pack covers, for a program whether it is set up and the work no skill does yet, and the line where molagent adds the pack's skills |
| `<agent_dir>/molagent/packs/<field>/<pack>/tools/<id>.md` | the program: its keys, commands, modules, check and version line, and the sections Find, Check, Install and Config |
| `<agent_dir>/molagent/packs/<field>/<pack>/pack.json` | the manifest: `pack`, `field`, `name`, `skills`, `made_by`, `date` |
| `<agent_dir>/molagent/pack-standard/<id>/` | the work folder: the draft, `install.md`, the places found, the check's `plan.json`, `check.sh`, `job.out` and `result.json` |

## Limits

| cannot do | use instead |
|---|---|
| install or build a program | the install routes of its tools file, by the user |
| replace a program a shipped pack covers | that pack's README |
| change a skill, shipped or the user's | skill-standard |
| change a field or a pack of the package molagent runs from | a development copy of the package (step 11) |
