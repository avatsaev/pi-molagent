#!/bin/bash
# lammps.sh — the only entry point of the lammps-run skill.
#
#   lammps.sh plan   <structure> <outdir> --mode relax|nvt|npt [flags]
#   lammps.sh run    <outdir>                        execute the plan
#   lammps.sh status <outdir>                        one screen: state and next action
#
# If a fact is missing, `plan` stops with NEED: lines and exit 10.

set -uo pipefail
SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" || {
    echo "ERROR: cannot resolve this script's own directory." >&2; exit 5; }

usage() {
    sed -n '2,8p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit "${1:-2}"
}

# ── portability ──────────────────────────────────────────────────────────────
# `readlink -f` is GNU-only: BSD/macOS readlink does not canonicalise a regular
# file. Resolve with cd+pwd, which is POSIX and works for both.
abspath() {
    local p=$1 d b
    d=$(dirname -- "$p"); b=$(basename -- "$p")
    d=$(cd -- "$d" 2>/dev/null && pwd) || return 1
    if [ "$b" = "/" ] || [ "$b" = "." ]; then printf '%s\n' "$d"
    else printf '%s\n' "${d%/}/$b"; fi
}

die() { printf '%s\n' "$@" >&2; exit "${DIE_CODE:-2}"; }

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

# ── config ───────────────────────────────────────────────────────────────────
# Read once, here, and say precisely what is wrong.
check_config() {
    local p=$MOLAGENT_EFFECTIVE_CONFIG
    if [ ! -e "$p" ]; then
        DIE_CODE=4 die \
          "ERROR: the molagent config does not exist at the path this session was given." \
          "         path: $p" \
          "       This is the path in \$MOLAGENT_EFFECTIVE_CONFIG. Nothing is wrong with your" \
          "       settings; the file itself is not there. Re-open pi, or run /molagent:doctor."
    fi
    if [ ! -r "$p" ]; then
        DIE_CODE=4 die "ERROR: the molagent config exists but cannot be read: $p"
    fi
    python3 - "$p" <<'PY' || DIE_CODE=4 die "ERROR: the molagent config is not valid JSON: $MOLAGENT_EFFECTIVE_CONFIG"
import json, sys
json.load(open(sys.argv[1]))
PY
}

cfgval() { python3 - "$MOLAGENT_EFFECTIVE_CONFIG" "$1" <<'PY'
import json, sys
cur = json.load(open(sys.argv[1]))
for k in sys.argv[2].split('.'):
    if not isinstance(cur, dict):
        cur = None; break
    cur = cur.get(k)
print('' if cur is None else cur)
PY
}

planval() { python3 - "$1" "$2" <<'PY'
import json, sys
cur = json.load(open(sys.argv[1]))
for k in sys.argv[2].split('.'):
    if not isinstance(cur, dict):
        cur = None; break
    cur = cur.get(k)
print('' if cur is None else cur)
PY
}

# Everything the job touches lives under the output directory, so if that is not
# shared with the machine that runs the job, nothing works -- and the failure is
# invisible: the scheduler cannot even open its own log file, so the job dies
# with no output anywhere. Refuse at submit time instead.
#
# Only the well-known node-local roots are rejected, and only when a scheduler is
# involved. /home, /scratch, /work, /groups, /xdisk and the like are untouched.
check_outdir_shared() {
    local outdir=$1
    [ "$MODE" = "slurm" ] || return 0
    case "$outdir" in
      *\ *)
        DIE_CODE=2 die \
          "ERROR: the output directory has a space in its path:" \
          "         $outdir" \
          "       SLURM cannot carry it. sbatch splits the path on the space, an" \
          "       absolute #SBATCH --output= is rejected as an invalid directive, and a" \
          "       relative one leaves the job running with its log written nowhere -- so" \
          "       a failure arrives as silence." \
          "       Rename the folder without spaces and run this again." ;;
      /tmp/*|/tmp|/var/tmp/*|/var/tmp|/dev/shm/*|/run/*|/scratch/local/*)
        DIE_CODE=2 die \
          "ERROR: the output directory is on node-local storage:" \
          "         $outdir" \
          "       The job runs on a different machine and cannot see it -- not the results," \
          "       not the staged config, not even its own log file, so it would fail with no" \
          "       output at all." \
          "       Choose a directory on shared storage (home, scratch, project space)." ;;
    esac
}

# Stage the config where the payload can actually read it.
#
# pi writes the effective config into a per-session directory under the system
# temp dir. On a cluster that is node-local: the submitting host and the compute
# host see different /tmp, so a path that is valid here does not exist there.
# The outdir is the one location that must be reachable from both -- the job
# writes its results into it -- so the config is copied there and the job is
# pointed at the copy.
#
# Rewritten on every submit. A copy left by an earlier session must never be
# picked up by a later run.
stage_config() {
    local outdir=$1 jobd=$1/.job dest
    mkdir -p "$jobd" || DIE_CODE=2 die "ERROR: cannot create $jobd"
    dest="$jobd/config.json"
    rm -f "$dest" "$jobd/config.local.json"
    python3 - "$MOLAGENT_EFFECTIVE_CONFIG" "$dest" <<'PY' || \
        DIE_CODE=4 die "ERROR: could not stage the config into the output directory."
import json, os, sys
cfg = json.load(open(sys.argv[1]))
tmp = sys.argv[2] + ".tmp"
with open(tmp, "w") as fh:
    json.dump(cfg, fh, indent=2)
os.replace(tmp, sys.argv[2])
PY
    printf '%s\n' "$dest"
}

# ── scheduler dispatch ──────────────────────────────────────────────────────
# Reads: MODE PART ACCT QOS SUB TIME MEM JOBNAME JOBD LOGPREFIX BODY
# Emits the job script, dispatches it per mode, and reports state.
write_job_script() {
    local js=$1
    {
        echo "#!/usr/bin/env bash"
        if [ "$MODE" = "slurm" ]; then
            echo "#SBATCH --job-name=${JOBNAME}"
            echo "#SBATCH --nodes=1"
            echo "#SBATCH --ntasks=${NTASKS:-1}"
            echo "#SBATCH --mem=${MEM}"
            echo "#SBATCH --time=${TIME}"
            [ -n "$PART" ] && echo "#SBATCH --partition=${PART}"
            [ -n "$ACCT" ] && echo "#SBATCH --account=${ACCT}"
            [ -n "$QOS"  ] && echo "#SBATCH --qos=${QOS}"
            echo "#SBATCH --output=${JOBD}/${LOGPREFIX}_%j.log"
            echo "#SBATCH --error=${JOBD}/${LOGPREFIX}_%j.err"
        fi
        echo ""
        echo "export MOLAGENT_PKG_ROOT='${MOLAGENT_PKG_ROOT}'"
        echo "export MOLAGENT_EFFECTIVE_CONFIG='${STAGED_CFG}'"
        echo "$BODY"
    } > "$js"
    chmod +x "$js"
}

# Job ids are not a SLURM monopoly. sbatch prints "Submitted batch job 12345",
# qsub prints "12345.head", bsub prints "Job <12345> is submitted...". Take the
# first token that contains digits and strip it down to them.
extract_jobid() {
    printf '%s\n' "$1" | tr ' \t<>,' '\n\n\n\n' \
        | grep -E '[0-9]' | head -1 | sed 's/[^0-9].*$//' | grep -E '^[0-9]+$'
}

# A skill the session found not ready (_resolvedEnv of the effective config): stop before a job goes out, and name
# each missing program with its config key. A config without _resolvedEnv passes.
need_ready() { python3 "$MOLAGENT_PKG_ROOT/lib/molagent_config.py" need-ready "$1" || exit 4; }

dispatch() {   # $1 = job script, $2 = outdir, $3 = jobid file, $4 = running-state
    local js=$1 outdir=$2 idfile=$3 state=$4
    [ "$MODE" = dry-run ] || need_ready lammps-run
    case "$MODE" in
      dry-run)
        printf 'DRY_RUN\n' > "$outdir/.job/STATE"
        printf 'nothing was submitted; runner.mode=dry-run\n' > "$outdir/.job/STATE.detail"
        echo "STATE=DRY_RUN  (runner.mode=dry-run — nothing submitted)"
        echo "SUBMIT_CMD would be: ${SUB:-bash} $js"
        echo "----- generated job script -----"
        cat "$js"
        ;;
      local)
        echo "RUN_MODE=local — running here, in the foreground."
        bash "$js"
        ;;
      *)
        local out jobid
        out=$("$SUB" "$js" 2>&1)
        jobid=$(extract_jobid "$out")
        if [ -z "$jobid" ]; then
            {
                echo "ERROR: could not read a job id from the submitter's reply."
                echo "       submitter: $SUB"
                echo "       it said  : $out"
                echo ""
                echo "       The job may or may not have been queued. Check before resubmitting:"
                echo "         squeue -u \"\$USER\"   (or your scheduler's equivalent)"
            } >&2
            exit 6
        fi
        printf '%s\n' "$jobid" > "$idfile"
        printf '%s\n' "$state" > "$outdir/.job/STATE"
        printf 'job %s queued\n' "$jobid" > "$outdir/.job/STATE.detail"
        echo "STATE=$state"
        echo "JOB=$jobid"
        ;;
    esac
}

load_runner() {   # from the live config, or from a frozen plan
    local src=$1 mode part acct qos sub sched
    if [ "$src" = "config" ]; then
        MODE=$(cfgval runner.mode);              [ -n "$MODE" ] || MODE=slurm
        PART=$(cfgval runner.slurm.default_partition)
        ACCT=$(cfgval runner.slurm.account)
        QOS=$(cfgval runner.slurm.qos)
        SUB=$(cfgval runner.slurm.submitter);    [ -n "$SUB" ] || SUB=sbatch
    fi
    sched=$(cfgval cluster.scheduler)
    if [ "$MODE" = "slurm" ] && [ "$sched" = "none" ]; then
        DIE_CODE=4 die \
          "ERROR: this site declares cluster.scheduler = \"none\", but runner.mode is \"slurm\"." \
          "       There is no scheduler here to submit to." \
          "       Set runner.mode to \"local\" in molagent.json, then run /molagent:doctor."
    fi
    if [ "$MODE" = "slurm" ] && [ -z "$PART" ]; then
        DIE_CODE=4 die \
          "ERROR: runner.slurm.default_partition is not set in molagent.json." \
          "       Set it (plus account/qos if your site needs them), then run /molagent:doctor." \
          "       Never invent a partition name."
    fi
}

# ── plan ─────────────────────────────────────────────────────────────────────
cmd_plan() {
    need_env; check_config
    [ $# -ge 2 ] || usage
    # The output folder is the one plan.py reports, wherever it stands among the arguments.
    local rc=2 line pj="" outdir
    while IFS= read -r line; do
        case "$line" in
          __PLAN_RC=*) rc=${line#__PLAN_RC=}; continue ;;
          PLAN_JSON=*) pj=${line#PLAN_JSON=} ;;
        esac
        printf '%s\n' "$line"
    done < <(python3 "$SCRIPTS/plan.py" "$@"; printf '__PLAN_RC=%s\n' "$?")
    [ -n "$pj" ] || return "$rc"
    outdir=$(dirname -- "$(dirname -- "$pj")")
    if [ "$rc" -eq 0 ]; then
        echo ""
        python3 "$SCRIPTS/render_plan.py" "$outdir/.job/plan.json" | tee "$outdir/.job/PLAN.txt"
    fi
    return $rc
}

# ── run ──────────────────────────────────────────────────────────────────────
cmd_run() {
    need_env; check_config
    [ $# -eq 1 ] || usage
    local OUTDIR PLAN
    OUTDIR=$(cd "$1" 2>/dev/null && pwd) || DIE_CODE=12 die "ERROR: no such directory: $1"
    PLAN="$OUTDIR/.job/plan.json"
    [ -f "$PLAN" ] || DIE_CODE=12 die "ERROR: no plan.json in $OUTDIR — run 'lammps.sh plan' first."
    python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$PLAN" 2>/dev/null || \
        DIE_CODE=12 die "ERROR: $PLAN is not valid JSON. Re-run 'lammps.sh plan'."

    local STATE; STATE=$(cat "$OUTDIR/.job/STATE" 2>/dev/null || echo UNKNOWN)
    if [ "$STATE" = "NEEDS_INPUT" ]; then
        DIE_CODE=13 die \
          "ERROR: this plan is incomplete — it is waiting on an answer from the user." \
          "       Read $OUTDIR/.job/STATE.detail, ask that question, then re-run plan."
    fi

    # A plan describes one exact input, whose hash it recorded: an input file that is gone, changed or cannot be
    # hashed stops the run.
    local SRC WANT GOT
    SRC=$(planval "$PLAN" input.path)
    WANT=$(planval "$PLAN" input.sha256)
    [ -n "$WANT" ] || DIE_CODE=11 die "ERROR: $PLAN records no input hash. Re-run 'lammps.sh plan'."
    [ -f "$SRC" ] || DIE_CODE=11 die \
        "ERROR: the planned input file is gone: $SRC" \
        "       Re-run 'lammps.sh plan' on the file you want."
    GOT=$(python3 - "$SRC" <<'PY'
import hashlib, sys
h = hashlib.sha256()
with open(sys.argv[1], 'rb') as fh:
    for chunk in iter(lambda: fh.read(65536), b''):
        h.update(chunk)
print(h.hexdigest())
PY
) || DIE_CODE=11 die "ERROR: could not hash the input file: $SRC"
    if [ "$WANT" != "$GOT" ]; then
        DIE_CODE=11 die \
          "ERROR: the input file changed after this plan was made." \
          "         input:   $SRC" \
          "         planned: ${WANT:0:16}…" \
          "         now:     ${GOT:0:16}…" \
          "       The deck refers to this exact structure." \
          "       Re-run 'lammps.sh plan' on the current file."
    fi

    MODE=$(planval "$PLAN" slurm.mode)
    PART=$(planval "$PLAN" slurm.partition); ACCT=$(planval "$PLAN" slurm.account)
    QOS=$(planval "$PLAN" slurm.qos);        SUB=$(planval "$PLAN" slurm.submitter)
    TIME=$(planval "$PLAN" slurm.time);      MEM=$(planval "$PLAN" slurm.mem)
    NTASKS=$(planval "$PLAN" slurm.ntasks);  [ -n "$NTASKS" ] || NTASKS=1
    [ -n "$SUB" ] || SUB=sbatch
    load_runner plan
    check_outdir_shared "$OUTDIR"
    STAGED_CFG=$(stage_config "$OUTDIR") || exit $?
    JOBD="$OUTDIR/.job"
    JOBNAME="lmp_$(planval "$PLAN" mode)_$(planval "$PLAN" name | tr -d '\n' | tr -c 'A-Za-z0-9_-' '_')"
    LOGPREFIX=job
    BODY="bash '${SCRIPTS}/job_body.sh' '${OUTDIR}'"
    write_job_script "$OUTDIR/job.sh"
    dispatch "$OUTDIR/job.sh" "$OUTDIR" "$JOBD/jobid" SUBMITTED
    if [ "$MODE" = "slurm" ]; then
        echo ""
        echo "Do not poll it. Check back later with:"
        echo "    lammps.sh status $OUTDIR"
    fi
}

# ── status ───────────────────────────────────────────────────────────────────
cmd_status() {
    [ $# -eq 1 ] || usage
    local OUTDIR; OUTDIR=$(cd "$1" 2>/dev/null && pwd) || {
        echo "STATE=NO_SUCH_DIR"; echo "NEXT=check the path"; exit 0; }
    local STATE JOBID DETAIL LOGNAME
    STATE=$(cat "$OUTDIR/.job/STATE" 2>/dev/null || echo NO_PLAN)
    DETAIL=$(cat "$OUTDIR/.job/STATE.detail" 2>/dev/null || echo "")
    JOBID=$(cat "$OUTDIR/.job/jobid" 2>/dev/null || echo "")
    LOGNAME=job

    # A job killed by walltime, memory or a node failure never runs its own
    # epilogue, so STATE is still whatever it was mid-run. Absence from the
    # queue plus an unfinished STATE is the only way to see that from outside.
    # Only trust that when the queue could actually be consulted.
    if [ -n "$JOBID" ] && { [ "$STATE" = "SUBMITTED" ] || [ "$STATE" = "RUNNING" ]; }; then
        # squeue forgets a finished job after MinJobAge and then answers
        # "Invalid job id specified": that job has left the queue too.
        if command -v squeue >/dev/null 2>&1; then
            local q qrc
            q=$(squeue -h -j "$JOBID" -o %T 2>&1); qrc=$?
            if { [ "$qrc" -eq 0 ] && [ -z "$q" ]; } || [[ $q == *"Invalid job id"* ]]; then
                STATE=VANISHED
                DETAIL="job $JOBID left the queue without writing a final state"
            fi
        fi
    fi

    echo "STATE=$STATE"
    [ -n "$JOBID"  ] && echo "JOB=$JOBID"
    [ -n "$DETAIL" ] && echo "DETAIL=$DETAIL"

    case "$STATE" in
      NO_PLAN)     echo "NEXT=run 'lammps.sh plan <structure> $OUTDIR --mode relax'";;
      NEEDS_INPUT) echo "NEXT=ask the user the NEED question in $OUTDIR/.job/STATE.detail, then re-run plan";;
      DRY_RUN)     echo "NEXT=nothing was submitted. Set runner.mode to slurm or local in molagent.json to execute.";;
      PLANNED)     echo "NEXT=show $OUTDIR/.job/PLAN.txt to the user, then run 'lammps.sh run $OUTDIR'";;
      SUBMITTED|RUNNING)
                   echo "NEXT=nothing. The job is doing the work. Check again later.";;
      DONE)        FINAL=""
                   for f in "$OUTDIR"/results/relaxed.data "$OUTDIR"/results/nvt.data "$OUTDIR"/results/npt.data \
                            "$OUTDIR"/results/equilibrate.data; do
                     [ -f "$f" ] && FINAL=$f && echo "FINAL=$f" && break
                   done
                   EQV=$(sed -n 's/^VERDICT=//p' "$OUTDIR/results/equilibration.txt" 2>/dev/null)
                   [ -n "$EQV" ] && echo "EQUILIBRATION=$EQV"
                   if [ -n "$EQV" ] && [ "$EQV" != PASS ]; then
                     PL="$OUTDIR/.job/plan.json"; M=$(planval "$PL" mode); [ "$M" = nvt ] || M=npt
                     echo "NEXT=report $OUTDIR/results/REPORT.md to the user: the last run has not settled ($EQV, results/equilibration.txt); to extend it: lammps.sh plan $FINAL $OUTDIR/run2 --mode $M --temperature $(planval "$PL" temperature) --pressure $(planval "$PL" pressure) --steps <steps>"
                   else
                     echo "NEXT=report $OUTDIR/results/REPORT.md to the user"
                   fi;;
      FAILED)      if [ -f "$OUTDIR/results/REPORT.md" ]; then
                       echo "NEXT=read $OUTDIR/results/REPORT.md — it names the failed check and the log"
                   else
                       echo "NEXT=read $OUTDIR/results/job.log — DETAIL above is the failure"
                   fi;;
      VANISHED)    if [ -f "$OUTDIR/.job/${LOGNAME}_${JOBID}.log" ]; then
                       echo "NEXT=read $OUTDIR/.job/${LOGNAME}_${JOBID}.log and 'sacct -j $JOBID', and tell the user; do not resubmit blindly"
                   else
                       echo "NEXT=the job wrote no log: read 'sacct -j $JOBID' and tell the user; do not resubmit blindly"
                   fi;;
    esac
}

case "${1:-}" in
    plan)   shift; cmd_plan   "$@";;
    run)    shift; cmd_run    "$@";;
    status) shift; cmd_status "$@";;
    -h|--help|help|"") usage 0;;
    *) echo "Unknown command: $1" >&2; usage;;
esac
