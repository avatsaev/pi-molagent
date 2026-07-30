#!/bin/bash
# Template SLURM script for VASP 6.4.1 on the user's HPC.
# Use vasp_std (NOT vasp_gam) — gamma-only would be unusable for ranking.
#
# Tier A: --ntasks=64 --time=12:00:00 --mem=80gb
# Tier B: --ntasks=90 --time=48:00:00 --mem=200gb
#
# Substitute {JOBNAME}, {NTASKS}, {TIME}, {MEM}

#SBATCH --job-name={JOBNAME}
#SBATCH --partition=high_priority
#SBATCH --account=jlbredas
#SBATCH --qos=user_qos_jlbredas
#SBATCH --nodes=1
#SBATCH --ntasks={NTASKS}
#SBATCH --mem={MEM}
#SBATCH --time={TIME}
#SBATCH --output=vasp_%j.out
#SBATCH --error=vasp_%j.err

module unload gnu13 openmpi5
module load intel
module load contrib
module load jlbredas/vasp/6.4.1
unset FI_VERBS_IFACE
# HDF5 pin (2026-07-24 cluster env change): vasp_std 6.4.1 is built against
# libhdf5*.so.310 (HDF5 1.14.0), but the intel/oneAPI stack's default HDF5 moved to
# 2.1.1 (.so.320), so vasp_std fails at load ("libhdf5_fortran.so.310: cannot open").
# The VASP modulefile does not pin HDF5, so point the linker at the matching
# intel/impi 1.14.0 build (verified: resolves .so.310 with no unresolved libs).
export LD_LIBRARY_PATH=/opt/ohpc/pub/libs/intel/impi/hdf5/1.14.0/lib:$LD_LIBRARY_PATH

cd $SLURM_SUBMIT_DIR
echo "START: $(date)"
mpirun -np $SLURM_NTASKS vasp_std > work.out 2>&1
echo "END: $(date)"
