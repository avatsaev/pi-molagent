#!/bin/bash
# run.sh — Driver for the dft-charges pipeline.
#
# Two modes:
#
#   Cached-shortcut: reuse an existing Gaussian .log + .com pair.
#       run.sh --workdir <dir> --cached-com <com> --cached-log <log>
#
#   Fresh-DFT helper: generate .com from <workdir>/final.mol2 and emit a
#       printable sbatch instruction.
#       run.sh --workdir <dir> --fresh
#
# Atomic-stage convention (per Critic review):
#   - Backup final.{mol2,lmp} -> final.cm1a-lbcc.{mol2,lmp} on first run.
#   - Stage patched files as final.dft.{mol2,lmp}.
#   - Promote (mv) only after 06_verify_neutrality.py PASS.

set -e

HERE=$(dirname "$(readlink -f "$0")")

WORKDIR=""
CACHED_COM=""
CACHED_LOG=""
FRESH=0

while [ $# -gt 0 ]; do
    case "$1" in
        --workdir)    WORKDIR=$2; shift 2;;
        --cached-com) CACHED_COM=$2; shift 2;;
        --cached-log) CACHED_LOG=$2; shift 2;;
        --fresh)      FRESH=1; shift;;
        *) echo "unknown arg: $1" >&2; exit 2;;
    esac
done

[ -z "$WORKDIR" ] && { echo "Usage: run.sh --workdir <dir> {--cached-com <com> --cached-log <log> | --fresh}" >&2; exit 2; }
[ ! -d "$WORKDIR" ] && { echo "No such dir: $WORKDIR" >&2; exit 2; }

cd "$WORKDIR"

[ ! -f "final.mol2" ] && { echo "No final.mol2 in $WORKDIR" >&2; exit 2; }
[ ! -f "final.lmp" ]  && { echo "No final.lmp in $WORKDIR"  >&2; exit 2; }

# 1. Backup LigParGen state (idempotent — only on first run)
if [ ! -f "final.cm1a-lbcc.mol2" ]; then
    cp final.mol2 final.cm1a-lbcc.mol2
    cp final.lmp  final.cm1a-lbcc.lmp
    echo "  backup -> final.cm1a-lbcc.{mol2,lmp}"
fi

if [ "$FRESH" = "1" ]; then
    python3 "$HERE/00_make_gaussian_com.py" final.mol2 final.com
    echo ""
    echo "  Generated final.com.  Submit DFT manually:"
    echo "    cd $WORKDIR"
    echo "    va && job-limits jlbredas       # gate-check before submit"
    echo "    INPUT_COM=final.com sbatch $HERE/01_run_dft.slurm"
    echo ""
    echo "  When the job finishes, re-run with:"
    echo "    $HERE/run.sh --workdir $WORKDIR --cached-com final.com --cached-log final.log"
    exit 0
fi

[ -z "$CACHED_COM" ] && { echo "--cached-com required (or use --fresh)" >&2; exit 2; }
[ -z "$CACHED_LOG" ] && { echo "--cached-log required (or use --fresh)" >&2; exit 2; }
[ ! -f "$CACHED_COM" ] && { echo "Not found: $CACHED_COM" >&2; exit 2; }
[ ! -f "$CACHED_LOG" ] && { echo "Not found: $CACHED_LOG" >&2; exit 2; }

# 2. Extract CM5 charges
python3 "$HERE/02_extract_cm5.py" "$CACHED_LOG" final.charges

# 3. WL atom-graph map
python3 "$HERE/03_map_atoms.py" "$CACHED_COM" final.mol2 final.atom-map

# 4. Patch mol2 (atomic stage)
python3 "$HERE/04_apply_to_mol2.py" final.mol2 final.charges final.atom-map final.dft.mol2

# 5. Patch lmp (atomic stage)
python3 "$HERE/05_apply_to_lmp.py" final.lmp final.charges final.atom-map final.dft.lmp

# 6. Verify
python3 "$HERE/06_verify_neutrality.py" final.dft.mol2 final.dft.lmp

# 7. Promote
mv final.dft.mol2 final.mol2
mv final.dft.lmp  final.lmp
rm -f final.charges final.atom-map

echo ""
echo "  -> final.mol2 + final.lmp updated with DFT-CM5 charges"
echo "  backup at final.cm1a-lbcc.{mol2,lmp}"
