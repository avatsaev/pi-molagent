#!/usr/bin/env python3
"""report.py <outdir> — write REPORT.md from what is on disk."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import os as _os
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
sys.path.insert(0, str(skill_dir("lammps-thermo") / "scripts"))
import lammps_thermo  # noqa: E402


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def runs_table(log, stages):
    """the log's thermo blocks (lammps-thermo): kind, status, steps, and the first and last temperature and density;
    the blocks after a minimisation are named by the protocol's stages."""
    blocks = lammps_thermo.blocks(str(log))
    if not blocks:
        return []
    L = ["## Runs", "", "| block | stage | kind | status | steps | Temp first → last | Density first → last |",
         "|---:|---|---|---|---|---|---|"]
    names = iter([s["name"] for s in stages] if stages else [])
    for b in blocks:
        name = next(names, "") if (stages and b.kind == "run") else ""
        def ends(col):
            try:
                v = b.column(col)
                return f"{v[0]:.4g} → {v[-1]:.4g}" if v else ""
            except (KeyError, ValueError):
                return ""
        steps = f"{b.rows[0][0]:.0f}..{b.rows[-1][0]:.0f}" if b.rows else ""
        L.append(f"| {b.index} | {name} | {b.kind} | {b.status} | {steps} | {ends('Temp')} | {ends('Density')} |")
    return L + [""]


def main():
    if len(sys.argv) != 2:
        return 2
    out = Path(sys.argv[1]).resolve()
    plan = json.loads((out / ".job" / "plan.json").read_text())
    state = (out / ".job" / "STATE").read_text().strip() if (out / ".job" / "STATE").is_file() else "UNKNOWN"
    detail = (out / ".job" / "STATE.detail").read_text().strip() if (out / ".job" / "STATE.detail").is_file() else ""
    ver = out / "results" / "verify.log"

    L = [f"# LAMMPS {plan['mode']} — {plan['name']}", "",
         f"**STATE: {state}**" + (f" — {detail}" if detail else ""), "",
         f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} "
         f"by the `lammps-run` skill.", "",
         "## What was run", "", "| | |", "|---|---|",
         f"| input | `{plan['input']['path']}` |",
         f"| atoms | {plan['atoms']} |",
         f"| mode | {plan['mode']} |",
         f"| force field | {plan['force_field']} |",
         f"| steps | {plan['steps']} |"]
    if plan["mode"] != "relax":
        L.append(f"| temperature | {plan['temperature']} K |")
    L.append("")
    if plan["force_field"].startswith("generic"):
        L += ["> The force field used here was generic — harmonic bonds and angles",
              "> with element-based Lennard-Jones, built from the topology of the",
              "> input. It exists only to separate overlapping atoms. **It is not a",
              "> force field for simulation**, and the relaxed structure still has to",
              "> be parameterized properly before anything is run on it.", ""]
    if ver.is_file():
        L += ["## Verification", "", "```", ver.read_text().rstrip(), "```", ""]
    log = out / "results" / "log.lammps"
    if log.is_file():
        L += runs_table(log, plan.get("stages"))
    eq = out / "results" / "equilibration.txt"
    if eq.is_file():
        L += ["## Equilibration of the last run (equilibration-check)", "", "```", eq.read_text().rstrip(), "```", ""]
    L += ["## Files", "", "| path | size |", "|---|---:|"]
    for p in sorted((out / "results").iterdir()) if (out / "results").is_dir() else []:
        if p.is_file():
            L.append(f"| `{p}` | {human(p.stat().st_size)} |")
    L += ["", "## Logs", ""]
    for f in sorted((out / "results").iterdir()) if (out / "results").is_dir() else []:
        if f.is_file():
            L.append(f"- `{f}` ({human(f.stat().st_size)})")
    L.append("")
    (out / "results" / "REPORT.md").write_text("\n".join(L) + "\n")
    print(f"REPORT={out / 'results' / 'REPORT.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
