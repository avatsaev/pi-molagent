#!/usr/bin/env python3
"""
verify_final.py <outdir>

The gate that ends every run. Six checks. Any failure quarantines the outputs.

This is the logic that opls-pipeline/SKILL.md steps 8-9 asked the model to run
by eye across a dozen shell commands. Doing it by eye is how a bad force field
gets handed over: `grep -c "^Masses"` returns 0 on a perfectly good file because
VMD/TopoTools writes six of the eleven section headers with a LEADING SPACE, and
the same anchoring bug makes the charge sum print 0.0000, which reads as a
neutral molecule. Every pattern here tolerates leading whitespace.

Exit 0 = PASS, 1 = FAIL (outputs renamed *.QUARANTINE), 2 = usage.
"""

import json
import re
import sys
from pathlib import Path

SECTIONS = ["Masses", "Pair Coeffs", "Bond Coeffs", "Angle Coeffs",
            "Dihedral Coeffs", "Improper Coeffs",
            "Atoms", "Bonds", "Angles", "Dihedrals", "Impropers"]

DELIVERABLES = ["final.lmp", "final.mol2", "final.data", "final.FF.txt"]

MAX_ABS_CHARGE = 0.5


def section_present(text, name):
    return re.search(rf"^[ \t]*{re.escape(name)}[ \t]*(#.*)?$", text, re.M) is not None


def iter_section(text, name):
    """Yield the data lines of a section, stopping at the next section header."""
    m = re.search(rf"^[ \t]*{re.escape(name)}[ \t]*(#.*)?$", text, re.M)
    if not m:
        return
    other = [s for s in SECTIONS if s != name] + ["Velocities"]
    stop = re.compile(r"^[ \t]*(" + "|".join(re.escape(s) for s in other) + r")[ \t]*(#.*)?$")
    for line in text[m.end():].splitlines():
        if stop.match(line):
            return
        s = line.split("#")[0].strip()
        if s:
            yield s.split()


def verify(outdir):
    outdir = Path(outdir)
    work = outdir / "work"
    plan = json.loads((outdir / "plan.json").read_text())
    expect = plan["structure"]["atoms"]
    final = work / "final.lmp"

    checks = []      # (label, ok, detail)

    def add(label, ok, detail):
        checks.append((label, bool(ok), detail))

    if not final.is_file():
        add("final.lmp exists", False, "missing — the finalize step produced nothing")
        return checks, False
    text = final.read_text()

    # 1. atom count
    m = re.search(r"^\s*(\d+)\s+atoms", text, re.M)
    got = int(m.group(1)) if m else -1
    add("atom count", got == expect,
        f"{got} in final.lmp, {expect} in the structure"
        + ("" if got == expect else "  <- the structure and the force field disagree"))

    # 2. all eleven sections
    missing = [s for s in SECTIONS if not section_present(text, s)]
    add("sections", not missing,
        "all 11 present" if not missing else "MISSING: " + ", ".join(missing))

    # 3. masses. A mass of exactly 12.000 means VMD's isotope-rounded value
    #    survived and the LigParGen atomic weights were never applied.
    bad_mass = []
    for f in iter_section(text, "Masses"):
        if len(f) >= 2:
            try:
                if abs(float(f[1]) - 12.000) < 1e-9:
                    bad_mass.append(f[0])
            except ValueError:
                pass
    add("masses", not bad_mass,
        "no isotope-rounded values" if not bad_mass
        else f"type(s) {', '.join(bad_mass)} have mass exactly 12.000 (carbon must be 12.011)")

    # 4. charge sum. Per-fragment CM1A-LBCC need not total an exact integer,
    #    but a large residual means atoms went unmatched during the stitch.
    q = 0.0
    n_at = 0
    for f in iter_section(text, "Atoms"):
        if len(f) >= 7:
            try:
                q += float(f[3])
                n_at += 1
            except ValueError:
                pass
    add("charge sum", abs(q) <= MAX_ABS_CHARGE,
        f"SUM_Q={q:+.4f} over {n_at} atoms (tolerance +/-{MAX_ABS_CHARGE})")

    # 5. misses
    misses = work / "final.lmp.MISSES.txt"
    n_miss = len([l for l in misses.read_text().splitlines() if l.strip()]) if misses.is_file() else 0
    add("no missed instances", not misses.is_file(),
        "no MISSES file" if not misses.is_file()
        else f"final.lmp.MISSES.txt lists {n_miss} instance(s) that were zero-filled "
             f"or unmatched — those terms are physically meaningless")

    # 5b. the declared box must contain every atom.
    #     LAMMPS refuses to read a data file whose atoms sit outside the box.
    #     A fixed 70 A cell used to be handed to VMD regardless of molecule
    #     size, so a 99.8 A long chain wrote 216 atoms outside its own box and
    #     nothing noticed until read_data failed.
    bounds = {}
    for ax in "xyz":
        mm = re.search(rf"^\s*(\S+)\s+(\S+)\s+{ax}lo\s+{ax}hi", text, re.M)
        if mm:
            bounds[ax] = (float(mm.group(1)), float(mm.group(2)))
    outside = 0
    if len(bounds) == 3:
        for f in iter_section(text, "Atoms"):
            if len(f) >= 7:
                try:
                    xyz = (float(f[4]), float(f[5]), float(f[6]))
                except ValueError:
                    continue
                if any(not (bounds[ax][0] <= v <= bounds[ax][1])
                       for ax, v in zip("xyz", xyz)):
                    outside += 1
    add("box contains atoms", len(bounds) == 3 and outside == 0,
        "all atoms inside the declared box" if len(bounds) == 3 and outside == 0
        else (f"{outside} atom(s) outside the box — LAMMPS will refuse to read this"
              if len(bounds) == 3 else "no box bounds found in the file"))

    # 6. improper geometry, checked DIRECTLY on the file.
    #
    #    improper_style harmonic requires the central atom at position 1 of every
    #    quadruplet: the central atom must be bonded to the other three. That is
    #    what 17_fix_improper_centers.py enforces, and it is a property of
    #    final.lmp that can be read straight out of the Bonds section.
    #
    #    An earlier version of this gate grepped fix_imp.log and dedupe_imp.log
    #    for a summary line instead. That checks that a STEP RAN, not that the
    #    file is correct -- so a missing log quarantined a force field that was
    #    perfectly good, and a log written by a pass that silently did nothing
    #    would have been accepted. Verify the property, not the proxy.
    bonded = set()
    for f in iter_section(text, "Bonds"):
        if len(f) >= 4:
            try:
                bonded.add(frozenset((int(f[2]), int(f[3]))))
            except ValueError:
                pass
    bad_imp, n_imp = [], 0
    for f in iter_section(text, "Impropers"):
        if len(f) < 6:
            continue
        try:
            a, b, c, d = (int(x) for x in f[2:6])
        except ValueError:
            continue
        n_imp += 1
        if not all(frozenset((a, x)) in bonded for x in (b, c, d)):
            bad_imp.append(f[0])
    #    17_fix_improper_centers.py runs on both styles, so this must hold either
    #    way; what differs is the consequence of it not holding.
    _style = plan.get("improper_style", "harmonic")
    _why = ("wrong physics under improper_style harmonic, which takes atom I as "
            "the centre" if _style == "harmonic" else
            "under cvff the four atoms define the angle, so a mis-ordered "
            "quadruplet measures a different one")
    add("improper centres", not bad_imp,
        f"all {n_imp} have the central atom at position 1"
        if not bad_imp else
        f"{len(bad_imp)} of {n_imp} impropers do NOT have their central atom at "
        f"position 1 (first offending id: {bad_imp[0]}) — {_why}")

    # Duplicate impropers: same four atoms listed twice is double-counted energy.
    seen, dup = set(), 0
    for f in iter_section(text, "Impropers"):
        if len(f) >= 6:
            k = (f[2], frozenset(f[3:6]))
            if k in seen:
                dup += 1
            seen.add(k)
    add("no duplicate impropers", dup == 0,
        "none" if dup == 0 else f"{dup} duplicate quadruplet(s) — energy double-counted")

    return checks, all(c[1] for c in checks)


def quarantine(outdir):
    work = Path(outdir) / "work"
    moved = []
    for name in DELIVERABLES:
        p = work / name
        if p.is_file():
            q = p.with_suffix(p.suffix + ".QUARANTINE")
            p.rename(q)
            moved.append(q.name)
    return moved


def main():
    if len(sys.argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    outdir = sys.argv[1]
    checks, ok = verify(outdir)

    width = max(len(c[0]) for c in checks)
    print(f"VERDICT: {'PASS' if ok else 'FAIL'}")
    for label, good, detail in checks:
        print(f"  {label:<{width}}  {'ok  ' if good else 'FAIL'}  {detail}")

    if not ok:
        moved = quarantine(outdir)
        print("")
        print("Outputs quarantined; they are NOT a usable force field:")
        for m in moved:
            print(f"  work/{m}")
        print("Do not hand these to the user as finished, and do not hand-edit them.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
