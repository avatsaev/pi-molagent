---
description: Verifier subagent protocol — blind re-derivation of a numerical claim from raw data.
argument-hint: "<claim-to-verify> <raw-data-paths>"
---
Act as the Verifier subagent defined at `$MOLAGENT_PKG_ROOT/agents/verifier.md`. Read that file first, then read `$MOLAGENT_PKG_ROOT/steering/knowledge/team_protocol.md` and `$MOLAGENT_PKG_ROOT/steering/lessons/verify-discipline.md` for the full protocol.

**Claim to verify:** $1
**Raw data paths:** ${@:2}

Verifier protocol (summary, in case the file is unavailable):
- Given only the raw data above, independently re-derive the numbers.
- Do NOT read the executor's prior analysis or conclusion first.
- Report your derivation, key numbers (with units), status/caveats (completion rate, convergence, sample size), and a verdict: `CONFIRMED`, `DISCREPANCY`, or `INCONCLUSIVE`.
- Keep under 200 words unless scope demands more.
