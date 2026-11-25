#!/usr/bin/env python3
"""
render_plan.py — turn plan.json into the block a human reads and confirms.

Kept separate from plan.py so the wording can change without touching the
logic, and so `status` can re-render the same plan later without re-planning.
"""

import json
import sys
from pathlib import Path


def _rng(nums):
    """Compact a radius list: [8,7,6] -> '8-6', [4] -> '4', [8,5] -> '8,5'."""
    n = sorted(set(nums), reverse=True)
    if len(n) > 2 and n == list(range(n[0], n[0] - len(n), -1)):
        return f"{n[0]}-{n[-1]}"
    return ",".join(str(x) for x in n)


def _runs(win):
    """Group consecutive radii that share a verdict AND the same detail.

    Merging on the verdict alone kept only the first radius's numbers, so two
    radii that failed the same way with different sizes collapsed into one line
    showing one of them -- the reader would take those numbers as applying to
    both.
    """
    w = sorted(win, key=lambda x: -x["radius"])
    out = []
    for e in w:
        if (out and out[-1][2] == e["verdict"] and out[-1][3] == e["detail"]
                and out[-1][0] - 1 == e["radius"]):
            out[-1] = (e["radius"], out[-1][1], e["verdict"], out[-1][3], e["ok"])
        else:
            out.append((e["radius"], e["radius"], e["verdict"], e["detail"], e["ok"]))
    return out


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
        if ov is None:
            L.append("  close contacts not reported by the builder")
        elif ov["intra"] + ov["inter"] == 0:
            L.append("  close contacts none below 0.9 A")
        else:
            L.append(f"  close contacts {ov['intra'] + ov['inter']} atom pair(s) below 0.9 A "
                     f"({ov['intra']} within a chain, {ov['inter']} between chains)")
    else:
        L.append("  mode           AS-IS — parameterizing this file exactly as given")
        L.append("                 (no N-mer is built. To build one, re-run with")
        L.append("                  --head <id> --tail <id> --n-monomers <N>)")

    route = plan.get("route", "")
    reason = plan.get("route_reason")
    L.append(f"  route          {route.upper()}" + (f"  ({reason})" if reason else ""))
    if route == "fragmented":
        frags = plan["fragments"]
        L.append(f"                 {len(frags)} fragments, parameterized separately then stitched:")
        for f in frags:
            L.append(f"                   {f['name']:<16} {f['atoms']:>4} atoms  "
                     f"{f['n_cuts']} cut(s)  resname {f['resname']}")
    if route == "standin":
        L.append("                 each stand-in goes through LigParGen whole; every term of the")
        L.append("                 structure is copied from the stand-in where its atoms match deepest:")
        for f in plan["fragments"]:
            units = "-".join(str(u) for u in f["units"])
            real = ", ".join(f["real_chains"]) or "none (all cut to CH3)"
            L.append(f"                   {f['name']:<4} unit {units:<6} {f['atoms']:>4} atoms  "
                     f"real side chains on {real}")

    rx = plan.get("relax")
    if rx:
        L.append(f"  geometry       {rx['target']} overlapping pair(s) in the built chain, "
                 f"closest {rx['worst']} A")
        L.append("                 the run relaxes it before parameterizing — atoms that")
        L.append("                 close are read as bonded and LigParGen returns nothing")
        if route != "standin":
            L.append("                 fragmentation is decided after that, on the relaxed chain")

    win = plan.get("bridge_window") or []
    if plan.get("bridge_radius") == "multi":
        L.append("  bridge radius  n/a — multi-bridge cover")
        L.append("                 no single bridge fits: several ring systems meet at one")
        L.append("                 atom, so one bridge would have to contain all of them.")
        L.append("                 Covered with several smaller fragments instead.")
        cov = plan.get("coverage") or {}
        if cov:
            L.append("                 covers " + ", ".join(
                f"{v[0]}/{v[1]} {k}s" for k, v in cov.items()))
        win = []
    if win:
        used = plan.get("bridge_radius")
        ok = [w["radius"] for w in win if w["ok"]]
        head = (" (you pinned it)" if plan.get("bridge_radius_pinned")
                else " (the only value that works)" if len(ok) == 1
                else f" (largest of {_rng(ok)} that fit)" if len(ok) > 1 else "")
        L.append(f"  bridge radius  {used}{head}")
        cov = plan.get("coverage") or {}
        covtxt = ", ".join(f"{v[0]}/{v[1]} {k}s" for k, v in cov.items())
        # one line per run of consecutive radii sharing a verdict, largest first
        for lo, hi, verdict, detail, is_ok in _runs(win):
            label = _rng(list(range(hi, lo - 1, -1)))
            if is_ok:
                what = f"valid ({used} used)" if lo != hi else "valid, used"
                L.append(f"                 {label:<6} {what:<16} {covtxt}")
            else:
                L.append(f"                 {label:<6} {verdict:<16} {detail}")
    prov = plan.get("provenance") or {}
    if prov.get("converted"):
        L.append(f"  source         {prov['source_format']} converted to mol2 by prep")
        L.append(f"                 bond orders {prov['bond_orders'].upper()}"
                 + ("  <-- PERCEIVED from geometry, you confirmed them"
                    if prov["bond_orders"] == "perceived" else "  (read from the file)"))
        if prov.get("net_charge") is not None:
            L.append(f"  net charge     {prov['net_charge']}  (from prep)")
    for a in (plan.get("alerts") or []):
        words, line, wrapped = a.split(), "", []
        for w in words:
            if len(line) + len(w) + 1 > 60:
                wrapped.append(line); line = w
            else:
                line = f"{line} {w}".strip()
        if line:
            wrapped.append(line)
        L.append(f"  ALERT          {wrapped[0]}")
        L += [f"                 {r}" for r in wrapped[1:]]
    L.append(f"  molname        {plan['molname']}")
    L.append(f"  resname        {plan['resname']}")
    L.append(f"  charge model   {plan['charge_model']}  {tag(plan.get('charge_model_source'))}")
    imp = plan.get("improper_style")
    if imp == "none":
        L.append("  impropers      none — no atom in this molecule has exactly three")
        L.append("                 neighbours, so there is no improper to define")
    else:
        imp_txt = ("as LigParGen produces them: K, d, n" if imp == "cvff"
                   else "OPLS override: K=86.6, or 136.4 if any of the 4 atoms is O, chi0=0")
        n = plan.get("impropers")
        L.append(f"  improper style {imp}  [you asked]  ({imp_txt})")
        if n:
            L.append(f"                 {n} improper(s) expected")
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
        L.append("  Show this to the user, then run:")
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
