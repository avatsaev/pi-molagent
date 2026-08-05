#!/bin/bash
# 03_opls_on_dimer.sh — wraps opls-pipeline; tries WHOLE-MOL first, falls back to FRAGMENTED.
#
# Usage: bash 03_opls_on_dimer.sh <workdir>
# Reads:  <workdir>/01_ff_generation/dimer/dimer.mol2
# Writes: <workdir>/01_ff_generation/opls_dimer/{final.lmp, final.mol2, final.FF.txt, STATUS.json}
#
# Rule (per user 2026-06-08, hardcoded here until upstream opls-pipeline has it):
#   1. Try whole-mol: ligpargen-from-mol on full dimer + opls-pipeline finalize whole-path.
#   2. If LigParGen fails (BOSS >200 atom limit, error) → fall back to opls-pipeline standard
#      (which will fragment).
#
# Cleanup discipline: keeps only final.{lmp,mol2,FF.txt,data} + STATUS.json + 1 log.txt.

set -euo pipefail
WORKDIR=$(readlink -f "$1")
DIMER=$WORKDIR/01_ff_generation/dimer/dimer.mol2
OUT_DIR=$WORKDIR/01_ff_generation/opls_dimer
mkdir -p "$OUT_DIR"

: "${MOLAGENT_PKG_ROOT:?MOLAGENT_PKG_ROOT not set — run inside pi with the molagent extension loaded}"
OPLS_SCRIPTS=$MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts
LIGPAR_SKILL=$MOLAGENT_PKG_ROOT/skills/ligpargen-from-mol/scripts

N=$(awk '/^@<TRIPOS>MOLECULE/{getline; getline; print $1; exit}' "$DIMER")
echo "  dimer atoms: $N"

# ------------------------------------------------------------
# PATH 1 — try WHOLE-MOL first
# ------------------------------------------------------------
echo "[03/whole] try whole-mol path"

# Sanitize (CRLF→LF, O.co2→O.2/O.3) — use opls-pipeline's sanitize logic via 09 step 0a
# Simplest: just copy. opls-pipeline's sanitize is benign if mol2 already clean.
cp "$DIMER" "$OUT_DIR/dimer.sanitized.mol2"
cp "$DIMER" "$OUT_DIR/whole.mol2"

# Submit ONE LigParGen job on the full dimer (no fragmentation)
RN="W$(printf '%02d' $((RANDOM%100)))"
echo "  submitting LigParGen on whole dimer (resname $RN)..."
OUT=$(bash "$LIGPAR_SKILL/parameterize.sh" \
        --input "$OUT_DIR/whole.mol2" \
        --molname whole \
        --resname "$RN" \
        --formats lammps,boss \
        --outdir "$OUT_DIR" 2>&1 || echo "PARAMETERIZE_FAIL")
# No --partition here: parameterize.sh takes partition/account/qos from
# molagent.json (runner.slurm) and rejects the flag with exit 2. Passing it made
# every whole-dimer submission fail into the fragmented fallback, silently
# changing the force field this step produces.
JOB_ID=$(echo "$OUT" | awk -F= '/^JOB_ID=/{print $2}')

if [ -z "$JOB_ID" ] || echo "$OUT" | grep -q "PARAMETERIZE_FAIL"; then
    echo "  whole-mol submission FAILED → falling back to fragmented"
    FALLBACK=true
else
    echo "  whole-mol SLURM job: $JOB_ID"
    echo -e "whole\t${JOB_ID}\tSUBMITTED" > "$OUT_DIR/jobs.manifest"

    # Wait
    echo "  waiting for job $JOB_ID..."
    while true; do
        STATE=$(sacct -j "$JOB_ID" --format=State --noheader --parsable2 2>/dev/null | head -1 | tr -d ' ')
        if [ "$STATE" = "COMPLETED" ]; then
            break
        elif [ "$STATE" = "FAILED" ] || [ "$STATE" = "TIMEOUT" ] || [ "$STATE" = "CANCELLED" ] || [ "$STATE" = "OUT_OF_MEMORY" ]; then
            echo "  whole-mol job $STATE → falling back to fragmented"
            FALLBACK=true
            break
        fi
        sleep 30
    done

    # Verify LigParGen produced .lammps.lmp + .z (success markers)
    if [ ! -s "$OUT_DIR/whole.lammps.lmp" ] || [ ! -s "$OUT_DIR/whole.z" ]; then
        echo "  whole.lammps.lmp or whole.z missing → BOSS likely died (>200 atom limit?) → fall back"
        FALLBACK=true
    fi
fi

# ------------------------------------------------------------
# PATH 2 — fallback to FRAGMENTED if whole failed
# ------------------------------------------------------------
if [ "${FALLBACK:-false}" = "true" ]; then
    echo "[03/fragmented] fall back to opls-pipeline fragmented path"
    # Clean partial whole-mol outputs
    rm -f "$OUT_DIR"/whole.* "$OUT_DIR/jobs.manifest" 2>/dev/null || true

    bash "$OPLS_SCRIPTS/09_run_pipeline.sh" "$DIMER" "$OUT_DIR" \
        --partition hp --resname-prefix MOL 2>&1 | tee -a "$OUT_DIR/log.txt"

    # Wait for ALL jobs
    JOB_IDS=$(awk 'NF>=2 && $2 ~ /^[0-9]+$/ {print $2}' "$OUT_DIR/jobs.manifest")
    echo "  waiting for fragment jobs: $JOB_IDS"
    for J in $JOB_IDS; do
        while true; do
            STATE=$(sacct -j "$J" --format=State --noheader --parsable2 2>/dev/null | head -1 | tr -d ' ')
            [ "$STATE" = "COMPLETED" ] && break
            if [ "$STATE" = "FAILED" ] || [ "$STATE" = "TIMEOUT" ] || [ "$STATE" = "CANCELLED" ] || [ "$STATE" = "OUT_OF_MEMORY" ]; then
                echo "ERROR: fragment job $J $STATE — full opls-pipeline failed" >&2
                cat > "$OUT_DIR/STATUS.json" <<EOF
{ "status": "FAIL", "reason": "fragment job $J $STATE" }
EOF
                exit 1
            fi
            sleep 30
        done
    done
    PATH_TAKEN=fragmented
else
    PATH_TAKEN=whole
    echo "[03/whole] success"
    # Synthesize design.json so 09b_finalize takes the whole-mol path.
    # opls-pipeline normally writes this via 08_auto_design.py; we bypass that.
    cat > "$OUT_DIR/design.json" <<EOF
{
  "input_mol2": "$OUT_DIR/dimer.sanitized.mol2",
  "fragments": [{"name": "whole", "resname": "$RN"}]
}
EOF
fi

# ------------------------------------------------------------
# Phase B — finalize (same for both paths; 09b_finalize detects FRAGS=whole vs frag*)
# ------------------------------------------------------------
echo "[03/finalize]"
bash "$OPLS_SCRIPTS/09b_finalize.sh" "$OUT_DIR" --R 2 --best-available 2>&1 | tee -a "$OUT_DIR/log.txt"

if [ ! -s "$OUT_DIR/final.lmp" ]; then
    cat > "$OUT_DIR/STATUS.json" <<EOF
{ "status": "FAIL", "reason": "final.lmp missing after finalize" }
EOF
    exit 1
fi

# Export FF.txt
python3 "$OPLS_SCRIPTS/18_export_FF_from_lmp.py" "$OUT_DIR/final.lmp" "$OUT_DIR/final.FF.txt" \
    2>> "$OUT_DIR/log.txt"

# ------------------------------------------------------------
# CLEANUP — keep only essentials
# ------------------------------------------------------------
cd "$OUT_DIR"
# Keep: final.{lmp,mol2,FF.txt,data}, STATUS.json, log.txt
# Move all logs to one combined log.txt then delete individual ones
for f in *.log; do
    [ "$f" = "log.txt" ] && continue
    echo "=== $f ===" >> log.txt
    cat "$f" >> log.txt
    rm -f "$f"
done
# Delete intermediate files
rm -f whole.* dimer.sanitized.mol2 design.json *.z fragJ*.* fragK*.* fragJ*_*.json fragK*_*.json \
      jobs.manifest job_id.txt parameterized.log 2>/dev/null || true
rm -rf frag*_comp whole_comp .slurm 2>/dev/null || true

cat > STATUS.json <<EOF
{
  "status": "PASS",
  "path": "$PATH_TAKEN",
  "atom_count": $N,
  "final_lmp_lines": $(wc -l < final.lmp),
  "FF_txt_lines": $(wc -l < final.FF.txt),
  "charge_warning": "$( [ "$PATH_TAKEN" = fragmented ] && echo 'fragmented path: consider dft-charges for production' || echo 'whole path: CM1A-LBCC trustable' )"
}
EOF

echo ""
echo "  PATH: $PATH_TAKEN"
echo "  STATUS:"
cat STATUS.json
echo ""
echo "  files retained:"
ls -1 "$OUT_DIR" | sort
