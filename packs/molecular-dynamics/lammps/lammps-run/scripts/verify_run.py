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
import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
sys.path.insert(0, str(skill_dir("structure-convert") / "scripts"))
from molio import fmt_lammps, lammps_full  # noqa: E402


def read_data_atoms(path):
    """[(id, type, x, y, z)] plus the box, from a LAMMPS data file (molio's section parser, so that a file
    whose topology does not add up still gives its atoms); box["tilt"] = (xy, xz, yz) of a triclinic box."""
    _, _, raw, secs = fmt_lammps.parse(Path(path).read_text(errors="replace"))
    box = {k[0]: tuple(raw[k][:2]) for k in ("xlo xhi", "ylo yhi", "zlo zhi") if k in raw}
    if "xy xz yz" in raw:
        box["tilt"] = tuple(raw["xy xz yz"][:3])
    atoms = []
    for data, _ in secs.get("Atoms", ("", []))[1]:
        f = data.split()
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

    try:
        lammps_full.read(res)
    except (lammps_full.DataError, ValueError) as e:
        add("result reads as atom_style full", False, str(e))
    try:
        atoms, box = read_data_atoms(res)
    except ValueError:
        atoms, box = [], {}
    add("atom count", len(atoms) == plan["atoms"],
        f"{len(atoms)} out, {plan['atoms']} in")

    # LAMMPS says so itself when a run ends badly.
    bad = [w for w in ("ERROR", "Lost atoms", "Bond atoms", "Angle atoms",
                       "Out of range atoms") if w in logtxt]
    add("no LAMMPS errors", not bad, "clean" if not bad else "; ".join(bad))

    # A blown-up run shows as a non-finite or absurd energy: the PotEng column of
    # the thermo header (E_pair for the minimiser's), else the third column; and
    # as any non-finite number of the last thermo line.
    e, col, name, hdr, row = None, 2, "value", None, None
    for line in logtxt.splitlines():
        f = line.split()
        if f and f[0] == "Step":
            hdr = f
            col, name = next(((f.index(k), k) for k in ("PotEng", "E_pair") if k in f), (2, "value"))
        elif len(f) > col and f[0].isdigit():
            try:
                e, row = float(f[col]), f
            except ValueError:
                pass
    nonfinite = []
    if hdr and row and len(row) == len(hdr):
        for k, v in zip(hdr, row):
            try:
                if not (math.isfinite(float(v)) and abs(float(v)) < 1e12):
                    nonfinite.append(k)
            except ValueError:
                pass
    finite = e is None or (math.isfinite(e) and abs(e) < 1e12 and not nonfinite)
    add("energy finite", finite,
        "no energy parsed" if e is None else f"last {name} {e:.4g}"
        + (f"; not finite or above 1e12: {', '.join(nonfinite)}" if nonfinite else ""))

    add("coordinates finite",
        all(all(math.isfinite(v) for v in a[2:]) for a in atoms),
        "all real" if atoms else "no atoms")

    if all(ax in box for ax in "xyz") and atoms and "tilt" in box:
        # A triclinic box: an atom is inside when its fractional coordinates in
        # the tilted cell lie within 0..1 (LAMMPS: x = xlo + a*lx + b*xy + c*xz,
        # y = ylo + b*ly + c*yz, z = zlo + c*lz), give or take 1e-9: an atom on a
        # face comes out about 1e-16 beyond 0 or 1 by rounding, and 1e-9 is 1e-7 A
        # in a 100 A cell, far below any real displacement.
        (xlo, xhi), (ylo, yhi), (zlo, zhi) = box["x"], box["y"], box["z"]
        xy, xz, yz = box["tilt"]
        margin = 1e-9

        def frac(x, y, z):
            c = (z - zlo) / (zhi - zlo)
            b = (y - ylo - c * yz) / (yhi - ylo)
            return (x - xlo - b * xy - c * xz) / (xhi - xlo), b, c
        outside = sum(1 for a in atoms
                      if any(not (-margin <= u <= 1.0 + margin) for u in frac(*a[2:])))
        add("atoms inside the box", outside == 0,
            "all inside" if outside == 0
            else f"{outside} outside the tilted cell")
    elif len(box) == 3 and atoms:
        outside = sum(1 for a in atoms
                      if any(not (box[ax][0] <= v <= box[ax][1])
                             for ax, v in zip("xyz", a[2:])))
        add("atoms inside the box", outside == 0,
            "all inside" if outside == 0
            else f"{outside} outside the box")

    # The point of a relax is that the contacts are gone. Check it rather than
    # assume the minimiser succeeded.
    if plan["mode"] == "relax":
        mol2 = plan["input"]["path"]
        if Path(mol2).suffix.lower() == ".mol2":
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
