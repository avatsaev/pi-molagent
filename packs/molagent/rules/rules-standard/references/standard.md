# Rule standard

Every rule file follows this file: the package's `AGENTS.md`, the user's file in pi's agent folder and a project's `AGENTS.md`. `$MOLAGENT_PKG_ROOT/lib/rules_check.py` checks it and prints each problem as `line <n>: rule <k> <name>: <what>`, `<k>` and `<name>` from this list.

1. The first line is the title, `# ` and a few words; check `rule 1 a title first`.
2. Then come the sections, in this order, each once. The package's file has `## How you work`, `## Fields and packs`, `## Going down`, `## The machine`, `## Files`; the user's and a project's file have only those they use of `## Machine`, `## Jobs`, `## Programs`, `## Files`, `## Reporting`, each with a rule; check `rule 2 the five sections`.
3. Every other non-blank line is one rule, `- ` and one line saying what to do, with no continuation line, sub-item, heading, table, code, marker or comment. The package's file alone also has molagent's own text: a paragraph under its title, and the sections Fields and packs and Going down; check `rule 3 one rule a line`.
4. A rule holds no history (no date, no incident, no story of what went wrong): the reason for a rule lives in its commit message or its test; check `rule 4 no history`, which finds a date (`2026-04-29`, `2026-05`, `April 2026`, `4 Dec`, `(2026)`), an incident record (`Symptom:`, `Cause:`, `Date:`) and the words of a story (the list `STORY` in `rules_check.py`).
5. A rule holds no value that belongs in `site.json` or `molagent.json` (accounts, partitions, qos, module names, program paths, a site's limits); check `rule 5 no site value`, which finds the value of a site key of the effective config and names the key, and with or without a config a job script line (`#SBATCH`, `#PBS`), a scheduler option with a value, `module load <name>` and a key of the settings with its value; in the package's file it also finds any absolute or home path and any number of cores, GPUs, nodes, memory or hours, while the user's and a project's file keep their own folders and job sizes, which no key of the settings holds.
6. A file holds each rule once; check `rule 6 no repeat`, which finds two rules with the same words (case, spaces and punctuation aside) and two rules of 6 words or more whose word-level `difflib` ratio is 0.75 or more.
7. The user's and a project's file repeat no rule of the package's file; check `rule 7 no repeat of the package`, the test of rule 6 against the package's `AGENTS.md`.

The site keys, the patterns, the threshold of 0.75 and the 6 words come from the examples of `test/skills/rules-standard/check.mjs`.
