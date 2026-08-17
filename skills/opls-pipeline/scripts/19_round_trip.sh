#!/bin/bash
# 19_round_trip.sh — regenerate final.lmp from a (possibly geometry-modified)
# final.mol2 using the extracted FF.txt.
#
# Why a dedicated script: final.mol2 has the chem-env name in COL 2 (atom_name)
# and SYBYL in COL 6 (atom_type). VMD needs COL 6 = SYBYL for correct
# `guessimpropers`, but downstream matching needs chem-env names. This wrapper
# runs VMD on the original (SYBYL-typed) mol2, then renames the atom types to
# chem-env post-hoc so `11_apply_ff.py` can match coefficients against the
# extracted `FF.txt`. Finally `17_fix_improper_centers.py` ensures the usual
# position-1-central convention.
#
# Usage:
#   19_round_trip.sh <final.mol2> <FF.txt> <out.lmp>
#
# Produces <out.lmp> which should match the original final.lmp in every
# bonded + LJ coefficient (atom-instance level).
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
HERE=$(dirname "$(readlink -f "$0")")

IN=$1
FF=$2
OUT=$3
IMPROPER_STYLE="${4:-harmonic}"   # default harmonic K=86.6/136.4; pass 'cvff' to skip
REF_MASSES="${5:-}"   # .lmp carrying LigParGen atomic weights
if [ -z "$IN" ] || [ -z "$FF" ] || [ -z "$OUT" ]; then
    echo "Usage: $0 <final.mol2> <FF.txt> <out.lmp> [harmonic|cvff]" >&2
    exit 2
fi

# A fixed 70 A cell is smaller than the molecule for anything longer than that:
# a 5-mer measures 99.8 A end to end and would leave atoms outside the box, which
# LAMMPS refuses to read. Size it from the structure, with 70 as a floor so
# everything that already fitted is unchanged.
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
NAMEMAP=$TMP/names.txt
# Extract atom_id → chem-env name from col 2 of final.mol2
python3 - "$IN" > "$NAMEMAP" <<'PYEOF'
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
        if len(p) >= 2 and p[0].isdigit():
            print(f"{p[0]} {p[1]}")
PYEOF

TCL=$TMP/conv.tcl
cat > "$TCL" <<EOF
package require topotools
set mol [mol new "$IN" type mol2 waitfor all]
molinfo \$mol set {a b c} {$BOX $BOX $BOX}
molinfo \$mol set {alpha beta gamma} {90 90 90}
topo retypebonds
topo guessangles
topo guessdihedrals
topo guessimpropers tolerance 180
# Rename atom types to chem-env from name map
array set id2name {}
set fp [open "$NAMEMAP" r]
while {[gets \$fp line] >= 0} {
    set p [regexp -all -inline {\\S+} \$line]
    if {[llength \$p] >= 2} { set id2name([lindex \$p 0]) [lindex \$p 1] }
}
close \$fp
set nat [molinfo \$mol get numatoms]
for {set i 0} {\$i < \$nat} {incr i} {
    set aid [expr {\$i + 1}]
    if {[info exists id2name(\$aid)]} {
        set sel [atomselect \$mol "index \$i"]
        \$sel set type \$id2name(\$aid)
        \$sel delete
    }
}
topo retypebonds
topo retypeangles
topo retypedihedrals
topo retypeimpropers
topo writelammpsdata "$TMP/skel.data" full
mol delete \$mol
quit
EOF
"$VMD" -dispdev text -e "$TCL" > "$TMP/vmd.log" 2>&1
if [ ! -s "$TMP/skel.data" ]; then
    echo "ERROR: VMD produced no data. See $TMP/vmd.log" >&2
    exit 1
fi

python3 "$HERE/11_apply_ff.py" "$TMP/skel.data" "$FF" "$OUT" \
    > "$TMP/apply.log" 2>&1
python3 "$HERE/17_fix_improper_centers.py" "$IN" "$OUT" "$OUT.tmp" \
    > "$TMP/fix_imp.log" 2>&1 \
    && mv "$OUT.tmp" "$OUT"
if [ "$IMPROPER_STYLE" = "harmonic" ]; then
    python3 "$HERE/18_apply_harmonic_impropers.py" "$OUT" \
        > "$TMP/imp_harmonic.log" 2>&1
fi
# Masses: VMD writes isotope-rounded values, so carbon comes out at 12.000. A
# reference .lmp carrying LigParGen's atomic weights corrects them. Pass one as
# the 5th argument; otherwise look beside the FF, which is where the pipeline's
# own final.lmp sits.
REF_LMP="${REF_MASSES:-${FF%.FF.txt}.lmp}"
# Never use the file being written as its own reference -- it would be a no-op
# that looks like it worked.
[ "$REF_LMP" = "$OUT" ] && REF_LMP=""
if [ -n "$REF_LMP" ] && [ -f "$REF_LMP" ]; then
    python3 "$HERE/16_fix_masses.py" "$OUT" "$REF_LMP" "$OUT.tmp" \
        > "$TMP/fix_mass.log" 2>&1 && mv "$OUT.tmp" "$OUT"
fi
echo "# round-trip OK: $IN + $FF → $OUT"
rm -rf "$TMP"
