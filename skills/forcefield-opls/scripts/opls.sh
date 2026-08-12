#!/bin/bash
# opls.sh — the only entry point of the forcefield-opls skill.
#
#   opls.sh prep   <input> <outdir>                any format -> mol2, identify it
#   opls.sh plan   <input> <outdir> [flags]        decide everything, submit nothing
#   opls.sh run    <outdir>                        submit ONE job that does the rest
#   opls.sh status <outdir>                        one screen: state and next action
#
# Nothing in this skill asks the caller to compute, compare, poll or judge.
# If a fact is missing, `plan` stops with NEED: lines and exit 10.

set -uo pipefail
SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() {
    sed -n '2,11p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit "${1:-2}"
}

need_env() {
    if [ -z "${MOLAGENT_EFFECTIVE_CONFIG:-}" ] || [ -z "${MOLAGENT_PKG_ROOT:-}" ]; then
        {
            echo "ERROR: this skill reads its scheduler settings and LigParGen paths from"
            echo "       molagent.json, and needs the molagent extension to say where it is."
            echo ""
            [ -z "${MOLAGENT_PKG_ROOT:-}" ]         && echo "       MOLAGENT_PKG_ROOT         is not set"
            [ -z "${MOLAGENT_EFFECTIVE_CONFIG:-}" ] && echo "       MOLAGENT_EFFECTIVE_CONFIG is not set"
            echo ""
            echo "       Run this from inside pi. If molagent was never configured:"
            echo "         /molagent:init --global      then      /molagent:doctor"
        } >&2
        exit 4
    fi
}

cfgval() { python3 -c "
import json,os,sys
d=json.load(open(os.environ['MOLAGENT_EFFECTIVE_CONFIG']))
cur=d
for k in sys.argv[1].split('.'):
    cur=(cur or {}).get(k)
print(cur if cur is not None else '')" "$1"; }

planval() { python3 -c "
import json,sys
d=json.load(open(sys.argv[1]))
cur=d
for k in sys.argv[2].split('.'):
    cur=(cur or {}).get(k)
print(cur if cur is not None else '')" "$1" "$2"; }

# ── prep ─────────────────────────────────────────────────────────────────────
cmd_prep() {
    need_env
    [ $# -eq 2 ] || usage
    local SRC OUTDIR
    SRC=$(readlink -f "$1" 2>/dev/null) || { echo "ERROR: no such file: $1" >&2; exit 2; }
    [ -f "$SRC" ] || { echo "ERROR: no such file: $1" >&2; exit 2; }
    mkdir -p "$2" || exit 2
    OUTDIR=$(cd "$2" && pwd)
    local JOBD="$OUTDIR/.job"; mkdir -p "$JOBD"

    local MODE PART ACCT QOS SUB
    MODE=$(cfgval runner.mode); [ -n "$MODE" ] || MODE=slurm
    PART=$(cfgval runner.slurm.default_partition)
    ACCT=$(cfgval runner.slurm.account)
    QOS=$(cfgval runner.slurm.qos)
    SUB=$(cfgval runner.slurm.submitter); [ -n "$SUB" ] || SUB=sbatch
    if [ "$MODE" = "slurm" ] && [ -z "$PART" ]; then
        echo "ERROR: runner.slurm.default_partition is not set in molagent.json." >&2
        echo "       Set it, then run /molagent:doctor." >&2
        exit 4
    fi

    local SAFE JS
    SAFE=$(basename "$SRC" | tr -d '\n' | tr -c 'A-Za-z0-9_-' '_')
    JS="$JOBD/prep.sh"
    {
        echo "#!/bin/bash"
        echo "#SBATCH --job-name=prep_${SAFE}"
        echo "#SBATCH --nodes=1"
        echo "#SBATCH --ntasks=1"
        echo "#SBATCH --mem=4gb"
        echo "#SBATCH --time=00:15:00"
        [ -n "$PART" ] && echo "#SBATCH --partition=${PART}"
        [ -n "$ACCT" ] && echo "#SBATCH --account=${ACCT}"
        [ -n "$QOS"  ] && echo "#SBATCH --qos=${QOS}"
        echo "#SBATCH --output=${JOBD}/prep_%j.log"
        echo "#SBATCH --error=${JOBD}/prep_%j.err"
        echo ""
        echo "export MOLAGENT_PKG_ROOT='${MOLAGENT_PKG_ROOT}'"
        echo "export MOLAGENT_EFFECTIVE_CONFIG='${MOLAGENT_EFFECTIVE_CONFIG}'"
        echo "bash '${SCRIPTS}/prep_body.sh' '${SRC}' '${OUTDIR}'"
    } > "$JS"
    chmod +x "$JS"

    case "$MODE" in
      dry-run)
        echo "DRY_RUN=1  (runner.mode=dry-run — nothing submitted)"
        cat "$JS" ;;
      local)
        echo "RUN_MODE=local — running prep here, in the foreground."
        bash "$JS" ;;
      *)
        local OUT JOBID
        OUT=$("$SUB" "$JS" 2>&1); JOBID=$(echo "$OUT" | awk '{print $NF}')
        if ! [[ "$JOBID" =~ ^[0-9]+$ ]]; then
            echo "ERROR: the submitter did not return a job id." >&2
            echo "       $SUB said: $OUT" >&2
            exit 6
        fi
        printf '%s\n' "$JOBID" > "$JOBD/prep_jobid"
        printf 'PREPARING\n' > "$OUTDIR/STATE"
        printf 'prep job %s queued\n' "$JOBID" > "$OUTDIR/STATE.detail"
        echo "STATE=PREPARING"
        echo "JOB=$JOBID"
        echo ""
        echo "It converts the file to mol2 and identifies the molecule."
        echo "Do not poll it. When it is done:"
        echo "    opls.sh plan $SRC $OUTDIR" ;;
    esac
}

# ── plan ─────────────────────────────────────────────────────────────────────
cmd_plan() {
    need_env
    [ $# -ge 2 ] || usage
    python3 "$SCRIPTS/plan.py" "$@"
    local rc=$?
    local outdir
    outdir=$(cd "$2" 2>/dev/null && pwd) || return $rc
    if [ "$rc" -eq 0 ]; then
        echo ""
        python3 "$SCRIPTS/render_plan.py" "$outdir/plan.json" | tee "$outdir/PLAN.txt"
    fi
    return $rc
}

# ── run ──────────────────────────────────────────────────────────────────────
cmd_run() {
    need_env
    [ $# -eq 1 ] || usage
    local OUTDIR; OUTDIR=$(cd "$1" 2>/dev/null && pwd) || {
        echo "ERROR: no such directory: $1" >&2; exit 12; }
    local PLAN="$OUTDIR/plan.json"
    [ -f "$PLAN" ] || { echo "ERROR: no plan.json in $OUTDIR — run 'opls.sh plan' first." >&2; exit 12; }

    local STATE; STATE=$(cat "$OUTDIR/STATE" 2>/dev/null || echo UNKNOWN)
    if [ "$STATE" = "NEEDS_INPUT" ]; then
        echo "ERROR: this plan is incomplete — it is waiting on an answer from the user." >&2
        echo "       Read $OUTDIR/STATE.detail, ask that question, then re-run plan." >&2
        exit 13
    fi

    # A plan describes ONE exact input. If the file changed since, every atom id
    # in the carved fragments may now point somewhere else.
    local WANT GOT SRC
    SRC=$(planval "$PLAN" input.path)
    WANT=$(planval "$PLAN" input.sha256)
    GOT=$(python3 -c "
import hashlib, sys
h = hashlib.sha256()
with open(sys.argv[1], 'rb') as fh:
    for chunk in iter(lambda: fh.read(65536), b''):
        h.update(chunk)
print(h.hexdigest())" "$SRC" 2>/dev/null)
    if [ "$WANT" != "$GOT" ]; then
        {
            echo "ERROR: the input file changed after this plan was made."
            echo "         input:   $SRC"
            echo "         planned: ${WANT:0:16}…"
            echo "         now:     ${GOT:0:16}…"
            echo ""
            echo "       The carved fragments refer to atom ids in the planned file, so"
            echo "       running now would parameterize a mixture of two structures."
            echo "       Re-run 'opls.sh plan' on the current file."
        } >&2
        exit 11
    fi

    local SAFE MODE PART ACCT QOS SUB TIME MEM
    SAFE=$(planval "$PLAN" molname | tr -d '\n' | tr -c 'A-Za-z0-9_-' '_')
    MODE=$(planval "$PLAN" slurm.mode); PART=$(planval "$PLAN" slurm.partition)
    ACCT=$(planval "$PLAN" slurm.account); QOS=$(planval "$PLAN" slurm.qos)
    SUB=$(planval "$PLAN" slurm.submitter); TIME=$(planval "$PLAN" slurm.time)
    MEM=$(planval "$PLAN" slurm.mem)
    local JOBD="$OUTDIR/.job"; mkdir -p "$JOBD"
    local JS="$JOBD/job.sh"

    {
        echo "#!/bin/bash"
        echo "#SBATCH --job-name=ff_${SAFE}"
        echo "#SBATCH --nodes=1"
        echo "#SBATCH --ntasks=1"
        echo "#SBATCH --mem=${MEM}"
        echo "#SBATCH --time=${TIME}"
        [ -n "$PART" ] && echo "#SBATCH --partition=${PART}"
        [ -n "$ACCT" ] && echo "#SBATCH --account=${ACCT}"
        [ -n "$QOS"  ] && echo "#SBATCH --qos=${QOS}"
        echo "#SBATCH --output=${JOBD}/job_%j.log"
        echo "#SBATCH --error=${JOBD}/job_%j.err"
        echo ""
        echo "export MOLAGENT_PKG_ROOT='${MOLAGENT_PKG_ROOT}'"
        echo "export MOLAGENT_EFFECTIVE_CONFIG='${MOLAGENT_EFFECTIVE_CONFIG}'"
        echo "bash '${SCRIPTS}/job_body.sh' '${OUTDIR}'"
    } > "$JS"
    chmod +x "$JS"

    case "$MODE" in
      dry-run)
        echo "DRY_RUN=1  (runner.mode=dry-run — nothing submitted)"
        echo "SUBMIT_CMD would be: $SUB $JS"
        echo "----- generated job script -----"
        cat "$JS"
        ;;
      local)
        echo "RUN_MODE=local — running here, in the foreground."
        echo "STATE will be written to $OUTDIR/STATE when it finishes."
        bash "$JS"
        ;;
      *)
        local OUT JOBID
        OUT=$("$SUB" "$JS" 2>&1); JOBID=$(echo "$OUT" | awk '{print $NF}')
        if ! [[ "$JOBID" =~ ^[0-9]+$ ]]; then
            echo "ERROR: the submitter did not return a job id." >&2
            echo "       $SUB said: $OUT" >&2
            echo "       Quote that to the user. Do not resubmit blindly." >&2
            exit 6
        fi
        printf '%s\n' "$JOBID" > "$JOBD/jobid"
        printf 'SUBMITTED\n' > "$OUTDIR/STATE"
        printf 'job %s queued\n' "$JOBID" > "$OUTDIR/STATE.detail"
        echo "STATE=SUBMITTED"
        echo "JOB=$JOBID"
        echo "SCRIPT=$JS"
        echo ""
        echo "The job does everything else on its own: identity check, LigParGen,"
        echo "the whole->fragment fallback if needed, stitching, and verification."
        echo "Do not poll it. Check back later with:"
        echo "    opls.sh status $OUTDIR"
        ;;
    esac
}

# ── status ───────────────────────────────────────────────────────────────────
cmd_status() {
    [ $# -eq 1 ] || usage
    local OUTDIR; OUTDIR=$(cd "$1" 2>/dev/null && pwd) || {
        echo "STATE=NO_SUCH_DIR"; echo "NEXT=check the path"; exit 0; }
    local STATE JOBID DETAIL
    STATE=$(cat "$OUTDIR/STATE" 2>/dev/null || echo NO_PLAN)
    DETAIL=$(cat "$OUTDIR/STATE.detail" 2>/dev/null || echo "")
    JOBID=$(cat "$OUTDIR/.job/jobid" 2>/dev/null || echo "")

    # A job killed by walltime or OOM never runs its own epilogue, so STATE is
    # still whatever it was mid-run. Queue absence plus an unfinished STATE is
    # the only way to see that from outside.
    [ -z "$JOBID" ] && JOBID=$(cat "$OUTDIR/.job/prep_jobid" 2>/dev/null || echo "")
    if [ -n "$JOBID" ] && [ "$STATE" = "SUBMITTED" -o "$STATE" = "RUNNING" -o "$STATE" = "PREPARING" ]; then
        if command -v squeue >/dev/null 2>&1; then
            if [ -z "$(squeue -h -j "$JOBID" -o %T 2>/dev/null)" ]; then
                STATE=VANISHED
                DETAIL="job $JOBID is no longer in the queue but never wrote a final state — killed by walltime, memory, or a node failure"
            fi
        fi
    fi

    echo "STATE=$STATE"
    [ -n "$JOBID"  ] && echo "JOB=$JOBID"
    [ -n "$DETAIL" ] && echo "DETAIL=$DETAIL"
    [ -f "$OUTDIR/plan.json" ] && echo "ROUTE=$(planval "$OUTDIR/plan.json" route)"

    case "$STATE" in
      NO_PLAN)     echo "NEXT=run 'opls.sh plan <input> $OUTDIR'  (non-mol2 input: 'opls.sh prep <input> $OUTDIR' first)";;
      PREPARING)   echo "NEXT=nothing. The prep job is converting and identifying the molecule.";;
      PREPARED)    echo "NEXT=run 'opls.sh plan <input> $OUTDIR'";;
      NEEDS_INPUT) echo "NEXT=ask the user the NEED question in $OUTDIR/STATE.detail, then re-run plan";;
      PLANNED)     echo "NEXT=show $OUTDIR/PLAN.txt to the user; on their go-ahead run 'opls.sh run $OUTDIR'";;
      SUBMITTED|RUNNING)
                   echo "NEXT=nothing. The job is doing the work. Check again later.";;
      DONE)        echo "FINAL=$OUTDIR/work/final.lmp"
                   echo "NEXT=report $OUTDIR/REPORT.md to the user";;
      FAILED)      echo "NEXT=read $OUTDIR/REPORT.md — it names the failed check and the log";;
      VANISHED)    echo "NEXT=read $OUTDIR/.job/job_${JOBID}.log and tell the user; do not resubmit blindly";;
    esac
}

case "${1:-}" in
    prep)   shift; cmd_prep   "$@";;
    plan)   shift; cmd_plan   "$@";;
    run)    shift; cmd_run    "$@";;
    status) shift; cmd_status "$@";;
    -h|--help|help|"") usage 0;;
    *) echo "Unknown command: $1" >&2; usage;;
esac
