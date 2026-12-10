# skill-feedback: a miss (step 2)

A miss: the AI did or proposed something the user had to correct. It shows as a correction of the user, or as molagent's note `[molagent] The user typed an answer of their own to "…"`. A typed answer that only gives another value (a path, a name, a number) is no miss: go on with the work.

## Log it at once, then go on

1. Find the text that led there: a line of a rule file (the package's `AGENTS.md`, the user's file in the agent folder, a project's file), a line of a skill's SKILL.md, or none.
2. Pick the name and the type:

   | the text | name | type |
   |---|---|---|
   | a line of a skill that says something false, or is unclear | that skill | `wrong`, `unclear` |
   | a line of a rule file that says something false, or is unclear | `rules` | `wrong`, `unclear` |
   | a right line that was not followed | its skill, else `rules` | `ignored` |
   | no text covers it | `rules` | `missing` |

3. Look for the same miss with `summary <name>` (step 3). Listed: count it with `seen <id>` (step 4); a miss listed as fixed has come back, and `seen` opens it again with its earlier fix. `STATE=DUPLICATE` from `add` (step 4) names the entry to count. From the second time (`SEEN=2` or more) offer the fix, rules-standard for `rules`, skill-standard for a skill.
4. Not listed: log it. `<type>` is `wrong`, `unclear`, `missing` or `ignored`; `--text` is the line, word for word, and after it in brackets the path of its file; it is left out for `missing`. A line of a skill: the same command with the skill's name in place of `rules`.

   ```bash
   python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py add rules --type <type> --problem "<what the AI did or proposed, and what the user said>" --fix "<the line to change, its file, and how>" --text "<the line, word for word> (<the path of its file>)"
   ```

5. Tell the user in one line what was logged: the id, the name, the type. Then go on with the work.
