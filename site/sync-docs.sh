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
#   1. `cp` each canonical doc into site/docs/
#   2. Post-process QUANTUM.md to rewrite cross-references that don't
#      resolve inside the documentation SPA (steering/ paths → GitHub blob
#      URLs; sibling .md links → SPA anchors).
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
  STEERING.md
  MIGRATION.md
  QUANTUM.md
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

# ── QUANTUM.md post-process ──────────────────────────────────────────────
#
# Upstream paths that don't resolve inside the SPA:
#   ../steering/knowledge/gaussian.md  → external GitHub link
#   ../steering/knowledge/hpc.md       → external GitHub link
#   (CONFIG.md)                        → SPA anchor (#config)
#
# All three are present in the canonical QUANTUM.md as relative-link targets.
GH_BLOB="https://github.com/avatsaev/pi-molagent/blob/main"

if [[ -f "${DST}/QUANTUM.md" ]]; then
  # Rewrite steering-tree references to absolute GitHub URLs.
  sed -i \
    -e "s|](\.\./steering/knowledge/gaussian\.md)|](${GH_BLOB}/steering/knowledge/gaussian.md)|g" \
    -e "s|](\.\./steering/knowledge/hpc\.md)|](${GH_BLOB}/steering/knowledge/hpc.md)|g" \
    -e "s|](CONFIG\.md)|](#config)|g" \
    "${DST}/QUANTUM.md"
  echo "  ~ QUANTUM.md links rewritten (steering→GitHub, CONFIG.md→#config)"
fi

echo
echo "done. ${#DOCS[@]} doc(s) in ${DST}"
