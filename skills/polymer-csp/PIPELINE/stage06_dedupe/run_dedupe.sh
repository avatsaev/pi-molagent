#!/bin/bash
# SLURM wrapper for dedupe.py (imports pymatgen -> off-login, RULE #0).
# Usage: sbatch run_dedupe.sh <workdir>
#SBATCH --job-name=csp_dedupe
# Allocation is not baked in: pass it on the submit line from the config,
#   sbatch -p "$PARTITION" ${ACCOUNT:+-A "$ACCOUNT"} ${QOS:+--qos "$QOS"} ...
#SBATCH --nodes=1
#SBATCH --ntasks=2
#SBATCH --mem=8gb
#SBATCH --time=01:00:00
#SBATCH --output=dedupe_%j.out
#SBATCH --error=dedupe_%j.err

cd $SLURM_SUBMIT_DIR
echo "START $(date)"
source ~/miniconda3/etc/profile.d/conda.sh
conda activate base
export OMP_NUM_THREADS=$SLURM_NTASKS

WORKDIR="${1:?usage: sbatch run_dedupe.sh <workdir>}"
# SLURM copies this script to a spool dir, so $0's dir is NOT where dedupe.py lives.
# Our drivers always `cd <stage dir> && sbatch run_dedupe.sh`, so the worker sits in
# $SLURM_SUBMIT_DIR.
WORKER="$SLURM_SUBMIT_DIR/dedupe.py"
test -f "$WORKER" || { echo "ERROR: dedupe.py not in submit dir $SLURM_SUBMIT_DIR" >&2; exit 1; }
python "$WORKER" "$WORKDIR"
echo "END $(date)"
