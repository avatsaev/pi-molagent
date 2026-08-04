#!/bin/bash
# 02_build_dimer.sh — wraps polymer-builder skill to build a dimer.
#
# Usage: bash 02_build_dimer.sh <workdir>
# Reads:  <workdir>/input/{polymer.mol2, config.json}
#         requires config.json{head_atom_id, tail_atom_id}
# Writes: <workdir>/01_ff_generation/dimer/{dimer.mol2, dimer.data, log.txt}
#
# Mechanical: passes through polymer-builder with hardcoded N=2, regio=ht.
# No retry, no AI judgment. If polymer-builder fails → exit 1.

set -euo pipefail
WORKDIR=$(readlink -f "$1")
OUT_DIR=$WORKDIR/01_ff_generation/dimer
mkdir -p "$OUT_DIR"

INPUT=$WORKDIR/input/polymer.mol2
CONFIG=$WORKDIR/input/config.json

HEAD=$(python3 -c "import json; print(json.load(open('$CONFIG'))['head_atom_id'])")
TAIL=$(python3 -c "import json; print(json.load(open('$CONFIG'))['tail_atom_id'])")

if [ "$HEAD" -eq 0 ] || [ "$TAIL" -eq 0 ]; then
    echo "ERROR: head_atom_id or tail_atom_id is 0 in config.json (edit required)" >&2
    exit 1
fi

: "${MOLAGENT_PKG_ROOT:?MOLAGENT_PKG_ROOT not set — run inside pi with the molagent extension loaded}"
SKILL=$MOLAGENT_PKG_ROOT/skills/polymer-builder/scripts/build_polymer.py

cd "$OUT_DIR"
# All args explicit — no interactive prompts
python3 "$SKILL" "$INPUT" \
    --head "$HEAD" \
    --tail "$TAIL" \
    --n-monomers 2 \
    --n-chains 1 \
    --regio ht \
    --tacticity iso \
    --output-prefix dimer \
    2>&1 | tee log.txt

# polymer-builder writes dimer.mol2 + dimer.data per --output-prefix
if [ ! -s dimer.mol2 ]; then
    echo "ERROR: polymer-builder did not produce dimer.mol2" >&2
    exit 1
fi

# Record atom count for downstream gates
N=$(awk '/^@<TRIPOS>MOLECULE/{getline; getline; print $1; exit}' dimer.mol2)
echo "  dimer.mol2: $N atoms"
cat > dimer_meta.json <<EOF
{ "n_atoms": $N, "head_atom_id_monomer": $HEAD, "tail_atom_id_monomer": $TAIL, "regio": "ht", "n_monomers": 2 }
EOF
