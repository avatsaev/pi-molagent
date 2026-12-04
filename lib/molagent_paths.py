"""
molagent_paths.py — where a skill of the package is.

One rule finds a skill by its name:
  1. $MOLAGENT_SKILLS/<name>, when MOLAGENT_SKILLS is set, its .package file names the package that
     holds this lib/, and that folder holds SKILL.md (the view the extension builds at session start:
     one link per skill to the version in use);
  2. else the one packs/<field>/<pack>/<name> of the package that holds this lib/;
  3. else stop with a message naming the skill and both places looked.

A script finds this lib/ by walking up from its own real location to the first folder that holds
lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT; then:

    from molagent_paths import skill_dir
    sys.path.insert(0, str(skill_dir("structure-convert") / "scripts"))
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from molagent_config import pkg_root, skill_script  # re-export

PKG = Path(__file__).resolve().parent.parent


def lib_root() -> Path:
    """Absolute path to the lib/ directory (where this file lives)."""
    return PKG / "lib"


def own_view():
    """(view, where): $MOLAGENT_SKILLS when its .package names this package, else (None, why not)."""
    view = os.environ.get("MOLAGENT_SKILLS")
    if not view:
        return None, "$MOLAGENT_SKILLS (not set)"
    try:
        with open(os.path.join(view, ".package"), encoding="utf-8") as fh:
            owner = fh.read().strip()
    except OSError:
        return None, "%s (no .package file)" % view
    if os.path.realpath(owner) != os.path.realpath(str(PKG)):
        return None, "%s (the view of %s)" % (view, owner)
    return view, view


def skill_dir(skill_name: str) -> Path:
    """The folder of the skill skill_name: this package's view's link, else its folder in this package."""
    view, where = own_view()
    if view and (Path(view) / skill_name / "SKILL.md").is_file():
        return Path(view) / skill_name
    found = sorted(p.parent for p in PKG.glob("packs/*/*/%s/SKILL.md" % skill_name))
    if len(found) == 1:
        return found[0]
    looked = "%s/%s" % (view, skill_name) if view else where
    raise SystemExit("ERROR: skill %r not found: looked in %s and in %s/packs/*/*/%s%s" % (
        skill_name, looked, PKG, skill_name, " (%d folders of that name)" % len(found) if found else ""))


def skill_scripts(skill_name: str) -> Path:
    """Absolute path to a skill's scripts/ directory."""
    return skill_dir(skill_name) / "scripts"


def add_skill_to_path(skill_name: str) -> None:
    """
    Insert a sibling skill's scripts/ directory at the front of sys.path.
    Use this to import Python modules from a sibling skill.

    Example
    -------
        from molagent_paths import add_skill_to_path
        add_skill_to_path("wrap-unwrap")
        from pbc_core import unwrap_atoms   # noqa: E402
    """
    p = str(skill_scripts(skill_name))
    if p not in sys.path:
        sys.path.insert(0, p)
