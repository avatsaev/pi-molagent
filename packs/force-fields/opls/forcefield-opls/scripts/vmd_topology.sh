#!/bin/bash
# vmd_topology.sh <input.mol2> <out.data> [<names>]
#
# VMD/TopoTools builds the topology of <input.mol2>: bonds from the mol2, angles, dihedrals
# and impropers from connectivity, in a cubic box of the molecule's largest extent + 30 A
# (70 A at least). It writes LAMMPS atom_style full to <out.data>, VMD's log to
# <out.data>.vmd.log.
#   <names>  a mol2 with the same atoms: after the topology is built, atom k takes the
#            type named by its atom name in <names>, and the bond, angle, dihedral and
#            improper types are renamed from them.
# VMD comes from $VMD, else from molagent.json binaries.vmd. Exit 0 written, 1 VMD wrote
# nothing or failed, 2 usage error or no VMD.
set -e

IN=$1; OUT=$2; NAMES=${3:-}
if [ -z "$IN" ] || [ ! -f "$IN" ] || [ -z "$OUT" ]; then
    echo "Usage: $0 <input.mol2> <out.data> [<names.mol2>]" >&2
    exit 2
fi
if [ -z "${VMD:-}" ]; then
    if [ -n "${MOLAGENT_PKG_ROOT:-}" ] && [ -x "$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" ]; then
        VMD=$("$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" vmd) || exit 2
    else
        echo "ERROR: VMD not set and MOLAGENT_PKG_ROOT unavailable." >&2
        echo "       Run inside pi (set binaries.vmd in molagent.json), or export VMD=/path/to/vmd." >&2
        exit 2
    fi
fi
[ -x "$VMD" ] || { echo "ERROR: VMD not found at $VMD" >&2; exit 2; }

# molagent lib/: the first folder above this script that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up=$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
while [ -n "$_up" ] && [ "$_up" != / ] && [ ! -f "$_up/lib/molagent_paths.py" ]; do _up=$(dirname -- "$_up"); done
[ -f "$_up/lib/molagent_paths.py" ] || _up=${MOLAGENT_PKG_ROOT:-}
. "$_up/lib/molagent_paths.sh" || true
MOLIO="$(molagent_skill_dir structure-convert)/scripts"
BOX=$(python3 - "$MOLIO" "$IN" <<'PYBOX'
import math, sys
sys.path.insert(0, sys.argv[1])
from molio.mol2_rows import rows
atoms = rows(sys.argv[2], min_fields=5)[0]
ext = max(max(a[c] for a in atoms) - min(a[c] for a in atoms) for c in "xyz") if atoms else 0.0
print(max(70, int(math.ceil(ext)) + 30))
PYBOX
)

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
RENAME=""
if [ -n "$NAMES" ]; then
    python3 - "$MOLIO" "$NAMES" > "$TMP/names.txt" <<'PYEOF'
import sys
sys.path.insert(0, sys.argv[1])
from molio.mol2_rows import rows
for a in rows(sys.argv[2], min_fields=5)[0]:
    print(a["id"], a["name"])
PYEOF
    RENAME="array set id2name {}
set fp [open \"$TMP/names.txt\" r]
while {[gets \$fp line] >= 0} {
    set p [regexp -all -inline {\\S+} \$line]
    if {[llength \$p] >= 2} { set id2name([lindex \$p 0]) [lindex \$p 1] }
}
close \$fp
set nat [molinfo \$mol get numatoms]
for {set i 0} {\$i < \$nat} {incr i} {
    set aid [expr {\$i + 1}]
    if {[info exists id2name(\$aid)]} {
        set sel [atomselect \$mol \"index \$i\"]
        \$sel set type \$id2name(\$aid)
        \$sel delete
    } else {
        puts \"WARN no name for atom_id \$aid\"
    }
}
topo retypebonds
topo retypeangles
topo retypedihedrals
topo retypeimpropers"
fi

cat > "$TMP/topology.tcl" <<EOF
package require topotools
set mol [mol new "$IN" type mol2 waitfor all]
molinfo \$mol set {a b c} {$BOX $BOX $BOX}
molinfo \$mol set {alpha beta gamma} {90 90 90}
topo retypebonds
topo guessangles
topo guessdihedrals
topo guessimpropers tolerance 180
$RENAME
topo writelammpsdata "$OUT" full
mol delete \$mol
quit
EOF

rc=0; "$VMD" -dispdev text -e "$TMP/topology.tcl" > "${OUT}.vmd.log" 2>&1 || rc=$?
if [ "$rc" -ne 0 ] || [ ! -s "$OUT" ]; then
    echo "ERROR: VMD produced no output. See ${OUT}.vmd.log" >&2
    tail -20 "${OUT}.vmd.log" >&2
    exit 1
fi
echo "OK: $OUT  ATOMS=$(awk '/atoms$/{print $1; exit}' "$OUT")  ATOM_TYPES=$(awk '/atom types$/{print $1; exit}' "$OUT")"
