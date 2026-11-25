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

Exit 0 = PASS, 1 = FAIL (outputs renamed *.QUARANTINE), 2 = usage,
10 = NEEDS_DECISION: the only failure is a charge leftover (the molecule's total is off its formal charge by at
most 0.5 e, as the fragmented route leaves it). Outputs stay in work/, .job/charge_leftover holds the numbers, and
the user decides: spread it evenly (`opls.sh neutralize`) or not.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SECTIONS = ["Masses", "Pair Coeffs", "Bond Coeffs", "Angle Coeffs",
            "Dihedral Coeffs", "Improper Coeffs",
            "Atoms", "Bonds", "Angles", "Dihedrals", "Impropers"]

DELIVERABLES = ["final.lmp", "final.mol2", "final.data", "final.FF.txt"]

MAX_LEFTOVER = 0.5      # e; a larger miss is an error in the charges, not a leftover

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import check_charges  # noqa: E402


def net_formal_charge(outdir):
    """the identity check's net formal charge (.job/net_charge), or None"""
    p = Path(outdir) / ".job" / "net_charge"
    try:
        return int(p.read_text().strip())
    except (OSError, ValueError):
        return None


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


def crosscheck_ligpargen(work, final_lmp, improper_style):
    """Whole route only: compare our file against LigParGen's own.

    On the whole route LigParGen wrote a LAMMPS file for this exact molecule, so
    there are two independent routes to the same answer -- its file, and ours
    (VMD topology + FF.txt lookup). Push its output through the same compressor
    and compare instance by instance.

    Returns (ok, detail) or None when the check does not apply.
    """
    raw = work / "whole.lammps.lmp"
    if not raw.is_file():
        return None
    opls = Path(__file__).resolve().parent.parent.parent / "opls-pipeline" / "scripts"
    merge, bench = opls / "06_index_merge.py", opls / "bench_whole_vs_fragmented.py"
    if not (merge.is_file() and bench.is_file()):
        return None

    tmp = work / ".xcheck"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    cleanup = tmp
    shutil.copy(raw, tmp / "whole.lmp")
    env = dict(os.environ, OPLS_OUTDIR=str(tmp), OPLS_PREFIX_NAME="XCK")
    r = subprocess.run(["python3", str(merge), "whole.lmp"],
                       cwd=tmp, env=env, capture_output=True, text=True)
    reduced = tmp / "lammps" / "whole_reduced.lmp"
    if r.returncode != 0 or not reduced.is_file():
        return (None, "could not compress LigParGen's output for comparison")

    # The comparator exits non-zero when it finds mismatches, which is the very
    # thing being asked about -- so judge it by whether it printed counts, not by
    # its exit code.
    r = subprocess.run(["python3", str(bench), "--whole", str(reduced),
                        "--fragmented", str(final_lmp)], capture_output=True, text=True)

    per = {m[0]: (int(m[1]), int(m[2])) for m in re.findall(
        r"^(ATOM|BOND|ANGLE|DIHEDRAL|IMPROPER)_MISMATCH: (\d+)/(\d+)", r.stdout, re.M)}
    if not per:
        return (None, "the comparator printed no per-section counts")

    # Impropers are only comparable when they were not deliberately replaced:
    # LigParGen writes cvff, and the harmonic option overrides it on purpose.
    kinds = ["ATOM", "BOND", "ANGLE", "DIHEDRAL"]
    if improper_style == "cvff":
        kinds.append("IMPROPER")
    bad = {k: per[k] for k in kinds if k in per and per[k][0] != 0}
    tot = sum(per[k][1] for k in kinds if k in per)
    if bad:
        return (False, "differs from LigParGen's own output: "
                       + ", ".join(f"{v[0]}/{v[1]} {k.lower()}s" for k, v in bad.items()))
    shutil.rmtree(cleanup, ignore_errors=True)
    note = "" if improper_style == "cvff" else " (impropers excluded: style overridden)"
    return (True, f"identical to LigParGen's own output, {tot} instances{note}")


def verify(outdir):
    outdir = Path(outdir)
    work = outdir / "work"
    plan = json.loads((outdir / ".job" / "plan.json").read_text())
    expect = plan["structure"]["atoms"]
    final = work / "final.lmp"

    checks = []      # (label, ok, detail)
    checks_charge = CHARGE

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

    # 2. sections. Which ones a file must have depends on the molecule: a 3-atom
    #    molecule has no dihedral (that needs a 4-atom path) and no improper (that
    #    needs an atom with three neighbours), so demanding all eleven fails a
    #    perfectly good water. The header declares the counts; a section is
    #    required exactly when its count is non-zero.
    #
    #    A count of zero is not taken on trust -- check 2b below compares the
    #    impropers actually present against what the topology says there should
    #    be, so a section silently lost cannot pass as "this molecule has none".
    counts = {}
    for kind in ("bonds", "angles", "dihedrals", "impropers"):
        m = re.search(rf"^\s*(\d+)\s+{kind}\s*$", text, re.M)
        counts[kind] = int(m.group(1)) if m else 0
    required = ["Masses", "Pair Coeffs", "Atoms"]
    for kind, pair in (("bonds", ("Bond Coeffs", "Bonds")),
                       ("angles", ("Angle Coeffs", "Angles")),
                       ("dihedrals", ("Dihedral Coeffs", "Dihedrals")),
                       ("impropers", ("Improper Coeffs", "Impropers"))):
        if counts[kind]:
            required.extend(pair)
    missing = [s for s in required if not section_present(text, s)]
    absent = [k for k, v in counts.items() if not v]
    add("sections", not missing,
        (f"all {len(required)} present"
         + (f"; no {', '.join(absent)} in this molecule" if absent else ""))
        if not missing else "MISSING: " + ", ".join(missing))

    # 2b. the improper count must be what the structure implies. An improper needs
    #     a central atom with exactly three neighbours, so those atoms count them.
    #
    #     Derived from the structure this file was made from, not from a number
    #     stored at plan time: a polymer run parameterizes a short basis first and
    #     verifies that, then verifies the full chain, and the two have different
    #     counts. A stored number describes only one of them.
    expect_imp = None
    st = (plan.get("structure") or {}).get("path")
    if st and Path(st).is_file() and Path(st).suffix.lower() == ".mol2":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import plan as planmod
        expect_imp = planmod.improper_sites(st)
    if expect_imp is not None:
        add("improper count", counts["impropers"] == expect_imp,
            f"{counts['impropers']} present, {expect_imp} implied by the topology")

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

    # 4. charges (lib/check_charges.py): the molecule adds up to its net formal charge within 0.001 e, H positive,
    #    O negative, F negative. Per-fragment CM1A-LBCC leaves a leftover; that is the user's call (exit 10).
    netq = net_formal_charge(outdir)
    res = check_charges.check(str(final), netq if netq is not None else 0)
    for label, status, detail in res["items"]:
        add(f"charges: {label}", status in ("ok", "warn"),
            ("warning: " if status == "warn" else "") + detail
            + (" (net formal charge not known; 0 assumed)" if label == "system total" and netq is None else ""))
    checks_charge["total"], checks_charge["expected"] = res["total"], netq if netq is not None else 0

    # 5. misses
    # 12_stitch_v2.py writes "R=<n>", then one "<kind> misses (N):" header per
    # section, then one "<kind> inconsistencies (N):" header per section, each
    # followed by up to 100/50 sample items. Counting non-blank lines therefore
    # counts 11 headers as instances, truncates at the sample cap, and folds
    # inconsistencies -- which the stitcher resolved -- into the zero-filled
    # total. Read the counts out of the "misses" headers instead.
    misses = work / "final.lmp.MISSES.txt"
    n_miss = 0
    if misses.is_file():
        n_miss = sum(int(m) for m in
                     re.findall(r"^\S+ misses \((\d+)\):", misses.read_text(), re.M))
    add("no missed instances", not misses.is_file(),
        "no MISSES file" if not misses.is_file()
        else f"final.lmp.MISSES.txt reports {n_miss} zero-filled instance(s) — "
             f"those terms carry no force field and are physically meaningless")

    # 5b. LAMMPS refuses to read a data file whose atoms sit outside the box.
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

    # 6. improper_style harmonic takes atom I as the centre, so every quadruplet's
    #    first atom must be bonded to the other three. Read that off the Bonds
    #    section rather than trusting a log line from the step that sets it.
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

    # 7. whole route only: an independent comparison against the source
    # Only when LigParGen produced this very molecule. A chain assembled from a
    # stored basis was never given to it, so there is nothing to compare against.
    if plan.get("route") == "whole" and not plan.get("from_bundle"):
        xc = crosscheck_ligpargen(work, final, plan.get("improper_style", "harmonic"))
        if xc is not None:
            ok, detail = xc
            if ok is None:
                print(f"  (cross-check skipped: {detail})")
            else:
                add("matches LigParGen", ok, detail)

    return checks, all(c[1] for c in checks)


CHARGE = {}


def leftover_only(checks):
    """True when every failed check is a charge total and the miss is a leftover (at most MAX_LEFTOVER)"""
    failed = [c[0] for c in checks if not c[1]]
    if not failed or any(f not in ("charges: molecule totals", "charges: system total") for f in failed):
        return False
    return "total" in CHARGE and abs(CHARGE["total"] - CHARGE["expected"]) <= MAX_LEFTOVER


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
    left = not ok and leftover_only(checks)
    print(f"VERDICT: {'PASS' if ok else ('NEEDS_DECISION' if left else 'FAIL')}")
    for label, good, detail in checks:
        print(f"  {label:<{width}}  {'ok  ' if good else 'FAIL'}  {detail}")

    if left:
        q, n = CHARGE["total"], CHARGE["expected"]
        n_atoms = sum(1 for f in iter_section(Path(outdir, "work", "final.lmp").read_text(), "Atoms") if len(f) >= 7)
        (Path(outdir) / ".job" / "charge_leftover").write_text(f"{q:+.4f} {n} {n_atoms}\n")
        print("")
        route = json.loads((Path(outdir) / ".job" / "plan.json").read_text()).get("route")
        print(f"NEED: final.lmp adds up to {q:+.4f} e, but the molecule's net formal charge is {n} e: a leftover of "
              f"{q - n:+.4f} e from the {'stand-ins' if route == 'standin' else 'fragmented route'}.")
        print(f"NEED: Spread it evenly over all {n_atoms} atoms ({(n - q) / n_atoms:+.6f} e each) so the molecule "
              f"adds up to exactly {n} e? (yes = spread it / no = keep it; the outputs are then not usable as "
              f"they are)")
        print(f"On yes: opls.sh neutralize {Path(outdir).resolve()}")
        print("Outputs kept in work/ (not quarantined) until the user decides.")
        return 10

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
