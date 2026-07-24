#!/bin/bash
# 00_run_step02.sh — orchestrator for step 02 (backbone enumeration, K=1/2/3)
#
# Chain: 01 (derive roles) → 02 (generate cells) → 03 (verify)
#
# Usage: bash 00_run_step02.sh <workdir>
# Requires step01 already completed (needs <workdir>/01_ff_generation/structure_analyze/report.json)

set -euo pipefail

if [ $# -lt 1 ]; then
    echo "Usage: bash 00_run_step02.sh <workdir>" >&2
    exit 1
fi
WORKDIR=$(readlink -f "$1")
SCRIPT_DIR=$(dirname "$(readlink -f "$0")")

# Sanity
test -f "$WORKDIR/input/polymer.mol2" || { echo "ERROR: $WORKDIR/input/polymer.mol2 missing" >&2; exit 1; }
test -f "$WORKDIR/input/config.json"  || { echo "ERROR: $WORKDIR/input/config.json missing" >&2; exit 1; }
test -f "$WORKDIR/01_ff_generation/structure_analyze/report.json" || {
    echo "ERROR: structure_analyze report missing. Run step 01 first." >&2; exit 1; }

STEP_DIR=$WORKDIR/02_backbone
mkdir -p "$STEP_DIR"

status_fail() {
    cat > "$STEP_DIR/STATUS.json" <<EOF
{ "status": "FAIL", "gate": "$1", "reason": "$2" }
EOF
    touch "$STEP_DIR/FAILED.tag"
    echo "STEP 02 FAILED at $1: $2" >&2
    exit 1
}

# 01 — derive roles
echo "[step02/01] derive backbone roles"
python3 "$SCRIPT_DIR/01_derive_backbone_roles.py" "$WORKDIR" \
    || status_fail "01_derive_backbone_roles" "see stderr"

# 02 — generate cells
echo "[step02/02] generate cells"
python3 "$SCRIPT_DIR/02_backbone_gen.py" "$WORKDIR" \
    || status_fail "02_backbone_gen" "see stderr"

# 03 — verify
echo "[step02/03] verify"
python3 "$SCRIPT_DIR/03_verify.py" "$WORKDIR" \
    || status_fail "03_verify" "see verification/REPORT.md"

# Done
K=$(python3 -c "import json; print(json.load(open('$STEP_DIR/backbone_roles.json'))['K'])")
N=$(python3 -c "import json; print(json.load(open('$STEP_DIR/STATUS.json'))['cell_count'])" 2>/dev/null || echo "?")
cat > "$STEP_DIR/STATUS.json" <<EOF
{ "status": "PASS", "K": $K, "cell_count": $N }
EOF
echo ""
echo "STEP 02 COMPLETE. K=$K, $N cells. See $STEP_DIR/"
