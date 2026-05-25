# `find-skills` — Discover and install agent skills

> Helps users discover and install agent skills when they ask "how do I
> do X", "find a skill for X", "is there a skill that can…", or express
> interest in extending capabilities. Wraps the `npx skills` CLI and the
> <https://skills.sh/> leaderboard.

**Layer**: meta.

**Inputs**: natural-language query about a domain or task.

**Outputs**: a suggested skill (name, install count, install command,
documentation link), optionally installed.

---

## When to use

The agent activates this skill when the user:

- Asks "how do I do X" where X might be a common task with an existing
  skill.
- Says "find a skill for X" or "is there a skill for X".
- Asks "can you do X" where X is a specialized capability.
- Expresses interest in extending agent capabilities.
- Wants to search for tools, templates, or workflows.
- Mentions they wish they had help with a specific domain (design,
  testing, deployment, etc.).

---

## Decision flow

1. **Understand what they need** — identify domain (React, testing,
   design, deployment, …) and the specific task.
2. **Check the leaderboard first** — visit <https://skills.sh/>. Most
   popular skills (`vercel-labs/agent-skills`, `anthropics/skills`) often
   cover the request.
3. **Search via CLI** if the leaderboard doesn't help:
   ```bash
   npx skills find [query]
   ```
   Examples:
   - "how do I make my React app faster?" → `npx skills find react performance`
   - "PR reviews" → `npx skills find pr review`
   - "create a changelog" → `npx skills find changelog`
4. **Verify quality before recommending** — install count (prefer 1 K+,
   cautious < 100), source reputation (`vercel-labs`, `anthropics`,
   `microsoft` more trustworthy than unknown authors), GitHub stars on
   the source repo.
5. **Present options to the user** with: skill name + description,
   install count + source, install command, link to learn more.
6. **Offer to install**:
   ```bash
   npx skills add <owner/repo@skill> -g -y
   ```
   The `-g` flag installs globally; `-y` skips confirmation.

---

## CLI quick reference

| Command | Purpose |
|---|---|
| `npx skills find [query]` | Search interactively or by keyword |
| `npx skills add <package>` | Install from GitHub or other sources |
| `npx skills check` | Check for skill updates |
| `npx skills update` | Update all installed skills |

Browse skills at <https://skills.sh/>.

---

## Common skill categories

| Category | Example queries |
|---|---|
| Web Development | react, nextjs, typescript, css, tailwind |
| Testing | testing, jest, playwright, e2e |
| DevOps | deploy, docker, kubernetes, ci-cd |
| Documentation | docs, readme, changelog, api-docs |
| Code Quality | review, lint, refactor, best-practices |
| Design | ui, ux, design-system, accessibility |
| Productivity | workflow, automation, git |

---

## When no skills are found

1. Acknowledge no existing skill was found.
2. Offer to help with the task directly using general capabilities.
3. Suggest the user could create their own skill:
   ```bash
   npx skills init my-xyz-skill
   ```

---

## Tips

- Use specific keywords: "react testing" > "testing".
- Try alternative terms: if "deploy" doesn't work, try "deployment" or
  "ci-cd".
- Check popular sources: many skills come from `vercel-labs/agent-skills`
  or `ComposioHQ/awesome-claude-skills`.
