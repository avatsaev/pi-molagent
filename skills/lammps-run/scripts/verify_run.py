#!/usr/bin/env python3
"""
verify_run.py <outdir>

The gate that ends every run. A result that fails is renamed *.QUARANTINE and
the run is FAILED, so nothing that did not converge can be handed on as if it
had.
"""

import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def read_data_atoms(path):
    """[(id, type, x, y, z)] plus the box, from a LAMMPS data file."""
    txt = Path(path).read_text(errors="replace")
    box = {}
    for ax in "xyz":
        m = re.search(rf"^\s*(\S+)\s+(\S+)\s+{ax}lo\s+{ax}hi", txt, re.M)
        if m:
            box[ax] = (float(m.group(1)), float(m.group(2)))
    m = re.search(r"^\s*Atoms.*$", txt, re.M)
    atoms = []
    if m:
        stop = re.compile(r"^\s*[A-Z][A-Za-z ]*\s*$")
        for line in txt[m.end():].splitlines():
            s = line.split("#")[0].strip()
            if not s:
                continue
            if stop.match(line):
                break
            f = s.split()
            if len(f) >= 7 and f[0].isdigit():
                atoms.append((int(f[0]), int(f[2]), float(f[4]), float(f[5]), float(f[6])))
    return atoms, box


def main():
    if len(sys.argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    out = Path(sys.argv[1]).resolve()
    plan = json.loads((out / ".job" / "plan.json").read_text())
    res = Path(plan["result"])
    log = (out / "results" / "lammps.log")
    logtxt = log.read_text(errors="replace") if log.is_file() else ""

    checks = []

    def add(label, ok, detail):
        checks.append((label, bool(ok), detail))

    add("result written", res.is_file() and res.stat().st_size > 0,
        f"{res.name}" if res.is_file() else "missing")
    if not res.is_file():
        report(checks, out, res)
        return 1

    atoms, box = read_data_atoms(res)
    add("atom count", len(atoms) == plan["atoms"],
        f"{len(atoms)} out, {plan['atoms']} in")

    # LAMMPS says so itself when a run ends badly.
    bad = [w for w in ("ERROR", "Lost atoms", "Bond atoms", "Angle atoms",
                       "Out of range atoms") if w in logtxt]
    add("no LAMMPS errors", not bad, "clean" if not bad else "; ".join(bad))

    # A blown-up run shows as a non-finite or absurd energy.
    e = None
    for m in re.finditer(r"^\s*\d+\s+(\S+)\s+(\S+)", logtxt, re.M):
        try:
            e = float(m.group(2))
        except ValueError:
            pass
    finite = e is None or (math.isfinite(e) and abs(e) < 1e12)
    add("energy finite", finite,
        "no energy parsed" if e is None else f"last value {e:.4g}")

    add("coordinates finite",
        all(all(math.isfinite(v) for v in a[2:]) for a in atoms),
        "all real" if atoms else "no atoms")

    if len(box) == 3 and atoms:
        outside = sum(1 for a in atoms
                      if any(not (box[ax][0] <= v <= box[ax][1])
                             for ax, v in zip("xyz", a[2:])))
        add("atoms inside the box", outside == 0,
            "all inside" if outside == 0
            else f"{outside} outside — LAMMPS will refuse to read this")

    # The point of a relax is that the contacts are gone. Check it rather than
    # assume the minimiser succeeded.
    if plan["mode"] == "relax":
        mol2 = plan["input"]["path"]
        if Path(mol2).suffix.lower() == ".mol2":
            sys.path.insert(0, str(HERE.parent.parent / "forcefield-opls" / "scripts"))
            import check_contacts as cc
            before = cc.check(mol2)
            after = cc.from_data(str(res), mol2)
            add("overlaps cleared", not after["fused"],
                f"{len(before['fused'])} fused before, {len(after['fused'])} after"
                + ("" if not after["fused"]
                   else f" — closest still {after['fused'][0]['d']} A"))
    report(checks, out, res)
    return 0 if all(c[1] for c in checks) else 1


def report(checks, out, res):
    width = max(len(c[0]) for c in checks)
    ok = all(c[1] for c in checks)
    print(f"VERDICT: {'PASS' if ok else 'FAIL'}")
    for label, good, detail in checks:
        print(f"  {label:<{width}}  {'ok  ' if good else 'FAIL'}  {detail}")
    if not ok and res.is_file():
        q = res.with_suffix(res.suffix + ".QUARANTINE")
        res.rename(q)
        print("")
        print(f"Quarantined; this is not a usable structure:\n  {q}")


if __name__ == "__main__":
    sys.exit(main())
