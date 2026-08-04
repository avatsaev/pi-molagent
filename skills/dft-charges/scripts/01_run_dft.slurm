#!/bin/bash
# 01_run_dft.slurm — Gaussian G16 SP for CM5 charges (template).
#
# Submit with:
#   INPUT_COM=mol.com sbatch 01_run_dft.slurm
#
# Customize via env vars:
#   INPUT_COM    (required)  input .com filename in $SLURM_SUBMIT_DIR
#   OUTPUT_LOG   (optional)  default = ${INPUT_COM%.com}.log
#   SCR          (optional)  scratch dir; default = /tmp
#   GAUSS_ROOT   (optional)  Gaussian install root; default = dirname of `which g16`
#   GAUSS_MODULE (optional)  module to load before running; default = none
#
# Allocation is NOT baked in: pass it on the submit line from the config values
# (runner.slurm.*), e.g.
#   INPUT_COM=mol.com sbatch -p "$PARTITION" ${ACCOUNT:+-A "$ACCOUNT"} \
#       ${QOS:+--qos "$QOS"} 01_run_dft.slurm
#
#SBATCH --job-name=dft-cm5
#SBATCH --nodes=1
#SBATCH --ntasks=64
#SBATCH --mem=160gb
#SBATCH --time=12:00:00
#SBATCH --output=g16-%j.out

set -e

cd "$SLURM_SUBMIT_DIR"

if [ -z "$INPUT_COM" ]; then
    echo "ERROR: INPUT_COM not set" >&2
    exit 2
fi
[ ! -f "$INPUT_COM" ] && { echo "ERROR: $INPUT_COM not found" >&2; exit 2; }

OUTPUT_LOG=${OUTPUT_LOG:-${INPUT_COM%.com}.log}
# SCR may arrive containing a literal $SLURM_JOB_ID (cluster.scratch_dir); expand
# it here, where the variable exists, and make sure the directory is present.
SCR=${SCR:-/tmp}
SCR=$(eval echo "$SCR")
mkdir -p "$SCR"

# Load the Gaussian module if the caller named one (binaries.gaussian_module).
if [ -n "${GAUSS_MODULE:-}" ]; then
    module load "$GAUSS_MODULE"
fi

# Install root: caller-provided (binaries.gaussian_root), else derive it from the
# resolved g16 binary. Deriving keeps this working on any site that ships g16 on
# PATH via its module.
if [ -z "${GAUSS_ROOT:-}" ]; then
    G16_BIN=$(command -v g16 || true)
    [ -z "$G16_BIN" ] && { echo "ERROR: g16 not on PATH. Set GAUSS_MODULE or GAUSS_ROOT." >&2; exit 2; }
    GAUSS_ROOT=$(dirname "$G16_BIN")
fi

export PATH=$GAUSS_ROOT:$PATH
export GAUSS_ARCDIR=$SCR
export GAUSS_EXEDIR=$GAUSS_ROOT
export GAUSS_SCRDIR=$SCR

/usr/bin/time g16 < "$INPUT_COM" > "$OUTPUT_LOG"
