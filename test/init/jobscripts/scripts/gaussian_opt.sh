#!/bin/bash
#SBATCH -J opt
#SBATCH -A grp-beta
#SBATCH --partition=general
#SBATCH --partition=short
#SBATCH -N 1
#SBATCH -n 1
#SBATCH -c 16
#SBATCH --mem-per-cpu=4G
#SBATCH -t 12:00:00
export GAUSS_SCRDIR=/scratch/alice/$SLURM_JOB_ID
module load gaussian/g16
module load anaconda
source /opt/conda/etc/profile.d/conda.sh
conda activate chem
g16 < mol.com > mol.log
python xtune_g16.py mol.log \
    --omega 0.2
cat > next.slurm <<END
#SBATCH --partition=never-read
lmp -in fake.in
END
