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
# For "python": the config value (binaries.python) when it resolves, else $PI_STUDIO_PYTHON (the Python the
# Pi-Studio daemon manages) when that file is executable, else python3 on PATH.
# Falls back to PATH lookup of <binary-name> if the config key is absent or its value is not found.

set -euo pipefail

BINARY="${1:?Usage: resolve_binary.sh <binary-name>}"

# The interpreter that reads the config: python3 on PATH, else the daemon's managed Python.
PARSER=""
if command -v python3 &>/dev/null; then
    PARSER="python3"
elif [[ -n "${PI_STUDIO_PYTHON:-}" && -x "$PI_STUDIO_PYTHON" ]]; then
    PARSER="$PI_STUDIO_PYTHON"
fi

# ── 1. Read from MOLAGENT_EFFECTIVE_CONFIG (stdlib json parsing) ──────────────
if [[ -n "$PARSER" && -n "${MOLAGENT_EFFECTIVE_CONFIG:-}" && -f "$MOLAGENT_EFFECTIVE_CONFIG" ]]; then
    CFG_PATH=$("$PARSER" - "$BINARY" "$MOLAGENT_EFFECTIVE_CONFIG" <<'PYEOF'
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

# ── 2. The daemon's managed Python (python only) ──────────────────────────────
if [[ "$BINARY" == "python" && -n "${PI_STUDIO_PYTHON:-}" && -x "$PI_STUDIO_PYTHON" && -f "$PI_STUDIO_PYTHON" ]]; then
    echo "$PI_STUDIO_PYTHON"
    exit 0
fi

# ── 3. PATH lookup ────────────────────────────────────────────────────────────
if command -v "$BINARY" &>/dev/null; then
    command -v "$BINARY"
    exit 0
fi
if [[ "$BINARY" == "python" ]] && command -v python3 &>/dev/null; then
    command -v python3
    exit 0
fi

# ── 4. Not found ──────────────────────────────────────────────────────────────
echo "ERROR: Binary '$BINARY' not found." \
     "Set binaries.$BINARY in molagent.json or ensure '$BINARY' is on PATH." \
     "Run /molagent:doctor to see what is missing." >&2
exit 1
