#!/bin/bash
# prep_body.sh <input> <outdir>
#
# Turn any supported structure file into the one format this pipeline speaks --
# a Tripos mol2 with bond orders -- and establish what the molecule actually is
# before a single core-second is spent on it.
#
# Runs inside a scheduler job, because it needs OpenBabel and RDKit and those
# are off-limits on the login node (RULE #0). Writes prep.json; decides nothing.
#
# Why mol2 and not xyz: xyz carries no bonds at all. Everything downstream --
# LigParGen's typing, VMD's angle/dihedral/improper perception, the identity
# cross-check -- runs on bond orders. Converting to xyz would throw away the
# one thing that matters.

set -uo pipefail

IN=${1:?usage: prep_body.sh <input> <outdir>}
OUTDIR=${2:?usage: prep_body.sh <input> <outdir>}
IN=$(readlink -f "$IN")
OUTDIR=$(cd "$OUTDIR" && pwd)
# prep's output lives in its own directory, NOT in work/. plan rebuilds work/
# from scratch on every run -- a plan that inherits leftovers is how a stale
# fragment gets resubmitted -- so anything prep produces has to survive that.
PREPD="$OUTDIR/prepared"; LOGS="$OUTDIR/logs"
SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIGPAR="$(cd "$SCRIPTS/../.." && pwd)/ligpargen-from-mol/scripts"
mkdir -p "$PREPD" "$LOGS"
exec > >(tee -a "$LOGS/prep.log") 2>&1
echo "=== prep start: $(date -u +%FT%TZ) ==="
echo "input: $IN"

fail() { echo ""; echo "FAILED: $1"
         printf 'FAILED\n' > "$OUTDIR/STATE"
         printf '%s\n' "$1" > "$OUTDIR/STATE.detail"; exit 1; }

EXT="${IN##*.}"; EXT="${EXT,,}"

# Formats that carry real bond orders in the file, versus formats where a
# toolkit has to infer them from geometry. That distinction is the whole reason
# this step exists: inferred orders are invented chemistry and the user has to
# see them before anything is submitted.
case "$EXT" in
    mol2|mol|sdf|sd) ORDERS=read ;;
    pdb|ent|xyz)     ORDERS=perceived ;;
    *)               ORDERS=perceived ;;
esac
echo "format: $EXT   bond orders: $ORDERS"

# ── toolkits (same conda pattern the identity checker already uses) ──────────
if ! command -v obabel >/dev/null 2>&1 || ! python3 -c "import rdkit" 2>/dev/null; then
    if [ -n "${MOLAGENT_EFFECTIVE_CONFIG:-}" ] && [ -f "$MOLAGENT_EFFECTIVE_CONFIG" ]; then
        eval "$(python3 - "$MOLAGENT_EFFECTIVE_CONFIG" <<'PY'
import json, sys
lg = (json.load(open(sys.argv[1])).get("ligpargen") or {})
def q(v): return "'" + str(v or "").replace("'", "'\\''") + "'"
print("CONDA_PROFILE=" + q(lg.get("conda_profile")))
print("CONDA_ENV="     + q(lg.get("conda_env", "ligpargen")))
PY
)"
    fi
    if [ -n "${CONDA_PROFILE:-}" ]; then
        # shellcheck disable=SC1090
        source "$CONDA_PROFILE" && conda activate "${CONDA_ENV:-ligpargen}"
    else
        fail "obabel/RDKit are not available and ligpargen.conda_profile is not set in molagent.json.
   Set ligpargen.conda_profile and ligpargen.conda_env, then run /molagent:doctor."
    fi
fi
command -v obabel >/dev/null 2>&1 || fail "obabel is still not on PATH after activating the conda env"

# ── convert ─────────────────────────────────────────────────────────────────
MOL2="$PREPD/input.converted.mol2"
if [ "$EXT" = "mol2" ]; then
    echo "already a mol2 — copied verbatim, not re-written"
    cp "$IN" "$MOL2"
    CONVERTED=no
else
    echo "converting $EXT -> mol2 with OpenBabel"
    # No --addh and no -h: adding hydrogens would invent atoms the user did not
    # supply. If they are missing, that is reported below, not silently fixed.
    obabel -i"$EXT" "$IN" -omol2 -O "$MOL2" > "$LOGS/obabel.log" 2>&1
    rc=$?
    sed 's/^/      /' "$LOGS/obabel.log"
    [ $rc -eq 0 ] && [ -s "$MOL2" ] || fail "OpenBabel could not convert this file — see logs/obabel.log"
    CONVERTED=yes
fi

# ── atom bookkeeping, straight from the produced mol2 ────────────────────────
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
            el = f[5].split('.')[0].upper()
            if el == 'H': hy += 1
            else: h += 1
print(n, h, hy)
PY
)"
echo "atoms: $NATOMS total, $NHEAVY heavy, $NH hydrogen"
[ "${NATOMS:-0}" -gt 0 ] || fail "the converted mol2 has no atoms"

# ── identity: the two toolkits must agree on what this molecule is ──────────
echo ""
echo "identity cross-check (RDKit + OpenBabel InChI)"
bash "$LIGPAR/mol_to_smiles.sh" "$MOL2" > "$LOGS/identity.txt" 2>&1
IDENT_RC=$?
sed 's/^/      /' "$LOGS/identity.txt"
if [ "$IDENT_RC" -ne 0 ]; then
    case $IDENT_RC in
      1) fail "the two toolkits disagree on what this molecule is (InChI mismatch).
   Both strings are in logs/identity.txt. On a file that carries bond orders this
   means the orders in the file are wrong. On a pdb or xyz it means the two
   toolkits perceived different chemistry, and neither answer can be trusted.
   Show the user both strings and ask for a corrected file or a mol2." ;;
      *) fail "identity check failed with exit $IDENT_RC — see logs/identity.txt" ;;
    esac
fi
g() { awk -v k="$1" '$0 ~ "^"k": " {sub("^"k": ",""); print; exit}' "$LOGS/identity.txt"; }

python3 - "$OUTDIR/prep.json" "$IN" "$MOL2" "$EXT" "$ORDERS" "$CONVERTED" \
         "$NATOMS" "$NHEAVY" "$NH" "$(g USE_SMILES)" "$(g USE_FORMULA)" "$(g USE_CHARGE)" <<'PY'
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

printf 'PREPARED\n' > "$OUTDIR/STATE"
printf 'converted=%s bond_orders=%s atoms=%s\n' "$CONVERTED" "$ORDERS" "$NATOMS" > "$OUTDIR/STATE.detail"
echo ""
echo "PREP_JSON=$OUTDIR/prep.json"
echo "MOL2=$MOL2"
echo "=== prep end: $(date -u +%FT%TZ) ==="
