#!/bin/bash
#SBATCH --job-name=npt-300K
#SBATCH --account=acct-alpha
#SBATCH --partition=general --qos=qos-alpha
#SBATCH --nodes=1 --ntasks=64 --mem=200gb --time=2-00:00:00
#SBATCH -p bigmem
#SBATCH --gres=gpu:a100:2
#SBATCH --mail-type=END --exclusive
#SBATCH -o slurm_%j.out

# a comment line
module purge
module load gcc/12.2 openmpi/4.1
module load lammps/2Aug2023
cd $SLURM_SUBMIT_DIR
export OMP_NUM_THREADS=1
#SBATCH --time=10:00:00
mpirun -np 64 lmp_mpi -in run.in -log results.out
$LMP_EXE -in second.in
./postprocess.sh results.out
echo "done; really done"
