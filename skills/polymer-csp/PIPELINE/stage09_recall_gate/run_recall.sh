#!/bin/bash
# SLURM wrapper for recall_gate.py (imports pymatgen -> off-login, RULE #0).
# Usage: sbatch run_recall.sh <workdir>
#SBATCH --job-name=csp_recall
# Allocation is not baked in: pass it on the submit line from the config,
#   sbatch -p "$PARTITION" ${ACCOUNT:+-A "$ACCOUNT"} ${QOS:+--qos "$QOS"} ...
#SBATCH --nodes=1
#SBATCH --ntasks=2
#SBATCH --mem=8gb
#SBATCH --time=00:30:00
#SBATCH --output=recall_%j.out
#SBATCH --error=recall_%j.err

cd $SLURM_SUBMIT_DIR
echo "START $(date)"
source ~/miniconda3/etc/profile.d/conda.sh
conda activate base
export OMP_NUM_THREADS=$SLURM_NTASKS

WORKDIR="${1:?usage: sbatch run_recall.sh <workdir>}"
# SLURM copies this script to a spool dir; our drivers always `cd <stage dir> &&
# sbatch run_recall.sh`, so the worker sits in $SLURM_SUBMIT_DIR.
WORKER="$SLURM_SUBMIT_DIR/recall_gate.py"
test -f "$WORKER" || { echo "ERROR: recall_gate.py not in submit dir $SLURM_SUBMIT_DIR" >&2; exit 1; }
python "$WORKER" "$WORKDIR"
echo "END $(date)"
