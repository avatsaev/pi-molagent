# skill-standard: a skill from a chat (step 2)

The user asks for a skill from the work of a chat: make a skill from this chat, turn this into a skill. The chat may already hold the work the skill captures: take the answers from it first, write the brief, and ask the user only for what it leaves open.

## What to take from the chat

From the conversation in context, and from the files the chat read and wrote (plans, scripts, job files, outputs; read again the ones a detail depends on):

1. the tools and programs used;
2. the sequence of the steps that worked, with their exact commands;
3. every correction the user made: what was done or proposed, and what the user wanted;
4. the inputs and the outputs, in the formats seen.

## When the chat in context is not enough

pi summarizes the older part of a long chat: the context then starts with a summary, and the exact commands and words of that part are in the chat's session file only. An earlier chat is in its session file only. Write the chat as text, then search the text for what the brief needs.

This chat:

```bash
python3 $MOLAGENT_SKILLS/skill-standard/scripts/chat_facts.py
```

An earlier chat is a file of pi's sessions folder (`$PI_CODING_AGENT_SESSION_DIR`, else `sessionDir` of pi's settings, else `<agent folder>/sessions/`). List the latest files, pick the chat with the user, and write it as text with `--file`:

```bash
ls -lt $(find <sessions_dir> -name '*.jsonl') | head -20
```

```bash
python3 $MOLAGENT_SKILLS/skill-standard/scripts/chat_facts.py --file <session_file>
```

| printed | next action |
|---|---|
| `STATE=FACTS … OUT=<chat_text> …` | the chat is in `<chat_text>`, one line per fact in the chat's order: search it and read parts of it |
| `STATE=NO_SESSION` (exit 3) | no session file: ask the user for the chat's file, or write the brief from the chat in context |

Search the text for a word, then read the lines around a hit:

```bash
grep -n -i "<word>" <chat_text>
```

```bash
sed -n '<first>,<last>p' <chat_text>
```

| line of `<chat_text>` | what it is |
|---|---|
| `USER <n>: …` | a message of the user, in the chat's order |
| `RAN ok: …`, `RAN failed: …` | a bash command of the chat and whether it ended with exit 0 |
| `TYPED: "<question>" -> <answer>` | an answer the user typed to a question in place of the options: a correction |

The text file holds the whole chat: delete it when the user has confirmed the brief.

```bash
rm <chat_text>
```

## The brief

One part each, from the chat in context, its files, and the chat's text where it was written, each placed in the SKILL.md as the table says:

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
