#!/bin/bash
# 00_run_step04.sh — orchestrator for step 04 (LAMMPS candidate generation + OPLS rank).
#
# Thin driver over the existing validated step04 scripts (RULE #2 — no rewrite):
#   01_merge_ff.py   → 04_lammps/crystal_data/    (merge FF onto step03 cells)
#   02_setup_jobs.py → 04_lammps/jobs/ + manifest  (per protocol×method×cell run.sh)
#   [sbatch each job run.sh]                        (SLURM — the ~5000 relaxations)
#   04_monitor.py    → wait for completion
#   05_harvest.py    → 04_lammps/results.csv       (PE, VOL, DENSITY, ...)
#   06_rank_opls.py  → 05_opls_screen/{leaderboard,topN}.csv   (e_at = PE/n_atoms)
#
# Blocking gate: crash rate > 20% → STOP (STATUS.json), do not proceed to ranking.
#
# Usage: bash 00_run_step04.sh <workdir> [--max-per-cell N] [--topn N] \
#                                        [--protocols F H03 ...] [--methods A]
# Requires step 03 completed (03_sidechain cells present).

set -euo pipefail

WORKDIR=""
MAXPC=""
TOPN=200
EXTRA=()
while [ $# -gt 0 ]; do
    case "$1" in
        --max-per-cell) MAXPC=$2; shift 2;;
        --topn) TOPN=$2; shift 2;;
        # Emit the flag ONCE followed by all values: 02_setup_jobs.py uses nargs="+",
        # so repeated `--protocols X --protocols Y` keeps only the LAST (Y). Must be
        # `--protocols X Y Z`. (Bug: pre-fix, only the last protocol/method ran.)
        --protocols) shift; EXTRA+=(--protocols); while [ $# -gt 0 ] && [[ "$1" != --* ]]; do EXTRA+=("$1"); shift; done;;
        --methods)   shift; EXTRA+=(--methods);   while [ $# -gt 0 ] && [[ "$1" != --* ]]; do EXTRA+=("$1"); shift; done;;
        *) [ -z "$WORKDIR" ] && WORKDIR=$(readlink -f "$1"); shift;;
    esac
done
[ -z "$WORKDIR" ] && { echo "Usage: bash 00_run_step04.sh <workdir> [--max-per-cell N] [--topn N]" >&2; exit 1; }

SCRIPT_DIR=$(dirname "$(readlink -f "$0")")
STEP=$WORKDIR/04_lammps
mkdir -p "$STEP"

# 01_merge_ff rebuilds FF topology for every conformer — minutes of CPU for a large K.
# Run it as a SLURM job (not on the orchestrator/login node); wait and check success.
# (Header mirrors the LAMMPS run.sh convention in 02_setup_jobs.py.)
echo "[step04] 01_merge_ff (SLURM job — keeps the login node clean)"
# Allocation from molagent.json (runner.slurm.*); flags omitted when unset.
eval "$(python3 - "${MOLAGENT_EFFECTIVE_CONFIG:-}" <<'PYCFG'
import json, sys
p = sys.argv[1] if len(sys.argv) > 1 else ""
cfg = {}
if p:
    try:
        cfg = json.load(open(p))
    except Exception:
        cfg = {}
s = (cfg.get("runner") or {}).get("slurm") or {}
def q(v): return "'" + str(v or "").replace("'", "'\\''") + "'"
print("SL_PARTITION=" + q(s.get("default_partition")))
print("SL_ACCOUNT="   + q(s.get("account")))
print("SL_QOS="       + q(s.get("qos")))
PYCFG
)"
if [ -z "$SL_PARTITION" ]; then
    echo "[step04] ERROR: no SLURM partition. Set runner.slurm.default_partition in molagent.json." >&2
    exit 2
fi
MERGE_JID=$(sbatch --parsable \
    --job-name=pcsp_merge --partition="$SL_PARTITION" \
    ${SL_ACCOUNT:+--account="$SL_ACCOUNT"} ${SL_QOS:+--qos="$SL_QOS"} \
    --nodes=1 --ntasks=1 --mem=8gb --time=00:40:00 \
    --output="$STEP/merge_%j.log" --error="$STEP/merge_%j.err" \
    --wrap="source ~/miniconda3/etc/profile.d/conda.sh 2>/dev/null; conda activate base 2>/dev/null; exec python3 '$SCRIPT_DIR/01_merge_ff.py' '$WORKDIR'")
[ -z "$MERGE_JID" ] && { echo "ERROR: failed to submit 01_merge_ff" >&2; exit 1; }
echo "  merge job $MERGE_JID — waiting for it to clear the queue"
while squeue -h -j "$MERGE_JID" 2>/dev/null | grep -q .; do sleep 20; done
MST=$(sacct -j "$MERGE_JID" -n -X -o State 2>/dev/null | head -1 | awk '{print $1}')
if [ "$MST" != "COMPLETED" ]; then
    echo "ERROR: 01_merge_ff SLURM job $MERGE_JID ended: $MST" >&2
    tail -20 "$STEP"/merge_"${MERGE_JID}".err 2>/dev/null >&2
    exit 1
fi
echo "  merge done (job $MERGE_JID)"

echo "[step04] 02_setup_jobs"
SETUP_ARGS=("$WORKDIR")
[ -n "$MAXPC" ] && SETUP_ARGS+=(--max-per-cell "$MAXPC")
SETUP_ARGS+=("${EXTRA[@]}")
python3 "$SCRIPT_DIR/02_setup_jobs.py" "${SETUP_ARGS[@]}"

echo "[step04] submitting LAMMPS jobs"
JOBIDS=()
while read -r JD; do
    JID=$(cd "$JD" && sbatch --parsable run.sh)
    JOBIDS+=("$JID")
    echo "  submitted $(basename "$JD") -> $JID"
done < <(python3 -c "import json,sys; [print(j['job_dir']) for j in json.load(open('$STEP/jobs/manifest.json'))]")
printf '%s\n' "${JOBIDS[@]}" > "$STEP/jobs/jobids.txt"
echo "  ${#JOBIDS[@]} jobs submitted"

echo "[step04] waiting for SLURM jobs to clear the queue"
while :; do
    LEFT=0
    while read -r JID; do
        [ -z "$JID" ] && continue
        if squeue -h -j "$JID" 2>/dev/null | grep -q .; then LEFT=$((LEFT+1)); fi
    done < "$STEP/jobs/jobids.txt"
    [ "$LEFT" -eq 0 ] && break
    echo "  $LEFT job(s) still in queue; sleeping 300s"
    sleep 300
done

echo "[step04] 04_monitor (final status)"
python3 "$SCRIPT_DIR/04_monitor.py" "$WORKDIR" || true

echo "[step04] 05_harvest"
python3 "$SCRIPT_DIR/05_harvest.py" "$WORKDIR"

# Blocking gate: crash rate. attempted = sum of manifest n_structs; done = rows in results.csv.
ATTEMPTED=$(python3 -c "import json; print(sum(j['n_structs'] for j in json.load(open('$STEP/jobs/manifest.json'))))")
DONE=$(($(wc -l < "$STEP/results.csv") - 1))
CRASH=$(python3 -c "a=$ATTEMPTED; d=$DONE; print(0 if a==0 else round(100*(a-d)/a))")
echo "[step04] attempted=$ATTEMPTED done=$DONE crash=${CRASH}%"
if [ "$CRASH" -gt 20 ]; then
    python3 -c "import json; json.dump({'stage':'04_lammps','status':'FAIL_GATE','crash_pct':$CRASH,'attempted':$ATTEMPTED,'done':$DONE}, open('$WORKDIR/STATUS.json','w'), indent=2)"
    echo "[step04] GATE FAIL: crash rate ${CRASH}% > 20% — STOP. Inspect a lammps.log before proceeding." >&2
    exit 1
fi

echo "[step04] 06_rank_opls (top-$TOPN)"
python3 "$SCRIPT_DIR/06_rank_opls.py" "$WORKDIR" --topn "$TOPN"
echo "[step04] DONE — leaderboard at $WORKDIR/05_opls_screen/"
