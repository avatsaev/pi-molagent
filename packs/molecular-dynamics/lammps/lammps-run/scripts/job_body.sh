#!/usr/bin/env bash
# job_body.sh <outdir> — run the planned LAMMPS deck and check the result.

set -uo pipefail

OUTDIR=${1:?usage: job_body.sh <outdir>}
OUTDIR=$(cd -- "$OUTDIR" 2>/dev/null && pwd) || {
    echo "ERROR: the output directory is not reachable from $(hostname): $1" >&2
    echo "       If this ran as a scheduler job, it is not shared with the" >&2
    echo "       compute nodes. Choose a directory that is." >&2
    exit 2; }
WORK="$OUTDIR"; LOGS="$OUTDIR/results"; RESULT="$OUTDIR/results"
PLAN="$OUTDIR/.job/plan.json"
SCRIPTS="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)" || exit 5
mkdir -p "$LOGS" || { echo "ERROR: cannot write into $OUTDIR" >&2; exit 2; }
exec > >(tee -a "$LOGS/job.log") 2>&1
echo "=== lammps-run start: $(date -u +%FT%TZ) on $(hostname) ==="

set_state() { printf '%s\n' "$1" > "$OUTDIR/.job/STATE"
              printf '%s\n' "${2:-}" > "$OUTDIR/.job/STATE.detail"; }
fail() { echo ""; echo "FAILED: $1"; set_state FAILED "$1"; exit 1; }

command -v python3 >/dev/null 2>&1 || fail "python3 is not on PATH on $(hostname)."
[ -f "$PLAN" ] || fail "no plan.json in $OUTDIR"

CFG=${MOLAGENT_EFFECTIVE_CONFIG:-}
[ -n "$CFG" ] && [ -f "$CFG" ] || fail "the molagent config is not readable from $(hostname):
     ${CFG:-(unset)}
   lammps.sh stages a copy into the output directory so the payload can read it,
   so this means that directory is not shared with this machine."

get() { python3 -c "import json,sys;print(json.load(open('$PLAN')).get(sys.argv[1],''))" "$1"; }
MODE=$(get mode); DECK=$(get deck); RES=$(get result)
# Use what the scheduler actually gave us. Asking mpirun for more ranks than the
# allocation has is a hard failure, and the plan's number is only a request.
NT=${SLURM_NTASKS:-$(python3 -c "
import json;print((json.load(open('$PLAN'))['slurm']).get('ntasks',1))")}
set_state RUNNING "mode=$MODE"
echo "mode=$MODE  deck=$DECK"

# ── locate LAMMPS ───────────────────────────────────────────────────────────
# Config first, then the site module, then a personal build. Resolved here, on
# the machine that will run it, not where the job was submitted.
eval "$(python3 - "$CFG" <<'PY'
import json, sys
b = (json.load(open(sys.argv[1])).get("binaries") or {})
def q(v): return "'" + str(v or "").replace("'", "'\\''") + "'"
print("LMP_CFG="  + q(b.get("lammps")))
print("LMP_MOD="  + q(b.get("lammps_module")))
print("LMP_FALL=" + q(b.get("lammps_fallback")))
PY
)"
if [ -n "${LMP_MOD:-}" ] && command -v module >/dev/null 2>&1; then
    module load "$LMP_MOD" >/dev/null 2>&1 || true
fi
LMP=""
for cand in "$LMP_CFG" "$LMP_FALL"; do
    [ -z "$cand" ] && continue
    if command -v "$cand" >/dev/null 2>&1; then LMP=$(command -v "$cand"); break; fi
    [ -x "$cand" ] && { LMP=$cand; break; }
done
[ -n "$LMP" ] || fail "LAMMPS was not found on $(hostname).
   Tried binaries.lammps ('${LMP_CFG:-unset}'), the module '${LMP_MOD:-unset}',
   and binaries.lammps_fallback ('${LMP_FALL:-unset}').
   Set one of them in molagent.json and run /molagent:doctor."
echo "lammps: $LMP"

# ── run ─────────────────────────────────────────────────────────────────────
echo ""
echo "[1/3] running $MODE"
cd "$WORK" || fail "cannot enter $WORK"
if command -v mpirun >/dev/null 2>&1 && [ "${NT:-1}" -gt 1 ]; then
    mpirun -np "$NT" "$LMP" -in "$DECK" -log "$LOGS/log.lammps" > "$LOGS/lammps.log" 2>&1
else
    "$LMP" -in "$DECK" -log "$LOGS/log.lammps" > "$LOGS/lammps.log" 2>&1
fi
RC=$?
tail -20 "$LOGS/lammps.log" | sed 's/^/      /'
[ "$RC" -eq 0 ] || fail "LAMMPS exited $RC — see results/lammps.log"
[ -s "$RES" ] || fail "LAMMPS finished but wrote no result at $RES — see results/lammps.log"

# A .data carries positions but no bond orders, so nothing downstream can use it
# directly. When the run started from a mol2, hand back a mol2: the original
# topology, which was never what needed fixing, with the relaxed coordinates.
SRC=$(python3 -c "import json;print(json.load(open('$PLAN'))['input']['path'])")
case "$SRC" in
  *.mol2)
    OUTMOL2="$RESULT/$(basename "${RES%.*}").mol2"
    python3 "$SCRIPTS/writeback_mol2.py" "$SRC" "$RES" "$OUTMOL2" 2>&1 | sed 's/^/      /'
    [ -s "$OUTMOL2" ] || fail "could not write the relaxed structure back as a mol2"
    ;;
esac

# The structure the run started from, beside what it produced, so results/ shows
# both ends without going back to the run directory.
DATA=$(python3 -c "import json;print(json.load(open('$PLAN'))['data'])" 2>/dev/null)
if [ -n "$DATA" ] && [ -f "$DATA" ]; then
    cp -n "$DATA" "$RESULT/initial_$(basename "$DATA")" 2>/dev/null || true
fi

echo ""
echo "[2/3] verification"
python3 "$SCRIPTS/verify_run.py" "$OUTDIR" | tee "$LOGS/verify.log"
VRC=${PIPESTATUS[0]}
# Has the last run settled? equilibration-check on its thermo block; its verdict is reported, it fails nothing.
EQ=$(get eqcheck); EQV=""
if [ -n "$EQ" ] && [ -f "$EQ" ] && [ "$VRC" -eq 0 ]; then
    echo ""
    echo "[3/3] equilibration of the last run"
    python3 "$EQ" "$LOGS/log.lammps" | tee "$LOGS/equilibration.txt"
    EQV=$(sed -n 's/^VERDICT=//p' "$LOGS/equilibration.txt")
fi
if [ "$VRC" -eq 0 ]; then
    set_state DONE "$MODE finished and passed every check${EQV:+; equilibration $EQV}"
else
    set_state FAILED "verification failed — see results/verify.log"
fi
python3 "$SCRIPTS/report.py" "$OUTDIR" || true
echo ""
echo "=== lammps-run end: $(date -u +%FT%TZ)  STATE=$(cat "$OUTDIR/.job/STATE") ==="
exit "$VRC"
