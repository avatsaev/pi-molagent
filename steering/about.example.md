---
name: User profile
description: Template — fill in your details
type: user
---

<!-- Copy this file to your project's .pi/about.md and fill in your details,
     OR set MOLAGENT_PROFILE=<key> (e.g. MOLAGENT_PROFILE=uarizona-puma)
     to have the extension symlink the matching examples/about.<key>.md.
     Do NOT commit personal info to the molagent package. -->

- **Name:** {{ user_name }}
- **Role:** Computational chemist, {{ group }}, {{ institution }}
- **Expertise:** {{ expertise }}
- **HPC:** {{ cluster }} (account `{{ slurm_account }}`)

How to collaborate well:
- Senior expert. Skip remedial explanations.
- Verify before recommending (Analysis Discipline — see AGENTS.md).
- LAMMPS commands: copy-verbatim, never paraphrase.
- Scripts in my project folders change only when I ask; automation goes in a new script on top. Skills are improved: reuse other skills, fewer and shorter scripts, proven by identical output.
- Plot conventions and short polymer names: see `steering/lessons/plot-discipline.md`.
- For result-summary files: aligned plain-text or markdown tables, NOT raw CSV.
