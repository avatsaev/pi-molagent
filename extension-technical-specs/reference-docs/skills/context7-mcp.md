# `context7-mcp` — Fetch up-to-date library docs

> This skill should be used when the user asks about libraries, frameworks,
> API references, or needs code examples. Activates for setup questions,
> code generation involving libraries, or mentions of specific frameworks
> like React, Vue, Next.js, Prisma, Supabase, etc.

**Layer**: meta.

**Inputs**: a library name + the user's question.

**Outputs**: synthesized, up-to-date library docs (from Context7's
indexed sources).

---

## When to activate

When the user:

- Asks setup or configuration questions ("How do I configure Next.js
  middleware?").
- Requests code involving libraries ("Write a Prisma query for…").
- Needs API references ("What are the Supabase auth methods?").
- Mentions specific frameworks (React, Vue, Svelte, Express, Tailwind,
  …).

**Also activate for scientific stacks** — for LAMMPS, PLUMED, Colvars,
RDKit, OpenBabel — any keyword outside the vetted staples in
`knowledge/lammps.md` (see [`claude_config.md`](../claude_config.md)).
Training data is a frozen snapshot; these libraries change.

---

## Steps

### Step 1 — Resolve the Library ID

Call `resolve-library-id` with:

- `libraryName`: the library name extracted from the user's question.
- `query`: the user's full question (improves relevance ranking).

### Step 2 — Select the best match

From the resolution results, choose based on:

- Exact or closest name match.
- Higher benchmark scores → better documentation quality.
- Version-specific IDs when the user mentioned a version (e.g., "React 19").

### Step 3 — Fetch the documentation

Call `query-docs` with:

- `libraryId`: the selected Context7 library ID (e.g. `/vercel/next.js`).
- `query`: the user's specific question.

### Step 3.5 — Retry with researchMode

If the default `query-docs` answer didn't satisfy, call `query-docs`
**again** for the same library with `researchMode: true`. This retries
with sandboxed agents that git-pull the actual source repos plus a live
web search, then synthesizes a fresh answer. **More costly** than the
default — use as a targeted retry before falling back to training data.

### Step 4 — Use the documentation

- Answer the user's question with current, accurate information.
- Include relevant code examples from the docs.
- Cite the library version when relevant.

---

## Guidelines

- **Be specific**: pass the user's full question as the query.
- **Version awareness**: when users mention versions ("Next.js 15", "React
  19"), use version-specific library IDs if available.
- **Prefer official sources**: when multiple matches exist, prefer
  official / primary packages over community forks.

---

## Vetted LAMMPS staples (do NOT need Context7)

From `lessons/lammps-gotchas.md`:

- `fix nvt`/`npt` OPLS defaults
- `lj/cut/coul/long`
- `pppm`
- `dump custom`
- standard `thermo_style`
- `special_bonds`
- `mix geometric`
- `nharmonic`
- recovery checklist
- polymer-solvent merging

**Anything outside this list** — consult Context7 first. Library IDs:

- `/websites/lammps` (or `/lammps/lammps`)
- `/websites/colvars_github_io_master`
- `/plumed/plumed2`

Always cite the docs URL when claiming "the manual says X".

---

## Do NOT use Context7 for

(from `rules/context7.md`)

- Refactoring
- Writing scripts from scratch
- Debugging business logic
- Code review
- General programming concepts

Context7 is for *library documentation*, not generic engineering advice.
