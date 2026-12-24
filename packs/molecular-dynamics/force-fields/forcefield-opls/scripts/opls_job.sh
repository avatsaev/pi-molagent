#!/bin/bash
# opls_job.sh <outdir>
#
# Everything expensive, in one serial pass, inside ONE scheduler job: one job id,
# one state file. The whole -> fragment fallback is a plain `if`, because by the
# time it is evaluated the LigParGen call has already returned in this process.
#
# Reads plan.json. Writes STATE, STATE.detail, REPORT.md.
# Never edits the user's input; never invents a value that was not planned.

set -uo pipefail

OUTDIR=${1:?usage: opls_job.sh <outdir>}
OUTDIR=$(cd -- "$OUTDIR" 2>/dev/null && pwd) || {
    echo "ERROR: the output directory is not reachable from $(hostname): $1" >&2
    echo "       If this ran as a scheduler job, that directory is not shared" >&2
    echo "       with the compute nodes. Choose one that is." >&2
    exit 2; }
WORK="$OUTDIR/work"; LOGS="$OUTDIR/logs"; JOBD="$OUTDIR/.job"
PLAN="$OUTDIR/.job/plan.json"
SCRIPTS="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)" || {
    echo "ERROR: cannot resolve the skill's script directory." >&2; exit 5; }
# molagent lib/: the first folder above this script that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up=$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
while [ -n "$_up" ] && [ "$_up" != / ] && [ ! -f "$_up/lib/molagent_paths.py" ]; do _up=$(dirname -- "$_up"); done
[ -f "$_up/lib/molagent_paths.py" ] || _up=${MOLAGENT_PKG_ROOT:-}
. "$_up/lib/molagent_paths.sh" || true
OPLS="$SCRIPTS"
LIGPAR="$SCRIPTS"

mkdir -p "$LOGS" "$JOBD" || { echo "ERROR: cannot write into $OUTDIR" >&2; exit 2; }
exec > >(tee -a "$LOGS/job.log") 2>&1
echo "=== forcefield-opls job start: $(date -u +%FT%TZ) ==="

jq_get() { python3 -c "import json,sys;d=json.load(open('$PLAN'));print(eval(sys.argv[1],{'d':d}))" "$1"; }

set_state() {
    printf '%s\n' "$1" > "$OUTDIR/.job/STATE"
    printf '%s\n' "${2:-}"  > "$OUTDIR/.job/STATE.detail"
}

fail() {
    echo ""
    echo "FAILED: $1"
    set_state FAILED "$1"
    python3 "$SCRIPTS/finish.py" report "$OUTDIR" || true
    exit 1
}

if [ ! -f "$PLAN" ]; then
    set_state FAILED "no plan.json in $OUTDIR - run 'opls.sh plan' first"
    echo "FAILED: no plan.json in $OUTDIR" >&2; exit 12
fi
# The job inherits the environment of whatever submitted it -- for pi that is the
# daemon's, not an interactive shell's -- so PATH is not guaranteed to carry even
# python3. Check it here, where the cause is still obvious.
command -v python3 >/dev/null 2>&1 || fail "python3 is not on PATH on $(hostname).
   The job inherits the submitting process's environment, which for a daemon may
   not be a login shell. Set binaries.python in molagent.json or load the module
   your site needs."

CFG=${MOLAGENT_EFFECTIVE_CONFIG:-}
[ -n "$CFG" ] || fail "MOLAGENT_EFFECTIVE_CONFIG is not set in this job's environment."
[ -f "$CFG" ] || fail "the molagent config is not readable from $(hostname):
     $CFG
   opls.sh stages a copy into the output directory precisely so the payload can
   read it, so this means that directory is not shared with this machine."
python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$CFG" 2>/dev/null \
    || fail "the staged molagent config is not valid JSON: $CFG"
set_state RUNNING "job started"

ROUTE=$(jq_get "d['route']")
IMPROPER=$(jq_get "d['improper_style']")
echo "improper option: $IMPROPER ($(jq_get "d.get('improper_label', '')"))"

# Relax a structure this skill built, in this job, using lammps-run. Not a new
# scheduler job: lammps-run's planner and payload are ordinary scripts, and this
# is already on a compute node.
LMR=$(molagent_skill_dir lammps-run 2>/dev/null)/scripts || LMR=
relax_here() {   # <in.mol2> <tag>; echoes the relaxed mol2 on success
    # Every failure says which step failed and where to look. A helper that just
    # returns 1 leaves the caller reporting "could not relax" with nothing to read.
    # Declared separately: under `set -u` a name assigned in the same `local`
    # statement is not yet visible to the ones after it.
    local in=$1 tag=$2
    local rd="$WORK/relax_$tag"
    if [ -z "${LMR:-}" ] || [ ! -f "$LMR/plan.py" ]; then
        echo "the lammps-run skill was not found" >&2
        molagent_skill_dir lammps-run >/dev/null
        return 1
    fi
    if ! python3 "$LMR/plan.py" "$in" "$rd" --mode relax \
            --cpus "${SLURM_NTASKS:-1}" > "$LOGS/relax_$tag.plan.log" 2>&1; then
        echo "planning the relaxation failed; see logs/relax_$tag.plan.log" >&2
        return 1
    fi
    if ! bash "$LMR/job_body.sh" "$rd" > "$LOGS/relax_$tag.log" 2>&1; then
        echo "the relaxation itself failed; see logs/relax_$tag.log" >&2
        return 1
    fi
    if [ ! -s "$rd/results/relaxed.mol2" ]; then
        echo "the relaxation reported success but wrote no mol2 at" >&2
        echo "$rd/results/relaxed.mol2" >&2
        return 1
    fi
    printf '%s\n' "$rd/results/relaxed.mol2"
}

# The chain the user asked for is delivered, so its geometry has to be usable
# too -- coefficients come from the bundle, but atoms on top of each other make
# the file useless whatever the coefficients say.
relax_target_if_needed() {
    python3 -c "
import json,sys
d=json.load(open('$PLAN'))
sys.exit(0 if (d.get('relax') and not d.get('target',{}).get('relaxed')) else 1)" || return 0
    local t rt
    t=$(jq_get "d['target']['path']")
    echo "      relaxing the requested chain before applying the coefficients"
    rt=$(relax_here "$t" target) || return 1
    grep -E "overlaps cleared" "$LOGS/relax_target.log" | sed 's/^/      /'
    python3 - "$PLAN" "$rt" <<'PYUP'
import json, sys
d = json.load(open(sys.argv[1]))
d["target"]["path"] = sys.argv[2]
d["target"]["relaxed"] = True
json.dump(d, open(sys.argv[1], "w"), indent=2)
PYUP
}

# The plan left the fragmentation undecided because the geometry was not final.
# Relax what was built, then run the same search the plan would have run.
if [ "$ROUTE" = "deferred" ]; then
    STRUCT=$(jq_get "d['structure']['path']")
    echo ""
    echo "[1/6] relaxing the built chain ($(jq_get "d['relax']['target']") overlapping pair(s))"
    RELAXED=$(relax_here "$STRUCT" struct) || fail "could not relax the built chain.
   logs/relax_struct.log has the detail. Re-run plan with --accept-contacts to
   parameterize the overlapping geometry anyway, knowing LigParGen may return
   nothing and that any charges would come from atoms sitting on top of each other."
    grep -E "overlaps cleared|VERDICT" "$LOGS/relax_struct.log" | sed 's/^/      /'
    python3 - "$PLAN" "$RELAXED" <<'PYUP'
import json, sys
p, new = sys.argv[1], sys.argv[2]
d = json.load(open(p))
d["structure"]["path"] = new
d["structure"]["relaxed"] = True
json.dump(d, open(p, "w"), indent=2)
PYUP
    echo ""
    echo "[2/6] deciding the fragmentation on the relaxed chain"
    python3 "$SCRIPTS/opls_plan.py" redesign "$PLAN" > "$LOGS/redesign.log" 2>&1
    [ $? -eq 0 ] || { sed 's/^/      /' "$LOGS/redesign.log"
        fail "the relaxed chain could not be fragmented. logs/redesign.log lists
   every bridge radius that was tried and why each failed."; }
    sed 's/^/      /' "$LOGS/redesign.log"
    ROUTE=$(jq_get "d['route']")
fi

# A stored force field for this monomer means the whole expensive half is already
# done: assign names from the basis and apply the coefficients. No LigParGen, no
# fragments, no design.
if [ "$ROUTE" = "reuse" ]; then
    BDIR=$(jq_get "d['bundle']['dir']")
    echo ""
    relax_target_if_needed || fail "could not relax the requested chain before
   applying the stored coefficients. logs/relax_target.log has the detail."
    echo "[1/2] applying the stored force field from $BDIR"
    python3 "$SCRIPTS/polymer.py" use "$OUTDIR" "$BDIR" 2>&1 | sed 's/^/      /'
    [ "${PIPESTATUS[0]}" -eq 0 ] || fail "could not apply the stored force field.
   See logs/round_trip.log. Re-run plan with --fresh-bundle to parameterize this
   monomer again instead of reusing what is stored."
    grep -h '17_ligpargen_impropers:' "$LOGS/round_trip.log" | sed 's/^ */      /'
    echo ""
    echo "[2/2] verification"
    python3 "$SCRIPTS/finish.py" verify "$OUTDIR" | tee "$LOGS/verify.log"
    VERIFY_RC=${PIPESTATUS[0]}
    if [ "$VERIFY_RC" -eq 0 ]; then
        python3 "$SCRIPTS/finish.py" tidy "$OUTDIR" | sed 's/^/      /'
        set_state DONE "final.lmp passed every check (stored force field)"
    elif [ "$VERIFY_RC" -eq 10 ]; then
        set_state NEEDS_DECISION "charge leftover: the user decides whether to spread it (opls.sh status)"
    else
        set_state FAILED "verification failed — outputs quarantined, see REPORT.md"
    fi
    python3 "$SCRIPTS/finish.py" report "$OUTDIR"
    echo ""
    echo "=== forcefield-opls job end: $(date -u +%FT%TZ)  STATE=$(cat "$OUTDIR/.job/STATE") ==="
    exit "$VERIFY_RC"
fi
# parameterize.sh submits via sbatch. Rather than modify a validated script
# (RULE #2), point it at a copy of the config whose runner.mode is "local";
# it then runs the container in the foreground. Nothing else in the config
# is altered, so partition/account/qos stay exactly as the user set them.
use_local_config() {
    rm -f "$JOBD/config.local.json"
    python3 - "$CFG" "$JOBD/config.local.json" <<'PY'
import json, sys
cfg = json.load(open(sys.argv[1]))
cfg.setdefault("runner", {})["mode"] = "local"
json.dump(cfg, open(sys.argv[2], "w"), indent=2)
PY
    [ -s "$JOBD/config.local.json" ] || fail "could not derive the local-mode config from $CFG"
    export MOLAGENT_EFFECTIVE_CONFIG="$JOBD/config.local.json"
}

# Stand-ins: pieces of the structure, each through LigParGen whole; polymer.py assemble
# copies every term from the piece in which its atoms match deepest.
if [ "$ROUTE" = "standin" ]; then
    CHARGE_MODEL=$(jq_get "d['charge_model']")
    OPT=$(jq_get "d['opt']")
    IMPROPER=$(jq_get "d['improper_style']")
    [ "$IMPROPER" = "none" ] && IMPROPER=cvff
    echo ""
    # The stand-ins are cut from the structure the plan designed them on (design.json's input_mol2), for a chain
    # the chain as built, so LigParGen parameterizes them at the built geometry. A chain the job relaxes (lammps-run's
    # generic cleanup field) gives final.lmp and final.mol2 their coordinates only.
    echo "[1/5] carving the stand-ins from $(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['input_mol2'])" "$WORK/design.json")"
    python3 "$SCRIPTS/opls_plan.py" carve "$WORK/design.json" "$WORK" > "$LOGS/carve.log" 2>&1 \
        || fail "carving the stand-ins failed - see logs/carve.log"
    sed 's/^/      /' "$LOGS/carve.log"
    relax_target_if_needed || fail "could not relax the requested chain before assembling
   it from the stand-ins. logs/relax_target.log has the detail."
    python3 - "$PLAN" "$WORK/design.json" <<'PYUP'
import json, sys
p, d = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
src = (p.get("target") or {}).get("path") or p["structure"]["path"]
p["structure"]["path"] = d["input_mol2"] = src
json.dump(p, open(sys.argv[1], "w"), indent=2)
json.dump(d, open(sys.argv[2], "w"), indent=2)
PYUP
    STRUCT=$(jq_get "d['structure']['path']")

    echo "[2/5] identity check, LigParGen and finalize, per stand-in"
    . "$SCRIPTS/rdkit_env.sh"
    rdkit_env 2> "$LOGS/rdkit_env.log" || fail "$(cat "$LOGS/rdkit_env.log")
   Set ligpargen.conda_profile and ligpargen.conda_env, then run /molagent:doctor."
    IDENT=$(jq_get "d['standin']['identity_source']")
    python3 "$SCRIPTS/identity.py" "$IDENT" > "$LOGS/identity.txt" 2>&1 \
        || fail "LigParGen does not read $IDENT as the molecule it is - see logs/identity.txt"
    NETQ=$(awk '/^USE_CHARGE: /{sub(/^USE_CHARGE: /,"");print;exit}' "$LOGS/identity.txt")
    [ -n "$NETQ" ] && NETQ=$(( NETQ * $(jq_get "d['standin']['charge_multiplier']") ))
    printf '%s\n' "${NETQ:-unknown}" > "$JOBD/net_charge"
    echo "      net formal charge: ${NETQ:-unknown}"
    use_local_config
    # a stand-in cut from a chain as built may hold a pair of atoms closer than a bond (lib/check_contacts.py
    # FUSED), which LigParGen reads as bonded: the identity check of each stand-in of a chain stops on it
    standin_contacts() {   # <name> <mol2>; the check goes into logs/identity_<name>.txt, the stop message to stdout
        local log="$LOGS/identity_$1.txt" rc n first
        python3 "$MOLAGENT_LIB_PKG/lib/check_contacts.py" "$2" >> "$log" 2>&1
        rc=$?
        [ "$rc" -eq 0 ] && return 0
        n=$(sed -n 's/^# contacts: [0-9]* atoms, \([0-9]*\) fused.*/\1/p' "$log" | tail -1)
        first=$(awk '$1 == "FUSED" {print $2 " at " $3 " A"; exit}' "$log")
        if [ "$rc" -eq 1 ] && [ -n "$n" ]; then
            echo "stand-in $1, cut from the chain as built, has $n pair(s) of atoms closer than a bond (the first $first), which LigParGen reads as bonded - see logs/identity_$1.txt"
        else
            echo "the contact check of stand-in $1 exited $rc - see logs/identity_$1.txt"
        fi
        return 1
    }
    # the charges LigParGen gave stand-in <name> add up to its formal charge (its identity check)
    standin_charge() {   # <name> <dir>
        local q
        q=$(awk '/^USE_CHARGE: /{sub(/^USE_CHARGE: /,"");print;exit}' "$LOGS/identity_$1.txt")
        python3 "$SCRIPTS/finish.py" charge "$2/whole.lammps.lmp" "${q:-none}" "stand-in $1" \
            > "$LOGS/charge_$1.txt" 2>&1
    }
    for S in $(jq_get "' '.join(f['name'] for f in d['fragments'])"); do
        RN=$(jq_get "next(f['resname'] for f in d['fragments'] if f['name']=='$S')")
        D="$WORK/$S"
        mkdir -p "$D" && cp "$WORK/$S.mol2" "$D/whole.mol2"
        printf '{"input_mol2": "%s", "fragments": [{"name": "whole", "cuts": []}]}\n' \
            "$D/whole.mol2" > "$D/design.json"
        echo "      $S (resname $RN)"
        python3 "$SCRIPTS/identity.py" "$D/whole.mol2" > "$LOGS/identity_$S.txt" 2>&1 \
            || fail "LigParGen does not read stand-in $S as the molecule it is - see logs/identity_$S.txt"
        if [ "$(jq_get "d['mode']")" = "polymer" ]; then
            MSG=$(standin_contacts "$S" "$D/whole.mol2") || fail "$MSG"
        fi
        bash "$LIGPAR/parameterize.sh" --input "$D/whole.mol2" --molname whole \
            --resname "$RN" --formats "lammps,boss" --outdir "$D" \
            --charge-model "$CHARGE_MODEL" --opt "$OPT" > "$LOGS/ligpargen_$S.log" 2>&1
        [ -s "$D/whole.lammps.lmp" ] \
            || fail "LigParGen produced nothing for stand-in $S - see logs/ligpargen_$S.log"
        standin_charge "$S" "$D" || fail "$(cat "$LOGS/charge_$S.txt"). Both totals are in logs/charge_$S.txt;
   LigParGen's own log is work/$S/.ligpargen_work/whole/whole.log."
        # LigParGen's own (cvff) impropers: the assembled file is re-compressed in that
        # form, and the requested style is applied once, to the whole structure.
        python3 "$SCRIPTS/finalize.py" "$D" --R 2 --best-available --improper-style cvff \
            > "$LOGS/finalize_$S.log" 2>&1 && [ -s "$D/final.lmp" ] \
            || fail "finalizing stand-in $S failed - see logs/finalize_$S.log"
    done

    echo "[3/5] assembling the structure from the stand-ins"
    bash "$SCRIPTS/vmd_topology.sh" "$STRUCT" "$WORK/skeleton.data" > "$LOGS/vmd.log" 2>&1 \
        || fail "VMD could not build the topology of $STRUCT - see logs/vmd.log"
    python3 "$SCRIPTS/polymer.py" assemble "$WORK/design.json" "$WORK/skeleton.data" \
        "$WORK" "$WORK/final.lmp" > "$LOGS/assemble.log" 2>&1
    AS_RC=$?
    sed 's/^/      /' "$LOGS/assemble.log"
    [ "$AS_RC" -eq 0 ] || fail "some terms have no matching stand-in - see work/final.lmp.MISSES.txt"
    python3 "$SCRIPTS/finalize.py" "$WORK" --assembled --improper-style "$IMPROPER" \
        > "$LOGS/finalize.log" 2>&1 || fail "finalize exited non-zero - see logs/finalize.log"
    grep -h '17_ligpargen_impropers:' "$LOGS/finalize.log" | sed 's/^ */      /'

    echo "[4/5] verification"
    python3 "$SCRIPTS/finish.py" verify "$OUTDIR" | tee "$LOGS/verify.log"
    VERIFY_RC=${PIPESTATUS[0]}
    echo "[5/5] report"
    if [ "$VERIFY_RC" -eq 0 ]; then
        python3 "$SCRIPTS/finish.py" tidy "$OUTDIR" | sed 's/^/      /'
        set_state DONE "final.lmp passed every check"
    elif [ "$VERIFY_RC" -eq 10 ]; then
        set_state NEEDS_DECISION "charge leftover: the user decides whether to spread it (opls.sh status)"
    else
        set_state FAILED "verification failed - outputs quarantined, see REPORT.md"
    fi
    python3 "$SCRIPTS/finish.py" report "$OUTDIR"
    echo ""
    echo "=== forcefield-opls job end: $(date -u +%FT%TZ)  STATE=$(cat "$OUTDIR/.job/STATE") ==="
    exit "$VERIFY_RC"
fi
STRUCT=$(jq_get "d['structure']['path']")
EXPECT_ATOMS=$(jq_get "d['structure']['atoms']")
CHARGE_MODEL=$(jq_get "d['charge_model']")
OPT=$(jq_get "d['opt']")
IMPROPER=$(jq_get "d['improper_style']")
# "none" means the molecule has no impropers at all. Downstream takes cvff, which
# is LigParGen's own form and applies no override -- a no-op on an empty section.
[ "$IMPROPER" = "none" ] && IMPROPER=cvff
echo "route=$ROUTE  structure=$STRUCT  atoms=$EXPECT_ATOMS  impropers=$IMPROPER"

# ── 1. Identity check ────────────────────────────────────────────────────────
echo ""
echo "[1/5] identity check (the structure as LigParGen reads it)"
. "$SCRIPTS/rdkit_env.sh"
rdkit_env 2> "$LOGS/rdkit_env.log" || fail "$(cat "$LOGS/rdkit_env.log")
   Set ligpargen.conda_profile and ligpargen.conda_env, then run /molagent:doctor."
python3 "$SCRIPTS/identity.py" "$STRUCT" > "$LOGS/identity.txt" 2>&1
IDENT_RC=$?
sed 's/^/      /' "$LOGS/identity.txt"
case $IDENT_RC in
  0) ;;
  1) fail "LigParGen does not read this structure as the molecule it is:
   $(awk '/^REASON: /{sub(/^REASON: /,"");print;exit}' "$LOGS/identity.txt")
   See logs/identity.txt. Show the user the reason and ask for a corrected file." ;;
  *) fail "identity check failed with exit $IDENT_RC - see logs/identity.txt" ;;
esac
NETQ=$(awk '/^USE_CHARGE: /{sub(/^USE_CHARGE: /,"");print;exit}' "$LOGS/identity.txt")
echo "      net formal charge: ${NETQ:-unknown}"
printf '%s\n' "${NETQ:-unknown}" > "$JOBD/net_charge"

# ── 2. Local-mode config so LigParGen runs here, not as a nested job ─────────
use_local_config

# ── 3. LigParGen / BOSS, one fragment at a time ─────────────────────────────
run_ligpargen() {   # $1 = fragment name, $2 = resname
    local F=$1 RN=$2
    echo "      $F (resname $RN)"
    bash "$LIGPAR/parameterize.sh" \
        --input "$WORK/$F.mol2" --molname "$F" --resname "$RN" \
        --formats "lammps,boss" --outdir "$WORK" \
        --charge-model "$CHARGE_MODEL" --opt "$OPT" \
        > "$LOGS/ligpargen_$F.log" 2>&1
    local rc=$?
    if [ "$rc" -ne 0 ]; then
        echo "        exit $rc — see logs/ligpargen_$F.log"
        return 1
    fi
    # The generated job script has no `set -e`, so a BOSS crash still exits 0.
    # The only trustworthy evidence is the output file.
    [ -s "$WORK/$F.lammps.lmp" ] || { echo "        no .lammps.lmp produced"; return 1; }
    return 0
}

frag_loop() {
    local names rn ok=0 bad=0
    names=$(jq_get "' '.join(f['name'] for f in d['fragments'])")
    for F in $names; do
        rn=$(jq_get "next(f['resname'] for f in d['fragments'] if f['name']=='$F')")
        if run_ligpargen "$F" "$rn"; then ok=$((ok+1)); else bad=$((bad+1)); fi
    done
    echo "      $ok succeeded, $bad failed"
    return $bad
}

echo ""
echo "[2/5] LigParGen + BOSS  (route=$ROUTE)"
frag_loop
FRAG_FAILED=$?

# ── 4. whole -> fragment fallback: a plain `if`, not a resubmission ─────────
if [ "$ROUTE" = "whole" ] && [ "$FRAG_FAILED" -ne 0 ]; then
    echo ""
    echo "[2b/5] the whole-molecule attempt produced no LigParGen output."
    echo "       Re-designing as fragmented and continuing in this same job."
    echo "       The cause is not diagnosed here: BOSS's silent size limit and an"
    echo "       environment failure are indistinguishable from outside."
    echo "       logs/ligpargen_whole.log has the detail. If the fragments also"
    echo "       produce nothing, size was not the problem."
    mv -f "$WORK/whole.mol2" "$WORK/whole.mol2.failed" 2>/dev/null
    rm -f "$WORK"/whole.lammps.lmp "$WORK"/whole.*.lmp
    python3 "$SCRIPTS/opls_plan.py" redesign "$PLAN" --force-fragment > "$LOGS/redesign.log" 2>&1
    RD_RC=$?
    sed 's/^/      /' "$LOGS/redesign.log"
    [ "$RD_RC" -eq 0 ] || fail "the whole-molecule attempt produced nothing, and the molecule
   could not be re-designed as fragments either. logs/redesign.log lists every
   bridge radius that was tried and why each failed."
    ROUTE=fragmented
    echo "[2c/5] LigParGen + BOSS on the fragments"
    frag_loop
    FRAG_FAILED=$?
fi

[ "$FRAG_FAILED" -eq 0 ] || fail "$FRAG_FAILED fragment(s) produced no LigParGen output.
   Read the matching logs/ligpargen_<name>.log. A fragment with no .lammps.lmp
   leaves coefficient gaps, so the run stops here rather than stitching a force
   field with holes in it."

# The charges LigParGen gave each fragment add up to the formal charge LigParGen read from it (the
# 'AUTO DETECTED CHARGE' of its own log); logs/charge_<name>.txt holds both numbers.
if [ "$ROUTE" = "fragmented" ]; then
    BADQ=()
    for F in $(jq_get "' '.join(f['name'] for f in d['fragments'])"); do
        Q=$(sed -n 's/.*AUTO DETECTED CHARGE: *\(-\{0,1\}[0-9][0-9]*\).*/\1/p' \
            "$WORK/.ligpargen_work/$F/$F.log" 2>/dev/null | head -1)
        python3 "$SCRIPTS/finish.py" charge "$WORK/$F.lammps.lmp" "${Q:-none}" "fragment $F" \
            > "$LOGS/charge_$F.txt" 2>&1 \
            || BADQ+=("$(cat "$LOGS/charge_$F.txt"). Both totals are in logs/charge_$F.txt;
   LigParGen's own log is work/.ligpargen_work/$F/$F.log.")
    done
    [ "${#BADQ[@]}" -eq 0 ] || fail "$(printf '%s\n' "${BADQ[@]}")"
fi

# ── 5. finalize ─────────────────────────────────────────────────────────────
echo ""
echo "[3/5] finalize: validate, compress, VMD, stitch/apply"
python3 "$SCRIPTS/finalize.py" "$WORK" --R 2 --best-available \
    --improper-style "$IMPROPER" \
    > "$LOGS/finalize.log" 2>&1
FIN_RC=$?
tail -25 "$LOGS/finalize.log" | sed 's/^/      /'
[ "$FIN_RC" -eq 0 ] || fail "finalize exited $FIN_RC — see logs/finalize.log"

# ── 6. verification gate ────────────────────────────────────────────────────
echo ""
echo "[4/5] verification"
python3 "$SCRIPTS/finish.py" verify "$OUTDIR" | tee "$LOGS/verify.log"
VERIFY_RC=${PIPESTATUS[0]}

echo ""
# A polymer run parameterized a BASIS oligomer. Store it, then build the chain
# length that was actually asked for from it.
BUNDLE_ROUTE=$(python3 -c "
import json,sys
p=json.load(open('$PLAN'))
print((p.get('bundle') or {}).get('route',''))" 2>/dev/null)
# A charge leftover on the basis (10) does not stop the chain: the chain is checked again and asks the user.
if { [ "$VERIFY_RC" -eq 0 ] || [ "$VERIFY_RC" -eq 10 ]; } && [ "$BUNDLE_ROUTE" = "build" ]; then
    echo ""
    echo "[5/6] storing the force field for reuse"
    python3 "$SCRIPTS/polymer.py" write "$OUTDIR" 2>&1 | sed 's/^/      /'
    BDIR=$(python3 -c "
import json
p=json.load(open('$PLAN'))['bundle']
print(p['store'] + '/' + p['id'])")
    if [ -f "$BDIR/manifest.json" ]; then
        echo ""
        relax_target_if_needed || fail "the basis was parameterized and stored, but
   the requested chain could not be relaxed. logs/relax_target.log has the detail."
        echo "[6/6] building the requested chain from it"
        python3 "$SCRIPTS/polymer.py" use "$OUTDIR" "$BDIR" 2>&1 | sed 's/^/      /'
        [ "${PIPESTATUS[0]}" -eq 0 ] || fail "the basis was parameterized and stored, but
   building the requested chain from it failed. See logs/round_trip.log."
        python3 "$SCRIPTS/finish.py" verify "$OUTDIR" | tee "$LOGS/verify.log"
        VERIFY_RC=${PIPESTATUS[0]}
    else
        fail "the basis was parameterized but the bundle was not written to $BDIR"
    fi
fi

echo "[5/5] report"
if [ "$VERIFY_RC" -eq 0 ]; then
    # Tidy only on success. A failed run keeps every intermediate, because at
    # that point they are the evidence.
    python3 "$SCRIPTS/finish.py" tidy "$OUTDIR" | sed 's/^/      /'
    set_state DONE "final.lmp passed every check"
elif [ "$VERIFY_RC" -eq 10 ]; then
    set_state NEEDS_DECISION "charge leftover: the user decides whether to spread it (opls.sh status)"
else
    set_state FAILED "verification failed — outputs quarantined, see REPORT.md"
fi
python3 "$SCRIPTS/finish.py" report "$OUTDIR"
echo ""
echo "=== forcefield-opls job end: $(date -u +%FT%TZ)  STATE=$(cat "$OUTDIR/.job/STATE") ==="
exit "$VERIFY_RC"
