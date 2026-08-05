#!/bin/bash
# 01_structure_analyze.sh — wraps structure-analyze skill on the monomer.
#
# Usage: bash 01_structure_analyze.sh <workdir>
# Reads:  <workdir>/input/polymer.mol2
# Writes: <workdir>/01_ff_generation/structure_analyze/{report.json, log.txt}
#
# Mechanical: passes through structure-analyze; no decisions made here.

set -euo pipefail
WORKDIR=$(readlink -f "$1")
OUT_DIR=$WORKDIR/01_ff_generation/structure_analyze
mkdir -p "$OUT_DIR"

INPUT=$WORKDIR/input/polymer.mol2
: "${MOLAGENT_PKG_ROOT:?MOLAGENT_PKG_ROOT not set — run inside pi with the molagent extension loaded}"
SKILL_DIR=$MOLAGENT_PKG_ROOT/skills/structure-analyze

# Find the script that produces JSON output
if [ -f "$SKILL_DIR/scripts/analyze.sh" ]; then
    bash "$SKILL_DIR/scripts/analyze.sh" "$INPUT" --json > "$OUT_DIR/report.json" 2> "$OUT_DIR/log.txt"
elif [ -f "$SKILL_DIR/scripts/describe_molecule.py" ]; then
    python3 "$SKILL_DIR/scripts/describe_molecule.py" "$INPUT" --json > "$OUT_DIR/report.json" 2> "$OUT_DIR/log.txt"
else
    echo "ERROR: structure-analyze scripts not found at $SKILL_DIR/scripts/" >&2
    exit 1
fi

# Sanity check on output
if [ ! -s "$OUT_DIR/report.json" ]; then
    echo "ERROR: structure-analyze produced empty report" >&2
    exit 1
fi

echo "  Wrote: $OUT_DIR/report.json"
