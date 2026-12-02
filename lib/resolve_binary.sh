#!/usr/bin/env bash
# resolve_binary.sh — look up a binary path from molagent.json or PATH.
#
# Usage:
#   VMD=$("$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" vmd)
#   LAMMPS=$("$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" lammps)
#
# Exit codes:
#   0 — binary found; path printed to stdout
#   1 — binary not found; error message printed to stderr
#
# Requires: $MOLAGENT_EFFECTIVE_CONFIG to point to the effective config JSON.
# A config value without '/' ("python3", "g16") is a command name, looked up on PATH.
# Falls back to PATH lookup of <binary-name> if the config key is absent or its value is not found.

set -euo pipefail

BINARY="${1:?Usage: resolve_binary.sh <binary-name>}"

# ── 1. Read from MOLAGENT_EFFECTIVE_CONFIG (python3 stdlib json parsing) ──────
if [[ -n "${MOLAGENT_EFFECTIVE_CONFIG:-}" && -f "$MOLAGENT_EFFECTIVE_CONFIG" ]]; then
    CFG_PATH=$(python3 - "$BINARY" "$MOLAGENT_EFFECTIVE_CONFIG" <<'PYEOF'
import json, sys
name, cfg_file = sys.argv[1], sys.argv[2]
cfg = json.load(open(cfg_file))
path = (cfg.get("binaries") or {}).get(name) or \
       (cfg.get("binaries") or {}).get(f"{name}_fallback")
if path:
    print(path, end="")
PYEOF
)
    if [[ -n "$CFG_PATH" && -x "$CFG_PATH" ]]; then
        echo "$CFG_PATH"
        exit 0
    fi
    if [[ -n "$CFG_PATH" && "$CFG_PATH" != */* ]] && FOUND=$(type -P "$CFG_PATH") && [[ -x "$FOUND" ]]; then
        echo "$FOUND"
        exit 0
    fi
fi

# ── 2. PATH lookup ────────────────────────────────────────────────────────────
if command -v "$BINARY" &>/dev/null; then
    command -v "$BINARY"
    exit 0
fi

# ── 3. Not found ──────────────────────────────────────────────────────────────
echo "ERROR: Binary '$BINARY' not found." \
     "Set binaries.$BINARY in molagent.json or ensure '$BINARY' is on PATH." \
     "Run /molagent:doctor to see what is missing." >&2
exit 1
