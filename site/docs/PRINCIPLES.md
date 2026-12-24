# How molagent writes its rules and skills

molagent gives an AI agent the knowledge to run computational chemistry work: rules, skills and settings. How that knowledge is organised decides whether the agent checks or guesses, and how much it costs to run. Each principle below comes from published guidance or research. For each one we give the source, its own words, and how molagent applies it.

## 1. Every fact lives in one place

The source: Andy Hunt and Dave Thomas, *The Pragmatic Programmer* (1999), the DRY principle: "Every piece of knowledge must have a single, unambiguous, authoritative representation within a system." Dave Thomas later explained that DRY covers all of a system's knowledge, documentation included, and not only code.

How molagent applies it:
- Each rule is written once, in the file whose work it covers: the main AGENTS.md for every session, a pack's README for the pack, a skill for its own job.
- Each list is written once: catalog.json lists the fields, and molagent builds the rest from the folders and the skills' own descriptions: the fields and their packs into the main AGENTS.md, a pack's skills into its README. Adding a field is one entry in catalog.json; adding a pack or a skill is adding its folder.
- Each value (accounts, partitions, program paths, defaults) lives only in the user's settings: site.json for where and how jobs run, molagent.json for the rest. Rules and skills name the setting's key, never the value.
- A skill that uses another skill points to that skill's rules and does not copy them. Changing a building block changes it everywhere.

## 2. Load only what the task needs

The source: Anthropic, *Agent Skills*: "This filesystem-based architecture allows progressive disclosure: Claude loads information in stages as needed, rather than consuming context upfront." And: "Progressive disclosure ensures only relevant content occupies the context window at any given time."

How molagent applies it: knowledge is organised in three levels: field (a kind of work), pack (one program or one kind of task) and skill. A session starts with the main rules and the fields with their packs, one line each. The agent reads the pack's README, then the skill, as the request leads it there.

## 3. Keep the always-loaded file minimal

The sources:
- Anthropic, *Skill authoring best practices*: "The context window is a public good." And: "Only add context Claude doesn't already have."
- Gloaguen et al., *Evaluating AGENTS.md: Are Repository-Level Context Files Helpful for Coding Agents?* (ETH Zurich, arXiv 2602.11988). Testing coding agents on real tasks, the authors found that "providing context files does not generally improve task success rates", "while increasing inference cost by over 20% on average". They also found that the instructions in such files are well followed. So what the file says matters, and every line in it costs something.

How molagent applies it: the main AGENTS.md holds only what applies to every session (how to work, the login node, installs, the fields and packs, one line each). Everything specific to a pack or a skill lives in its own file and is read only when the work reaches it.

## 4. Give the reason behind a rule

The source: Anthropic, *Prompting best practices*: "Providing context or motivation behind your instructions, such as explaining to Claude why such behavior is important, can give Claude more information about your goals and help it deliver more targeted responses." And: "Claude can generalize from the explanation."

How molagent applies it: a rule that could be misread carries a short reason, so the agent can apply it to cases the rule does not name.

## 5. Write rules in plain, calm language

The source: Anthropic, *Prompting best practices*: recent models "are also more responsive to the system prompt than previous models", and instructions written to push harder on older models now make them over-apply rules. "The fix is to soften any aggressive language. Where you might have said 'CRITICAL: You MUST use this tool when...,' you can use more normal prompting such as 'Use this tool when...' instead."

How molagent applies it: no capitals and no alarm words in rules. Each rule says plainly what to do and when.

## 6. Check before claiming, aimed at what the claim depends on

The source: Anthropic, *Prompting best practices*, on hallucinations: "Never speculate about code you have not opened." The same guide warns against blanket versions of this: "Instructions such as 'If in doubt, use [tool]' cause overtriggering", and advises: "Replace blanket defaults with more targeted instructions."

How molagent applies it: before the agent says how a skill, program, file or setting works, it reads the part its answer depends on. What it could not check, it marks as not checked. A value that must come from the user or from a calculation is taken from a file or asked for, never filled in from memory.

## 7. A role sets the focus, not the expertise

The sources:
- Anthropic, *Prompting best practices*: "Setting a role in the system prompt focuses Claude's behavior and tone for your use case."
- Basil, Shapiro, Shapiro, Mollick, Mollick and Meincke, *Playing Pretend: Expert Personas Don't Improve Factual Accuracy* (Wharton Generative AI Labs, Prompting Science Report 4, December 2025). Tested on GPQA Diamond and MMLU-Pro: "assigning expert personas" "does not reliably improve accuracy".

How molagent applies it: the main AGENTS.md names the setting in one plain sentence and claims no expertise. A claimed expertise invites confident answers, and molagent wants checked ones.

## 8. Keep references shallow and read files in full

The source: Anthropic, *Skill authoring best practices*: "Claude might partially read files when they're referenced from other referenced files." Its advice for skills: "Keep references one level deep from SKILL.md."

How molagent applies it: the chain is never deeper than main AGENTS.md, pack README, skill. The READMEs are short. The rule that leads down the levels says to read each file in full, and tests check that the agent does.

## 9. Fixed work goes in scripts, checks go in code

The source: Anthropic, *Skill authoring best practices*: "Prefer scripts for deterministic operations." Pre-made scripts "are more reliable than generated code". The same guide recommends a plan, validate, execute pattern for high-stakes operations.

How molagent applies it: a skill's scripts do its fixed work and print a clear result. What code can check (a missing value, a wrong file, a job limit) is checked by the script, not left to a written rule.

## 10. Skills are short and say what they do and when

The source: Anthropic, *Skill authoring best practices*: the description "should include both what the Skill does and when to use it". "Keep the SKILL.md body under 500 lines for optimal performance."

How molagent applies it: each skill does one job and calls other skills for theirs. Its description says what it does and when to use it.

## 11. Ask before what cannot be undone

The source: Anthropic, *Prompting best practices*: "for actions that are hard to reverse, affect shared systems, or could be destructive, ask the user before proceeding."

How molagent applies it: the agent asks before overwriting or deleting files, submitting large batches of jobs, installing software, or publishing anything.

## 12. Test with real tasks, against a baseline

The source: Anthropic, *Skill authoring best practices*: "Create evaluations BEFORE writing extensive documentation." It also advises watching how the agent actually moves through the files: "Iterate based on these observations rather than assumptions."

How molagent applies it: changes to the rules and the levels are tested in an isolated copy of the agent's setup. The same model gets the same ordinary requests under the old design and the new one, several times each, and a script reads every run: which files the agent read, which skill it reached, whether it asked for what it had to ask, and whether its output followed the rules.

## Sources

- Hunt, A. and Thomas, D., *The Pragmatic Programmer*, Addison-Wesley, 1999. Interview with Dave Thomas on DRY: https://www.artima.com/intv/dry.html
- Anthropic, Agent Skills: https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview
- Anthropic, Skill authoring best practices: https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices
- Anthropic, Prompting best practices: https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices
- Gloaguen, T., Mündler-Sasahara, N., Müller, M. N., Raychev, V. and Vechev, M., Evaluating AGENTS.md: Are Repository-Level Context Files Helpful for Coding Agents?, arXiv 2602.11988: https://arxiv.org/abs/2602.11988
- Basil, S., Shapiro, I., Shapiro, D., Mollick, E., Mollick, L. and Meincke, L., Playing Pretend: Expert Personas Don't Improve Factual Accuracy, Wharton Generative AI Labs, 2025: https://gail.wharton.upenn.edu/research-and-insights/playing-pretend-expert-personas/
