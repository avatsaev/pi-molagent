---
name: rules-standard
description: Add, change or check the rules of the user's own AGENTS.md, of a project's AGENTS.md and of the user's own README of a pack in the one form of every rule file - pick each rule's home with the user (molagent.json, a skill, the user's file, a project's file, a pack), write it after a yes, then check it with lib/rules_check.py. Use when the user says add a rule, from now on always or never, make this a rule, check my rules or my AGENTS.md, fix the rules from the log, or where should this rule go. Not for a problem with a skill (use skill-feedback) or changing a skill (use skill-standard).
---

# rules-standard

Writes one rule, after the user's yes, into the file where it belongs, in the form of `references/standard.md`, checks the rule files pi loads with `lib/rules_check.py`, and fixes the rules from the log of `rules`.

## Inputs

| input | from | default |
|---|---|---|
| the rule, in the user's words | user | — |
| its home: `molagent.json`, a skill, the user's file, a project's file | user | — |
| `<work_dir>`: the folder whose rule files pi loads (its own and its parents'); for one project, the project's folder: the one the user names, else the folder of the `(project)` line of step 4 nearest to the current folder, else the current folder | run | the current folder |
| `<rules_file>`: the file a rule goes to, or the file to check | run | — |
| the site values the files are checked against | config | `$MOLAGENT_EFFECTIVE_CONFIG` |

## Steps

1. Read `references/standard.md`. Every line this skill writes follows it.
2. Write the rule as one line: `- ` and what to do, with no date, no story and no value of `molagent.json`. For a change, write the new form of the rule; its old line is in the file of step 4.
3. Pick its home with the user: when the request names none, ask with ask_user_question, the homes of this table as the options, the one the rule fits first.

   | the rule | home | what this skill does |
   |---|---|---|
   | a value code can check: an account, the partitions jobs use (`runner.slurm.default_partition`; a partition never to use goes in `runner.slurm.avoid_partitions`), a program's path | `site.json` (`runner.*`, `cluster.*`) or `molagent.json` (the rest), under its key | name the key and the file, and stop; the user or `/molagent:init` writes it |
   | about one skill | that skill | log it under that skill (the command below, `<skill>` in place of `rules`), and stop; skill-standard changes the skill when the user asks |
   | for all the user's work | the user's file in pi's agent folder | step 4 |
   | for one project | the file pi loads in that project's folder | step 4, with that folder as `<work_dir>` |
   | how the user works with the program or the kind of work of one pack | the user's own README of that pack, `<agent_folder>/molagent/packs/<field>/<pack>/README.md` (`<agent_folder>`: `$PI_CODING_AGENT_DIR`, else `~/.pi/agent`) | compare the line by meaning with the package's README of that pack, which molagent shows first, and drop or reword a repeat; after the yes, add it where it fits (a new file starts with `# <pack>` and one line saying it holds the user's own rules for the pack), and go to step 7 |
   | switch off a rule of the package's `AGENTS.md` for this user | `molagent.json`, `rules.off` | write the list `rules.off` as it is plus the rule's opening words (without `- `) with molagent_config_write, after the user's yes in its dialog, and stop; the line leaves the sessions after `/reload`, and molagent's guard in code stays on |
   | a change to a rule of the package's `AGENTS.md` | the package | log it under `rules` with the command below, and stop; the package's file changes in a development copy of the package, as skill-standard changes a skill, and passes `rules_check.py` |

   ```bash
   python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py problem rules --title '<rule_title>' --what 'the user asked for this rule' --where '<rules_file>' --done 'logged, not written' --change '<rule_text>'
   ```
4. List the rule files pi loads for `<work_dir>`. pi's agent folder is `$PI_CODING_AGENT_DIR`, else `~/.pi/agent`; in it and in each folder from `/` down to `<work_dir>`, pi loads the first of `AGENTS.override.md`, `AGENTS.md`, `AGENTS.MD`, `CLAUDE.md`, `CLAUDE.MD` that is a file, and a rule goes into that file; in a git worktree inside its main repository, the worktree's own file stands in for the main repository's file of the same name. The `(agent folder)` line is the user's file; the `(project)` line in `<work_dir>` is the project's file; a `LOADED none in` line names the file to create there.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/lib/rules_check.py --loaded <work_dir>
   ```
5. Pick the section of the line: Machine (the login node), Jobs (batch jobs), Programs (programs, installs, skills), Files (folders, outputs, versions), Reporting (what to ask, what to report). Compare the line by meaning with the rules of the package's `AGENTS.md`, which every turn carries: a rule the package already has is not added; tell the user which package rule covers it, and stop. Show the user the line, `<rules_file>` and the section, for a change also the old line, for a new file in a git worktree inside its main repository also that it hides the main repository's file of the same name there, and wait for a yes (ask_user_question: write it, change it, drop it).
6. After the yes, add the line at the end of its section, or for a change put it in place of the old line. A section the file lacks goes where the order of the standard puts it; a new file starts with the line `# Rules` and the section.
7. Check the file, and report its `VERDICT` line and each `FAIL` line. A `FAIL` line of the new rule: write the rule again (step 2), show it, and wait for a yes before the change.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/lib/rules_check.py <rules_file>
   ```
8. Check the rules: the user asks to check the rule files, or after step 7. Run the checker on every file pi loads here and report each `VERDICT` line and each `FAIL` line.

   ```bash
   python3 $MOLAGENT_PKG_ROOT/lib/rules_check.py --loaded <work_dir>
   ```
9. A file of another form (a file written by hand, from another agent, or before this standard): report what the checker printed, and reshape it only when the user asks. Write the new form into `<rules_file>.new`, every old line in it, each as a rule of its section; show the user the diff and wait for a yes.

   ```bash
   diff <rules_file> <rules_file>.new
   ```
10. After the yes, keep the old file as `<rules_file>.bak`, put the new one in its place, then check it as step 7 does.

    ```bash
    cp <rules_file> <rules_file>.bak && mv <rules_file>.new <rules_file>
    ```
11. Fix the rules from the log: the user asks to fix the rules from the log. Read the log of `rules` (`<agent_folder>`: `$PI_CODING_AGENT_DIR`, else `~/.pi/agent`): its `summary.md`, then the log files of the problems the user wants fixed; each says what happened, where (the rule line and its file) and what should change.

    ```bash
    cat <agent_folder>/molagent/skill-logs/rules/summary.md
    ```
12. For each problem (one a `fix` line of `summary.md` names is done: leave it), propose one change: a line that is wrong or unclear, rewritten; a case no line covers, a new line (steps 2 and 5); a right line that was not followed, no change the first time, and say so, from the second time a sharper line or a place higher up in its file. A problem that came back after a fix: show that fix, and propose another change. Show the file, the line before and the line after, and wait for a yes (ask_user_question: change it, leave it).
13. After the yes, a line of the user's file or of a project's file changes as steps 6 and 7 say; then log the fix with the log files it fixes, as `summary.md` names them. A line of the package's `AGENTS.md` changes only in a development copy of the package.

    ```bash
    python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py fix rules --title '<rule_title>' --what '<old_line>' --where '<rules_file>' --done '<new_line>' --fixes <fixed_logs>
    ```

## Results

| printed | next action |
|---|---|
| `STATE=LOGGED FILE=…` (step 3) | tell the user where the rule is logged; done |
| the lines of `summary.md` (step 11) | the problems of `rules`: step 12 for each the user wants fixed; no `problem` line: nothing to fix, done |
| `STATE=LOGGED FILE=…` (step 13) | the fix is logged: the next problem, or done |
| `LOADED <file> (agent folder)` | the user's file (step 4) |
| `LOADED <file> (project)` | a project's file pi loads; the one in `<work_dir>` is that project's file (step 4) |
| `LOADED none in the agent folder …` or `LOADED none in <work_dir> …` | no file there yet; the line names the file to create (step 6) |
| `CONFIG <file> (… site values)` or `CONFIG none: …` | the site values the files are checked against |
| `SHIPPED <file> (… rules)` | the package's rules that the other files are checked against |
| `CHECK <file> (…)` and `FAIL  line <n>: rule <k> <name>: …` lines | each line names a rule of `references/standard.md` the file breaks; report it |
| `FAIL` line `rule 7 no repeat of the package` for the new line | the package's rules reach every session already: tell the user, and take the line out after a yes |
| `VERDICT=PASS <file>` | the file is in the standard's form |
| `VERDICT=FAIL <file> (… problems)` | step 7 for the new rule, step 9 for the other lines |
| `SUMMARY pass=… fail=…` with exit 0 | every file passes |
| `SUMMARY pass=… fail=…` with exit 1 | a file fails: its `FAIL` lines |
| `ERROR: …` (exit 2), or a usage line | a file or the config cannot be read, or the command is wrong: fix what it names and run the step again |
| `diff` lines (step 9) | `<` lines are the old text, `>` lines the new form; an old line whose words are in no `>` line is lost: put it into `<rules_file>.new` and show the diff again |

## Options

| option | default | meaning |
|---|---|---|
| `--loaded` | the current folder | check the rule files pi loads for a session in the folder given: the agent folder's, then each folder's from `/` down to it |
| `--shipped` | the package's `AGENTS.md` | the file whose rules the other files repeat none of |
| `--config` | `$MOLAGENT_EFFECTIVE_CONFIG` | the effective `molagent.json` whose site values the files hold none of |

## Outputs

| file | content |
|---|---|
| `<rules_file>` | the rule file with the new line, or in the new form |
| `<rules_file>.bak` | the file as it was before a new form (step 10) |
| a log file of skill-feedback (steps 3, 13) | a rule for a skill, for skill-standard; a change to the package's `AGENTS.md`, under `rules`; a fix of a rule |

## Limits

| cannot do | use instead |
|---|---|
| change the package's `AGENTS.md` in an installed package | a development copy of the package; the rule logged under `rules` (step 3) |
| write `molagent.json`, except `rules.off` (step 3) | the user, or `/molagent:init` |
| change a skill | skill-standard |
| log a problem with a skill | skill-feedback |
