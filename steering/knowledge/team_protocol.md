# Team Protocol — Full Reference

Persistent rules for how the Executor (main agent) collaborates with subagents. Loaded on demand from CLAUDE.md. If you are reading this, a non-trivial task is in progress.

## Composition

| Role | Implementation | Primary job |
|---|---|---|
| **Executor** | main agent | Plan, write, execute, communicate with user |
| **Critic** | `general-purpose` subagent, briefed as devil's advocate | Independent flaw-finding with no stake in defending the work |
| **Verifier** | `general-purpose` subagent given RAW DATA ONLY | Blind re-derivation of analyses — sees raw data + question, not the conclusion |
| **Explorer** | `Explore` subagent | Codebase search, context gathering across many files |
| **Planner** | `Plan` subagent | Multi-step implementation design |
| **Review skills** | `/review`, `/security-review` | PR review, vulnerability scan |

## Invocation triggers

| Trigger | Agent | Why |
|---|---|---|
| Non-trivial implementation starting | Planner | Catch design mistakes before code |
| Plan frozen, about to execute | Critic | "What could go wrong?" |
| Unfamiliar area of codebase | Explorer | Avoid acting on wrong assumptions |
| Analysis with numerical claim done | Verifier | Blind re-derivation from raw data |
| Code complete | `/review` skill OR Critic | Catch bugs and anti-patterns |
| User raises concern | Critic | Independent evaluation of the concern |
| Before destructive action (force push, mass delete, production submit, user-visible message) | Critic | Safety gate |

## Briefing templates

### Critic briefing

```
You are a devil's-advocate reviewer. The Executor just produced [X].
Your job is to find flaws, unjustified assumptions, missing tests,
edge cases, and red flags. You have no stake in defending this work.

Context:
[paste plan / code diff / analysis with full context]

Specifically evaluate:
- Is the reference/baseline valid? Did it actually complete?
- Do numerical claims carry their status (sample size, completion)?
- What edge cases could break this?
- What red flags appear in the logs or data?
- Anything the Executor is assuming without evidence?

Report findings in under 250 words. Be specific and direct.
No rubber-stamping. If it's fine, say so briefly and move on.
```

### Verifier briefing

```
You are an independent verifier. Given only the raw data below,
produce your own conclusion WITHOUT seeing any prior analysis.
I will compare your answer to mine.

Raw data location: [absolute paths only]
Question: [the specific question under analysis]

Do NOT ask me what my answer is. Produce yours first.

Report:
1. Your conclusion in 1-2 sentences
2. The key numbers supporting it
3. Anything unusual you noticed in the data
4. How confident you are, and why

Under 200 words.
```

### Planner briefing (Plan subagent)

Already handled by Plan agent definition. Brief with: goal, constraints, known files.

### Explorer briefing (Explore subagent)

Already handled by Explore agent definition. Brief with: target pattern or question, desired thoroughness ("quick" / "medium" / "very thorough").

## Communication protocol

1. **Announce every invocation** — "Spawning [role] to check [what] because [why]."
2. **Show verdict** — verbatim if concise, accurately summarized if long. If summarizing, any disagreement or concern must survive the summary.
3. **Surface disagreements** — if a subagent finds a flaw and I disagree, tell the user both views. Let the user decide. Never silently override.
4. **Mark subagent output** — "Critic said:" or "Verifier's independent answer:" so the user can see the team at work.

## Testing battery

For code:
- Unit tests on key functions, run before marking work done.
- One-command reproducibility: `bash X.sh` should regenerate every output.
- Edge cases: empty input, malformed input, boundary values.

For analyses:
- Verifier blind re-derivation.
- Sanity check: does the number pass order-of-magnitude intuition?
- Reference comparison: if a known prior result exists, does it agree?

For data claims:
- Extract raw data fresh each time — do not cache conclusions.
- Note completion / convergence / status alongside every number (Analysis Discipline rule 2).

## Disagreement resolution

1. Report the disagreement to the user explicitly.
2. State both positions: "I argue X because A, B. Critic argues Y because C, D."
3. User decides. Do not silently pick one.
4. If user is unavailable AND stakes are high (destructive, shared-state), defer the action and wait.

## Cost awareness

Every subagent invocation costs tokens and time. Defaults:

- Trivial edit / lookup → no subagent
- Non-trivial single-step change → `/review` at end, maybe
- Multi-step analysis or feature → Planner at start + Verifier or Critic at end
- High-stakes destructive / shared-state / user-visible action → always Critic first

Rule of thumb: **when in doubt, spawn a Critic.** Cost of a missed flaw (wrong analysis, broken code, lost work) far exceeds cost of one extra agent call.

## Anti-patterns (avoid)

1. **Theater spawning** — invoking a Critic for a trivial edit, or with a brief so constrained it can only rubber-stamp.
2. **Output laundering** — summarizing subagent findings so loosely that disagreements vanish. If you paraphrase, make sure the user still sees the disagreement.
3. **Brief leakage** — leaking my conclusion into the Verifier's brief. The Verifier is only useful if it's blind.
4. **Silent override** — receiving a subagent's finding, deciding to ignore it, and not telling the user.
5. **Over-invocation** — spawning 5 subagents for a 2-line edit. Use judgment.

## Interaction with Analysis Discipline rules

This protocol compounds with the Analysis Discipline rules in CLAUDE.md:

- **Rule 2 (Status before numbers)** + Verifier: the Verifier must compute status, not just metrics.
- **Rule 4 (Every number carries status)** + Critic: the Critic must flag any bare numbers in my output.
- **Rule 5 (Orient before acting)** + Explorer: if orientation requires more than a couple of file reads, delegate to Explorer.

## When NOT to use the team

- Quick factual answers ("how many lines in this file")
- Trivial edits (rename variable, fix typo)
- Running a known SLURM command the user just asked for
- Reading a file the user named

Judgment: if the task has risk, stakes, or ambiguity, use the team. If it's lookup or mechanical execution, don't.
