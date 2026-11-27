#!/usr/bin/env python3
"""
report.py <outdir>

Write <outdir>/details/REPORT.md — what was asked for, what was produced, and what was
verified. Written on success AND on failure; a failed run is the case where a
report matters most.

Everything here is read back off disk. Nothing is remembered from earlier in
the job, so the report cannot describe a step that did not actually happen.
"""

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def tail(path, n=25):
    p = Path(path)
    if not p.is_file():
        return None
    lines = p.read_text(errors="replace").splitlines()
    return "\n".join(lines[-n:])


def main():
    if len(sys.argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    outdir = Path(sys.argv[1]).resolve()
    work, details = outdir / "work", outdir / "details"
    # A finished run is tidied: final.lmp at the top, the rest in details/, work/ removed.
    # A failed run keeps work/ and logs/ intact.
    tidied = (outdir / "final.lmp").is_file()
    logs = details / "logs" if (details / "logs").is_dir() else outdir / "logs"

    def where(name):
        if not tidied:
            return work / name
        return outdir / name if name == "final.lmp" else details / name
    plan = json.loads((outdir / ".job" / "plan.json").read_text())
    state = (outdir / ".job" / "STATE").read_text().strip() if (outdir / ".job" / "STATE").is_file() else "UNKNOWN"
    detail = (outdir / ".job" / "STATE.detail").read_text().strip() if (outdir / ".job" / "STATE.detail").is_file() else ""

    L = []
    A = L.append
    A(f"# OPLS-AA force field — {plan['molname']}")
    A("")
    A(f"**STATE: {state}**" + (f" — {detail}" if detail else ""))
    A("")
    A(f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} "
      f"by the `forcefield-opls` skill.")
    A("")

    # ── what was asked for ───────────────────────────────────────────────
    inp, st = plan["input"], plan.get("structure", {})
    A("## What was asked for")
    A("")
    A("| | |")
    A("|---|---|")
    A(f"| input | `{inp['path']}` |")
    A(f"| input size | {inp['atoms']} atoms ({inp['heavy']} heavy), {inp['formula']} |")
    A(f"| input sha256 | `{inp['sha256'][:16]}…` |")
    if plan["mode"] == "polymer":
        p = plan["polymer"]
        A(f"| mode | POLYMER — {p['n_monomers']}-mer built from HEAD={p['head']} "
          f"TAIL={p['tail']} (both supplied by the user) |")
        A(f"| geometry | regio={p['regio']}, tacticity={p['tacticity']}, "
          f"junction dihedral={p['junction_dihedral']:g}°, seed={p['seed']} |")
        A(f"| parameterized | {st.get('atoms')} atoms, {st.get('formula')} |")
    else:
        A("| mode | AS-IS — the input file was parameterized exactly as given |")
    A(f"| route | {plan['route'].upper()} — {plan['route_reason']} |")
    A(f"| charge model | {plan['charge_model']} ({plan.get('charge_model_source')}) |")
    _imp = plan.get("improper_style")
    A(f"| improper style | {_imp} — "
      + ("as LigParGen produces them (K, d, n)" if _imp == "cvff"
         else "OPLS override, K=86.6 or 136.4 when any of the four atoms is O, chi0=0")
      + " |")
    A(f"| BOSS opt level | {plan['opt']} |")
    A("")

    if plan["route"] == "fragmented":
        A("### Fragments")
        A("")
        A("| fragment | atoms | cuts | resname | LigParGen output |")
        A("|---|---:|---:|---|---|")
        for f in plan["fragments"]:
            lmp = work / f"{f['name']}.lammps.lmp"
            got = (human(lmp.stat().st_size) if lmp.is_file()
                   else "stitched in, intermediate removed" if plan.get("tidied")
                   else "**missing**")
            A(f"| {f['name']} | {f.get('atoms','?')} | {f.get('n_cuts', f.get('cuts_n','?'))} "
              f"| {f['resname']} | {got} |")
        A("")
    if plan["route"] == "standin":
        A("### Stand-ins")
        A("")
        A("| stand-in | units | atoms | real side chains | LigParGen output |")
        A("|---|---|---:|---|---|")
        for f in plan["fragments"]:
            lmp = work / f["name"] / "whole.lammps.lmp"
            got = (human(lmp.stat().st_size) if lmp.is_file()
                   else "assembled in, intermediate removed" if plan.get("tidied")
                   else "**missing**")
            A(f"| {f['name']} | {'-'.join(str(u) for u in f['units'])} | {f['atoms']} "
              f"| {', '.join(f['real_chains']) or 'none'} | {got} |")
        A("")

    # ── net charge ───────────────────────────────────────────────────────
    nq = outdir / ".job" / "net_charge"
    if nq.is_file():
        A("## Net formal charge")
        A("")
        A(f"The identity check read a net formal charge of **{nq.read_text().strip()}** "
          f"from the structure.")
        A("")
        A("Confirm this matches the protonation state you intended before trusting "
          "the parameters — the charge comes from the structure alone and nothing "
          "downstream questions it.")
        A("")

    # ── verification ─────────────────────────────────────────────────────
    ver = logs / "verify.log"
    if ver.is_file():
        A("## Verification")
        A("")
        A("```")
        A(ver.read_text().rstrip())
        A("```")
        A("")
    spread = logs / "neutralize.log"
    if spread.is_file():
        A("## Charge leftover spread on the user's request")
        A("")
        A("```")
        A(spread.read_text().rstrip())
        A("```")
        A("")

    # ── deliverables ─────────────────────────────────────────────────────
    A("## Files")
    A("")
    wanted = ["final.lmp", "final.mol2", "final.FF.txt"]
    rows = []
    for name in wanted:
        p, q = where(name), work / (name + ".QUARANTINE")
        if p.is_file() and state == "NEEDS_DECISION":
            rows.append(f"| `{p}` | {human(p.stat().st_size)} | **waiting for the charge decision** |")
        elif p.is_file():
            rows.append(f"| `{p}` | {human(p.stat().st_size)} | ok |")
        elif q.is_file():
            rows.append(f"| `{q}` | {human(q.stat().st_size)} | **QUARANTINED** |")
        else:
            rows.append(f"| `{p}` | — | **missing** |")
    A("| path | size | status |")
    A("|---|---:|---|")
    L.extend(rows)
    A("")

    if state == "DONE":
        A("### Using it")
        A("")
        A("```")
        A(f"read_data {where('final.lmp')}")
        A("```")
        A("")
        A("Pair/bond/angle/dihedral/improper styles come from `lammps_defaults` "
          "in molagent.json. The charges are CM1A-LBCC"
          + (" computed per fragment" if plan["route"] == "fragmented" else
             " from the stand-ins" if plan["route"] == "standin" else "")
          + (", with the leftover spread evenly on the user's request"
             if spread.is_file() else "")
          + ". DFT (CM5) charges come from the `dft-charges-v2` skill.")
        A("")
    else:
        A("## What went wrong")
        A("")
        A(f"`{detail}`" if detail else "See the logs below.")
        A("")
        A("The outputs above, if any, are **not** a usable force field. Do not "
          "hand-edit them and do not resubmit unchanged — read the log named in "
          "the failure and fix the cause.")
        A("")
        for label, path in [("job", logs / "job.log"),
                            ("identity check", logs / "identity.txt"),
                            ("finalize", logs / "finalize.log")]:
            t = tail(path)
            if t:
                A(f"### tail of {label} log")
                A("")
                A("```")
                A(t)
                A("```")
                A("")

    A("## Logs")
    A("")
    if logs.is_dir():
        for f in sorted(logs.iterdir()):
            if f.is_file():
                A(f"- `{f}` ({human(f.stat().st_size)})")
    A("")

    (outdir / "details").mkdir(exist_ok=True)
    (outdir / "details" / "REPORT.md").write_text("\n".join(L) + "\n")
    print(f"REPORT={outdir / 'details' / 'REPORT.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
