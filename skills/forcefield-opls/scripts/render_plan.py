#!/usr/bin/env python3
"""
render_plan.py — turn plan.json into the block a human reads and confirms.

Kept separate from plan.py so the wording can change without touching the
logic, and so `status` can re-render the same plan later without re-planning.
"""

import json
import sys
from pathlib import Path


def tag(source):
    return {"user": "[you asked]", "molagent.json": "[molagent.json]",
            "default": "[default]", "derived": "[derived]"}.get(source, "")


def render(plan):
    L = []
    inp, st = plan["input"], plan.get("structure", {})
    name = Path(inp["path"]).name
    L.append(f"PLAN   {name}  ->  {plan['outdir']}")
    L.append("")

    L.append(f"  input          {inp['atoms']} atoms ({inp['heavy']} heavy)  {inp['formula']}")

    if plan["mode"] == "polymer":
        p = plan["polymer"]
        L.append(f"  mode           POLYMER — build a {p['n_monomers']}-mer, then parameterize it")
        L.append(f"                 HEAD={p['head']}  TAIL={p['tail']}   [you gave these; nothing derived them]")
        L.append(f"                 regio={p['regio']}  tacticity={p['tacticity']}  "
                 f"junction dihedral={p['junction_dihedral']:g}deg  seed={p['seed']}")
        L.append(f"  built          {st['atoms']} atoms ({st['heavy']} heavy)  {st['formula']}")
        ov = p.get("overlaps")
        if ov is not None:
            n = ov["intra"] + ov["inter"]
            note = ("none" if n == 0 else
                    f"{n} pair(s) < 0.9 A at the junctions — normal for sp2-sp2 "
                    f"with bulky sidechains; MD relaxes them")
            L.append(f"  overlaps       {note}")
    else:
        L.append("  mode           AS-IS — parameterizing this file exactly as given")
        L.append("                 (no N-mer is built. To build one, re-run with")
        L.append("                  --head <id> --tail <id> --n-monomers <N>)")

    route = plan["route"]
    L.append(f"  route          {route.upper()}  ({plan['route_reason']})")
    if route == "fragmented":
        frags = plan["fragments"]
        L.append(f"                 {len(frags)} fragments, parameterized separately then stitched:")
        for f in frags:
            L.append(f"                   {f['name']:<16} {f['atoms']:>4} atoms  "
                     f"{f['n_cuts']} cut(s)  resname {f['resname']}")

    if plan.get("bridge_radius_reduced"):
        first = next((a for a in plan.get("bridge_attempts", [])), None)
        L.append(f"  bridge radius  {plan['bridge_radius']}  [reduced from {plan['bridge_radius_default']}]")
        if first:
            L.append(f"                 at {first['radius']}: {first['why']}")
        cov = plan.get("coverage") or {}
        if cov:
            L.append("                 this design covers "
                     + ", ".join(f"{v[0]}/{v[1]} {k}s" for k, v in cov.items()))
    prov = plan.get("provenance") or {}
    if prov.get("converted"):
        L.append(f"  source         {prov['source_format']} converted to mol2 by prep")
        L.append(f"                 bond orders {prov['bond_orders'].upper()}"
                 + ("  <-- PERCEIVED from geometry, you confirmed them"
                    if prov["bond_orders"] == "perceived" else "  (read from the file)"))
        if prov.get("net_charge") is not None:
            L.append(f"  net charge     {prov['net_charge']}  (from prep)")
    L.append(f"  molname        {plan['molname']}")
    L.append(f"  resname        {plan['resname']}")
    L.append(f"  formats        {','.join(plan['formats'])}  {tag(plan.get('formats_source'))}")
    if plan.get("formats_note"):
        L.append(f"                 {plan['formats_note']}")
    L.append(f"  charge model   {plan['charge_model']}  {tag(plan.get('charge_model_source'))}")
    imp = plan.get("improper_style")
    imp_txt = ("as LigParGen produces them: K, d, n" if imp == "cvff"
               else "OPLS override: K=86.6, or 136.4 if any of the 4 atoms is O, chi0=0")
    L.append(f"  improper style {imp}  [you asked]  ({imp_txt})")
    opt_txt = ("single point at the input geometry, no BOSS optimization"
               if plan["opt"] == 0 else f"BOSS optimization level {plan['opt']}")
    L.append(f"  opt level      {plan['opt']}  ({opt_txt})")
    if not (plan.get("provenance") or {}).get("converted"):
        L.append("  net charge     checked inside the job (needs RDKit, not available on the login node)")

    s = plan["slurm"]
    if s["mode"] == "slurm":
        who = " / ".join(x for x in (s["partition"], s["account"], s["qos"]) if x)
        L.append(f"  slurm          1 job  {who}  {s['mem']}  {s['time']}")
    else:
        L.append(f"  runner         {s['mode']} (no scheduler)")

    L.append("")
    needs = plan.get("needs") or []
    if needs:
        L.append("  NEED:")
        for n in needs:
            L.append("    " + n if n else "")
    else:
        L.append("  NEED: nothing. Every value above is either given or defaulted.")
        L.append("")
        L.append("  Show this to the user. On their go-ahead:")
        L.append(f"      opls.sh run {plan['outdir']}")
    return "\n".join(L)


def main():
    if len(sys.argv) != 2:
        print("Usage: render_plan.py <plan.json>", file=sys.stderr)
        return 2
    print(render(json.loads(Path(sys.argv[1]).read_text())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
