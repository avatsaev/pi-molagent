#!/usr/bin/env bash
# resolve_ligpargen.sh — emit KEY=VALUE lines for LigParGen config.
#
# Usage in a shell script:
#   eval "$("$MOLAGENT_PKG_ROOT/lib/resolve_ligpargen.sh")"
#   # Now $BOSS_SIF, $BOSS_DIR, $LIGPARGEN_SRC, $CONDA_PY, $CONDA_PATH
#   # are set and ready for the apptainer invocation.
#
# Requires: $MOLAGENT_EFFECTIVE_CONFIG

set -euo pipefail

if [[ -z "${MOLAGENT_EFFECTIVE_CONFIG:-}" || ! -f "$MOLAGENT_EFFECTIVE_CONFIG" ]]; then
    echo "echo 'ERROR: MOLAGENT_EFFECTIVE_CONFIG not set or missing' >&2; exit 1"
    exit 0
fi

python3 - "$MOLAGENT_EFFECTIVE_CONFIG" <<'PYEOF'
import json, sys, os

cfg_file = sys.argv[1]
cfg = json.load(open(cfg_file))
lg = cfg.get("ligpargen") or {}

def q(s):
    """Shell-safe quoting."""
    if s is None:
        return "''"
    return "'" + str(s).replace("'", "'\\''") + "'"

boss_sif      = lg.get("container")
boss_dir      = lg.get("boss_dir")
ligpargen_src = lg.get("src_dir")
conda_py      = lg.get("conda_python")
conda_profile = lg.get("conda_profile")
conda_env     = lg.get("conda_env", "ligpargen")

missing = []
if not boss_sif:      missing.append("ligpargen.container")
if not boss_dir:      missing.append("ligpargen.boss_dir")
if not ligpargen_src: missing.append("ligpargen.src_dir")
if not conda_py:      missing.append("ligpargen.conda_python")

if missing:
    print(f"echo 'ERROR: Missing LigParGen config keys: {', '.join(missing)}'  >&2")
    print("echo 'Set them in molagent.json and run /molagent:doctor to verify.' >&2")
    print("exit 1")
    sys.exit(0)

# Build the conda PATH prefix
if conda_py:
    conda_bin_dir = str(__import__("pathlib").Path(conda_py).parent)
else:
    conda_bin_dir = ""

print(f"BOSS_SIF={q(boss_sif)}")
print(f"BOSS_DIR={q(boss_dir)}")
print(f"LIGPARGEN_SRC={q(ligpargen_src)}")
print(f"CONDA_PY={q(conda_py)}")
print(f"CONDA_PROFILE={q(conda_profile)}")
print(f"CONDA_ENV={q(conda_env)}")
print(f"CONDA_BIN_DIR={q(conda_bin_dir)}")
PYEOF
