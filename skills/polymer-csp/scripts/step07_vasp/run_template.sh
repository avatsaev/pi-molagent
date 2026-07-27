#!/bin/bash
# Template SLURM script for a VASP relaxation.
# Use vasp_std (NOT vasp_gam) — gamma-only would be unusable for ranking.
#
# Tier A: --ntasks=64 --time=12:00:00 --mem=80gb
# Tier B: --ntasks=90 --time=48:00:00 --mem=200gb
#
# Substitute {JOBNAME}, {NTASKS}, {TIME}, {MEM}, and the config-derived
# {ALLOC_BLOCK}, {MODULE_BLOCK}, {LD_BLOCK}, {VASP_BIN}

#SBATCH --job-name={JOBNAME}
{ALLOC_BLOCK}
#SBATCH --nodes=1
#SBATCH --ntasks={NTASKS}
#SBATCH --mem={MEM}
#SBATCH --time={TIME}
#SBATCH --output=vasp_%j.out
#SBATCH --error=vasp_%j.err

module unload gnu13 openmpi5 2>/dev/null || true
{MODULE_BLOCK}
unset FI_VERBS_IFACE
# Some VASP builds need a specific library version that the VASP modulefile does
# not pin (e.g. an HDF5 build matching the one vasp_std was linked against);
# cluster.extra_ld_library_path supplies it. Symptom when missing: vasp_std fails
# at load with "libhdf5_fortran.so.NNN: cannot open shared object file".
{LD_BLOCK}

cd $SLURM_SUBMIT_DIR
echo "START: $(date)"
mpirun -np $SLURM_NTASKS {VASP_BIN} > work.out 2>&1
echo "END: $(date)"
