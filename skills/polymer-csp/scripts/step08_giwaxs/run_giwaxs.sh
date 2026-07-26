#!/bin/bash
# SLURM wrapper for the GIWAXS stage. 01_simulate.py imports pymatgen + pygidsim
# (heavy) -> must run off-login (RULE #0). Deps live in the base conda env
# (~/miniconda3: pygidsim 0.1.1, pymatgen, scipy, matplotlib).
# Usage: sbatch run_giwaxs.sh <workdir> [exp_image_png] [edge_frac]
#   exp_image is OPTIONAL (pass "" to simulate patterns without experiment scoring).
#SBATCH --job-name=csp_giwaxs
# Allocation is not baked in: pass it on the submit line from the config,
#   sbatch -p "$PARTITION" ${ACCOUNT:+-A "$ACCOUNT"} ${QOS:+--qos "$QOS"} ...
#SBATCH --nodes=1
#SBATCH --ntasks=4
#SBATCH --mem=16gb
#SBATCH --time=00:30:00
#SBATCH --output=giwaxs_%j.out
#SBATCH --error=giwaxs_%j.err

cd $SLURM_SUBMIT_DIR
echo "START $(date)"
source ~/miniconda3/etc/profile.d/conda.sh
conda activate base
export MPLBACKEND=Agg

WORKDIR="${1:?usage: sbatch run_giwaxs.sh <workdir> [exp_image] [edge_frac]}"
EXP_IMAGE="${2:-}"        # OPTIONAL — empty = simulate only, no experiment scoring
EDGE_FRAC="${3:-0.35}"    # orientation mix: edge-on fraction (default 0.35)
# SLURM copies this script to a spool dir; our driver always `cd <step08 dir> &&
# sbatch`, so 00_run_step08.sh sits in $SLURM_SUBMIT_DIR.
DRIVER="$SLURM_SUBMIT_DIR/00_run_step08.sh"
test -f "$DRIVER" || { echo "ERROR: 00_run_step08.sh not in $SLURM_SUBMIT_DIR" >&2; exit 1; }
if [ -n "$EXP_IMAGE" ]; then
    bash "$DRIVER" "$WORKDIR" --exp-image "$EXP_IMAGE" --edge-frac "$EDGE_FRAC"
else
    bash "$DRIVER" "$WORKDIR" --edge-frac "$EDGE_FRAC"
fi
echo "END $(date)"
