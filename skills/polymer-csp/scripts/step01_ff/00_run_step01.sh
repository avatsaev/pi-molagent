#!/bin/bash
# 00_run_step01.sh — orchestrator for step 01 (FF generation via dimer)
#
# Mechanical chain: 01 → 02 → 03 (SLURM wait) → 04 → 05 → 06 → 07 (SLURM wait)
# On any non-zero exit: write FAILED.tag + STATUS.json + exit 1.
# No AI thinking. No interactive recovery.
#
# Usage: bash 00_run_step01.sh <workdir>
#   workdir must contain input/polymer.mol2 + input/config.json
#   step writes outputs to workdir/01_ff_generation/

set -euo pipefail

if [ $# -lt 1 ]; then
    echo "Usage: bash 00_run_step01.sh <workdir>" >&2
    exit 1
fi
WORKDIR=$(readlink -f "$1")
SCRIPT_DIR=$(dirname "$(readlink -f "$0")")

# Sanity
test -f "$WORKDIR/input/polymer.mol2" || { echo "ERROR: $WORKDIR/input/polymer.mol2 missing" >&2; exit 1; }
test -f "$WORKDIR/input/config.json" || { echo "ERROR: $WORKDIR/input/config.json missing" >&2; exit 1; }

STEP_DIR=$WORKDIR/01_ff_generation
mkdir -p "$STEP_DIR"

# Logging helper: status_fail <gate_id> <reason>
status_fail() {
    cat > "$STEP_DIR/STATUS.json" <<EOF
{ "status": "FAIL", "gate": "$1", "reason": "$2" }
EOF
    touch "$STEP_DIR/FAILED.tag"
    echo "STEP 01 FAILED at $1: $2" >&2
    exit 1
}

# 01 — structure-analyze
echo "[step01/01] structure-analyze"
bash "$SCRIPT_DIR/01_structure_analyze.sh" "$WORKDIR" \
    || status_fail "01_structure_analyze" "see structure_analyze/log"

# 02 — build dimer via polymer-builder
echo "[step01/02] build dimer (polymer-builder N=2)"
bash "$SCRIPT_DIR/02_build_dimer.sh" "$WORKDIR" \
    || status_fail "02_build_dimer" "see dimer/log"

# 03 — opls-pipeline on dimer (submits SLURM, waits)
echo "[step01/03] opls-pipeline on dimer"
bash "$SCRIPT_DIR/03_opls_on_dimer.sh" "$WORKDIR" \
    || status_fail "03_opls_on_dimer" "see opls_dimer/STATUS.json"

# 04 — extract polymer FF (middle-environment types)
echo "[step01/04] extract polymer FF"
python3 "$SCRIPT_DIR/04_extract_polymer_ff.py" "$WORKDIR" \
    || status_fail "04_extract_polymer_ff" "see polymer_ff/log"

# 05 — crystal_align (strip H/T, add PBC bond, align)
echo "[step01/05] crystal_align"
python3 "$SCRIPT_DIR/05_crystal_align.py" "$WORKDIR" \
    || status_fail "05_crystal_align" "see crystal_aligned/log"

# 06 — apply FF
echo "[step01/06] apply polymer FF"
python3 "$SCRIPT_DIR/06_apply_ff.py" "$WORKDIR" \
    || status_fail "06_apply_ff" "see final/log"

# 07 — verify (G1-G6)
echo "[step01/07] verify gates"
python3 "$SCRIPT_DIR/07_verify.py" "$WORKDIR" \
    || status_fail "07_verify" "see verification/REPORT.md"

# Success
cat > "$STEP_DIR/STATUS.json" <<EOF
{ "status": "PASS", "steps_completed": [1,2,3,4,5,6,7] }
EOF
echo ""
echo "STEP 01 COMPLETE. See $STEP_DIR/REPORT.md"
