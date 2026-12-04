#!/bin/bash
# on_node.sh — run one analysis stage (numpy + matplotlib) as a short SLURM job,
# wait for it, print its output and exit with its exit code.
#
# Usage: on_node.sh <stage script> --run-root <dir> [stage args...]
#   e.g. on_node.sh 01_dft_outlier_audit.py --run-root "$RUN_ROOT"
#        on_node.sh 02_lammps_initial_scan.py --run-root "$RUN_ROOT" --mode collect
#
# Account / partition / qos come from molagent.json (same rule as the LAMMPS
# jobs, see lib/lammps_runner.py); the Python is binaries.python.
set -euo pipefail

SCRIPTS="$(cd "$(dirname "$0")" && pwd)"
STAGE="${1:?Usage: on_node.sh <stage script> --run-root <dir> [args...]}"
shift

RUN_ROOT=""
ARGS=("$@")
for ((i = 0; i < ${#ARGS[@]} - 1; i++)); do
    [[ "${ARGS[i]}" == "--run-root" ]] && RUN_ROOT="${ARGS[i + 1]}"
done
[[ -n "$RUN_ROOT" && -d "$RUN_ROOT" ]] || { echo "ERROR: on_node.sh needs an existing --run-root" >&2; exit 2; }

PY="$("$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python)"
mapfile -t SBATCH_OPTS < <(python3 -c "
import sys; sys.path.insert(0, sys.argv[1] + '/lib')
from lammps_runner import _slurm_partition_block
print(_slurm_partition_block().replace('#SBATCH ', ''))" "$SCRIPTS")

LOG="$RUN_ROOT/on_node-%j.out"
JOB_FILE="$(mktemp "$RUN_ROOT/on_node-XXXXXX.sh")"
trap 'rm -f "$JOB_FILE"' EXIT
printf '#!/bin/bash\n%s < /dev/null\n' "$(printf '%q ' "$PY" "$SCRIPTS/$STAGE" "$@")" > "$JOB_FILE"

set +e
JOB=$(sbatch --parsable --wait "${SBATCH_OPTS[@]}" \
    --job-name="dihfit_${STAGE%.py}" --ntasks=1 --mem=4gb --time=00:30:00 \
    --output="$LOG" "$JOB_FILE")
RC=$?
set -e

LOG="${LOG/\%j/${JOB%%;*}}"
if [[ -f "$LOG" ]]; then
    cat "$LOG"; rm -f "$LOG"
else
    echo "$JOB" >&2
fi
exit $RC
