#!/usr/bin/env bash
# opls_prep.sh <input> <outdir>
#
# Turn any supported structure file into the one format this pipeline speaks --
# a Tripos mol2 with bond orders -- and establish what the molecule is before
# any compute is spent on it. Writes prep.json. Decides nothing.
#
# Runs wherever the runner puts it (a scheduler job, or in the foreground under
# runner.mode=local), because it needs OpenBabel and RDKit.
#
# Converts to mol2, never xyz: xyz carries no bonds, and bond orders are what
# LigParGen types from, what VMD builds angles/dihedrals/impropers from, and
# what the identity check compares.

set -uo pipefail

IN=${1:?usage: opls_prep.sh <input> <outdir>}
OUTDIR=${2:?usage: opls_prep.sh <input> <outdir>}

# POSIX absolutisation. GNU `readlink -f` is not available on BSD/macOS, and its
# failure mode there is an empty string that propagates silently.
abspath() {
    local p=$1 d b
    d=$(dirname -- "$p"); b=$(basename -- "$p")
    d=$(cd -- "$d" 2>/dev/null && pwd) || return 1
    printf '%s\n' "${d%/}/$b"
}

IN=$(abspath "$IN")     || { echo "ERROR: cannot resolve input path: $1" >&2; exit 2; }
OUTDIR=$(cd -- "$OUTDIR" 2>/dev/null && pwd) || {
    echo "ERROR: the output directory is not reachable from $(hostname): $2" >&2
    echo "       If this ran as a scheduler job, that directory is not shared with" >&2
    echo "       the compute nodes. Choose one that is." >&2
    exit 2; }

PREPD="$OUTDIR/prepared"; LOGS="$OUTDIR/logs"
SCRIPTS="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)" || {
    echo "ERROR: cannot resolve the skill's script directory." >&2; exit 5; }
# molagent lib/: the first folder above this script that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up=$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
while [ -n "$_up" ] && [ "$_up" != / ] && [ ! -f "$_up/lib/molagent_paths.py" ]; do _up=$(dirname -- "$_up"); done
[ -f "$_up/lib/molagent_paths.py" ] || _up=${MOLAGENT_PKG_ROOT:-}
. "$_up/lib/molagent_paths.sh" || true
CONVERT=$(molagent_skill_dir structure-convert) || {
    echo "ERROR: the skill package is not reachable from $(hostname)." >&2
    exit 5; }
LIGPAR="$SCRIPTS"
mkdir -p "$PREPD" "$LOGS" || { echo "ERROR: cannot write into $OUTDIR" >&2; exit 2; }
exec > >(tee -a "$LOGS/prep.log") 2>&1
echo "=== prep start: $(date -u +%FT%TZ) on $(hostname) ==="
echo "input: $IN"

set_state() { printf '%s\n' "$1" > "$OUTDIR/.job/STATE"
              printf '%s\n' "${2:-}" > "$OUTDIR/.job/STATE.detail"; }
fail() { echo ""; echo "FAILED: $1"; set_state FAILED "$1"; exit 1; }


# ── the config must be readable HERE, not merely where this was submitted ────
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

# ── what does this file format actually carry? ──────────────────────────────
EXT=$(printf '%s' "${IN##*.}" | tr '[:upper:]' '[:lower:]')
case "$EXT" in
    mol2|mol|sdf|sd)  ORDERS=read ;;       # bond orders are in the file
    pdb|ent|xyz|gro)  ORDERS=perceived ;;  # no bond orders; inferred from geometry
    *)                ORDERS=unknown ;;    # do not guess on the user's behalf
esac
# a mol2 with a bond of order 'un' (unknown) does not carry all its bond orders: perceive every one
if [ "$EXT" = "mol2" ]; then
    NUN=$(python3 - "$CONVERT/scripts" "$IN" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from molio.mol2_rows import rows
print(sum(1 for b in rows(sys.argv[2])[1] if b["order"].lower() == "un"))
PY
) || fail "could not read the bonds of $IN"
    case $NUN in ''|*[!0-9]*) fail "could not count the bonds of order un in $IN" ;; esac
    [ "$NUN" -gt 0 ] && ORDERS=perceived
fi
if [ "$EXT" = "mol2" ] && [ "$ORDERS" = read ]; then ACTION=copy; else ACTION=convert; fi
echo "format: $EXT   bond orders: $ORDERS   $([ "$ACTION" = copy ] && echo "copied verbatim" || echo "converted by structure-convert")"

# A format without positions (structure-convert's list: SMILES, InChI, ...) has no 3D coordinates
# and no hydrogens; every later step works on the 3D structure with all its hydrogens.
NOPOS=$(python3 - "$CONVERT/scripts" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import convert
print(" ".join(sorted(convert.NO_POSITIONS)))
PY
)
case " $NOPOS " in
    *" $EXT "*) fail "a '$EXT' file has no 3D coordinates and no hydrogens; this skill needs both.
   Ask the user for the molecule as a 3D structure with its hydrogens (mol2, sdf or mol)." ;;
esac

# ── RDKit, for the identity check ───────────────────────────────────────────
. "$SCRIPTS/rdkit_env.sh"
rdkit_env 2> "$LOGS/rdkit_env.log" || fail "$(cat "$LOGS/rdkit_env.log")
   Set ligpargen.conda_profile and ligpargen.conda_env, then run /molagent:doctor."

# ── convert ─────────────────────────────────────────────────────────────────
MOL2="$PREPD/input.converted.mol2"
CONV_IN=$IN
if [ "$ACTION" = copy ]; then
    echo "already a mol2 — copied verbatim, not re-written"
    cp -- "$IN" "$MOL2" || fail "could not copy the input into $PREPD"
    CONVERTED=no
else
    if [ "$EXT" = "mol2" ]; then
        # convert.py keeps the SYBYL types: fix an ester's O.co2 first (RDKit cannot read it), as the job does
        CONV_IN="$PREPD/input.sanitized.mol2"
        python3 "$SCRIPTS/ff_design.py" 00_sanitize_sybyl.py "$IN" "$CONV_IN" > "$LOGS/sanitize.log" 2>&1 \
            || fail "could not sanitize the SYBYL types of $IN. See logs/sanitize.log."
    fi
    echo "converting $EXT -> mol2 with structure-convert"
    case "$ORDERS" in perceived) BONDS=guess ;; *) BONDS=auto ;; esac
    # this already runs as the prep job: structure-convert runs OpenBabel here, not as a job of its own
    python3 - "$CFG" "$PREPD/config.local.json" <<'PY' || fail "could not write the local-mode config"
import json, sys
c = json.load(open(sys.argv[1])); c.setdefault("runner", {})["mode"] = "local"
json.dump(c, open(sys.argv[2], "w"), indent=2)
PY
    MOLAGENT_EFFECTIVE_CONFIG="$PREPD/config.local.json" \
        python3 "$CONVERT/scripts/convert.py" "$CONV_IN" "$MOL2" --bonds "$BONDS" \
        > "$LOGS/convert.log" 2>&1
    rc=$?
    sed 's/^/      /' "$LOGS/convert.log"
    # 10: the orders were guessed from the coordinates; the identity check below and the
    # user's --confirm-perceived decide on them, as for every perceived input.
    if [ $rc -ne 0 ] && [ $rc -ne 10 ]; then
        fail "structure-convert exited $rc converting this file as format '$EXT'.
   See logs/convert.log."
    fi
    [ -s "$MOL2" ] || fail "structure-convert produced no mol2 from '$EXT'. See logs/convert.log."
    CONVERTED=yes
fi

read -r NATOMS NHEAVY NH <<<"$(python3 - "$CONVERT/scripts" "$MOL2" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from molio.mol2_rows import rows
atoms = rows(sys.argv[2])[0]
hy = sum(1 for a in atoms if a["type"].split(".")[0].upper() == "H")
print(len(atoms), len(atoms) - hy, hy)
PY
)"
echo "atoms: ${NATOMS:-0} total, ${NHEAVY:-0} heavy, ${NH:-0} hydrogen"
if [ "${NATOMS:-0}" -eq 0 ]; then
    if [ "$CONVERTED" = "no" ]; then
        fail "your input mol2 has no parseable @<TRIPOS>ATOM block: $IN"
    else
        fail "the mol2 produced from your '$EXT' file has no atoms.
   The conversion reported success, so OpenBabel read the file but found no
   molecule in it. Your file: $IN"
    fi
fi

# ── identity: the mol2 as LigParGen reads it must be the input ──────────────
echo ""
echo "identity check (the mol2 as LigParGen reads it, against the input)"
python3 "$SCRIPTS/identity.py" "$MOL2" "$IN" > "$LOGS/identity.txt" 2>&1
IDENT_RC=$?
sed 's/^/      /' "$LOGS/identity.txt"
[ "$IDENT_RC" -eq 0 ] || fail "the mol2 is not the input molecule as LigParGen reads it:
   $(awk '/^REASON: /{sub(/^REASON: /,"");print;exit}' "$LOGS/identity.txt")
   See logs/identity.txt. Show the user the reason and ask for a corrected file."
g() { awk -v k="$1" '$0 ~ "^"k": " {sub("^"k": ",""); print; exit}' "$LOGS/identity.txt"; }
SMILES=$(g USE_SMILES); FORMULA=$(g USE_FORMULA); CHARGE=$(g USE_CHARGE)
[ -n "$FORMULA" ] || fail "the identity check reported success but printed no formula.
   logs/identity.txt does not have the expected USE_FORMULA line."

python3 - "$OUTDIR/prep.json" "$IN" "$MOL2" "$EXT" "$ORDERS" "$CONVERTED" \
         "$NATOMS" "$NHEAVY" "$NH" "$SMILES" "$FORMULA" "$CHARGE" <<'PY' \
    || fail "could not write prep.json into $OUTDIR"
import hashlib, json, sys
(out, src, mol2, ext, orders, converted,
 natoms, nheavy, nh, smiles, formula, charge) = sys.argv[1:13]
h = hashlib.sha256()
with open(src, "rb") as fh:
    for c in iter(lambda: fh.read(65536), b""):
        h.update(c)
json.dump({
    "schema": 1,
    "source": {"path": src, "format": ext, "sha256": h.hexdigest()},
    "mol2": mol2,
    "converted": converted == "yes",
    "bond_orders": orders,
    "atoms": int(natoms), "heavy": int(nheavy), "hydrogens": int(nh),
    "smiles": smiles, "formula": formula,
    "net_charge": int(charge) if charge.lstrip("+-").isdigit() else None,
}, open(out, "w"), indent=2)
PY

set_state PREPARED "converted=$CONVERTED bond_orders=$ORDERS atoms=$NATOMS"
echo ""
echo "PREP_JSON=$OUTDIR/prep.json"
echo "MOL2=$MOL2"
echo "=== prep end: $(date -u +%FT%TZ)  STATE=PREPARED ==="
