#!/usr/bin/env python3
"""render_plan.py <plan.json> — the block a human reads and confirms."""

import json
import sys
from pathlib import Path

WHAT = {"relax": "minimise the geometry",
        "nvt":   "equilibrate at fixed volume and temperature",
        "npt":   "equilibrate at fixed pressure",
        "equilibrate": "minimise, then the stages of a multi-stage equilibration"}


def _wrap(text, width=60):
    out, line = [], ""
    for w in text.split():
        if len(line) + len(w) + 1 > width:
            out.append(line); line = w
        else:
            line = f"{line} {w}".strip()
    if line:
        out.append(line)
    return out


def render(p):
    L = [f"PLAN   {Path(p['input']['path']).name}  ->  {p['outdir']}", ""]
    L.append(f"  mode           {p['mode'].upper()} — {WHAT.get(p['mode'], '')}")
    L.append(f"  input          {p['atoms']} atoms, {p['input']['format']}")
    L.append(f"  force field    {p['force_field']}")
    if p.get("settings"):
        L.append(f"  settings       {p['settings']}")
        L.append("                 its styles and constraints replace the configured ones")
    for k, v in (p.get("data_styles") or {}).items():
        how = p.get("data_styles_from")
        L.append(f"  {k:<14} {v}, " + ("as the data file names it" if how in (None, "named")
                                       else f"by the {how} of the data file's improper coefficients"))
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
    if p.get("stages"):
        st = p["stages"]
        L.append(f"  protocol       {p['protocol']}: {len(st)} stages, {sum(s['steps'] * s['dt'] for s in st) / 1e6:.4g} ns, "
                 f"up to {max(s['t0'] for s in st):g} K" + (f" and {max(s['p'] or 0 for s in st):g} atm" if p["protocol"] == "21step" else ""))
        L.append(f"                 ends with an NPT hold of {st[-1]['steps']} steps at {st[-1]['t1']:g} K, {st[-1]['p']:g} atm")
    if p.get("restart"):
        L.append(f"  restart file   {p['restart']}")
    if p.get("cpus_auto"):
        L.append(f"  cpus           {p['slurm']['ntasks']}  (auto, ~1 per 200 atoms; --cpus to set)")
    L.append(f"  result         {p['result']}")
    s = p["slurm"]
    if s["mode"] == "slurm":
        who = " / ".join(x for x in (s["partition"], s["account"], s["qos"]) if x)
        L.append(f"  slurm          1 job  {who}  {s['mem']}  {s['time']}  {s['ntasks']} task(s)")
    else:
        L.append(f"  runner         {s['mode']} (no scheduler)")
    for a in (p.get("alerts") or []):
        first, *rest = _wrap(a)
        L.append(f"  ALERT          {first}")
        L += [f"                 {r}" for r in rest]
    L += ["", "  NEED: nothing.", "",
          "  Show this to the user, then run:",
          f"      lammps.sh run {p['outdir']}"]
    return "\n".join(L)


def main():
    if len(sys.argv) != 2:
        return 2
    print(render(json.loads(Path(sys.argv[1]).read_text())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
