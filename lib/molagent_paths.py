"""
molagent_paths.py — path resolution helpers for molagent skills.

Thin wrappers around molagent_config.pkg_root() for the most common
patterns.  Import this module in scripts that need to reference sibling
skills or the shared lib directory.
"""

from __future__ import annotations

from pathlib import Path
from molagent_config import pkg_root, skill_script  # re-export


def skills_root() -> Path:
    """Absolute path to the skills/ directory."""
    return pkg_root() / "skills"


def lib_root() -> Path:
    """Absolute path to the lib/ directory (where this file lives)."""
    return pkg_root() / "lib"


def skill_dir(skill_name: str) -> Path:
    """Absolute path to a skill's root directory."""
    return skills_root() / skill_name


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
        from io_lammps import read_lammps_data   # noqa: E402
    """
    import sys
    p = str(skill_scripts(skill_name))
    if p not in sys.path:
        sys.path.insert(0, p)
