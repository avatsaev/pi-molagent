#!/usr/bin/env bash
#
# demo-mode — keep one file in the workspace showing the latest result.
#
# The point is a molviewer left open on a single file. Each finished step
# refreshes it, so a monomer visibly becomes a polymer, then ten of them, then a
# relaxed box, without anyone reopening anything.
#
# It only ever copies. No skill reads demo.data, nothing is computed from it,
# and turning demo mode off leaves every real output exactly where it was.

set -euo pipefail

MARKER=.demo_mode
DEMO=demo.data

usage() {
    cat <<'EOF'
demo.sh — mirror the latest result into one file for a live molviewer.

  demo.sh on  <workspace> [seed]   turn on; seed is the structure to show first
  demo.sh update <result>          refresh the mirror; silent no-op when off
  demo.sh off  [workspace]         turn off; demo.data is left alone
  demo.sh status [workspace]

`update` is safe to call after every step: with demo mode off it does nothing
and exits 0, so it never needs guarding.
EOF
    exit 2
}

# The workspace is the nearest ancestor carrying the marker. Searching upward
# from the result means a file written deep inside a run directory still finds
# it, which is where results actually land.
find_workspace() {
    local d
    d=$(cd "${1:-$PWD}" 2>/dev/null && pwd) || return 1
    while [ "$d" != "/" ]; do
        [ -f "$d/$MARKER" ] && { printf '%s\n' "$d"; return 0; }
        d=$(dirname "$d")
    done
    [ -f "/$MARKER" ] && { printf '%s\n' "/"; return 0; }
    return 1
}

# Written to a temporary name in the same directory and renamed, because a
# viewer polling the file must never catch it half-written.
mirror() {
    local src=$1 ws=$2 dest="$2/$DEMO" tmp="$2/.$DEMO.tmp" ext=${1##*.}
    case "${ext,,}" in
        data|lmp)
            cp -- "$src" "$tmp" ;;
        mol2)
            # A mol2 carries no force field, and demo.data is a LAMMPS file. The
            # generic field is wrong on purpose and fine here: only coordinates
            # and bonds are being looked at.
            python3 "$MOLAGENT_PKG_ROOT/skills/lammps-run/scripts/generic_ff.py" \
                    "$src" "$tmp" >/dev/null ;;
        *)
            echo "DEMO=skipped  ($ext is not a structure this mirrors)"
            return 0 ;;
    esac
    mv -f -- "$tmp" "$dest"
    echo "DEMO=$dest  <- $src"
}

[ $# -ge 1 ] || usage
cmd=$1; shift

case "$cmd" in
  on)
    [ $# -ge 1 ] || usage
    ws=$(cd "$1" 2>/dev/null && pwd) || { echo "ERROR: no such directory: $1" >&2; exit 2; }
    : > "$ws/$MARKER"
    echo "DEMO_MODE=ON  workspace=$ws"
    if [ $# -ge 2 ]; then
        [ -f "$2" ] || { echo "ERROR: no such file: $2" >&2; exit 2; }
        mirror "$(cd "$(dirname "$2")" && pwd)/$(basename "$2")" "$ws"
    else
        # A viewer needs a file to open. Turning demo mode on and leaving nothing
        # there means opening the viewer is the next thing that fails, so when
        # the workspace holds exactly one structure that is plainly the one being
        # looked at, show it. More than one is a choice, and it is not ours.
        seeds=()
        while IFS= read -r c; do seeds+=("$c"); done < <(
            find "$ws" -maxdepth 1 -type f \
                 \( -iname '*.mol2' -o -iname '*.data' -o -iname '*.lmp' \) \
                 ! -name "$DEMO" 2>/dev/null | sort)
        if [ "${#seeds[@]}" -eq 1 ]; then
            mirror "${seeds[0]}" "$ws"
        elif [ "${#seeds[@]}" -eq 0 ]; then
            echo "DEMO=empty  (no structure here yet; the next finished step fills it)"
        else
            echo "DEMO=empty  (${#seeds[@]} structures here — name one:"
            echo "             /molagent:demo <file>)"
        fi
    fi
    ;;

  update)
    [ $# -ge 1 ] || usage
    [ -f "$1" ] || { echo "ERROR: no such file: $1" >&2; exit 2; }
    src=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
    ws=$(find_workspace "$(dirname "$src")") || ws=$(find_workspace "$PWD") || exit 0
    mirror "$src" "$ws"
    ;;

  off)
    ws=$(find_workspace "${1:-$PWD}") || { echo "DEMO_MODE=OFF  (was not on)"; exit 0; }
    rm -f -- "$ws/$MARKER"
    echo "DEMO_MODE=OFF  workspace=$ws"
    echo "KEPT=$ws/$DEMO  (left as it was; delete it yourself if you do not want it)"
    ;;

  status)
    if ws=$(find_workspace "${1:-$PWD}"); then
        echo "DEMO_MODE=ON  workspace=$ws"
        [ -f "$ws/$DEMO" ] && echo "DEMO=$ws/$DEMO" || echo "DEMO=empty"
    else
        echo "DEMO_MODE=OFF"
    fi
    ;;

  *) usage ;;
esac
