"""
molagent_config.py — stdlib-only config reader for molagent skills.

All Python scripts that need binary paths, SLURM defaults, or skill-specific
settings import from this module.  No third-party dependencies.

Usage
-----
    import os, sys
    from pathlib import Path
    sys.path.insert(0, str(Path(os.environ["MOLAGENT_PKG_ROOT"]) / "lib"))
    from molagent_config import config, binary, slurm_defaults, pkg_root, skill_script

The extension writes the effective config to $MOLAGENT_EFFECTIVE_CONFIG at
session_start.  Scripts should always read that path rather than re-discovering
molagent.json themselves.
"""

from __future__ import annotations

import json
import math
import os
import shutil
from functools import lru_cache
from pathlib import Path
from typing import Any


# ─── Internal loader ──────────────────────────────────────────────────────────

@lru_cache(maxsize=1)
def _load() -> dict[str, Any]:
    """Read and cache the effective config.  Raises RuntimeError on failure."""
    cfg_path = os.environ.get("MOLAGENT_EFFECTIVE_CONFIG")
    if not cfg_path:
        raise RuntimeError(
            "MOLAGENT_EFFECTIVE_CONFIG is not set. "
            "Is the molagent pi extension loaded?  "
            "Run `pi -e <pkg>/extension/index.ts` or install the package."
        )
    cfg_file = Path(cfg_path)
    if not cfg_file.exists():
        raise RuntimeError(
            f"MOLAGENT_EFFECTIVE_CONFIG points to a non-existent file: {cfg_path}"
        )
    with cfg_file.open("r", encoding="utf-8") as fh:
        return json.load(fh)


# ─── Public API ───────────────────────────────────────────────────────────────

def config() -> dict[str, Any]:
    """Return the full effective config dict (cached for the process lifetime)."""
    return _load()


def pkg_root() -> Path:
    """Absolute path to the molagent package root (packs/ is a subdir)."""
    root = os.environ.get("MOLAGENT_PKG_ROOT") or _load().get("_pkgRoot")
    if not root:
        raise RuntimeError("MOLAGENT_PKG_ROOT is not set and _pkgRoot missing from config.")
    return Path(root)


def binary(name: str, fallback: str | None = None) -> str:
    """
    Resolve a binary path.

    Discovery order:
      1. config().binaries.<name>
      2. PATH lookup via shutil.which
      3. fallback argument
      4. Raises RuntimeError

    Parameters
    ----------
    name:     Key under config.binaries (e.g. "vmd", "lammps", "gaussian").
    fallback: Optional hard path to try last.
    """
    cfg = _load()
    # 1. Explicit config
    bin_cfg: dict[str, Any] = cfg.get("binaries") or {}
    explicit = bin_cfg.get(name)
    if explicit and Path(explicit).exists():
        return explicit

    # 2. PATH
    from_path = shutil.which(name)
    if from_path:
        return from_path

    # 3. Caller-supplied fallback
    if fallback:
        fb = Path(fallback)
        if fb.exists():
            return str(fb)

    # 4. Config-supplied binary fallback (e.g. lammps_fallback for lammps)
    fallback_key = f"{name}_fallback"
    cfg_fallback = bin_cfg.get(fallback_key)
    if cfg_fallback and Path(cfg_fallback).exists():
        return cfg_fallback

    raise RuntimeError(
        f"Binary '{name}' not found. "
        f"Set binaries.{name} in molagent.json or ensure '{name}' is on PATH. "
        f"Run /molagent:doctor to see what is missing."
    )


def slurm_defaults() -> dict[str, Any]:
    """
    Return the SLURM settings: account, partition, qos, walltime, etc.

    No site's value is filled in: an unset account, partition or qos is "" (its job line is left
    out, so the scheduler's own default applies, or the skill stops and names the key), an unset
    max_walltime_h is None (no cap), an unset fallback_partitions is []. An unset request_walltime_h
    is None: the job script names no time, and the scheduler's default time applies.
    """
    cfg = _load()
    runner = cfg.get("runner") or {}
    slurm  = runner.get("slurm") or {}
    return {
        "account":            slurm.get("account", ""),
        "default_partition":  slurm.get("default_partition", ""),
        "qos":                slurm.get("qos", ""),
        "max_walltime_h":     slurm.get("max_walltime_h"),
        "request_walltime_h": slurm.get("request_walltime_h"),
        "submitter":          slurm.get("submitter", "sbatch"),
        "fallback_partitions": slurm.get("fallback_partitions", []),
    }


def slurm_time(hours: Any, pad: bool = False) -> str:
    """
    The #SBATCH --time text (H:MM:SS) of a number of hours, such as runner.slurm.request_walltime_h.

    A fraction of an hour is rounded to the minute (a half minute up), and a time above zero is at
    least one minute: 0.5 gives 0:30:00, 0.1667 gives 0:10:00, 0.001 gives 0:01:00. A whole number of
    hours gives H:00:00 (24 gives 24:00:00); a time of zero or less gives int()'s hours. pad=True
    writes the hours with two digits at least (00:30:00, 01:00:00, 220:00:00).
    """
    h = float(hours)
    if h > 0 and not h.is_integer():
        hh, mm = divmod(max(1, math.floor(round(h * 60, 6) + 0.5)), 60)
    else:
        hh, mm = (int(hours) if isinstance(hours, int) else int(h)), 0
    return f"{hh:02d}:{mm:02d}:00" if pad else f"{hh}:{mm:02d}:00"


def runner_mode() -> str:
    """Return 'slurm', 'local', or 'dry-run'."""
    cfg = _load()
    return (cfg.get("runner") or {}).get("mode", "slurm")


def lammps_defaults() -> dict[str, Any]:
    """Return LAMMPS force-field defaults (pair_style, bond_style, etc.)."""
    cfg = _load()
    ld  = cfg.get("lammps_defaults") or {}
    return {
        "pair_style":     ld.get("pair_style",     "lj/cut/coul/long 12.0"),
        "pair_modify":    ld.get("pair_modify",     "mix geometric tail yes"),
        "kspace_style":   ld.get("kspace_style",    "pppm 1.0e-4"),
        "bond_style":     ld.get("bond_style",      "harmonic"),
        "angle_style":    ld.get("angle_style",     "harmonic"),
        "improper_style": ld.get("improper_style",  "cvff"),
        "dihedral_style": ld.get("dihedral_style",  "nharmonic"),
        "special_bonds":  ld.get("special_bonds",   "lj/coul 0.0 0.0 0.5"),
    }


def skill_cfg(skill_name: str) -> dict[str, Any]:
    """Return the skills.<skill_name> sub-dict (empty dict if not configured)."""
    cfg   = _load()
    skills = cfg.get("skills") or {}
    # skill_name uses hyphens (directory name); config keys use underscores
    key   = skill_name.replace("-", "_")
    return skills.get(key) or {}


def skill_script(skill: str, script: str) -> Path:
    """
    Resolve a sibling-skill script path.

    Example
    -------
        describe = skill_script("structure-analyze", "describe_molecule.py")
    """
    from molagent_paths import skill_dir
    return skill_dir(skill) / "scripts" / script


def ligpargen_cfg() -> dict[str, Any]:
    """Return the ligpargen config section."""
    return (_load().get("ligpargen") or {})


def cluster_cfg() -> dict[str, Any]:
    """Return the cluster config section."""
    return (_load().get("cluster") or {})


def scratch_dir() -> str:
    """Return GAUSS_SCRDIR / scratch location (may contain $SLURM_JOB_ID)."""
    return cluster_cfg().get("scratch_dir", "/tmp/$SLURM_JOB_ID")


def not_ready(skill: str) -> str | None:
    """The stop message for a skill the session found not ready (_resolvedEnv of the effective config): each missing
    program with its config key. None when the skill is ready, or when the config holds no verdict."""
    env = config().get("_resolvedEnv") or {}
    s = next((x for x in env.get("skills") or [] if x.get("skill") == skill), None)
    if not s or s.get("status") == "ready":
        return None
    tools = {t.get("id"): t for t in env.get("tools") or []}
    lines = [f"ERROR: {skill} is not ready; nothing was submitted."]
    for i in s.get("missing") or []:
        t = tools.get(i) or {}
        keys = [k[0] for k in t.get("need") or []] or [(t.get("fix") or {}).get("config") or "none"]
        lines.append(f"       {t.get('name', i)} is {t.get('state', 'missing')}"
                     + (f" ({t['note']})" if t.get("note") else "") + f"; config key: {', '.join(keys)}")
    lines += ["       Ask the user for the path or module of each; save it with molagent_config_write after their yes;",
              "       then run this again."]
    return "\n".join(lines)


if __name__ == "__main__":
    # python3 molagent_config.py need-ready <skill>: exit 1 with the stop message on stderr when the skill is not ready
    import sys
    if len(sys.argv) != 3 or sys.argv[1] != "need-ready":
        sys.exit("usage: molagent_config.py need-ready <skill>")
    msg = not_ready(sys.argv[2])
    if msg:
        sys.exit(msg)
