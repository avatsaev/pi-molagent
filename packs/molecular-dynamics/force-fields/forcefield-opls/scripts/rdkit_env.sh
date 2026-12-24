# rdkit_env.sh -- sourced, not run: puts RDKit on python3 from ligpargen.conda_profile and
# ligpargen.conda_env of $MOLAGENT_EFFECTIVE_CONFIG when it is not there already.
# Defines rdkit_env; it returns 0 when python3 imports rdkit afterwards, else 1 with the reason
# on stderr.
rdkit_env() {
    python3 -c "import rdkit" 2>/dev/null && return 0
    local cfg=${MOLAGENT_EFFECTIVE_CONFIG:-} vals
    [ -f "$cfg" ] || { echo "MOLAGENT_EFFECTIVE_CONFIG is not a readable file: '$cfg'" >&2; return 1; }
    vals=$(python3 - "$cfg" <<'PY'
import json, sys
lg = json.load(open(sys.argv[1])).get("ligpargen") or {}
print(lg.get("conda_profile") or "")
print(lg.get("conda_env") or "ligpargen")
PY
) || { echo "the config is not valid JSON: $cfg" >&2; return 1; }
    local profile env
    profile=$(printf '%s\n' "$vals" | sed -n 1p); env=$(printf '%s\n' "$vals" | sed -n 2p)
    [ -n "$profile" ] || { echo "ligpargen.conda_profile is not set in $cfg" >&2; return 1; }
    [ -f "$profile" ] || { echo "ligpargen.conda_profile is not a file: $profile" >&2; return 1; }
    # shellcheck disable=SC1090
    source "$profile" && conda activate "$env" \
        || { echo "conda activate '$env' failed (ligpargen.conda_env)" >&2; return 1; }
    python3 -c "import rdkit" 2>/dev/null \
        || { echo "RDKit is not importable in conda env '$env'" >&2; return 1; }
}
