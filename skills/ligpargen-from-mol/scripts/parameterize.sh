#!/bin/bash
# parameterize.sh — generate OPLS-AA parameters via LigParGen+BOSS in
# the boss_runtime.sif container, submit as SLURM job, copy requested
# output formats. Designed to be called by the ligpargen-from-mol skill.
#
# Required flags:
#   --smiles      "<canonical SMILES>"
#   --molname     <name>     (used as filename stem, must be safe chars)
#   --resname     <3-letter> (CHX, ANS, etc.)
#   --formats     <csv>      (lammps,gromacs,openmm,charmm,tinker,q,desmond,xplor,pqr,boss)
#   --outdir      <dir>      (will be created; output files copied here)
#   --partition   <hp|std|oce|wf>
#
# Optional:
#   --charge-model CM1A | CM1A-LBCC   (default CM1A-LBCC)
#   --opt          0|1|2|3            (default 0)
set -e

CHARGE_MODEL="CM1A-LBCC"
OPT=0
PARTITION_TAG="hp"

while [ $# -gt 0 ]; do
    case "$1" in
        --smiles)        SMI=$2;            shift 2;;
        --input)         INPUT_FILE=$2;     shift 2;;
        --molname)       MOLNAME=$2;        shift 2;;
        --resname)       RESNAME=$2;        shift 2;;
        --formats)       FORMATS=$2;        shift 2;;
        --outdir)        OUTDIR=$2;         shift 2;;
        --partition)     PARTITION_TAG=$2;  shift 2;;
        --charge-model)  CHARGE_MODEL=$2;   shift 2;;
        --opt)           OPT=$2;            shift 2;;
        *) echo "Unknown arg: $1" >&2; exit 2;;
    esac
done

for v in MOLNAME RESNAME FORMATS OUTDIR; do
    [ -z "${!v}" ] && { echo "Missing --${v,,}" >&2; exit 2; }
done
if [ -z "$SMI" ] && [ -z "$INPUT_FILE" ]; then
    echo "Need either --smiles or --input <mol2|pdb|mol|sdf|xyz>" >&2; exit 2
fi
if [ -n "$SMI" ] && [ -n "$INPUT_FILE" ]; then
    echo "--smiles and --input are mutually exclusive" >&2; exit 2
fi
if [ -n "$INPUT_FILE" ] && [ ! -f "$INPUT_FILE" ]; then
    echo "Input file not found: $INPUT_FILE" >&2; exit 2
fi

# Sanitize molname for filesystem
SAFE=${MOLNAME//[^A-Za-z0-9_-]/_}
mkdir -p "$OUTDIR/.slurm"
WORKROOT="$OUTDIR/.ligpargen_work"
LOGDIR="$OUTDIR/.slurm"
mkdir -p "$WORKROOT" "$LOGDIR"

# Map partition tag → SLURM directives
case "$PARTITION_TAG" in
    hp|high_priority)
        CLUSTER=puma
        SLURM_DIRECTIVES="#SBATCH --partition=high_priority
#SBATCH --account=jlbredas
#SBATCH --qos=user_qos_jlbredas"
        ;;
    std|standard)
        CLUSTER=puma
        SLURM_DIRECTIVES="#SBATCH --partition=standard
#SBATCH --account=jlbredas"
        ;;
    oce|ocelote)
        CLUSTER=ocelote
        SLURM_DIRECTIVES="#SBATCH --partition=standard
#SBATCH --account=jlbredas"
        ;;
    wf|windfall)
        CLUSTER=puma
        SLURM_DIRECTIVES="#SBATCH --partition=windfall"
        ;;
    *) echo "Unknown partition tag: $PARTITION_TAG" >&2; exit 2;;
esac

# Map format names → glob patterns to copy
declare -A FMT_GLOB=(
    [lammps]='*.lammps.lmp'
    [gromacs]='*.gmx.itp *.gmx.gro'
    [openmm]='*.openmm.xml *.openmm.pdb'
    [charmm]='*.charmm.prm *.charmm.rtf *.charmm.pdb'
    [tinker]='*.tinker.xyz *.tinker.key'
    [q]='*.q.prm *.q.lib *.q.pdb'
    [desmond]='*.desmond.cms'
    [xplor]='*.xplor.top *.xplor.param'
    [pqr]='*.pqr'
    [boss]='*.z *.out'
)

# Build copy lines for the SLURM script
COPY_BLOCK=""
for fmt in $(echo "$FORMATS" | tr ',' ' '); do
    [ -z "${FMT_GLOB[$fmt]}" ] && { echo "Unknown format: $fmt" >&2; exit 2; }
    for g in ${FMT_GLOB[$fmt]}; do
        COPY_BLOCK+="cp \$WD/${g} \"$OUTDIR/\" 2>/dev/null || echo \"WARN: no $g produced\""$'\n'
    done
done

JOB_NAME="lpg_${SAFE}"
SCRIPT="$LOGDIR/${SAFE}.slurm"

cat > "$SCRIPT" <<EOF
#!/bin/bash
#SBATCH --job-name=$JOB_NAME
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --mem=4gb
#SBATCH --time=00:30:00
$SLURM_DIRECTIVES
#SBATCH --output=$LOGDIR/${SAFE}_%j.log
#SBATCH --error=$LOGDIR/${SAFE}_%j.err

# apptainer is in /usr/bin on both Puma and Ocelote — no module load needed.
APPTAINER=\$(command -v apptainer || command -v singularity)
if [ -z "\$APPTAINER" ]; then
    echo "ERROR: apptainer/singularity not found" >&2
    exit 2
fi

WD="$WORKROOT/$SAFE"
rm -rf "\$WD"  # LigParGen wipes it anyway, but be explicit

# Workspace COPY of LigParGen (patched generateNewMoleculeWithProperOrder).
# Putting it first on PYTHONPATH overrides the egg-link in the conda env so the
# patched utilities.py is imported instead of /home/u20/ssaiev/ligpargen.
LIGPARGEN_COPY=/home/u20/ssaiev/ligpargen

"\$APPTAINER" exec \\
    --bind /home,/xdisk \\
    --env BOSSdir=/home/u20/ssaiev/boss \\
    --env PATH=/home/u20/ssaiev/miniconda3/envs/ligpargen/bin:/usr/bin:/bin \\
    --env PYTHONPATH=\$LIGPARGEN_COPY \\
    /home/u20/ssaiev/boss_runtime.sif \\
    /home/u20/ssaiev/miniconda3/envs/ligpargen/bin/python \\
    -m ligpargen.ligpargen \\
    $([ -n "$SMI" ] && echo "-s '$SMI'" || echo "-i '$INPUT_FILE'") \\
    -p "\$WD" -n "$SAFE" -r "$RESNAME" -cgen $CHARGE_MODEL -o $OPT

$COPY_BLOCK

# Provenance log
echo "\$(date -u +%F)  $MOLNAME  $RESNAME  $SMI  $FORMATS  job=\$SLURM_JOB_ID  ok" >> "$OUTDIR/parameterized.log"
echo "DONE \$SLURM_JOB_ID"
EOF
chmod +x "$SCRIPT"

# Submit
. /usr/local/bin/slurm-selector.sh "$CLUSTER" >/dev/null 2>&1
JOBID=$(sbatch "$SCRIPT" | awk '{print $NF}')
echo "JOB_ID=$JOBID"
echo "CLUSTER=$CLUSTER"
echo "SCRIPT=$SCRIPT"
echo "OUTDIR=$OUTDIR"
echo "WAIT_FOR_COMPLETION: squeue -j $JOBID  ;  see $LOGDIR/${SAFE}_${JOBID}.log"
