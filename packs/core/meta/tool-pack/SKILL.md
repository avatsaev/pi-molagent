---
name: tool-pack
description: Make the user's own pack for a program no pack of molagent covers - find it as init does, check that it starts where the jobs run, write its tools file, its config key and the pack's entry skill; later make each task the user repeats a skill of that pack. Use when the user works with a program molagent has no skill for, says add my program to molagent, make a pack for it, set it up for molagent, or make this task a skill of my pack. Not for a program molagent covers (LAMMPS, Gaussian, LigParGen, Open Babel, VMD - use its entry skill or init) or a change of a shipped skill (use skill-standard).
---

# tool-pack

Writes the user's own pack of one program, after the user's yes at each step, into the agent folder, where no package update touches it.

## Inputs

| input | from | default |
|---|---|---|
| the program and the task the user does with it | user | — |
| `<id>`: the program's id, lowercase letters, digits and single hyphens | user | the program's name in lowercase |
| the program's commands, module names, check command, version line and install routes, from its official documentation | user | — |
| `<licence>`: `free`, `free-registration` or `commercial` | user | — |
| `<field>`/`<pack>`: where the pack goes | user | `<field>` picked from the `fields` list, `<pack>` the `<id>` |
| account, partition and qos of the check job | config | `runner.slurm.account`, `runner.slurm.default_partition`, `runner.slurm.qos` |

## Steps

1. Ask the user which program and which task, and wait for the answer. Check that no pack covers it:

   ```bash
   node $MOLAGENT_SKILLS/tool-pack/scripts/tool_pack.mjs covered <program>
   ```
2. Read the program's official documentation for its command names, its version command and the line that prints the version, and its install routes. Write the install routes into `<agent_dir>/molagent/tool-pack/<id>/install.md`: each route with its page, its commands and the key it sets, for the user to follow. Ask the user for what the documentation does not give. Then write the tools file:

   ```bash
   node $MOLAGENT_SKILLS/tool-pack/scripts/tool_pack.mjs draft --id <id> --name "<program_name>" --licence <licence> --commands <cmd>,<cmd> --modules <prefix> --check "{exe} <version_args>" --version "<regex>" --install <agent_dir>/molagent/tool-pack/<id>/install.md
   ```
3. Find the program: the config, PATH, the modules, the conda environments and the job scripts of `<agent_dir>/molagent/site/`. Ask the user before reading the job scripts under the home folder (`--home`) or a folder the user names (`--folder <dir>`).

   ```bash
   node $MOLAGENT_SKILLS/tool-pack/scripts/tool_pack.mjs find --id <id>
   ```
4. Check that it starts. With `STATE=ASK_JOB`, ask "May molagent submit one batch job (<REQUEST>) that only runs the check line `<CHECK_LINE>` of <program_name>?", with the whole `CHECK_LINE`, and wait; after a yes, run the command again with `--submit`.

   ```bash
   node $MOLAGENT_SKILLS/tool-pack/scripts/tool_pack.mjs check --id <id>
   ```
5. Ask the user the pack's field with ask_user_question: the `FIELD` lines in their order (the shipped fields first, then the user's own), then a new field, and wait for the answer.

   ```bash
   node $MOLAGENT_SKILLS/tool-pack/scripts/tool_pack.mjs fields
   ```

   Show the user the `CHECK` lines and what goes where: the tools file `<agent_dir>/molagent/packs/<field>/<pack>/tools/<id>.md`, the manifest `pack.json` next to `tools/`, the entry skill `<agent_dir>/skills/<id>/SKILL.md`, and the config key of the check that passed. Ask which passing check to keep and wait for a yes; then write the pack:

   ```bash
   node $MOLAGENT_SKILLS/tool-pack/scripts/tool_pack.mjs write --id <id> --field <field> --pack <pack> --task "<task>" --place <n>
   ```
6. For each `CONFIG <key>=<value>` line, write the key with the tool molagent_config_write: the question asked in step 5, the user's answer, and the `SOURCE` of the line as its source. The user confirms each in molagent's dialog.
7. Tell the user to run `/reload`: the session then lists the entry skill `<id>`, and `/molagent:doctor` shows the program under "Your own packs". Report the files written and the keys set; then stop.
8. Later, for a task the user does again and again with the program: ask for the skill's name and check it. The skill is written with skill-standard as a skill of the user's own pack, into `<agent_dir>/skills/<name>/`, its scripts calling the core skills' scripts for the steps they own; then it joins the pack:

   ```bash
   node $MOLAGENT_SKILLS/tool-pack/scripts/tool_pack.mjs name <name>
   ```

   ```bash
   node $MOLAGENT_SKILLS/tool-pack/scripts/tool_pack.mjs add-skill --pack <field>/<pack> --name <name> --task "<task>"
   ```

## Results

| printed | next action |
|---|---|
| `STATE=NOT_COVERED` (step 1) | step 2 |
| `STATE=COVERED ID=… GUIDE=…` or `STATE=COVERED SKILL=…` (exit 3, step 1) | a shipped pack has it: read the entry skill of its pack, or the skills the line names, and stop here |
| `STATE=MINE ID=… PACK=…` (exit 5, steps 1, 2, 5) | the user's own pack has it: its entry skill `<id>`; stop here |
| `STATE=SHIPPED ID=…` (exit 4, steps 2, 5) | the package has a tools file of this id: its entry skill; stop here |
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
| `STATE=NOT_CHECKED` (exit 3, step 5) | no passing check with that number: step 4 |
| `STATE=TAKEN NAME=…` (exit 5) | `<agent_dir>/skills/<name>` exists: ask the user for another name |
| `STATE=SHIPPED NAME=…` (exit 4, steps 2, 5, 8) | a shipped skill has this name; a change of a shipped skill goes through skill-standard, make it mine; ask for another name |
| `STATE=BAD_NAME` (exit 2, step 8) | lowercase letters, digits and single hyphens: ask for another name |
| `STATE=FREE` (step 8) | write the skill with skill-standard, then `add-skill` |
| `TOOLS=`, `PACK=`, `SKILL=`, `CONFIG` lines and `STATE=WRITTEN` | step 6 |
| `PROBLEM` lines and `STATE=BAD_ENTRY` (exit 1, step 5) | nothing was written: fix the value each line names (`--task`, or the draft in step 2), run step 5 again |
| `STATE=WRITE_FAILED WHY=…` (exit 1) | nothing stays written: tell the user the reason, run step 5 again |
| `PROBLEM` lines or `VERDICT=FAIL` and `STATE=WRITTEN_WITH_PROBLEMS` (exit 1) | fix each line in the file it names, then `/reload` |
| `STATE=ADDED NAME=… PACK=…` (step 8) | the skill is in the pack and in the entry skill's table; `/reload` |
| `STATE=NO_PACK`, `STATE=NO_SKILL` (exit 3) or `STATE=BAD_SKILL` (exit 1, step 8) | the pack or the skill folder is not there, or the skill fails skill-standard's checker: fix it, run step 8 again |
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
| `--agent <dir>` | `$PI_CODING_AGENT_DIR`, else `~/.pi/agent` | the agent folder |

## Outputs

| file | content |
|---|---|
| `<agent_dir>/molagent/packs/<field>/<pack>/tools/<id>.md` | the program: its keys, commands, modules, check and version line, and the sections Find, Check, Install and Config |
| `<agent_dir>/molagent/packs/<field>/<pack>/pack.json` | the manifest: `pack`, `field`, `name`, `skills`, `made_by`, `date` |
| `<agent_dir>/skills/<id>/SKILL.md` | the entry skill of the pack |
| `<agent_dir>/molagent/tool-pack/<id>/` | the work folder: the draft, `install.md`, the places found, the check's `plan.json`, `check.sh`, `job.out` and `result.json` |

## Limits

| cannot do | use instead |
|---|---|
| install or build a program | the install routes of its tools file, by the user |
| replace a program a shipped pack covers | that pack's entry skill |
| change a shipped skill | skill-standard, make it mine |
