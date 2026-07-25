#!/bin/bash
# 15_vmd_whole_typed.sh — whole-path VMD conversion with correct impropers.
#
# Runs VMD on the ORIGINAL mol2 (SYBYL types → guessimpropers picks correct
# central atoms at position 1), then renames atom types to chem-env names
# from the compressor, AFTER topology perception. Finally retypes bonds/
# angles/dihedrals/impropers so the LAMMPS data has chem-env-keyed coeff
# comments (for 11_apply_ff to match against FF.txt).
#
# Usage:
#   15_vmd_whole_typed.sh <original.mol2> <compressor_named.mol2> <out.data> [box]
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

IN=$1
NAMED=$2
OUT=$3
BOX=${4:-70}

# Extract atom_id → chem-env-name from compressor mol2 (col 6)
NAMEMAP=$(mktemp --suffix=.namemap)
python3 - "$NAMED" > "$NAMEMAP" <<'PYEOF'
import sys
mode = None
with open(sys.argv[1]) as fh:
    for line in fh:
        t = line.strip()
        if t.startswith('@<TRIPOS>ATOM'):
            mode = 'a'; continue
        if t.startswith('@<TRIPOS>'):
            mode = None; continue
        if mode != 'a' or not t:
            continue
        p = t.split()
        if len(p) < 6 or not p[0].isdigit():
            continue
        print(f"{p[0]} {p[5]}")
PYEOF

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

# Read atom_id (1-based) → chem-env map
array set id2name {}
set fp [open "$NAMEMAP" r]
while {[gets \$fp line] >= 0} {
    set p [regexp -all -inline {\\S+} \$line]
    if {[llength \$p] >= 2} {
        set id2name([lindex \$p 0]) [lindex \$p 1]
    }
}
close \$fp

# Reassign atom types using id → chem-env map (atom index is 0-based,
# mol2 atom_id is 1-based → id = index + 1)
set nat [molinfo \$mol get numatoms]
for {set i 0} {\$i < \$nat} {incr i} {
    set aid [expr {\$i + 1}]
    if {[info exists id2name(\$aid)]} {
        set sel [atomselect \$mol "index \$i"]
        \$sel set type \$id2name(\$aid)
        \$sel delete
    } else {
        puts "WARN no name for atom_id \$aid"
    }
}

# Re-label bond/angle/dihedral/improper types so their names reflect the
# new chem-env atom types — required for 11_apply_ff to find matches.
topo retypebonds
topo retypeangles
topo retypedihedrals
topo retypeimpropers
topo writelammpsdata "$OUT" full
mol delete \$mol
quit
EOF

"$VMD" -dispdev text -e "$TCL" > "${OUT}.vmd.log" 2>&1
rm -f "$TCL" "$NAMEMAP"

if [ ! -s "$OUT" ]; then
    echo "ERROR: VMD produced no output. See ${OUT}.vmd.log" >&2
    exit 1
fi
