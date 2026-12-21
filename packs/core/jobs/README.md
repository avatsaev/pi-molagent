# Jobs

Running work as batch jobs where SITE names a scheduler.

## Rules

- Where jobs run through SLURM (runner.mode slurm): submit to SLURM, without asking, anything long, multi-core or memory-heavy.
- Never submit to a partition SITE marks never; never change account or partition yourself.
- Submit a job as a script file (`sbatch job.sh`), never with `sbatch --wrap`: inside --wrap the login node's shell fills in $VARIABLES and runs $(...) before the job exists, and some sites' sbatch splits the text again.

<the skills of this pack, with what each does, added by molagent when this file is read>
