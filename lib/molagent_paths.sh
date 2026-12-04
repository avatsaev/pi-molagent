# molagent_paths.sh — where a skill of the package is. Source it, then:
#
#   DIR=$(molagent_skill_dir structure-convert) || exit 2
#
# One rule (the same as molagent_paths.py skill_dir):
#   1. $MOLAGENT_SKILLS/<name>, when MOLAGENT_SKILLS is set, its .package file names the package
#      that holds this lib/, and that folder holds SKILL.md;
#   2. else the one packs/<field>/<pack>/<name> of the package that holds this lib/;
#   3. else a message naming the skill and both places looked, on stderr, and return 1.
#
# A script finds this lib/ by walking up from its own real location to the first folder that
# holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT.

MOLAGENT_LIB_PKG=$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)

molagent_skill_dir() {
    local name=${1:?usage: molagent_skill_dir <skill-name>} f found=() view=${MOLAGENT_SKILLS:-} owner= where
    if [ -z "$view" ]; then where='$MOLAGENT_SKILLS (not set)'
    elif ! owner=$(cat -- "$view/.package" 2>/dev/null) || [ -z "$owner" ]; then where="$view (no .package file)"; view=
    elif [ "$(cd -P -- "$owner" 2>/dev/null && pwd -P)" != "$MOLAGENT_LIB_PKG" ]; then where="$view (the view of $owner)"; view=
    else where="$view/$name"
    fi
    if [ -n "$view" ] && [ -f "$view/$name/SKILL.md" ]; then
        printf '%s\n' "$view/$name"
        return 0
    fi
    for f in "$MOLAGENT_LIB_PKG"/packs/*/*/"$name"/SKILL.md; do
        [ -f "$f" ] && found+=("${f%/SKILL.md}")
    done
    if [ "${#found[@]}" -eq 1 ]; then
        printf '%s\n' "${found[0]}"
        return 0
    fi
    echo "ERROR: skill '$name' not found: looked in $where and in $MOLAGENT_LIB_PKG/packs/*/*/$name${found[0]:+ (${#found[@]} folders of that name)}" >&2
    return 1
}
