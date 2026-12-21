#!/bin/bash
# build_com.slurm — write the "Opt pop=Hirshfeld" .com via gaussian-input-builder.
#
# A batch job: dft_charges.py com submits it with the scheduler values of
# molagent.json and waits for it.
#
# Follows gaussian-input-builder SKILL.md: step-4 preview, step-5 status gate,
# step-8 write. Only $TITLE.com is copied into $OUT_DIR -- every preview, JSON
# and log stays in a /tmp dir that is removed on exit, so the calc folder holds
# nothing but the .com and the slurm file.
#
# Required env: STRUCT_IN  OUT_DIR  TITLE
# Optional env: METHOD (M062X)  BASIS (6-31G(d))  NPROC (64)  MEMGB (160)
#               ROUTE  -- when set, the route is written verbatim via --job custom
#                        instead of --job opt. Use for restarts needing e.g.
#                        "Opt=Loose". Note: custom mode performs no route,
#                        basis or functional validation.
#SBATCH --job-name=build-com
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --mem=8gb
#SBATCH --time=00:20:00
#SBATCH --output=/dev/null

set -o pipefail

# molagent lib/: the first folder above this script that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up=$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
while [ -n "$_up" ] && [ "$_up" != / ] && [ ! -f "$_up/lib/molagent_paths.py" ]; do _up=$(dirname -- "$_up"); done
[ -f "$_up/lib/molagent_paths.py" ] || _up=${MOLAGENT_PKG_ROOT:-}
. "$_up/lib/molagent_paths.sh" || true
SKILL_DIR=$(molagent_skill_dir gaussian-input-builder) || exit 2
PY="$("$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python)"

for v in STRUCT_IN OUT_DIR TITLE; do
    if [ -z "${!v}" ]; then echo "ERROR: $v not set" >&2; exit 2; fi
done
[ ! -f "$STRUCT_IN" ] && { echo "ERROR: $STRUCT_IN not found" >&2; exit 2; }

METHOD=${METHOD:-M062X}
BASIS=${BASIS:-6-31G(d)}
NPROC=${NPROC:-64}
MEMGB=${MEMGB:-160}

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
REPORT="$OUT_DIR/build_com.report"
mkdir -p "$OUT_DIR"

ARGS=(
  --input "$STRUCT_IN"
)
if [ -n "${ROUTE:-}" ]; then
    ARGS+=( --job custom --route "$ROUTE" )
else
    ARGS+=( --job opt --method "$METHOD" --basis "$BASIS" --extra-route "pop=Hirshfeld" )
fi
ARGS+=(
  --charge 0
  --multiplicity 1
  --nprocshared "$NPROC"
  --mem-gb "$MEMGB"
  --title "$TITLE"
  --out-dir "$TMP"
)

{
  echo "# struct : $STRUCT_IN"
  if [ -n "${ROUTE:-}" ]; then
    echo "# route  : $ROUTE   (verbatim, --job custom, NOT validated)"
  else
    echo "# level  : $METHOD/$BASIS Opt pop=Hirshfeld gas, charge 0 mult 1"
  fi
  echo "# resources: nproc=$NPROC mem=${MEMGB}GB"

  "$PY" "$SKILL_DIR/scripts/prepare_input.py" "${ARGS[@]}" > "$TMP/preview.txt" 2>&1
  echo "preview_exit=$?"
  STATUS=$(grep -E "^[[:space:]]*Status[[:space:]]*:" "$TMP/preview.txt" \
           | head -1 | sed -E 's/.*Status[[:space:]]*:[[:space:]]*//' | tr -d '[:space:]')
  echo "Status=$STATUS"
  grep -A8 "^Messages:" "$TMP/preview.txt" || true

  case "$STATUS" in
    PASS|WARNING) echo "gate=OK" ;;
    REVIEW_REQUIRED)
        echo "gate=STOP REVIEW_REQUIRED -- nothing written" ; exit 3 ;;
    *)  echo "gate=STOP no Status parsed -- nothing written" ; exit 4 ;;
  esac

  "$PY" "$SKILL_DIR/scripts/prepare_input.py" "${ARGS[@]}" --write > "$TMP/write.txt" 2>&1
  echo "write_exit=$?"
  OUT=$(grep -E "Gaussian input written to:" "$TMP/write.txt" \
        | sed -E 's/.*written to:[[:space:]]*//' | tr -d '[:space:]')
  if [ -z "$OUT" ] || [ ! -f "$OUT" ]; then
      echo "ERROR: no output path parsed"; cat "$TMP/write.txt"; exit 5
  fi

  cp "$OUT" "$OUT_DIR/$TITLE.com"
  echo "wrote=$OUT_DIR/$TITLE.com"
  echo "route=$(sed -n '4p' "$OUT_DIR/$TITLE.com")"
  printf 'trailing_bytes='; tail -c 2 "$OUT_DIR/$TITLE.com" | od -An -c
} > "$REPORT" 2>&1

rc=$?
echo "report=$REPORT"
exit $rc
