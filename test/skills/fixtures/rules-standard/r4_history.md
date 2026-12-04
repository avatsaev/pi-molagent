# Rules of a project

## Jobs
- Check a job's exit code before reading its output (since 2026-04-29).
- Run each analysis as a batch job: the forked loop on the login node was an incident.
- Previously the tests ran on the login node; run them as a batch job.

## Files
- Keep a copy of the input deck next to each output, a lesson learned in April 2026.
- Cause: a run read the data file of another folder.

## Reporting
- Report the state of every job; we found two stuck jobs on 4 Dec.
