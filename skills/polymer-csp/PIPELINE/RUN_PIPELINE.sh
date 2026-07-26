#!/bin/bash
# RUN_PIPELINE.sh — universal polymer CSP funnel, one command, start to GIWAXS.
#
# You provide: <workdir>/input/polymer.mol2 + <workdir>/input/config.json
#              (config.json declares the Head/Tail atoms — confirmed at gate 00).
# The skill does: FF → backbone → sidechain → LAMMPS(18 cells x 50 x protocols) → OPLS rank → dedupe →
#                 VASP loose → VASP tight → recall gate → GIWAXS.
#
# Communicates at every stage; STOPS at four blocking gates:
#   00 confirm H/T   04 LAMMPS crash>20%   07 VASP conv<80%   09 recall FAIL
#
# Usage:
#   bash RUN_PIPELINE.sh <workdir> [--exp-image <EXPERIMENTAL_GIWAXS.png>] \   # exp-image OPTIONAL
#        [--from STAGE] [--to STAGE] [--topn 60] [--tight-k 12]
#   STAGE in: ff backbone sidechain lammps dedupe vasp_loose vasp_tight recall giwaxs
#
# Design note (naming bridge): run_vasp.py writes 07_vasp/{loose,tight}; the existing
# validated GIWAXS driver reads 07_vasp/tier_B/. We symlink tier_B -> tight before
# GIWAXS rather than edit the validated script (RULE #2).

set -euo pipefail

SKILL_DIR=$(dirname "$(readlink -f "$0")")
SCRIPTS="$SKILL_DIR/../scripts"
PIPE="$SKILL_DIR"
RVASP="$PIPE/stage07_vasp/run_vasp.py"   # used by BOTH the vasp stages and the recall gate

WORKDIR="" ; EXP_IMAGE="" ; FROM="ff" ; TO="giwaxs" ; TOPN=60 ; TIGHTK=12 ; CONFIRM_HT=""
# Sidechain seeds (--n-conf) and LAMMPS protocols (--protocols) are AUTO-SCALED after
# backbone enumeration to keep total jobs (cells x seeds x protocols) under the ~10000
# budget: cut sidechains first (to a floor of 10), then protocols 5->3. See lib/autoscale.py.
# Full set F,H03,H04,H07,H10 (all earn their place — of the foundation top-100: H03 38,
# H04 26, F 14, H10 13, H07 9). Empty here = auto; override with --n-conf / --protocols.
# --max-per-cell throttles generation for smokes.
PROTOCOLS="" ; NCONF="" ; MAXPC=""
VASP_RETRIES=2     # retry non-converged VASP structures N times (non-deterministic SCF; see vasp_stage_retry)
EDGE_FRAC="0.35"   # GIWAXS orientation mix: edge-on fraction (face-on = 1 - this)
while [ $# -gt 0 ]; do
    case "$1" in
        --exp-image) EXP_IMAGE=$2; shift 2;;
        --from) FROM=$2; shift 2;;
        --to) TO=$2; shift 2;;
        --topn) TOPN=$2; shift 2;;
        --tight-k) TIGHTK=$2; shift 2;;
        --protocols) PROTOCOLS=$2; shift 2;;
        --n-conf) NCONF=$2; shift 2;;
        --max-per-cell) MAXPC=$2; shift 2;;
        --vasp-retries) VASP_RETRIES=$2; shift 2;;
        --edge-frac) EDGE_FRAC=$2; shift 2;;
        --confirm-ht) CONFIRM_HT="--confirm"; shift;;
        *) [ -z "$WORKDIR" ] && WORKDIR=$(readlink -f "$1"); shift;;
    esac
done
[ -z "$WORKDIR" ] && { echo "Usage: bash RUN_PIPELINE.sh <workdir> [--exp-image <png>] --confirm-ht" >&2; exit 1; }

STAGES=(ff backbone sidechain lammps dedupe vasp_loose vasp_tight recall giwaxs)
idx() { local i=0; for s in "${STAGES[@]}"; do [ "$s" = "$1" ] && { echo $i; return; }; i=$((i+1)); done; echo -1; }
FI=$(idx "$FROM"); TI=$(idx "$TO")
run_stage() { local n=$(idx "$1"); [ "$n" -ge "$FI" ] && [ "$n" -le "$TI" ]; }
say() { echo; echo "=================== [$1] $2 ==================="; }

wait_jobs() {  # wait_jobs <jobid...>  — wait for the queue to clear, then REPORT failures
    local ids=("$@")
    while :; do local left=0
        for j in "${ids[@]}"; do [ -n "$j" ] && squeue -h -j "$j" 2>/dev/null | grep -q . && left=$((left+1)); done
        [ "$left" -eq 0 ] && break
        echo "  $left job(s) still queued; sleeping 600s"; sleep 600
    done
    # HIGH-4: "not in the queue" is identical for COMPLETED / FAILED / TIMEOUT / OOM /
    # CANCELLED. Ask sacct what actually happened and surface any non-COMPLETED state.
    # (harvest already counts a missing OUTCAR as non-converged; this makes the CAUSE
    # visible instead of silent.)
    local bad=0
    for j in "${ids[@]}"; do
        [ -z "$j" ] && continue
        local st
        st=$(sacct -j "$j" -n -X -o State 2>/dev/null | head -1 | awk '{print $1}')
        case "$st" in
            COMPLETED|"") ;;   # empty = too new for sacct; harvest will catch it
            *) echo "  [job $j] terminal state: $st" >&2; bad=$((bad+1));;
        esac
    done
    [ "$bad" -gt 0 ] && echo "  WARNING: $bad job(s) did not COMPLETE — see states above; downstream gates use OUTCARs, so a failed job counts as non-converged." >&2
    return 0
}

# ---------------- 00 gate: confirm Head/Tail (BLOCKING) ----------------
if run_stage ff; then
    say 00 "Confirm Head/Tail assignment"
    # Genuinely blocking: exits 2 until the user passes --confirm-ht. Everything
    # downstream is built on these two atoms; a typo here wastes the whole funnel.
    python3 "$PIPE/lib/confirm_ht.py" "$WORKDIR" $CONFIRM_HT
    say 01 "FF generation (dimer OPLS)"; bash "$SCRIPTS/step01_ff/00_run_step01.sh" "$WORKDIR"
fi

if run_stage backbone; then
    say 02 "Backbone enumeration"; bash "$SCRIPTS/step02_backbone/00_run_step02.sh" "$WORKDIR"; fi
# -------- auto-scale sidechain seeds + protocols to the job budget (unless overridden) --------
if run_stage sidechain || run_stage lammps; then
    if [ -f "$WORKDIR/02_backbone/STATUS.json" ]; then
        say "--" "Auto-scale funnel to job budget"
        SCALE=$(python3 "$PIPE/lib/autoscale.py" "$WORKDIR")   # stderr prints the human summary
        [ -z "$NCONF" ]     && NCONF=$(printf '%s' "$SCALE" | cut -f1)
        [ -z "$PROTOCOLS" ] && PROTOCOLS=$(printf '%s' "$SCALE" | cut -f2-)
    fi
    [ -z "$NCONF" ]     && NCONF=50                        # fallbacks if backbone status absent
    [ -z "$PROTOCOLS" ] && PROTOCOLS="F H03 H04 H07 H10"
    python3 "$PIPE/lib/overview.py" "$WORKDIR" >/dev/null 2>&1 || true   # early OVERVIEW.md
fi

if run_stage sidechain; then
    say 03 "Sidechain population ($NCONF seeds/cell)"
    bash "$SCRIPTS/step03_sidechain/00_run_step03.sh" "$WORKDIR" --n-conf "$NCONF"; fi

# ---------------- 04 gate: LAMMPS crash-rate (inside driver) ----------------
if run_stage lammps; then
    say 04 "LAMMPS generation + OPLS rank (gate: crash>20%)"
    L04=("$WORKDIR" --topn "$TOPN" --protocols $PROTOCOLS)
    [ -n "$MAXPC" ] && L04+=(--max-per-cell "$MAXPC")
    bash "$SCRIPTS/step04_lammps/00_run_step04.sh" "${L04[@]}"
fi

# ---------------- 06 dedupe (SLURM, pymatgen) ----------------
if run_stage dedupe; then
    say 06 "Dedupe → distinct basins"
    mkdir -p "$WORKDIR/06_dedupe"   # so SLURM can write the log there (MED-11)
    # cd to the stage dir so $SLURM_SUBMIT_DIR finds dedupe.py, but write logs into the
    # workdir, not the skill tree.
    JID=$(cd "$PIPE/stage06_dedupe" && sbatch --parsable \
        --output="$WORKDIR/06_dedupe/dedupe_%j.out" \
        --error="$WORKDIR/06_dedupe/dedupe_%j.err" \
        run_dedupe.sh "$WORKDIR")
    echo "  dedupe job $JID"; wait_jobs "$JID"
    test -f "$WORKDIR/06_dedupe/distinct.csv" || { echo "  ERROR: dedupe produced no distinct.csv" >&2; exit 1; }
    # Always communicate the dedupe outcome (candidates -> distinct -> duplicates);
    # full record in 06_dedupe/DEDUPE_REPORT.md.
    if [ -f "$WORKDIR/06_dedupe/DEDUPE_REPORT.md" ]; then
        grep -E 'Candidates in|Distinct basins out|Duplicates collapsed' \
            "$WORKDIR/06_dedupe/DEDUPE_REPORT.md" | sed 's/^- /  /; s/\*\*//g'
        echo "  (details: $WORKDIR/06_dedupe/DEDUPE_REPORT.md)"
    fi
    echo "  $(($(wc -l < "$WORKDIR/06_dedupe/distinct.csv")-1)) distinct basins → VASP loose"
fi

# ---------------- VASP SCF coin-flip retry (verified fix — option A) ----------------
# Large ~460-atom cells hit a NON-DETERMINISTIC SCF knife-edge: ~1/3 of dimers fail to
# converge on a given run, but a fresh run is an INDEPENDENT draw (verified — the same
# cell that diverged to 1e10 converged on a plain re-run; MKL 2024 vs 2025 bit-identical;
# node/geometry/memory/HDF5 all ruled out; naive INCAR mixing changes made it WORSE).
# INCARs set LWAVE/LCHARG=.FALSE., so every run starts fresh with nothing to reread ->
# a resubmit is a clean new draw. Retry ONLY the non-converged up to $VASP_RETRIES times:
# prep re-writes fresh inputs for just those (resumable, skips converged), submit
# resubmits just those, converged results are kept. ~2/3 converge per draw -> 2 retries
# recovers ~95%+. (Recall gate stage 09 runs run_vasp.py directly and is NOT retried.)
vasp_stage_retry() {   # $1 = tier (loose|tight)
    local tier=$1
    local base="$WORKDIR/07_vasp/$tier"
    local rv="$PIPE/stage07_vasp/run_vasp.py"
    local attempt=0 nnc
    while : ; do
        python3 "$rv" --tier "$tier" --workdir "$WORKDIR" --action prep
        python3 "$rv" --tier "$tier" --workdir "$WORKDIR" --action submit
        wait_jobs $(python3 -c "import json;print(' '.join(str(v) for v in json.load(open('$base/jobs.json')).values()))")
        python3 "$rv" --tier "$tier" --workdir "$WORKDIR" --action harvest
        nnc=$(python3 -c "import csv;r=list(csv.DictReader(open('$base/results_$tier.csv')));print(sum(1 for x in r if x.get('converged')!='True'))")
        [ "$nnc" -eq 0 ] && { echo "  [$tier] all structures converged"; break; }
        [ "$attempt" -ge "$VASP_RETRIES" ] && { echo "  [$tier] $nnc still non-converged after $VASP_RETRIES retr(ies) — leaving the rest to the gate"; break; }
        attempt=$((attempt+1))
        echo "  [$tier] $nnc non-converged (non-deterministic SCF) -> retry $attempt/$VASP_RETRIES: fresh resubmit of only those"
    done
}

# ---------------- 07 VASP loose (gate: conv<80%) ----------------
if run_stage vasp_loose; then
    say 07 "VASP loose screen (gate: convergence<80%)"
    vasp_stage_retry loose
    # gate
    python3 - "$WORKDIR/07_vasp/loose/results_loose.csv" <<'PY' || exit 1
import csv,sys
r=list(csv.DictReader(open(sys.argv[1])))
conv=sum(1 for x in r if x["converged"]=="True")
pct=100*conv/len(r) if r else 0
print(f"  loose convergence {conv}/{len(r)} = {pct:.0f}%")
sys.exit(0 if pct>=80 else 1)
PY
fi

# ---------------- build tight input from loose top-K ----------------
if run_stage vasp_tight; then
    say 08 "VASP tight final"
    python3 - "$WORKDIR" "$TIGHTK" <<'PY'
import csv,os,sys
wd,k=sys.argv[1],int(sys.argv[2])
loose=os.path.join(wd,"07_vasp","loose")
# With a long (160h) loose clock + resume-from-last-step, the slow cells now converge, so
# the tight tier takes the top-K by e_at among the FINISHED loose relaxations.
rows=[r for r in csv.DictReader(open(os.path.join(loose,"results_loose.csv")))
      if r["converged"]=="True" and r["e_at"] not in ("","None")]
rows.sort(key=lambda r:float(r["e_at"]))
top=rows[:k]
out=os.path.join(loose,"tight_input.csv")
with open(out,"w",newline="") as fh:
    w=csv.writer(fh); w.writerow(["gid","contcar"])
    for r in top:
        c=os.path.join(loose,r["gid"],"CONTCAR")
        if os.path.exists(c): w.writerow([r["gid"],c])
print(f"  tight input: {len(top)} loose tops -> {out}")
PY
    vasp_stage_retry tight
fi

# ---------------- 09 recall gate (BLOCKING; runs BEFORE GIWAXS) ----------------
if run_stage recall; then
    say 09 "Recall gate (falsifier — BLOCKING)"
    REJ_OUT="$WORKDIR/09_recall_gate/vasp_loose"
    # Pick the adversarial sample (near-misses + density extremes + garbage control)
    # and VASP-loose it. Idempotent: skip the DFT if it is already relaxed.
    if [ ! -d "$REJ_OUT" ]; then
        python3 "$PIPE/stage09_recall_gate/pick_rejects.py" "$WORKDIR"
        python3 "$RVASP" --tier loose --workdir "$WORKDIR" --action prep \
            --input "$WORKDIR/09_recall_gate/rejects.csv" --outdir "$REJ_OUT"
        python3 "$RVASP" --tier loose --workdir "$WORKDIR" --action submit \
            --outdir "$REJ_OUT"
        wait_jobs $(python3 -c "import json;print(' '.join(str(v) for v in json.load(open('$REJ_OUT/jobs.json')).values()))")
        python3 "$RVASP" --tier loose --workdir "$WORKDIR" --action harvest \
            --input "$WORKDIR/09_recall_gate/rejects.csv" --outdir "$REJ_OUT"
    else
        echo "  rejects already VASP-loose'd -> $REJ_OUT (skipping DFT)"
    fi
    JID=$(cd "$PIPE/stage09_recall_gate" && sbatch --parsable \
        --output="$WORKDIR/09_recall_gate/recall_%j.out" \
        --error="$WORKDIR/09_recall_gate/recall_%j.err" \
        run_recall.sh "$WORKDIR")
    echo "  recall job $JID"; wait_jobs "$JID"
    V=$(python3 -c "import json;print(json.load(open('$WORKDIR/09_recall_gate/recall_results.json'))['verdict'])")
    echo "  RECALL VERDICT: $V"
    [ "$V" = "PASS" ] || { echo "  GATE FAIL: recall FAIL — STOP. Fix generator or widen top-N. Do NOT run GIWAXS." >&2; exit 1; }
fi

# ---------------- 10 GIWAXS ----------------
if run_stage giwaxs; then
    say 10 "GIWAXS simulate$([ -n "$EXP_IMAGE" ] && echo ' + score vs experiment')"
    # --exp-image is OPTIONAL: the skill always PRODUCES the simulated patterns; the
    # comparison to a measured image only runs if --exp-image was given.
    # Naming bridge (RULE #2: don't edit the validated GIWAXS driver, feed it the path
    # it expects). Build tier_B as a REAL dir of per-struct symlinks to ONLY the
    # CONVERGED tight relaxations (MED-7: a job that hit NSW/walltime still has a
    # half-relaxed CONTCAR that must not be scored or win). Rebuild from scratch so a
    # stale tier_B can't nest or leak old structures (MED-10).
    TB="$WORKDIR/07_vasp/tier_B"
    rm -rf "$TB"; mkdir -p "$TB"
    NCONV=$(python3 - "$WORKDIR" "$TB" <<'PY'
import csv,os,sys
wd,tb=sys.argv[1],sys.argv[2]
res=os.path.join(wd,"07_vasp","tight","results_tight.csv")
n=0
for r in csv.DictReader(open(res)):
    if r["converged"]=="True":
        src=os.path.join(wd,"07_vasp","tight",r["gid"])
        if os.path.isdir(src):
            os.symlink(src, os.path.join(tb, r["gid"])); n+=1
print(n)
PY
)
    echo "  tier_B: $NCONV converged tight structures linked for GIWAXS"
    [ "$NCONV" -ge 1 ] || { echo "  ERROR: no converged tight structures to score — STOP." >&2; exit 1; }
    # GIWAXS imports pymatgen + pygidsim -> run on SLURM (RULE #0), not on login.
    mkdir -p "$WORKDIR/08_giwaxs"
    echo "  GIWAXS orientation mix: edge-on frac $EDGE_FRAC (face-on $(python3 -c "print(round(1-$EDGE_FRAC,2))")) — validated reference method; --edge-frac to change"
    JID=$(cd "$SCRIPTS/step08_giwaxs" && sbatch --parsable \
        --output="$WORKDIR/08_giwaxs/giwaxs_%j.out" \
        --error="$WORKDIR/08_giwaxs/giwaxs_%j.err" \
        run_giwaxs.sh "$WORKDIR" "$EXP_IMAGE" "$EDGE_FRAC")
    echo "  giwaxs job $JID"; wait_jobs "$JID"
    # success = patterns produced (REPORT.md only exists when --exp-image was given)
    test -n "$(find "$WORKDIR/08_giwaxs/per_struct" -name pattern.png 2>/dev/null | head -1)" \
        || { echo "  ERROR: GIWAXS produced no patterns — inspect $WORKDIR/08_giwaxs/giwaxs_${JID}.err" >&2; exit 1; }
    [ -n "$EXP_IMAGE" ] && echo "  scored vs experiment -> $WORKDIR/08_giwaxs/REPORT.md" \
                        || echo "  patterns only (no --exp-image) -> $WORKDIR/08_giwaxs/per_struct/"
fi

# Final full accounting (K, cells prepared/valid, sidechains x protocols, funnel counts)
python3 "$PIPE/lib/overview.py" "$WORKDIR" 2>/dev/null || true
say "DONE" "pipeline complete through $TO — see $WORKDIR/OVERVIEW.md"
