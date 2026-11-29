#!/bin/bash
# vmd_topology.sh <input.mol2> <out.data> [<names>]
#
# VMD/TopoTools builds the topology of <input.mol2>: bonds from the mol2, angles, dihedrals
# and impropers from connectivity, in a cubic box of the molecule's largest extent + 30 A
# (70 A at least). It writes LAMMPS atom_style full to <out.data>, VMD's log to
# <out.data>.vmd.log.
#   <names>  a mol2 with the same atoms: after the topology is built, atom k takes the
#            type named in <names>, and the bond, angle, dihedral and improper types are
#            renamed from them. "col6" takes the name from column 6 (the SYBYL type
#            column), "col2" from column 2 (the atom name column), as
#            <names>:col6 or <names>:col2.
# VMD comes from $VMD, else from molagent.json binaries.vmd. Exit 0 written, 1 VMD wrote
# nothing or failed, 2 usage error or no VMD.
set -e

IN=$1; OUT=$2; NAMES=${3:-}
if [ -z "$IN" ] || [ ! -f "$IN" ] || [ -z "$OUT" ]; then
    echo "Usage: $0 <input.mol2> <out.data> [<names.mol2>:col6|col2]" >&2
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

BOX=$(python3 - "$IN" <<'PYBOX'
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
)

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
RENAME=""
if [ -n "$NAMES" ]; then
    FILE=${NAMES%:*}; COL=${NAMES##*:}
    case "$COL" in col6) K=5 ;; col2) K=1 ;; *) echo "names must end in :col6 or :col2" >&2; exit 2 ;; esac
    python3 - "$FILE" "$K" > "$TMP/names.txt" <<'PYEOF'
import sys
mode, k = None, int(sys.argv[2])
for line in open(sys.argv[1]):
    t = line.strip()
    if t.startswith('@<TRIPOS>ATOM'):
        mode = 'a'; continue
    if t.startswith('@<TRIPOS>'):
        mode = None; continue
    if mode != 'a' or not t:
        continue
    p = t.split()
    if len(p) > k and p[0].isdigit():
        print(f"{p[0]} {p[k]}")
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
