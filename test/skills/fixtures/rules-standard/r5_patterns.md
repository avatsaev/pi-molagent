# Rules of a project

## Jobs
- Start every job script with #SBATCH --account=alphalab.
- Submit short tests with sbatch -p express job.sh.
- Send GPU runs to --partition=long_gpu.
- Set runner.slurm.account=alphalab in every job.
- Give every test job --mem=4G.
- Write each job's log with #SBATCH --output=/scratch/alphalab/logs/job.out.

## Programs
- Load LAMMPS with module load lammps/2Aug2023 before a run.
