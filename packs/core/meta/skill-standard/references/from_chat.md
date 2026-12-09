# skill-standard: a skill from a chat (step 2)

The user asks for a skill from the work of a chat: make a skill from this chat, turn this into a skill. The brief comes first, before the questions of step 2; what the brief settles is not asked again.

## The facts

The chat in context holds the recent work; a long chat is compacted there, and its session file holds all of it. Read the whole chat's facts:

```bash
python3 $MOLAGENT_SKILLS/skill-standard/scripts/chat_facts.py
```

An earlier chat is a file of pi's sessions folder (`$PI_CODING_AGENT_SESSION_DIR`, else `sessionDir` of pi's settings, else `<agent folder>/sessions/`). List the latest files, pick the chat with the user, and read it with `--file`:

```bash
ls -lt $(find <sessions_dir> -name '*.jsonl') | head -20
```

```bash
python3 $MOLAGENT_SKILLS/skill-standard/scripts/chat_facts.py --file <session_file>
```

| printed | next action |
|---|---|
| `USER <n>: …` | a message of the user, in the chat's order |
| `RAN ok: …`, `RAN failed: …` | a bash command of the chat and whether it ended with exit 0 |
| `TYPED: "<question>" -> <answer>` | an answer the user typed to a question in place of the options: a correction |
| `CUT RAN=<n>` | the facts passed `--max-chars`: every `USER` and `TYPED` line is there, of the `RAN` lines the failed ones and the latest; run again with a larger `--max-chars` to see the rest |
| `STATE=FACTS USER=… RAN=… FAILED=… TYPED=… FILE=…` | the counts of the chat; write the brief |
| `STATE=NO_SESSION` (exit 3) | no session file: ask the user for the chat's file, or write the brief from the chat in context |

## The brief

One part each, from the facts and the chat in context, each placed in the SKILL.md as the table says:

| part of the brief | goes to |
|---|---|
| the job, in one sentence | the sentence under the title, and the start of the description |
| the user's words that should start the skill | `Use when` of the description |
| the steps that worked, with their exact commands | Steps, one command each; a value of the chat becomes a placeholder and a row of Inputs |
| what failed, and each correction of the user (`RAN failed`, `TYPED`, a message that corrects the work) | a Results row for what a script printed, a Limits row for what the skill cannot do |
| the inputs and the outputs | Inputs and Outputs |
| the skills whose scripts it calls (the Reuse table of `references/standard.md`) | the commands of the Steps |
| the name | the frontmatter and the folder; the name check of `references/variants.md` |

## The proposal

The skill has one job, proposed as step 6 says. A skill of the user's own takes the own-skill route of `references/variants.md`.

Show the brief to the user and wait for the answer. A part the user corrects changes in the brief; then go on with step 2.
