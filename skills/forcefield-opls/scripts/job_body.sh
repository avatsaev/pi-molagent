#!/bin/bash
# job_body.sh <outdir>
#
# Everything expensive, in one serial pass, inside ONE scheduler job.
#
# The validated driver split this across phases with an inline 40-minute wait
# and a conditional resubmission in the middle. Here the whole -> fragment
# fallback is a plain `if`, because by the time it is evaluated the LigParGen
# call has already returned in this same process. One job id, one state file.
#
# Reads plan.json. Writes STATE, STATE.detail, REPORT.md.
# Never edits the user's input; never invents a value that was not planned.

set -uo pipefail

OUTDIR=${1:?usage: job_body.sh <outdir>}
OUTDIR=$(cd "$OUTDIR" && pwd)
WORK="$OUTDIR/work"; LOGS="$OUTDIR/logs"; JOBD="$OUTDIR/.job"
PLAN="$OUTDIR/plan.json"
SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILLS_ROOT="$(cd "$SCRIPTS/../.." && pwd)"
OPLS="$SKILLS_ROOT/opls-pipeline/scripts"
LIGPAR="$SKILLS_ROOT/ligpargen-from-mol/scripts"

mkdir -p "$LOGS" "$JOBD"
exec > >(tee -a "$LOGS/job.log") 2>&1
echo "=== forcefield-opls job start: $(date -u +%FT%TZ) ==="

jq_get() { python3 -c "import json,sys;d=json.load(open('$PLAN'));print(eval(sys.argv[1],{'d':d}))" "$1"; }

set_state() {
    printf '%s\n' "$1" > "$OUTDIR/STATE"
    printf '%s\n' "${2:-}"  > "$OUTDIR/STATE.detail"
}

fail() {
    echo ""
    echo "FAILED: $1"
    set_state FAILED "$1"
    python3 "$SCRIPTS/report.py" "$OUTDIR" || true
    exit 1
}

[ -f "$PLAN" ] || { echo "no plan.json in $OUTDIR" >&2; exit 12; }
set_state RUNNING "job started"

ROUTE=$(jq_get "d['route']")
STRUCT=$(jq_get "d['structure']['path']")
EXPECT_ATOMS=$(jq_get "d['structure']['atoms']")
CHARGE_MODEL=$(jq_get "d['charge_model']")
OPT=$(jq_get "d['opt']")
FORMATS=$(jq_get "','.join(d['formats'])")
IMPROPER=$(jq_get "d['improper_style']")
echo "route=$ROUTE  structure=$STRUCT  atoms=$EXPECT_ATOMS  impropers=$IMPROPER"

# ── 1. Identity cross-check ──────────────────────────────────────────────────
# RDKit + OpenBabel must agree on the InChI before a single core-second goes
# into BOSS. Wrong bond orders (O.co2 on esters, `am` on conjugated bonds,
# Kekule orders on .ar atoms) produce a force field for a different molecule,
# and nothing downstream catches it.
echo ""
echo "[1/5] identity cross-check (RDKit + OpenBabel InChI)"
bash "$LIGPAR/mol_to_smiles.sh" "$STRUCT" > "$LOGS/identity.txt" 2>&1
IDENT_RC=$?
sed 's/^/      /' "$LOGS/identity.txt"
if [ "$IDENT_RC" -ne 0 ]; then
    case $IDENT_RC in
      1) fail "the two toolkits disagree on what this molecule is (InChI mismatch).
   Both InChI strings are in logs/identity.txt. This is almost always wrong bond
   orders in the input mol2. Show the user both strings and ask them to correct
   the file or supply a SMILES. Do not auto-fix bond orders. Do not pick one." ;;
      3) fail "obabel/RDKit are not available and ligpargen.conda_profile is unset.
   Set ligpargen.conda_profile + ligpargen.conda_env in molagent.json, then run
   /molagent:doctor." ;;
      *) fail "identity check failed with exit $IDENT_RC — see logs/identity.txt" ;;
    esac
fi
NETQ=$(awk '/^USE_CHARGE: /{sub(/^USE_CHARGE: /,"");print;exit}' "$LOGS/identity.txt")
echo "      net formal charge: ${NETQ:-unknown}"
printf '%s\n' "${NETQ:-unknown}" > "$JOBD/net_charge"

# ── 2. Local-mode config so LigParGen runs here, not as a nested job ─────────
# parameterize.sh submits via sbatch. Rather than modify a validated script
# (RULE #2), point it at a copy of the config whose runner.mode is "local";
# it then runs the container in the foreground. Nothing else in the config
# is altered, so partition/account/qos stay exactly as the user set them.
python3 - "$MOLAGENT_EFFECTIVE_CONFIG" "$JOBD/config.local.json" <<'PY'
import json, sys
cfg = json.load(open(sys.argv[1]))
cfg.setdefault("runner", {})["mode"] = "local"
json.dump(cfg, open(sys.argv[2], "w"), indent=2)
PY
[ -s "$JOBD/config.local.json" ] || fail "could not write the local-mode config copy"
export MOLAGENT_EFFECTIVE_CONFIG="$JOBD/config.local.json"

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
    echo "[2b/5] the whole-molecule attempt produced nothing — BOSS's silent size"
    echo "       limit. Re-designing as fragmented and continuing in this same job."
    rm -f "$WORK"/whole.mol2 "$WORK"/whole.lammps.lmp "$WORK"/whole.*.lmp
    python3 "$OPLS/08_auto_design.py" "$STRUCT" "$WORK/design.json" --force-fragment \
        > "$LOGS/design_fallback.log" 2>&1 || fail "fallback re-design failed — see logs/design_fallback.log"
    python3 "$OPLS/04_preflight_cuts.py" "$WORK/design.json" \
        > "$LOGS/preflight_cuts_fallback.log" 2>&1
    grep -q '^PREFLIGHT: PASS' "$LOGS/preflight_cuts_fallback.log" \
        || fail "fallback cut preflight failed — see logs/preflight_cuts_fallback.log"
    python3 "$SCRIPTS/carve.py" "$WORK/design.json" "$WORK" \
        > "$LOGS/carve_fallback.log" 2>&1 || fail "fallback carving failed — see logs/carve_fallback.log"
    ROUTE=fragmented
    python3 - "$PLAN" <<'PY'
import json, sys
p = json.load(open(sys.argv[1]))
p["route"] = "fragmented"
p["route_reason"] = "whole attempt produced no output (BOSS silent size limit); refragmented in-job"
d = json.load(open(p["design_json"]))
p["fragments"] = [{"name": f["name"], "cuts_n": len(f["cuts"]),
                   "resname": f"{p['resname'][0]}{i:02d}"}
                  for i, f in enumerate(d["fragments"])]
json.dump(p, open(sys.argv[1], "w"), indent=2)
PY
    echo ""
    echo "[2c/5] LigParGen + BOSS on the fragments"
    frag_loop
    FRAG_FAILED=$?
fi

[ "$FRAG_FAILED" -eq 0 ] || fail "$FRAG_FAILED fragment(s) produced no LigParGen output.
   Read the matching logs/ligpargen_<name>.log. A fragment with no .lammps.lmp
   leaves coefficient gaps, so the run stops here rather than stitching a force
   field with holes in it."

# ── 5. finalize (unmodified opls-pipeline phase B) ──────────────────────────
echo ""
echo "[3/5] finalize: validate, compress, VMD, stitch/apply"
bash "$OPLS/09b_finalize.sh" "$WORK" --R 2 --best-available \
    --improper-style "$IMPROPER" \
    > "$LOGS/finalize.log" 2>&1
FIN_RC=$?
tail -25 "$LOGS/finalize.log" | sed 's/^/      /'
[ "$FIN_RC" -eq 0 ] || fail "finalize exited $FIN_RC — see logs/finalize.log"

# ── 6. verification gate ────────────────────────────────────────────────────
echo ""
echo "[4/5] verification"
python3 "$SCRIPTS/verify_final.py" "$OUTDIR" | tee "$LOGS/verify.log"
VERIFY_RC=${PIPESTATUS[0]}

echo ""
echo "[5/5] report"
if [ "$VERIFY_RC" -eq 0 ]; then
    set_state DONE "final.lmp passed every check"
else
    set_state FAILED "verification failed — outputs quarantined, see REPORT.md"
fi
python3 "$SCRIPTS/report.py" "$OUTDIR"
echo ""
echo "=== forcefield-opls job end: $(date -u +%FT%TZ)  STATE=$(cat "$OUTDIR/STATE") ==="
exit "$VERIFY_RC"
