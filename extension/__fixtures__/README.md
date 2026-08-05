# Preflight parser fixtures

Real output from a SLURM site's `job-limits` tool, with account and user names
replaced by placeholders. Used to regression-test `preflight.ts:parseJobLimits`
against the format it actually has to survive — ANSI colour codes, multiple
tables, `-` for "nothing running", and job-type labels ("High Priority") that
differ from partition keys ("high_priority").

Only the group-limits table is the binding constraint for "may this job start",
so it is the one parsed; the per-user table would understate group usage.
