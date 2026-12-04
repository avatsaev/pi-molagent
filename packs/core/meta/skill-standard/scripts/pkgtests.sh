#!/bin/bash
# pkgtests.sh PACKAGE_DIR OUT_FILE [SKILL]
#   The package tests of PACKAGE_DIR, written to OUT_FILE: the acceptance suite and the permanent
#   checks of every skill, or with SKILL the permanent checks of that skill only. Runs as a batch job
#   (one word per argument) or in the shell. Prints the FAIL and totals lines; the last line, also in
#   OUT_FILE, is STATE=DONE when every suite printed its totals, else STATE=INCOMPLETE.
#   Exit 0 done, 2 usage error or no node on PATH, 3 incomplete.
if [ $# -lt 2 ] || [ $# -gt 3 ] || [ ! -d "$1" ]; then
  echo "ERROR: usage: pkgtests.sh PACKAGE_DIR OUT_FILE [SKILL]; PACKAGE_DIR must be a folder" >&2
  exit 2
fi
PKG_DIR=$(cd "$1" && pwd)
OUT=$2
SKILL=${3:-}
if ! command -v node >/dev/null 2>&1; then
  echo "ERROR: node is not on PATH" >&2
  exit 2
fi
mkdir -p "$(dirname "$OUT")" || exit 2
cd "$PKG_DIR" || exit 2
{
  echo "== $PKG_DIR on $(hostname)"
  if [ -z "$SKILL" ]; then
    echo "== acceptance"
    MOLAGENT_PKG_ROOT=$PKG_DIR node --experimental-strip-types test/acceptance.mjs 2>&1
  fi
  echo "== skills"
  MOLAGENT_PKG_ROOT=$PKG_DIR node test/skills/run.mjs $SKILL 2>&1
} > "$OUT"
complete=1
if [ -z "$SKILL" ]; then
  awk '/^== acceptance$/{a=1; next} /^== skills$/{a=0} a && /^  [0-9]+ passed, [0-9]+ failed$/{t=1} END{exit !t}' "$OUT" ||
    complete=0
fi
awk '/^== skills$/{s=1; next} s && /^[0-9]+ of [0-9]+ skills passed$/{t=1} END{exit !t}' "$OUT" || complete=0
grep -E "FAIL|passed" "$OUT"
if [ "$complete" = 1 ]; then
  echo "STATE=DONE" | tee -a "$OUT"
  exit 0
fi
echo "STATE=INCOMPLETE" | tee -a "$OUT"
exit 3
