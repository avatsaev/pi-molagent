#!/usr/bin/env bash
# prep_body.sh <input> <outdir>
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

IN=${1:?usage: prep_body.sh <input> <outdir>}
OUTDIR=${2:?usage: prep_body.sh <input> <outdir>}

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
SKILLS_ROOT="$(cd -- "$SCRIPTS/../.." && pwd)" || {
    echo "ERROR: the skill package is not reachable from $(hostname): $SCRIPTS/../.." >&2
    exit 5; }
LIGPAR="$SKILLS_ROOT/ligpargen-from-mol/scripts"
mkdir -p "$PREPD" "$LOGS" || { echo "ERROR: cannot write into $OUTDIR" >&2; exit 2; }
exec > >(tee -a "$LOGS/prep.log") 2>&1
echo "=== prep start: $(date -u +%FT%TZ) on $(hostname) ==="
echo "input: $IN"

set_state() { printf '%s\n' "$1" > "$OUTDIR/.job/STATE"
              printf '%s\n' "${2:-}" > "$OUTDIR/.job/STATE.detail"; }
fail() { echo ""; echo "FAILED: $1"; set_state FAILED "$1"; exit 1; }

[ -f "$LIGPAR/mol_to_smiles.sh" ] || fail "the ligpargen-from-mol skill is missing from this package:
   expected $LIGPAR/mol_to_smiles.sh
   Do not substitute a script of your own. Report this."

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
echo "format: $EXT   bond orders: $ORDERS"

# ── toolkits ────────────────────────────────────────────────────────────────
if ! command -v obabel >/dev/null 2>&1 || ! python3 -c "import rdkit" 2>/dev/null; then
    eval "$(python3 - "$CFG" <<'PY'
import json, sys
lg = (json.load(open(sys.argv[1])).get("ligpargen") or {})
def q(v): return "'" + str(v or "").replace("'", "'\\''") + "'"
print("CONDA_PROFILE=" + q(lg.get("conda_profile")))
print("CONDA_ENV="     + q(lg.get("conda_env", "ligpargen")))
PY
)"
    [ -n "${CONDA_PROFILE:-}" ] || fail "obabel and RDKit are not on PATH on $(hostname), and
   ligpargen.conda_profile is not set in the config that was read:
     $CFG
   Set ligpargen.conda_profile and ligpargen.conda_env, then run /molagent:doctor."
    [ -f "$CONDA_PROFILE" ] || fail "ligpargen.conda_profile points at a file that does not exist
   on $(hostname):
     $CONDA_PROFILE"
    # shellcheck disable=SC1090
    source "$CONDA_PROFILE" || fail "could not source ligpargen.conda_profile: $CONDA_PROFILE"
    conda activate "${CONDA_ENV:-ligpargen}" \
        || fail "conda activate '${CONDA_ENV:-ligpargen}' failed on $(hostname).
   The profile sourced correctly, so the environment name is wrong or the env is missing.
   ligpargen.conda_env is currently '${CONDA_ENV:-ligpargen}'."
fi
command -v obabel >/dev/null 2>&1 \
    || fail "obabel is not present in conda env '${CONDA_ENV:-ligpargen}' on $(hostname)."
python3 -c "import rdkit" 2>/dev/null \
    || fail "RDKit is not importable in conda env '${CONDA_ENV:-ligpargen}' on $(hostname)."

# ── convert ─────────────────────────────────────────────────────────────────
MOL2="$PREPD/input.converted.mol2"
if [ "$EXT" = "mol2" ]; then
    echo "already a mol2 — copied verbatim, not re-written"
    cp -- "$IN" "$MOL2" || fail "could not copy the input into $PREPD"
    CONVERTED=no
else
    echo "converting $EXT -> mol2 with OpenBabel"
    # No -h / --addh: adding hydrogens would invent atoms the user did not
    # supply. If they are missing that is reported, not silently fixed.
    obabel -i"$EXT" "$IN" -omol2 -O "$MOL2" > "$LOGS/obabel.log" 2>&1
    rc=$?
    sed 's/^/      /' "$LOGS/obabel.log"
    if [ $rc -ne 0 ]; then
        fail "OpenBabel exited $rc converting this file as format '$EXT'.
   The format was taken from the filename extension. If the file is not really
   '$EXT', rename it or convert it yourself. See logs/obabel.log."
    fi
    [ -s "$MOL2" ] || fail "OpenBabel reported success but produced an empty mol2 from '$EXT'.
   Usually means it parsed no molecule. See logs/obabel.log."
    # OpenBabel runs aromaticity perception and writes 'ar' even when the source
    # carried an explicit Kekule structure. LigParGen's RDKit step then dies with
    # "Can't kekulize mol" on thiophene-like rings and returns no parameters at
    # all. Put the source's own orders back when the mapping is provably 1:1; the
    # helper leaves the file untouched otherwise, so this never invents chemistry
    # and never blocks the conversion.
    python3 "$SCRIPTS/restore_bond_orders.py" "$IN" "$MOL2" 2>&1 \
        | tee -a "$LOGS/obabel.log" | sed 's/^/      /'
    CONVERTED=yes
fi

read -r NATOMS NHEAVY NH <<<"$(python3 - "$MOL2" <<'PY'
import sys
n = h = hy = 0
mode = None
for line in open(sys.argv[1], errors="replace"):
    t = line.strip()
    if t.startswith('@<TRIPOS>ATOM'): mode = 'a'; continue
    if t.startswith('@<TRIPOS>'):
        if mode == 'a': break
        mode = None; continue
    if mode == 'a' and t:
        f = t.split()
        if len(f) >= 6 and f[0].isdigit():
            n += 1
            if f[5].split('.')[0].upper() == 'H': hy += 1
            else: h += 1
print(n, h, hy)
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

# ── identity: the two toolkits must agree on what this molecule is ──────────
echo ""
echo "identity cross-check (RDKit + OpenBabel InChI)"
bash "$LIGPAR/mol_to_smiles.sh" "$MOL2" > "$LOGS/identity.txt" 2>&1
IDENT_RC=$?
sed 's/^/      /' "$LOGS/identity.txt"
if [ "$IDENT_RC" -ne 0 ]; then
    OB=$(awk '/^  InChI:/{sub(/^  InChI:[[:space:]]*/,"");print;exit}' "$LOGS/identity.txt")
    RD=$(awk '/^  RD:|^  InChI:/{n++} n==2{sub(/^[^:]*:[[:space:]]*/,"");print;exit}' "$LOGS/identity.txt")
    if grep -q "RDKIT_ERR" "$LOGS/identity.txt"; then
        fail "RDKit could not interpret this structure at all (see logs/identity.txt).
   This is a parsing failure, not a disagreement about chemistry. Ask the user
   for a different file, or for a SMILES string."
    elif [ -z "$OB" ]; then
        fail "OpenBabel produced no InChI for this structure (see logs/identity.txt).
   That is a toolchain problem -- often a missing InChI plugin in conda env
   '${CONDA_ENV:-ligpargen}' -- not a problem with the molecule."
    elif [ "$IDENT_RC" -eq 1 ]; then
        fail "RDKit and OpenBabel read this file as two different molecules.
   Both InChI strings are in logs/identity.txt.
   For a format that carries bond orders, that means the orders in the file
   disagree with the geometry. For pdb/xyz it means the two toolkits inferred
   different chemistry and neither answer can be trusted.
   Show the user both strings and ask for a corrected file. Do not pick one."
    else
        fail "the identity check exited $IDENT_RC (see logs/identity.txt)."
    fi
fi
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
