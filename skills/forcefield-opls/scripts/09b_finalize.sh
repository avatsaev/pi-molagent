#!/bin/bash
# 09b_finalize.sh — Phase B of forcefield-opls. Run AFTER all LigParGen SLURM
# jobs (submitted by 09_run_pipeline.sh) have completed.
#
# Per molecule:
#   - whole molecule: validate → compress → VMD → apply FF → final.lmp + final.mol2
#   - fragmented:     per-frag validate + compress → VMD skeleton → stitch → final
#
# Usage:
#   09b_finalize.sh <workdir> [--R 2] [--best-available] [--zero-fill-missing]

set -e

WORKDIR=""
R=2
EXTRA=""
ASSEMBLED=no                # --assembled: final.lmp is standin.py output
IMPROPER_STYLE="harmonic"   # default: harmonic K=86.6/136.4 per project convention
                            # alt: cvff (LigParGen-native K=2.5/10.5 d=-1 n=2)
while [ $# -gt 0 ]; do
    case "$1" in
        --R) R=$2; shift 2;;
        --best-available) EXTRA="$EXTRA --best-available"; shift;;
        --zero-fill-missing) EXTRA="$EXTRA --zero-fill-missing"; shift;;
        --improper-style) IMPROPER_STYLE=$2; shift 2;;
        --assembled) ASSEMBLED=yes; shift;;
        *) [ -z "$WORKDIR" ] && WORKDIR=$1; shift;;
    esac
done

[ -z "$WORKDIR" ] && { echo "Usage: $0 <workdir> [--R N] [--best-available] [--zero-fill-missing] [--improper-style harmonic|cvff]" >&2; exit 2; }
[ ! -d "$WORKDIR" ] && { echo "No such dir: $WORKDIR" >&2; exit 2; }

# EXIT trap removes the .tmp on both success and failure paths (set -e safe).
trap 'rm -f "$WORKDIR/final.lmp.tmp"' EXIT

SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESIGN=$WORKDIR/design.json
[ ! -f "$DESIGN" ] && { echo "No design.json in $WORKDIR" >&2; exit 2; }

# Pull design data via stdlib python (login-node allowed per Rule #0 carve-out)
INPUT_MOL2=$(python3 -c "import json; print(json.load(open('$DESIGN'))['input_mol2'])")
FRAGS=$(python3 -c "import json; d=json.load(open('$DESIGN')); print(' '.join(f['name'] for f in d['fragments']))")
NAME=$(basename "$INPUT_MOL2" .mol2)

echo "=== finalize: $NAME ==="
echo "  input_mol2: $INPUT_MOL2"
echo "  fragments:  $FRAGS"

# 1. Validate + compress each fragment (stand-ins were finalized one by one)
[ "$ASSEMBLED" = yes ] && FRAGS_TO_COMPRESS="" || FRAGS_TO_COMPRESS=$FRAGS
for F in $FRAGS_TO_COMPRESS; do
    LMP=$WORKDIR/$F.lammps.lmp
    if [ ! -f "$LMP" ]; then
        echo "  $F: MISSING .lammps.lmp (LigParGen failed)"
        continue
    fi
    echo "  $F: validate + compress"
    python3 "$SCRIPTS/01_validate_topology.py" "$WORKDIR/$F.mol2" "$LMP" \
        > "$WORKDIR/$F.validate.log" 2>&1 || echo "    validate WARN"
    COMPDIR=$WORKDIR/${F}_comp
    mkdir -p "$COMPDIR"
    cp "$LMP" "$COMPDIR/$F.lmp"
    PREFIX_VAR=""
    [ "$F" = "whole" ] && PREFIX_VAR="OPLS_PREFIX_NAME=$NAME"
    (cd "$COMPDIR" && env OPLS_OUTDIR=$(pwd) $PREFIX_VAR python3 "$SCRIPTS/06_index_merge.py" "$F.lmp") \
        > "$COMPDIR/compress.log" 2>&1
done

# Stitched or assembled final.lmp -> whole-path shape: per-atom types, chem-env
# compression, improper centres and style, named mol2, final.data.
recompress_tail() {
    # ---- re-compress into whole-path shape ----
    # Expand stitched types to per-atom unique, then run 22_compress_nharmonic
    # (variant of 06_index_merge that preserves already-nharmonic dihedrals
    # verbatim — no Fourier re-conversion, no double-transform bug). Output
    # is structurally identical to the whole path's final.lmp for the same
    # molecule: ~30 atom types for Y6, ~24 for PM6.
    mkdir -p "$WORKDIR/recompressed"
    python3 "$SCRIPTS/21_expand_types.py" "$WORKDIR/final.lmp" \
        "$WORKDIR/recompressed/whole.lmp" > "$WORKDIR/expand.log" 2>&1
    (cd "$WORKDIR/recompressed" && OPLS_OUTDIR=$(pwd) \
        python3 "$SCRIPTS/22_compress_nharmonic.py" whole.lmp) \
        > "$WORKDIR/recompressed/compress.log" 2>&1
    cp "$WORKDIR/recompressed/lammps/whole_reduced.lmp" "$WORKDIR/final.lmp"
    cp "$WORKDIR/recompressed/FF.txt" "$WORKDIR/final.FF.txt"
    # cvff improper requires integer d, n — coerce.
    python3 - "$WORKDIR/final.lmp" <<'PYEOF'
import sys, re
p = sys.argv[1]; ls=open(p).readlines(); out=[]; f=0
for l in ls:
    s=l.strip()
    if s=='Improper Coeffs': f=1
    elif s and s[0].isalpha() and 'Coeffs' not in s: f=0
    if f and s and s[0].isdigit():
        pp=l.split('#',1); toks=pp[0].split()
        if len(toks)>=4:
            try: toks[2]=str(int(float(toks[2]))); toks[3]=str(int(float(toks[3])))
            except: pass
            l=' '.join(['']+toks) + (' #'+pp[1] if len(pp)>1 else '\n')
            if not l.endswith('\n'): l+='\n'
    out.append(l)
open(p,'w').writelines(out)
PYEOF
    # Enforce central atom at position 1 for every improper.
    python3 "$SCRIPTS/17_fix_improper_centers.py" "$INPUT_MOL2" \
        "$WORKDIR/final.lmp" "$WORKDIR/final.lmp.tmp" \
        > "$WORKDIR/fix_imp.log" 2>&1 \
        && mv "$WORKDIR/final.lmp.tmp" "$WORKDIR/final.lmp"
    if [ "$IMPROPER_STYLE" = "harmonic" ]; then
        python3 "$SCRIPTS/18_apply_harmonic_impropers.py" "$WORKDIR/final.lmp" \
            > "$WORKDIR/imp_harmonic.log" 2>&1
    fi
    # Deduplicate improper types (lossless): merge types sharing coefficient +
    # atom-type signature so the whole and fragmented paths emit the same
    # minimal improper set. After 17 (center at pos 1) + improper-style step.
    python3 "$SCRIPTS/23_dedupe_impropers.py" "$WORKDIR/final.lmp" \
        "$WORKDIR/final.lmp.tmp" > "$WORKDIR/dedupe_imp.log" 2>&1 \
        && mv "$WORKDIR/final.lmp.tmp" "$WORKDIR/final.lmp"
    python3 "$SCRIPTS/13_write_named_mol2.py" "$WORKDIR/final.lmp" \
        "$INPUT_MOL2" "$WORKDIR/final.mol2" > "$WORKDIR/named_mol2.log" 2>&1
    # Produce final.data analogous to the whole branch. skeleton.data
    # is the VMD/TopoTools structural conversion of the input mol2 (SYBYL
    # types preserved) — same role as the whole branch's typed VMD output
    # that lands at $WORKDIR/final.data.
    cp "$WORKDIR/skeleton.data" "$WORKDIR/final.data"
}

# 2. Whole vs fragmented path
N_FRAGS=$(echo $FRAGS | wc -w)
IS_WHOLE=no
if [ "$FRAGS" = "whole" ]; then IS_WHOLE=yes; fi

if [ "$ASSEMBLED" = "yes" ]; then
    echo "  assembled path (standin.py)"
    recompress_tail
elif [ "$IS_WHOLE" = "yes" ]; then
    echo "  whole-molecule path"
    COMPDIR=$WORKDIR/whole_comp
    # Run VMD on the ORIGINAL mol2 (SYBYL types, so guessimpropers picks
    # correct central atoms). After topology perception, rename atom types
    # to chem-env names so 11_apply_ff can match against FF.txt keys.
    bash "$SCRIPTS/15_vmd_whole_typed.sh" "$INPUT_MOL2" \
        "$COMPDIR/mol2/whole.mol2" "$WORKDIR/final.data" \
        > "$WORKDIR/vmd.log" 2>&1
    python3 "$SCRIPTS/11_apply_ff.py" "$WORKDIR/final.data" "$COMPDIR/FF.txt" \
        "$WORKDIR/final.lmp" > "$WORKDIR/apply_ff.log" 2>&1
    # VMD writes isotope-rounded masses; replace with LigParGen atomic weights
    # for consistency with the fragmented path. If the input mol2 contains
    # halogens (Cl, F, Br, I) or other atoms VMD can't infer mass for, the
    # Masses block is omitted entirely — 16_fix_masses.py creates one in
    # that case from chem-env names + reference whole_reduced.lmp.
    python3 "$SCRIPTS/16_fix_masses.py" "$WORKDIR/final.lmp" \
        "$COMPDIR/lammps/whole_reduced.lmp" "$WORKDIR/final.lmp.tmp" \
        > "$WORKDIR/fix_masses.log" 2>&1 \
        && mv "$WORKDIR/final.lmp.tmp" "$WORKDIR/final.lmp"
    # Charges: VMD inherits charges from the input mol2's USER_CHARGES
    # column. If the user supplied raw mol2 with charges = 0, final.lmp
    # ends up with zero charges — but LigParGen has computed CM1A-LBCC
    # charges and stored them in whole_reduced.lmp. Transfer them here
    # by xyz match (atom-by-atom).
    python3 "$SCRIPTS/16b_fix_charges.py" "$WORKDIR/final.lmp" \
        "$COMPDIR/lammps/whole_reduced.lmp" "$WORKDIR/final.lmp.tmp" \
        > "$WORKDIR/fix_charges.log" 2>&1 \
        && mv "$WORKDIR/final.lmp.tmp" "$WORKDIR/final.lmp"
    # Enforce central atom at position 1 for every improper (required by
    # improper_style harmonic / class2).
    python3 "$SCRIPTS/17_fix_improper_centers.py" "$INPUT_MOL2" \
        "$WORKDIR/final.lmp" "$WORKDIR/final.lmp.tmp" \
        > "$WORKDIR/fix_imp.log" 2>&1 \
        && mv "$WORKDIR/final.lmp.tmp" "$WORKDIR/final.lmp"
    if [ "$IMPROPER_STYLE" = "harmonic" ]; then
        python3 "$SCRIPTS/18_apply_harmonic_impropers.py" "$WORKDIR/final.lmp" \
            > "$WORKDIR/imp_harmonic.log" 2>&1
    fi
    # Deduplicate improper types (lossless): merge types sharing coefficient +
    # atom-type signature so the whole and fragmented paths emit the same
    # minimal improper set. After 17 (center at pos 1) + improper-style step.
    python3 "$SCRIPTS/23_dedupe_impropers.py" "$WORKDIR/final.lmp" \
        "$WORKDIR/final.lmp.tmp" > "$WORKDIR/dedupe_imp.log" 2>&1 \
        && mv "$WORKDIR/final.lmp.tmp" "$WORKDIR/final.lmp"
    python3 "$SCRIPTS/13_write_named_mol2.py" "$WORKDIR/final.lmp" \
        "$INPUT_MOL2" "$WORKDIR/final.mol2" > "$WORKDIR/named_mol2.log" 2>&1
    python3 "$SCRIPTS/18_export_FF_from_lmp.py" "$WORKDIR/final.lmp" \
        "$WORKDIR/final.FF.txt" > "$WORKDIR/export_ff.log" 2>&1
else
    echo "  fragmented path (stitch)"
    bash "$SCRIPTS/10_vmd_convert.sh" "$INPUT_MOL2" "$WORKDIR/skeleton.data" \
        > "$WORKDIR/vmd.log" 2>&1
    STITCH_ARGS="--reference $WORKDIR/skeleton.data --R $R --output $WORKDIR/final.lmp"
    for F in $FRAGS; do
        REDUCED=$WORKDIR/${F}_comp/lammps/${F}_reduced.lmp
        INFO=$WORKDIR/${F}_info.json
        if [ -f "$REDUCED" ] && [ -f "$INFO" ]; then
            STITCH_ARGS="$STITCH_ARGS --frag $F=$REDUCED:$INFO"
        else
            echo "  $F: skipping in stitch (no reduced lmp or info)"
        fi
    done
    python3 "$SCRIPTS/12_stitch_v2.py" $STITCH_ARGS $EXTRA \
        > "$WORKDIR/stitch.log" 2>&1 || { echo "  STITCH FAIL — see $WORKDIR/stitch.log"; exit 1; }
    recompress_tail
fi

echo "  → final.lmp + final.mol2 + final.data ready"
ls -la "$WORKDIR"/final.*
