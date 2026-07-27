#!/bin/bash
# 00_run_step08.sh — simulate GIWAXS for the top VASP candidates.
#
# Chain: for each CONTCAR in 07_vasp/tier_B/* → 01_simulate (always).
# If --exp-image is given → also 02_score + 03_report (compare to experiment).
# The experiment comparison is OPTIONAL: the skill always PRODUCES the simulated
# patterns; comparing them to a measured image is the user's call.
#
# Usage:
#   bash 00_run_step08.sh <workdir> [--exp-image <EXPERIMENTAL_GIWAXS.png>] [--edge-frac 0.35]
#
# Requires step 07 tier B completed (CONTCAR files under 07_vasp/tier_B/).

set -euo pipefail

WORKDIR=""
EXP_IMAGE=""
EDGE_FRAC="0.35"   # orientation mix: edge-on fraction (face-on = 1 - this). Film-tunable.
while [ $# -gt 0 ]; do
    case "$1" in
        --exp-image) EXP_IMAGE=$2; shift 2;;
        --edge-frac) EDGE_FRAC=$2; shift 2;;
        *) [ -z "$WORKDIR" ] && WORKDIR=$(readlink -f "$1"); shift;;
    esac
done

[ -z "$WORKDIR" ] && { echo "Usage: bash 00_run_step08.sh <workdir> [--exp-image <path>]"; exit 1; }
# --exp-image is OPTIONAL. If given it must exist; if absent we skip the comparison.
[ -n "$EXP_IMAGE" ] && [ ! -f "$EXP_IMAGE" ] && { echo "exp-image not found: $EXP_IMAGE" >&2; exit 1; }

SCRIPT_DIR=$(dirname "$(readlink -f "$0")")
STEP_DIR=$WORKDIR/08_giwaxs
mkdir -p "$STEP_DIR/per_struct"

# Find CONTCARs (assume tier B output layout)
TIER_B_DIR="$WORKDIR/07_vasp/tier_B"
if [ ! -d "$TIER_B_DIR" ]; then
    echo "ERROR: $TIER_B_DIR missing — run step 07 first" >&2; exit 1
fi

# Always communicate the orientation-mix choice (default 35/65, --edge-frac to change)
EF_PCT=$(python3 -c "print(f'{100*float(\"$EDGE_FRAC\"):.0f}')")
echo "[step08] simulate GIWAXS per struct — orientation mix ${EF_PCT}% edge-on / $((100-EF_PCT))% face-on (validated reference method; --edge-frac to change)"
N=0
for d in "$TIER_B_DIR"/*/; do
    name=$(basename "$d")
    contcar="$d/CONTCAR"
    if [ ! -f "$contcar" ]; then
        echo "  skip $name (no CONTCAR)"; continue
    fi
    out="$STEP_DIR/per_struct/$name"
    mkdir -p "$out"
    python3 "$SCRIPT_DIR/01_simulate.py" --contcar "$contcar" --out-dir "$out" \
            --edge-frac "$EDGE_FRAC" 2>&1 | tail -3
    N=$((N+1))
done
echo "  simulated $N structures -> $STEP_DIR/per_struct/<gid>/{pattern.png, pattern.npy}"
[ "$N" -ge 1 ] || { echo "ERROR: no GIWAXS patterns produced" >&2; exit 1; }

if [ -n "$EXP_IMAGE" ]; then
    echo "[step08] score vs experiment: $EXP_IMAGE"
    python3 "$SCRIPT_DIR/02_score.py" --workdir "$WORKDIR" --exp-image "$EXP_IMAGE"
    echo "[step08] write REPORT.md"
    python3 "$SCRIPT_DIR/03_report.py" --workdir "$WORKDIR"
    echo ""; echo "STEP 08 COMPLETE (simulated + scored). See $STEP_DIR/REPORT.md"
else
    echo ""
    echo "STEP 08 COMPLETE (simulated only; no --exp-image, so no experiment comparison)."
    echo "  Patterns are in $STEP_DIR/per_struct/. Compare to your measured GIWAXS yourself,"
    echo "  or re-run 'RUN_PIPELINE.sh <wd> --from giwaxs --exp-image <png>' to auto-score."
fi
