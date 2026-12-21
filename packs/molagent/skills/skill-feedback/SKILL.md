---
name: skill-feedback
description: Log how a skill worked, in the user's own log of each skill - a problem met in a skill's work or with a rule, a fix made to a skill or a rule, the user's answer whether a skill did what they needed. Use when the work did not go as a SKILL.md or a rule says, when a skill or a rule was fixed, or when the user says a skill did not do what they needed. Not for fixing a skill (use skill-standard) or a rule (use rules-standard).
---

# skill-feedback

Writes one log file per problem or fix in `<agent folder>/molagent/skill-logs/<skill>/<date>/`, and one line per event in that folder's `summary.md`.

## Inputs

| input | from | default |
|---|---|---|
| `<skill>`: the skill whose work did not go as its SKILL.md says; `rules` for a rule file, or when no text covers the case | run | — |
| `<title>`: the problem or the fix in a few words; the log file is named from it | run | — |
| `<what>`, `<where>`, `<done>`, `<change>`: the parts of the log (Options) | run | — |
| `<fixed_logs>`: the logs a fix resolves, as `summary.md` names them (`<date>/<file>.md`); another skill's or the rules' as `<skill>/<date>/<file>.md` | file | — |

## Steps

1. A problem: log it at once from what this task showed, then go on with the task. Write only about the skill and its work: no chat text, no contents of the user's files. Leave out `--change` when you have no proposal. Each part goes in single quotes; a `'` inside a part is written `'\''`.

   ```bash
   python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py problem <skill> --title '<title>' --what '<what>' --where '<where>' --done '<done>' --change '<change>'
   ```
2. A fix of a skill or a rule, once it is made: log it with the logs it resolves.

   ```bash
   python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py fix <skill> --title '<title>' --what '<what>' --where '<where>' --done '<done>' --fixes <fixed_logs>
   ```
3. End the task's report with one line per log of this task: `Logged: <skill>, <title> (<file>)`.

## Results

| printed | next action |
|---|---|
| `STATE=LOGGED`, `FILE=`, `SUMMARY=` | go on with the task; name `FILE` in the report's last line (step 3) |
| `ERROR:` and exit 2 | write the part or the log name the error gives, run the command again |

## Options

| option | default | meaning |
|---|---|---|
| `--title` | — | the problem or the fix in a few words |
| `--what` | — | what happened: what went wrong, or for a fix what was wrong |
| `--where` | — | the SKILL.md steps and other `.md` parts involved, the command, the error line; for a fix, the files changed |
| `--done` | — | what was done: how the work went on, or for a fix the change made |
| `--change` | none | what should change in the skill or the rule (`problem` only) |
| `--fixes` | — | the logs the fix resolves (`fix` only) |
| `answer <skill> yes\|no --comment "<text>"` | — | the user's answer to "Did `<skill>` do what you needed?", one line of `summary.md`; molagent runs it |

## Outputs

| file | content |
|---|---|
| `<agent folder>/molagent/skill-logs/<skill>/summary.md` | one line per event, in time order: date and time, `worked`, `did not work`, `problem` or `fix`, the title or the user's comment, the log file |
| `<agent folder>/molagent/skill-logs/<skill>/<date>/<title>.md` | one log: date, skill, kind, version (`package <version>` or `own`), model, then What happened, Where, What was done, and What should change or Fixes |

## Limits

| cannot do | use instead |
|---|---|
| fix a skill | skill-standard |
| fix a rule | rules-standard |
