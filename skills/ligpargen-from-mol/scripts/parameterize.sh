#!/bin/bash
# parameterize.sh — OPLS-AA parameters via LigParGen + BOSS, submitted per
# molagent.json. Every environment fact (container, BOSS/conda paths, account,
# partition, qos, submitter, run mode) is resolved from config through the pi
# helpers — nothing is hardcoded. See SKILL.md for the calling contract.
#
# Required flags: --molname <name> --resname <3-letter> --formats <csv> --outdir <dir>
#                 and exactly one of --smiles "<SMILES>" | --input <file>
# Optional:       --charge-model CM1A|CM1A-LBCC (default CM1A-LBCC)   --opt 0|1|2|3 (default 0)
set -euo pipefail

# Both env vars are set by the molagent pi extension at session start. Checked
# explicitly rather than with ${VAR:?msg}, whose output bash mangles into
# "script.sh: line 12: MOLAGENT_PKG_ROOT: MOLAGENT_PKG_ROOT not set - ...".
if [ -z "${MOLAGENT_PKG_ROOT:-}" ] || [ -z "${MOLAGENT_EFFECTIVE_CONFIG:-}" ]; then
    {
        echo "ERROR: this script reads its paths and scheduler settings from molagent.json,"
        echo "       and needs the molagent extension to tell it where that is."
        echo ""
        [ -z "${MOLAGENT_PKG_ROOT:-}" ]         && echo "       MOLAGENT_PKG_ROOT        is not set"
        [ -z "${MOLAGENT_EFFECTIVE_CONFIG:-}" ] && echo "       MOLAGENT_EFFECTIVE_CONFIG is not set"
        echo ""
        echo "       Run this from inside pi, where both are set automatically."
        echo "       If molagent has never been configured:  /molagent:init --global"
        echo "       To check what is configured:             /molagent:doctor"
        echo ""
        echo "       To run standalone, export both by hand:"
        echo "         export MOLAGENT_PKG_ROOT=<the molagent package directory>"
        echo "         export MOLAGENT_EFFECTIVE_CONFIG=<path to a molagent.json>"
    } >&2
    exit 1
fi
LIB="$MOLAGENT_PKG_ROOT/lib"

CHARGE_MODEL="CM1A-LBCC"; OPT=0
SMI=""; INPUT_FILE=""; MOLNAME=""; RESNAME=""; FORMATS=""; OUTDIR=""

while [ $# -gt 0 ]; do
    case "$1" in
        --smiles)       SMI=$2;          shift 2;;
        --input)        INPUT_FILE=$2;   shift 2;;
        --molname)      MOLNAME=$2;      shift 2;;
        --resname)      RESNAME=$2;      shift 2;;
        --formats)      FORMATS=$2;      shift 2;;
        --outdir)       OUTDIR=$2;       shift 2;;
        --charge-model) CHARGE_MODEL=$2; shift 2;;
        --opt)          OPT=$2;          shift 2;;
        *) echo "Unknown arg: $1" >&2; exit 2;;
    esac
done

for v in MOLNAME RESNAME FORMATS OUTDIR; do
    [ -z "${!v}" ] && { echo "Missing --${v,,}" >&2; exit 2; }
done
[ -z "$SMI" ] && [ -z "$INPUT_FILE" ] && { echo "Need --smiles or --input" >&2; exit 2; }
[ -n "$SMI" ] && [ -n "$INPUT_FILE" ] && { echo "--smiles and --input are mutually exclusive" >&2; exit 2; }
[ -n "$INPUT_FILE" ] && [ ! -f "$INPUT_FILE" ] && { echo "Input file not found: $INPUT_FILE" >&2; exit 2; }

SAFE=${MOLNAME//[^A-Za-z0-9_-]/_}
LOGDIR="$OUTDIR/.slurm"; WORKROOT="$OUTDIR/.ligpargen_work"
mkdir -p "$LOGDIR" "$WORKROOT"

# ── LigParGen/BOSS paths from molagent.json (guided error if any key unset) ──
eval "$("$LIB/resolve_ligpargen.sh")"   # -> BOSS_SIF BOSS_DIR LIGPARGEN_SRC CONDA_PY CONDA_BIN_DIR ...

# ── Scheduler settings from molagent.json (strings only — no login-node checks;
#    apptainer is resolved at RUNTIME on the compute node, never here) ──
eval "$(python3 - "$MOLAGENT_EFFECTIVE_CONFIG" <<'PY'
import json, sys
cfg = json.load(open(sys.argv[1]))
runner = cfg.get("runner") or {}
s = runner.get("slurm") or {}
b = cfg.get("binaries") or {}
def q(v): return "'" + str(v if v is not None else "").replace("'", "'\\''") + "'"
print("RUN_MODE="        + q(runner.get("mode", "slurm")))
print("SLURM_ACCOUNT="   + q(s.get("account", "")))
print("SLURM_PARTITION=" + q(s.get("default_partition", "")))
print("SLURM_QOS="       + q(s.get("qos", "")))
print("SLURM_SUBMITTER=" + q(s.get("submitter", "sbatch")))
print("CFG_APPTAINER="   + q(b.get("apptainer", "")))
PY
)"

# ── SLURM directives: emit account/qos only when set (empty value → line omitted) ──
if [ "$RUN_MODE" = "slurm" ] && [ -z "$SLURM_PARTITION" ]; then
    echo "ERROR: runner.slurm.default_partition not set in molagent.json." >&2
    echo "       Set it (+ account/qos if your site needs them), run /molagent:doctor." >&2
    exit 4
fi
DIRECTIVES="#SBATCH --partition=$SLURM_PARTITION"
if [ -n "$SLURM_ACCOUNT" ]; then DIRECTIVES+=$'\n'"#SBATCH --account=$SLURM_ACCOUNT"; fi
if [ -n "$SLURM_QOS" ];     then DIRECTIVES+=$'\n'"#SBATCH --qos=$SLURM_QOS";         fi

# ── Container binds: top-level dirs of the paths the job touches (generic form
#    of the old hardcoded "/home,/xdisk") ──
topdir() { printf '/%s' "$(realpath -m "$1" | cut -d/ -f2)"; }
BIND_SRC=("$OUTDIR" "$BOSS_DIR" "$LIGPARGEN_SRC" "$CONDA_PY")
# --input is handed to LigParGen INSIDE the container (see $MOL_ARG below), so
# its filesystem has to be bound too. It was missing: an input on one top-level
# filesystem with an outdir on another produced a bind list without the input's,
# and the container cannot see a path it has not been given.
# Resolve it once here so the bind list and the path written into the job script
# can never disagree — realpath follows symlinks and absolutises a relative path,
# and both sides must agree on the result. Empty for the --smiles route.
if [ -n "$INPUT_FILE" ]; then
    INPUT_FILE=$(realpath -m "$INPUT_FILE")
    BIND_SRC+=("$INPUT_FILE")
fi
# topdir "" yields "/" without tripping set -e; binding host root over the
# container root would be catastrophic, so drop it. LC_ALL=C pins collation so
# the bind list is byte-identical across locales.
BIND=$(for p in "${BIND_SRC[@]}"; do printf '%s\n' "$(topdir "$p")"; done \
       | sed '\|^/$|d' | LC_ALL=C sort -u | paste -sd, -)
if [ -z "$BIND" ]; then
    echo "ERROR: computed an empty container bind list (outdir=$OUTDIR)." >&2; exit 5
fi

# ── Format → output-glob map, build the copy block ──
declare -A FMT_GLOB=(
    [lammps]='*.lammps.lmp' [gromacs]='*.gmx.itp *.gmx.gro'
    [openmm]='*.openmm.xml *.openmm.pdb' [charmm]='*.charmm.prm *.charmm.rtf *.charmm.pdb'
    [tinker]='*.tinker.xyz *.tinker.key' [q]='*.q.prm *.q.lib *.q.pdb'
    [desmond]='*.desmond.cms' [xplor]='*.xplor.top *.xplor.param'
    [pqr]='*.pqr' [boss]='*.z *.out'
)
COPY_BLOCK=""
for fmt in $(echo "$FORMATS" | tr ',' ' '); do
    [ -z "${FMT_GLOB[$fmt]:-}" ] && { echo "Unknown format: $fmt" >&2; exit 2; }
    for g in ${FMT_GLOB[$fmt]}; do
        COPY_BLOCK+="cp \$WD/${g} \"$OUTDIR/\" 2>/dev/null || echo \"WARN: no $g produced\""$'\n'
    done
done

MOL_ARG=$([ -n "$SMI" ] && echo "-s '$SMI'" || echo "-i '$INPUT_FILE'")
JOB_NAME="lpg_${SAFE}"; SCRIPT="$LOGDIR/${SAFE}.slurm"

cat > "$SCRIPT" <<EOF
#!/bin/bash
#SBATCH --job-name=$JOB_NAME
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --mem=4gb
#SBATCH --time=00:30:00
$DIRECTIVES
#SBATCH --output=$LOGDIR/${SAFE}_%j.log
#SBATCH --error=$LOGDIR/${SAFE}_%j.err

# apptainer/singularity resolved at RUNTIME on the compute node (config value first)
APPTAINER="$CFG_APPTAINER"
[ -x "\$APPTAINER" ] || APPTAINER=\$(command -v apptainer || command -v singularity || true)
if [ -z "\$APPTAINER" ]; then echo "ERROR: apptainer/singularity not found on node" >&2; exit 2; fi

WD="$WORKROOT/$SAFE"
rm -rf "\$WD"

"\$APPTAINER" exec \\
    --bind "$BIND" \\
    --env BOSSdir="$BOSS_DIR" \\
    --env PATH="$CONDA_BIN_DIR:/usr/bin:/bin" \\
    --env PYTHONPATH="$LIGPARGEN_SRC" \\
    "$BOSS_SIF" \\
    "$CONDA_PY" -m ligpargen.ligpargen \\
    $MOL_ARG -p "\$WD" -n "$SAFE" -r "$RESNAME" -cgen $CHARGE_MODEL -o $OPT

$COPY_BLOCK
echo "\$(date -u +%F)  $MOLNAME  $RESNAME  ${SMI:-$INPUT_FILE}  $FORMATS  job=\${SLURM_JOB_ID:-local}  ok" >> "$OUTDIR/parameterized.log"
echo "DONE \${SLURM_JOB_ID:-local}"
EOF
chmod +x "$SCRIPT"

# ── Submit per runner.mode ──
case "$RUN_MODE" in
    dry-run)
        echo "DRY_RUN=1  (nothing submitted)"
        echo "SUBMIT_CMD would be: $SLURM_SUBMITTER $SCRIPT"
        echo "----- generated job script ($SCRIPT) -----"
        cat "$SCRIPT"
        ;;
    local)
        echo "RUN_MODE=local — executing job script directly"
        bash "$SCRIPT"
        ;;
    slurm|*)
        JOBID=$("$SLURM_SUBMITTER" "$SCRIPT" | awk '{print $NF}')
        echo "JOB_ID=$JOBID"
        echo "SCRIPT=$SCRIPT"
        echo "OUTDIR=$OUTDIR"
        echo "WAIT: squeue -j $JOBID ; log: $LOGDIR/${SAFE}_${JOBID}.log"
        ;;
esac
