#!/usr/bin/env python3
"""render_plan.py <plan.json> — the block a human reads and confirms."""

import json
import sys
from pathlib import Path

WHAT = {"relax": "minimise the geometry",
        "nvt":   "equilibrate at fixed volume and temperature",
        "npt":   "equilibrate at fixed pressure"}


def render(p):
    L = [f"PLAN   {Path(p['input']['path']).name}  ->  {p['outdir']}", ""]
    L.append(f"  mode           {p['mode'].upper()} — {WHAT.get(p['mode'], '')}")
    L.append(f"  input          {p['atoms']} atoms, {p['input']['format']}")
    L.append(f"  force field    {p['force_field']}")
    if p.get("settings"):
        L.append(f"  settings       {p['settings']}")
        L.append("                 its styles and constraints replace the configured ones")
    if p["force_field"].startswith("generic"):
        g = p.get("generic", {})
        L.append(f"                 harmonic bonds and angles from the topology "
                 f"({g.get('bond_types', '?')} bond, {g.get('angle_types', '?')} angle types),")
        L.append("                 element-based Lennard-Jones, no charges, no dihedrals.")
        L.append("                 It only separates atoms. The relaxed structure still")
        L.append("                 needs parameterizing before anything is simulated.")
    L.append(f"  steps          {p['steps']}")
    if p["mode"] != "relax":
        L.append(f"  temperature    {p['temperature']} K")
    L.append(f"  result         {p['result']}")
    s = p["slurm"]
    if s["mode"] == "slurm":
        who = " / ".join(x for x in (s["partition"], s["account"], s["qos"]) if x)
        L.append(f"  slurm          1 job  {who}  {s['mem']}  {s['time']}  {s['ntasks']} task(s)")
    else:
        L.append(f"  runner         {s['mode']} (no scheduler)")
    L += ["", "  NEED: nothing.", "",
          "  Show this to the user. On their go-ahead:",
          f"      lammps.sh run {p['outdir']}"]
    return "\n".join(L)


def main():
    if len(sys.argv) != 2:
        return 2
    print(render(json.loads(Path(sys.argv[1]).read_text())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
