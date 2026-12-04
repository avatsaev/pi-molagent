# Rules of a project

## Jobs
- Start every job script with #SBATCH --account=alphalab.
- Submit short tests with sbatch -p express job.sh.
- Send GPU runs to --partition=long_gpu.
- Set runner.slurm.account=alphalab in every job.
- Ask for at most 96 h of walltime.
- Give every job 4 GB of memory.

## Programs
- Load LAMMPS with module load lammps/2Aug2023 before a run.

## Files
- Keep scratch files in /scratch/alphalab/tmp.
- Keep the run logs in ~/runs/logs.
