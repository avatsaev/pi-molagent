#!/bin/bash
# 00_run_step03.sh — orchestrator for step 03 (universal sidechain population).
#
# Chain: 01 (derive roles) → 02 (Method A random walk) → 04 (verify)
# (Method B, the deprecated rotamer portfolio, was removed — see notes/HISTORY.md
#  Appendix C for the historical record of why.)
#
# Usage: bash 00_run_step03.sh <workdir> [--n-conf N]
# Requires step 02 completed.

set -euo pipefail

WORKDIR=""
N_CONF=50
while [ $# -gt 0 ]; do
    case "$1" in
        --n-conf) N_CONF=$2; shift 2;;
        *) [ -z "$WORKDIR" ] && WORKDIR=$(readlink -f "$1"); shift;;
    esac
done
[ -z "$WORKDIR" ] && { echo "Usage: bash 00_run_step03.sh <workdir> [--n-conf N]" >&2; exit 1; }

SCRIPT_DIR=$(dirname "$(readlink -f "$0")")
test -f "$WORKDIR/02_backbone/STATUS.json" || { echo "ERROR: step 02 not complete (no $WORKDIR/02_backbone/STATUS.json)" >&2; exit 1; }
test -f "$WORKDIR/02_backbone/backbone_roles.json" || { echo "ERROR: backbone_roles.json missing" >&2; exit 1; }

STEP_DIR=$WORKDIR/03_sidechain
mkdir -p "$STEP_DIR"

status_fail() {
    cat > "$STEP_DIR/STATUS.json" <<EOF
{ "status": "FAIL", "gate": "$1", "reason": "$2" }
EOF
    touch "$STEP_DIR/FAILED.tag"
    echo "STEP 03 FAILED at $1: $2" >&2
    exit 1
}

# 01 — derive sidechain roles
echo "[step03/01] derive sidechain roles"
python3 "$SCRIPT_DIR/01_derive_sidechain_roles.py" "$WORKDIR" \
    || status_fail "01_derive_sidechain_roles" "see stderr"

# 02 — Method A
echo "[step03/02] Method A (random walk) n_conf=$N_CONF"
python3 "$SCRIPT_DIR/02_run_method_A.py" "$WORKDIR" --n-conf "$N_CONF" \
    || status_fail "02_run_method_A" "see method_A/logs"

# 04 — verify
echo "[step03/04] verify"
python3 "$SCRIPT_DIR/04_verify.py" "$WORKDIR" \
    || status_fail "04_verify" "see REPORT.md"

echo ""
echo "STEP 03 COMPLETE. See $STEP_DIR/REPORT.md"
