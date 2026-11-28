#!/bin/bash
# 10_vmd_convert.sh — run VMD/TopoTools on a named mol2 to produce
# raw LAMMPS data file with chem-env names annotated in type comments.
#
# Usage:
#   10_vmd_convert.sh <input.mol2> [output.data] [box_size]
#
# Defaults:
#   output.data  = <input_basename>.data in same dir
#   box_size     = 70 (Å, cubic)
#
# Key recipe (verified 2026-04-19 against student's FINAL_updated output):
#   The mol2 must have atom_name col (col 2) = element letter and
#   atom_type col (col 6) = chem-env name. topo writelammpsdata uses
#   col 6 as the type discriminator.
set -e

# VMD: an explicit $VMD wins (standalone escape hatch); otherwise resolve from
# molagent.json binaries.vmd (which falls back to PATH) via the molagent resolver.
if [ -z "${VMD:-}" ]; then
    if [ -n "${MOLAGENT_PKG_ROOT:-}" ] && [ -x "$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" ]; then
        VMD=$("$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" vmd) || exit 1
    else
        echo "ERROR: VMD not set and MOLAGENT_PKG_ROOT unavailable." >&2
        echo "       Run inside pi (set binaries.vmd in molagent.json), or export VMD=/path/to/vmd." >&2
        exit 1
    fi
fi
if [ ! -x "$VMD" ]; then
    echo "ERROR: VMD not found at $VMD" >&2
    exit 2
fi

IN=$1
if [ -z "$IN" ] || [ ! -f "$IN" ]; then
    echo "Usage: $0 <input.mol2> [output.data] [box_size]" >&2
    exit 2
fi
# Box edge. A fixed 70 A silently produced a cell smaller than the molecule for
# anything longer than that: a 782-atom 5-mer measures 99.8 A end to end and left
# 216 atoms outside the declared box, which LAMMPS refuses to read. The box only
# declares the cell -- bonds come from the mol2 and angles/dihedrals/impropers
# from connectivity -- so enlarging it changes no topology. The 70 A floor is
# kept so every molecule that already fitted is byte-identical.
autobox() {
    python3 - "$1" <<'PYBOX'
import sys, math
xs = []; ys = []; zs = []; mode = None
for line in open(sys.argv[1], errors="replace"):
    t = line.strip()
    if t.startswith('@<TRIPOS>ATOM'):
        mode = 'a'; continue
    if t.startswith('@<TRIPOS>'):
        if mode == 'a':
            break
        mode = None; continue
    if mode == 'a' and t:
        f = t.split()
        if len(f) >= 5 and f[0].isdigit():
            xs.append(float(f[2])); ys.append(float(f[3])); zs.append(float(f[4]))
ext = max(max(v) - min(v) for v in (xs, ys, zs)) if xs else 0.0
print(max(70, int(math.ceil(ext)) + 30))
PYBOX
}

OUT=${2:-${IN%.mol2}.data}
BOX=${3:-$(autobox "$IN")}

TCL=$(mktemp --suffix=.tcl)
cat > "$TCL" <<EOF
package require topotools
set mol [mol new "$IN" type mol2 waitfor all]
molinfo \$mol set {a b c} {$BOX $BOX $BOX}
molinfo \$mol set {alpha beta gamma} {90 90 90}
topo retypebonds
topo guessangles
topo guessdihedrals
topo guessimpropers tolerance 180
topo writelammpsdata "$OUT" full
mol delete \$mol
quit
EOF

"$VMD" -dispdev text -e "$TCL" > "${OUT}.vmd.log" 2>&1
rc=$?
rm -f "$TCL"

if [ $rc -ne 0 ] || [ ! -s "$OUT" ]; then
    echo "ERROR: VMD failed. See ${OUT}.vmd.log" >&2
    tail -20 "${OUT}.vmd.log" >&2
    exit 3
fi

# Report
echo "OK: $OUT"
ATOMS=$(awk '/atoms$/{print $1; exit}' "$OUT")
TYPES=$(awk '/atom types$/{print $1; exit}' "$OUT")
BONDS=$(awk '/bonds$/{print $1; exit}' "$OUT")
DIH=$(awk '/dihedrals$/{print $1; exit}' "$OUT")
echo "ATOMS=$ATOMS  ATOM_TYPES=$TYPES  BONDS=$BONDS  DIHEDRALS=$DIH"
