#!/usr/bin/env python3
"""
redesign.py <plan.json> [--force-fragment]

Re-design in place, in the job.

Two callers. The whole -> fragment fallback passes --force-fragment, because the
whole route has already been tried and produced nothing. A run whose geometry was
not final at plan time passes nothing, and gets the ordinary decision with the
plan's fragment options: a small molecule still goes whole unless the user gave
--force-fragment.

Calls the same search plan.py used, so the fragment cap and the bridge-radius
selection the user approved are applied again rather than dropped. Invoking
08_auto_design.py directly here would silently reset the radius to its default
and discard --max-fragment-atoms, producing a fragment set that differs from the
one in PLAN.txt.

Updates plan.json: route, route_reason, fragments, bridge_radius, coverage.
Exit 0 on success, 3 if no design passes preflight.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan as planmod  # noqa: E402
import carve as carvemod  # noqa: E402


def main():
    if len(sys.argv) not in (2, 3) or sys.argv[2:] not in ([], ["--force-fragment"]):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    force = "--force-fragment" in sys.argv[1:]
    fallback = force
    plan_path = Path(sys.argv[1])
    plan = json.loads(plan_path.read_text())
    # a deferred design applies the fragment options the user gave the plan
    force = force or bool(plan.get("force_fragment"))
    pin = plan.get("bridge_radius") if plan.get("bridge_radius_pinned") else None

    paths = planmod.resolve_skill_paths()
    work = Path(plan["workdir"])
    logs = Path(plan["outdir"]) / "logs"
    struct = plan["structure"]["path"]
    cap = plan.get("max_fragment_atoms")

    try:
        (design, design_json, route, dtxt,
         radius, window, coverage) = planmod.step_design(
            paths, struct, work, logs, force_fragment=force, max_fragment_atoms=cap,
            pinned_radius=pin)
    except planmod.Need as n:
        print("REDESIGN FAILED:", file=sys.stderr)
        for ln in n.lines:
            print("  " + str(ln), file=sys.stderr)
        return 3

    carved = carvemod.carve(design_json, work)
    if carved is None:
        print("REDESIGN FAILED: carving the new fragments failed", file=sys.stderr)
        return 3

    resname = plan["resname"]
    for i, c in enumerate(carved):
        c["resname"] = f"{resname[0]}{i:02d}"

    plan["route"] = route
    plan["route_reason"] = (
        "the whole-molecule attempt produced no LigParGen output; refragmented "
        "in-job with the same fragment cap and bridge-radius search as the plan"
        if fallback else
        "decided in the job on the relaxed chain, with the plan's fragment options")
    plan["fragments"] = carved
    plan["bridge_radius"] = radius
    plan["bridge_radius_reduced"] = radius != planmod.BRIDGE_RADII[0]
    plan["bridge_window"] = [{"radius": r, "ok": ok, "verdict": v, "detail": d}
                             for r, ok, v, d in window]
    plan["coverage"] = {k: list(v) for k, v in coverage.items()}
    plan_path.write_text(json.dumps(plan, indent=2) + "\n")

    print(f"REDESIGN OK: {len(carved)} fragment(s), bridge radius {radius}"
          + (f", fragment cap {cap}" if cap else ""))
    for c in carved:
        print(f"  {c['name']}: {c['atoms']} atoms, {c['n_cuts']} cut(s), resname {c['resname']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
