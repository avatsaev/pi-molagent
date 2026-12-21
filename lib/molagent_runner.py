"""
molagent_runner.py — SLURM / local / dry-run dispatch for molagent skills.

Provides:
  render_slurm()   — fill {{ placeholders }} in a .slurm.tmpl file
  submit_slurm()   — render + sbatch and return job ID
  preflight()      — run and print the cluster.preflight commands
  run_local()      — run a command locally (no SLURM)
  dispatch()       — unified interface that reads runner.mode from config
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

from molagent_config import config, slurm_defaults, runner_mode, slurm_time


# ─── Template rendering ───────────────────────────────────────────────────────

def render_slurm(
    template_path: str | Path,
    output_path: str | Path,
    overrides: dict[str, Any] | None = None,
) -> Path:
    """
    Render a Jinja-lite .slurm.tmpl file by filling in {{ key }} placeholders.

    The default values come from site.json (runner.slurm, cluster) and molagent.json (binaries).
    Caller-supplied overrides take precedence.

    Supported placeholders
    ----------------------
    {{ account }}            runner.slurm.account
    {{ partition }}          runner.slurm.default_partition
    {{ qos }}                runner.slurm.qos
    {{ walltime }}           request_walltime_h as HH:MM:SS, to the minute (slurm_time); unset: empty
    {{ ntasks }}             runner.local.ntasks (fallback 4)
    {{ mem }}                mem per node (no default; pass in overrides)
    {{ lammps_module }}      binaries.lammps_module
    {{ gaussian_module }}    binaries.gaussian_module (if set)
    {{ scratch_dir }}        cluster.scratch_dir
    {{ python }}             binaries.python

    A template line that holds a placeholder whose value is empty (an unset account, partition,
    qos, walltime, mem or module) is left out of the job script, so the scheduler's own default applies
    and no "#SBATCH --partition=" or bare "module load" line is written.
    """
    cfg  = config()
    slurm = slurm_defaults()
    lammps_mod = (cfg.get("binaries") or {}).get("lammps_module", "")
    python_bin = (cfg.get("binaries") or {}).get("python", "python3")
    scratch    = (cfg.get("cluster") or {}).get("scratch_dir", "/tmp/$SLURM_JOB_ID")
    walltime_h = slurm.get("request_walltime_h")
    walltime   = slurm_time(walltime_h, pad=True) if walltime_h is not None else ""

    context: dict[str, str] = {
        "account":         slurm.get("account", ""),
        "partition":       slurm.get("default_partition") or "",
        "qos":             slurm.get("qos", ""),
        "walltime":        walltime,
        "ntasks":          str((cfg.get("runner") or {}).get("local", {}).get("ntasks", 4)),
        "mem":             "",
        "lammps_module":   lammps_mod,
        "gaussian_module": (cfg.get("binaries") or {}).get("gaussian_module", ""),
        "scratch_dir":     scratch,
        "python":          python_bin,
    }

    if overrides:
        context.update({k: str(v) for k, v in overrides.items()})

    template = Path(template_path).read_text(encoding="utf-8")

    def replacer(m: re.Match) -> str:
        key = m.group(1).strip()
        return context.get(key, m.group(0))

    placeholder = re.compile(r"\{\{\s*(\w+)\s*\}\}")
    kept = [line for line in template.splitlines(keepends=True)
            if not any(m.group(1) in context and not context[m.group(1)] for m in placeholder.finditer(line))]
    rendered = placeholder.sub(replacer, "".join(kept))

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(rendered, encoding="utf-8")
    return out


# ─── SLURM submission ─────────────────────────────────────────────────────────

def submit_slurm(
    script_path: str | Path,
    extra_args: list[str] | None = None,
    dry_run: bool = False,
    cwd: str | Path | None = None,
) -> str:
    """
    Submit a SLURM job and return the job ID string.

    Parameters
    ----------
    script_path : path to the rendered .slurm script
    extra_args  : additional sbatch arguments (e.g. ["--dependency=afterok:123"])
    dry_run     : if True, print the command but do not execute
    cwd         : directory sbatch runs in, the job's submit directory (default: the current one)
    """
    cfg       = config()
    submitter = (cfg.get("runner") or {}).get("slurm", {}).get("submitter", "sbatch")
    cmd       = [submitter] + (extra_args or []) + [str(script_path)]

    if dry_run or runner_mode() == "dry-run":
        print(f"[dry-run] Would run: {' '.join(cmd)}")
        return "dry-run"

    result = subprocess.run(
        cmd, capture_output=True, text=True, check=True, cwd=cwd,
    )
    # sbatch output: "Submitted batch job 123456"
    match = re.search(r"(\d+)", result.stdout)
    if not match:
        raise RuntimeError(f"Could not parse job ID from sbatch output: {result.stdout!r}")
    return match.group(1)


def preflight(account: str | None = None) -> None:
    """
    Run the allocation and limits commands of cluster.preflight in site.json
    (allocation_cmd, limits_cmd; {account} and {user} filled in) and print what
    they answer. Prints nothing when the config names none; a command that needs
    {account} is skipped without one.
    """
    import shlex
    pf = (config().get("cluster") or {}).get("preflight") or {}
    cmds = [pf[k] for k in ("allocation_cmd", "limits_cmd")
            if pf.get(k) and (account or "{account}" not in pf[k])]
    if not cmds:
        return
    print("\n  HPC preflight:")
    for c in cmds:
        cmd = shlex.split(c.format(account=account, user=os.environ.get("USER", "")))
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            print(f"  $ {' '.join(cmd)}")
            for line in (r.stdout or "").splitlines():
                print(f"    {line}")
            if r.returncode != 0 and r.stderr:
                print(f"    [stderr] {r.stderr.strip()}")
        except FileNotFoundError:
            print(f"  $ {' '.join(cmd)}  -- not found in PATH")
        except subprocess.TimeoutExpired:
            print(f"  $ {' '.join(cmd)}  -- timed out")


# ─── Local execution ──────────────────────────────────────────────────────────

def run_local(
    cmd: list[str],
    cwd: str | Path | None = None,
    env: dict[str, str] | None = None,
    dry_run: bool = False,
) -> subprocess.CompletedProcess:
    """
    Run a command locally.  Inherits the current environment unless env is
    supplied (in which case the caller's env is merged with os.environ).
    """
    if dry_run or runner_mode() == "dry-run":
        print(f"[dry-run] Would run: {' '.join(cmd)}")
        return subprocess.CompletedProcess(cmd, returncode=0, stdout="", stderr="")

    merged_env = {**os.environ, **(env or {})}
    return subprocess.run(
        cmd, cwd=cwd, env=merged_env,
        capture_output=False, check=True,
    )


# ─── Unified dispatch ─────────────────────────────────────────────────────────

def dispatch(
    slurm_script: str | Path | None = None,
    local_cmd: list[str] | None = None,
    cwd: str | Path | None = None,
    slurm_args: list[str] | None = None,
    overrides: dict[str, Any] | None = None,
    rendered_script: str | Path | None = None,
) -> str:
    """
    Unified entry point.  Reads runner.mode and dispatches accordingly.

    Parameters
    ----------
    slurm_script    : path to .slurm.tmpl (rendered before submission)
    local_cmd       : command list for local execution
    cwd             : working directory for local execution
    slurm_args      : extra sbatch arguments
    overrides       : template placeholders to override
    rendered_script : path for the rendered .slurm file (default: <script>.rendered)

    Returns the job ID string for SLURM, or "" for local runs.
    """
    mode = runner_mode()

    if mode == "slurm":
        if slurm_script is None:
            raise ValueError("slurm_script is required in slurm mode")
        tmpl = Path(slurm_script)
        out  = Path(rendered_script) if rendered_script else tmpl.with_suffix("")
        render_slurm(tmpl, out, overrides)
        return submit_slurm(out, slurm_args)

    if mode in ("local", "dry-run"):
        if local_cmd is None:
            raise ValueError("local_cmd is required in local/dry-run mode")
        run_local(local_cmd, cwd=cwd, dry_run=(mode == "dry-run"))
        return ""

    raise ValueError(f"Unknown runner mode: {mode!r}")
