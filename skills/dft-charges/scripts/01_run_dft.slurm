#!/bin/bash
# 01_run_dft.slurm — Gaussian G16 SP for CM5 charges (template).
#
# Submit with:
#   INPUT_COM=mol.com sbatch 01_run_dft.slurm
#
# Customize via env vars:
#   INPUT_COM    (required)  input .com filename in $SLURM_SUBMIT_DIR
#   OUTPUT_LOG   (optional)  default = ${INPUT_COM%.com}.log
#   SCR          (optional)  default = /tmp
#
# IMPORTANT: run `va && job-limits jlbredas` BEFORE sbatch'ing this template.
#
#SBATCH --job-name=dft-cm5
#SBATCH --nodes=1
#SBATCH --ntasks=64
#SBATCH --mem=160gb
#SBATCH --time=12:00:00
#SBATCH --partition=high_priority
#SBATCH --qos=user_qos_jlbredas
#SBATCH --account=jlbredas
#SBATCH --output=g16-%j.out

set -e

cd "$SLURM_SUBMIT_DIR"

if [ -z "$INPUT_COM" ]; then
    echo "ERROR: INPUT_COM not set" >&2
    exit 2
fi
[ ! -f "$INPUT_COM" ] && { echo "ERROR: $INPUT_COM not found" >&2; exit 2; }

OUTPUT_LOG=${OUTPUT_LOG:-${INPUT_COM%.com}.log}
SCR=${SCR:-/tmp}
ROOT=/opt/ohpc/pub/apps/gaussian/g16

export PATH=$ROOT:$PATH
export GAUSS_ARCDIR=$SCR
export GAUSS_EXEDIR=$ROOT
export GAUSS_SCRDIR=$SCR

module load gaussian/g16

/usr/bin/time g16 < "$INPUT_COM" > "$OUTPUT_LOG"
