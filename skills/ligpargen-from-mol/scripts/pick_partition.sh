#!/bin/bash
# Query live UA HPC load and recommend the best SLURM partition for a
# tiny LigParGen job (1 CPU, 4 GB, ~30 s).
#
# Output (stdout, key=value):
#   PICK_CLUSTER   = puma | ocelote
#   PICK_PARTITION = high_priority | standard | windfall
#   PICK_ACCOUNT   = jlbredas | (empty for windfall)
#   PICK_QOS       = user_qos_jlbredas | (empty)
#
# Status text on stderr.

set -e

. /usr/local/bin/slurm-selector.sh puma >/dev/null 2>&1

# Parse `job-limits` for jlbredas. Output format depends on whether jobs
# are running:
#   With jobs:   "Standard | 205.08G/16998G |  93/3290  | -/gres/gpu=4 | 2/-"
#   No jobs:     "Standard |    16998G      |    3290   | gres/gpu=4   | 10-00:00:00"
# Strategy: read CPU column (3rd |), look for "/" to detect "used/limit",
# else assume used=0.
parse_cpu() {
    local label=$1
    job-limits jlbredas 2>/dev/null | awk -F'|' -v lab="$label" '
        $1 ~ lab {
            cpu = $3
            gsub(/^[ \t]+|[ \t]+$/, "", cpu)
            if (cpu ~ /\//) {
                split(cpu, a, "/")
                used = a[1] + 0
                lim  = a[2] + 0
            } else {
                used = 0
                lim  = cpu + 0
            }
            print used, lim
            exit
        }'
}

read hp_used hp_max <<<"$(parse_cpu 'High Priority')"
read sd_used sd_max <<<"$(parse_cpu 'Standard')"
hp_used=${hp_used:-0}; hp_max=${hp_max:-5210}
sd_used=${sd_used:-0}; sd_max=${sd_max:-3290}

>&2 echo "=== HPC load snapshot ($(date -u +%FT%TZ)) ==="
>&2 echo "Puma jlbredas: high_priority $hp_used/$hp_max CPUs   standard $sd_used/$sd_max CPUs"

HEADROOM=10  # leave at least 10 CPU slack before declaring a partition full

if [ $((hp_max - hp_used)) -gt $HEADROOM ]; then
    >&2 echo "→ Puma high_priority (fastest queue start)"
    cat <<EOF
PICK_CLUSTER=puma
PICK_PARTITION=high_priority
PICK_ACCOUNT=jlbredas
PICK_QOS=user_qos_jlbredas
EOF
    exit 0
fi

if [ $((sd_max - sd_used)) -gt $HEADROOM ]; then
    >&2 echo "→ Puma standard (high_priority near limit)"
    cat <<EOF
PICK_CLUSTER=puma
PICK_PARTITION=standard
PICK_ACCOUNT=jlbredas
PICK_QOS=
EOF
    exit 0
fi

# Try Ocelote
. /usr/local/bin/slurm-selector.sh ocelote >/dev/null 2>&1
read oce_used oce_max <<<"$(parse_cpu 'Standard')"
oce_used=${oce_used:-0}; oce_max=${oce_max:-3290}
>&2 echo "Ocelote jlbredas standard: $oce_used/$oce_max CPUs"

if [ $((oce_max - oce_used)) -gt $HEADROOM ]; then
    >&2 echo "→ Ocelote standard (Puma at limit)"
    cat <<EOF
PICK_CLUSTER=ocelote
PICK_PARTITION=standard
PICK_ACCOUNT=jlbredas
PICK_QOS=
EOF
    exit 0
fi

>&2 echo "→ Puma windfall (everything else at limit)"
cat <<EOF
PICK_CLUSTER=puma
PICK_PARTITION=windfall
PICK_ACCOUNT=
PICK_QOS=
EOF
