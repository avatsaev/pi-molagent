#!/usr/bin/env bash
#
# Re-sync the upstream docs/*.md files into site/docs/.
#
# This is the cleanest way to keep the website in sync with the canonical
# documentation. Run it whenever upstream markdown changes.
#
# Usage:
#   ./site/sync-docs.sh          (from repo root)
#   ./sync-docs.sh               (from inside site/)
#
# What it does:
#   1. `cp` each canonical doc into site/docs/, and removes any other .md there
#   2. Rewrites, in each copy, the links that don't resolve inside the
#      documentation SPA: ../<path> (a file of the package) → GitHub blob URL;
#      a sibling doc (INSTALL.md, CONFIG.md, QUANTUM.md, PRINCIPLES.md) → its SPA anchor.
#
# Idempotent and safe to re-run.

set -euo pipefail

# Resolve repo root regardless of where the script is invoked from.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

SRC="${ROOT_DIR}/docs"
DST="${ROOT_DIR}/site/docs"

if [[ ! -d "${SRC}" ]]; then
  echo "ERROR: ${SRC} does not exist" >&2
  exit 1
fi
mkdir -p "${DST}"

# Canonical doc list — keep in sync with site/docs.html `data-source` tiles.
DOCS=(
  INSTALL.md
  CONFIG.md
  QUANTUM.md
  PRINCIPLES.md
)

echo "syncing docs:"
for f in "${DOCS[@]}"; do
  if [[ ! -f "${SRC}/${f}" ]]; then
    echo "  ! skip ${f} (missing in upstream)" >&2
    continue
  fi
  cp "${SRC}/${f}" "${DST}/${f}"
  echo "  + ${f}"
done

# A mirror holds only the canonical docs.
for old in "${DST}"/*.md; do
  [[ -e "${old}" ]] || continue
  name="$(basename "${old}")"
  keep=0
  for f in "${DOCS[@]}"; do [[ "${f}" == "${name}" ]] && keep=1; done
  if [[ "${keep}" == 0 ]]; then
    rm -f "${old}"
    echo "  - ${name} (not a canonical doc)"
  fi
done

# ── link post-process ────────────────────────────────────────────────────
#
# Links that don't resolve inside the SPA:
#   ](../<path>)            → ](${GH_BLOB}/<path>)   a file of the package
#   ](INSTALL.md[#...])     → ](#install)             a sibling doc
#   ](CONFIG.md[#...])      → ](#config)
#   ](QUANTUM.md[#...])     → ](#quantum)
#   ](PRINCIPLES.md[#...])  → ](#principles)
GH_BLOB="https://github.com/avatsaev/pi-molagent/blob/main"

for f in "${DOCS[@]}"; do
  [[ -f "${DST}/${f}" ]] || continue
  sed -i -E \
    -e "s#\]\(\.\./([^)]+)\)#](${GH_BLOB}/\1)#g" \
    -e "s#\]\(INSTALL\.md(\#[^)]*)?\)#](\#install)#g" \
    -e "s#\]\(CONFIG\.md(\#[^)]*)?\)#](\#config)#g" \
    -e "s#\]\(QUANTUM\.md(\#[^)]*)?\)#](\#quantum)#g" \
    -e "s#\]\(PRINCIPLES\.md(\#[^)]*)?\)#](\#principles)#g" \
    "${DST}/${f}"
done
echo "  ~ links rewritten (../ → GitHub, sibling docs → SPA anchors)"

echo
echo "done. ${#DOCS[@]} doc(s) in ${DST}"
