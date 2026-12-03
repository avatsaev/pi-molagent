#!/usr/bin/env python3
"""finish.py -- the end of a forcefield-opls run.

  finish.py verify <outdir>   the checks of work/final.lmp. Exit 0 PASS, 1 FAIL (outputs renamed
                              *.QUARANTINE), 2 usage, 10 NEEDS_DECISION: the only failure is a
                              charge leftover of at most 0.5 e; .job/charge_leftover holds the numbers
  finish.py tidy <outdir>     after a PASS: final.lmp at the top, the rest in details/, work/ removed
  finish.py report <outdir>   write details/REPORT.md from what is on disk, on success and failure
  finish.py bench --whole <a.lmp> --fragmented <b.lmp> [--tolerance T] [--detailed]
                              compare two LAMMPS data files instance by instance
  finish.py charge <file.lmp> <formal charge> <label>
                              exit 0 when the charges of <file.lmp> add up to the formal charge within
                              0.001 e, 1 when not (both numbers printed, <label> first), 2 usage
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
import importlib.util

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "lib"))
import check_charges  # noqa: E402
sys.path.insert(0, str(HERE.parents[1] / "structure-convert" / "scripts"))
from molio import lammps_full  # noqa: E402
_spec = importlib.util.spec_from_file_location("stitch", HERE / "12_stitch_v2.py")
stitch = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(stitch)
sys.path.insert(0, str(HERE))
from ff_steps import IMPROPER_OPTIONS, IMPROPER_OLD  # noqa: E402


# ============================================================================
# improper energies: LAMMPS's improper_cvff.cpp and improper_harmonic.cpp (patch_7Feb2024), the angle about the
# hinge (atoms 2-3), the same guards of sin theta
# ============================================================================

def imp_cos(x1, x2, x3, x4, style):
    """c = cos(phi) of LAMMPS's improper compute for atoms 1..4 (positions), clamped to [-1, 1]."""
    sub = lambda a, b: (a[0] - b[0], a[1] - b[1], a[2] - b[2])
    dot = lambda a, b: a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
    vb1, vb2, vb3 = sub(x1, x2), sub(x3, x2), sub(x4, x3)
    if style == "cvff":
        c0 = dot(vb1, vb3) / (dot(vb1, vb1) ** 0.5 * dot(vb3, vb3) ** 0.5)
        c1 = dot(vb1, vb2) / (dot(vb1, vb1) ** 0.5 * dot(vb2, vb2) ** 0.5)
        c2 = -dot(vb2, vb3) / (dot(vb2, vb2) ** 0.5 * dot(vb3, vb3) ** 0.5)
        s1, s2 = max(max(1.0 - c1 * c1, 0.0) ** 0.5, 0.001), max(max(1.0 - c2 * c2, 0.0) ** 0.5, 0.001)
        c = (c0 + c1 * c2) / (s1 * s2)
    else:
        r1, r2, r3 = (1.0 / dot(v, v) ** 0.5 for v in (vb1, vb2, vb3))
        c0 = dot(vb1, vb3) * r1 * r3
        c1 = dot(vb1, vb2) * r1 * r2
        c2 = -dot(vb3, vb2) * r3 * r2
        s1, s2 = max(1.0 - c1 * c1, 0.001), max(1.0 - c2 * c2, 0.001)
        c = (c1 * c2 + c0) * (1.0 / s1 * 1.0 / s2) ** 0.5
    return max(-1.0, min(1.0, c))


def imp_energy(style, coef, xs):
    """One improper's energy: cvff K [1 + d cos(n phi)] (n = 2), harmonic K (phi - chi0)^2."""
    import math
    c = imp_cos(*xs, style)
    if style == "cvff":
        k, d, n = float(coef[0]), int(float(coef[1])), int(float(coef[2]))
        if n != 2:
            return k * (1.0 + d * math.cos(n * math.acos(c)))
        p = 2.0 * c * c
        return k * (2.0 - p if d == -1 else p)
    return float(coef[0]) * (math.acos(c) - math.radians(float(coef[1]))) ** 2


def improper_option(plan, final_lmp):
    """The improper option of a run: plan.json's, else the option final.lmp names in its comment line after the
    title, else None. SystemExit(2) with one ERROR line for the value harmonic, which names two options."""
    opt = plan.get("improper_style")
    if opt is None and Path(final_lmp).is_file():
        head = Path(final_lmp).read_text(errors="replace").split("\n", 2)[1:2]
        m = re.match(r"# forcefield-opls improper option: (\S+)", head[0] if head else "")
        opt = m.group(1) if m else None
    if opt == "harmonic":
        print(f"ERROR: {IMPROPER_OLD}", file=sys.stderr)
        raise SystemExit(2)
    return opt


# ============================================================================
# verify_final.py: verify_final.py <outdir>
# ============================================================================

verify_DELIVERABLES = ["final.lmp", "final.mol2", "final.data", "final.FF.txt"]

verify_MAX_LEFTOVER = 0.5      # e; a larger miss is an error in the charges, not a leftover

def verify_net_formal_charge(outdir):
    """the identity check's net formal charge (.job/net_charge), or None"""
    p = Path(outdir) / ".job" / "net_charge"
    try:
        return int(p.read_text().strip())
    except (OSError, ValueError):
        return None

def verify_crosscheck_ligpargen(work, final_lmp, improper_style):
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
    opls = Path(__file__).resolve().parent
    merge, bench = opls / "06_index_merge.py", opls / "finish.py"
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
    r = subprocess.run(["python3", str(bench), "bench", "--whole", str(reduced),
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
    note = ("" if improper_style == "cvff" else
            " (impropers compared by their order and energy below)" if improper_style == "harmonic-converted" else
            " (impropers excluded: custom optimized parametrization)")
    return (True, f"identical to LigParGen's own output, {tot} instances{note}")


def dih_cos(x1, x2, x3, x4):
    """cos(phi) of LAMMPS's dihedral computes (vb1 = x1 - x2, vb2m = x2 - x3, vb3 = x4 - x3; a = vb1 x vb2m,
    b = vb3 x vb2m): trans 180 degrees, cos -1."""
    sub = lambda a, b: (a[0] - b[0], a[1] - b[1], a[2] - b[2])
    cross = lambda a, b: (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    dot = lambda a, b: a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
    vb1, vb2m, vb3 = sub(x1, x2), sub(x2, x3), sub(x4, x3)
    a, b = cross(vb1, vb2m), cross(vb3, vb2m)
    return max(-1.0, min(1.0, dot(a, b) / (dot(a, a) * dot(b, b)) ** 0.5))


def dih_energy(style, coef, xs):
    """nharmonic sum A_i cos^(i-1) phi (coef: n A_1..A_n); opls (LigParGen's) 1/2 [K1 (1 + cos phi) + K2 (1 - cos 2
    phi) + K3 (1 + cos 3 phi) + K4 (1 - cos 4 phi)]."""
    c = dih_cos(*xs)
    if style == "nharmonic":
        return sum(float(a) * c ** i for i, a in enumerate(coef[1:1 + int(float(coef[0]))]))
    k = [float(v) for v in coef[:4]] + [0.0] * (4 - len(coef[:4]))
    c2, c3, c4 = 2 * c * c - 1, 4 * c ** 3 - 3 * c, 8 * c ** 4 - 8 * c * c + 1
    return 0.5 * (k[0] * (1 + c) + k[1] * (1 - c2) + k[2] * (1 + c3) + k[3] * (1 - c4))


def verify_moved(xyz, step=0.05, seed=12345):
    """Every atom moved <step> A in a fixed pseudo-random direction (one direction per atom, by atom id order)."""
    import random
    rnd, out = random.Random(seed), {}
    for i in sorted(xyz):
        v = [rnd.gauss(0.0, 1.0) for _ in range(3)]
        n = sum(t * t for t in v) ** 0.5
        out[i] = tuple(p + step * t / n for p, t in zip(xyz[i], v))
    return out


def verify_ligpargen_terms(work, final_lmp, option):
    """Whole route: final.lmp's dihedral and improper terms against LigParGen's own file of the molecule, term by
    term (its atoms mapped by coordinates), at final.lmp's coordinates and at a copy with every atom moved 0.05 A in
    a fixed pseudo-random direction, as a coefficient written in another form can agree at one geometry only.
    Dihedrals: final.lmp's nharmonic against LigParGen's OPLS, reported (a difference is a warning). Impropers: cvff
    on LigParGen's hinge (atoms 2-3) against LigParGen's; harmonic-converted against the conversion of LigParGen's;
    harmonic-optimized's are not LigParGen's and are left out. Returns (impropers ok, [dihedral detail, improper
    detail]) or None when LigParGen's file is not there."""
    raw = work / "whole.lammps.lmp"
    if not raw.is_file():
        return None
    import finalize
    L, F = lammps_full.read(raw), lammps_full.read(final_lmp)
    xyz = {a.id: (a.x, a.y, a.z) for a in F.atoms}
    geoms = (xyz, verify_moved(xyz))
    m = finalize.lpg_atom_map(L, F)[0]
    tol = lambda a, b: abs(a - b) <= 1e-6 + 1e-9 * abs(b)
    out, ok = [], True
    # dihedrals
    lco = {int(t): r.partition("#")[0].split() for t, r in L.coeffs("Dihedral Coeffs")}
    fco = {int(t): r.partition("#")[0].split() for t, r in F.coeffs("Dihedral Coeffs")}
    lpg = {}
    for _, t, ids, _ in L.rows("Dihedrals"):
        if all(i in m for i in ids):
            q = tuple(m[i] for i in ids)
            lpg[min(q, q[::-1])] = lco[int(t)]
    both, worst, tot, bad, k4 = 0, [0.0, 0.0], [[0.0, 0.0], [0.0, 0.0]], 0, 0
    for _, t, ids, _ in F.rows("Dihedrals"):
        q = tuple(ids)
        key = min(q, q[::-1])
        if key not in lpg:
            continue
        both += 1
        differs = False
        for g, X in enumerate(geoms):
            ef = dih_energy("nharmonic", fco[int(t)], [X[i] for i in ids])
            el = dih_energy("opls", lpg[key], [X[i] for i in key])
            worst[g] = max(worst[g], abs(ef - el))
            tot[g][0] += ef
            tot[g][1] += el
            differs = differs or not tol(ef, el)
        bad += differs
        k4 += differs and len(lpg[key]) > 3 and float(lpg[key][3]) != 0.0
    n_f = len(F.rows("Dihedrals"))
    dih = (f"dihedrals {both} of {n_f} (LigParGen {len(lpg)}): max |dE| {worst[0]:.1e} kcal/mol at final.lmp's "
           f"coordinates, {worst[1]:.1e} moved 0.05 A (E_dih {tot[0][0]:.6f} against {tot[0][1]:.6f}; "
           f"moved {tot[1][0]:.6f} against {tot[1][1]:.6f})")
    if bad or not both == n_f == len(lpg):
        dih = (f"warning: {bad} of {both} dihedrals differ from LigParGen's"
               + (f", {k4} of them with LigParGen's K4 (its cos^4 term, which the 4-term nharmonic line does not "
                  f"carry)" if k4 else "") + "; " + dih)
    out.append(dih)
    # impropers
    n_imp = len(F.rows("Impropers"))
    if option in ("cvff", "harmonic-converted") and n_imp:
        lco = {int(t): r.partition("#")[0].split() for t, r in L.coeffs("Improper Coeffs")}
        fco = {int(t): r.partition("#")[0].split() for t, r in F.coeffs("Improper Coeffs")}
        bonded = {frozenset(ids) for _, _, ids, _ in F.rows("Bonds")}
        lpg = {}
        for _, t, ids, _ in L.rows("Impropers"):
            if all(i in m for i in ids):
                lpg[frozenset(m[i] for i in ids)] = ([m[i] for i in ids], lco[int(t)])
        style = IMPROPER_OPTIONS[option][0]
        hinge_bad, both, worst, tot, seen = [], 0, [0.0, 0.0], [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]], set()
        for rid, t, ids, _ in F.rows("Impropers"):
            key = frozenset(ids)
            if key not in lpg:
                continue
            both += 1
            seen.add(key)
            order, kdn = lpg[key]
            if {ids[1], ids[2]} != {order[1], order[2]}:
                hinge_bad.append(rid)
            centre = [x for x in order if all(frozenset((x, y)) in bonded for y in order if y != x)]
            chi0 = 180.0 if centre and order.index(centre[0]) in (1, 2) else 0.0
            for g, X in enumerate(geoms):
                ef = imp_energy(style, fco[int(t)], [X[i] for i in ids])
                ec = imp_energy("cvff", kdn, [X[i] for i in order])
                ew = ec if option == "cvff" else imp_energy(
                    "harmonic", (float(kdn[0]) * int(float(kdn[2])) ** 2 / 2.0, chi0), [X[i] for i in order])
                worst[g] = max(worst[g], abs(ef - ew))
                tot[g][0] += ef
                tot[g][1] += ew
                tot[g][2] += ec
                ok = ok and tol(ef, ew)
        ok = ok and not hinge_bad
        what = "LigParGen's" if option == "cvff" else "the conversion of LigParGen's"
        out.append((f"impropers {both} of {n_imp} on LigParGen's hinge" if not hinge_bad else
                    f"impropers: {len(hinge_bad)} of {both} NOT on LigParGen's hinge (first id {hinge_bad[0]})")
                   + f" ({n_imp - both} VMD only, {len(set(lpg) - seen)} LigParGen only): max |dE| {worst[0]:.1e}, "
                   f"{worst[1]:.1e} moved; E_imp {tot[0][0]:.6f} against {what} {tot[0][1]:.6f}"
                   + (f" (LigParGen's cvff {tot[0][2]:.6f}; moved {tot[1][0]:.6f} against {tot[1][2]:.6f})"
                      if option != "cvff" else f", moved {tot[1][0]:.6f} against {tot[1][1]:.6f}"))
    return ok, out


def verify_verify(outdir):
    outdir = Path(outdir)
    work = outdir / "work"
    plan = json.loads((outdir / ".job" / "plan.json").read_text())
    expect = plan["structure"]["atoms"]
    final = work / "final.lmp"

    checks = []      # (label, ok, detail)
    checks_charge = verify_CHARGE

    def add(label, ok, detail):
        checks.append((label, bool(ok), detail))

    if not final.is_file():
        add("final.lmp exists", False, "missing — the finalize step produced nothing")
        return checks, False
    try:
        d = lammps_full.read(final)
    except (lammps_full.DataError, ValueError) as e:
        add("final.lmp reads as atom_style full", False, str(e))
        return checks, False

    # 1. atom count
    got = d.header.get("atoms", -1)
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
    counts = {kind: d.header.get(kind, 0) for kind in ("bonds", "angles", "dihedrals", "impropers")}
    required = ["Masses", "Pair Coeffs", "Atoms"]
    for kind, pair in (("bonds", ("Bond Coeffs", "Bonds")),
                       ("angles", ("Angle Coeffs", "Angles")),
                       ("dihedrals", ("Dihedral Coeffs", "Dihedrals")),
                       ("impropers", ("Improper Coeffs", "Impropers"))):
        if counts[kind]:
            required.extend(pair)
    missing = [s for s in required if s != "Atoms" and s not in d.sections]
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
        import opls_plan as planmod
        expect_imp = planmod.improper_sites(st)
    if expect_imp is not None:
        add("improper count", counts["impropers"] == expect_imp,
            f"{counts['impropers']} present, {expect_imp} implied by the topology")

    # 3. masses. A mass of exactly 12.000 means VMD's isotope-rounded value
    #    survived and the LigParGen atomic weights were never applied.
    bad_mass = []
    for tid, rest in d.coeffs("Masses"):
        f = rest.partition("#")[0].split()
        if f:
            try:
                if abs(float(f[0]) - 12.000) < 1e-9:
                    bad_mass.append(tid)
            except ValueError:
                pass
    add("masses", not bad_mass,
        "no isotope-rounded values" if not bad_mass
        else f"type(s) {', '.join(bad_mass)} have mass exactly 12.000 (carbon must be 12.011)")

    # 4. charges (lib/check_charges.py): the molecule adds up to its net formal charge within 0.001 e, H positive,
    #    O negative, F negative. Per-fragment CM1A-LBCC leaves a leftover; that is the user's call (exit 10).
    netq = verify_net_formal_charge(outdir)
    res = check_charges.check(str(final), netq if netq is not None else 0, ask_h=False)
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
    bounds = {ax: tuple(d.box[f"{ax}lo {ax}hi"][:2]) for ax in "xyz" if f"{ax}lo {ax}hi" in d.box}
    outside = 0
    if len(bounds) == 3:
        for a in d.atoms:
            if any(not (bounds[ax][0] <= v <= bounds[ax][1]) for ax, v in zip("xyz", (a.x, a.y, a.z))):
                outside += 1
    add("box contains atoms", len(bounds) == 3 and outside == 0,
        "all atoms inside the declared box" if len(bounds) == 3 and outside == 0
        else (f"{outside} atom(s) outside the box — LAMMPS will refuse to read this"
              if len(bounds) == 3 else "no box bounds found in the file"))

    # 6. the centre of every improper, the atom bonded to the other three, read off the Bonds section. LAMMPS
    #    folds an improper about atoms 2-3 (the hinge): harmonic-optimized has the centre at position 1 (its chi0 0
    #    is flat for a hinge of two neighbours); cvff and harmonic-converted have LigParGen's order, the centre on
    #    the hinge, and harmonic-converted's chi0 must be the flat value of its hinge (180 on it, 0 off it).
    option = improper_option(plan, final)
    bonded = {frozenset(ids) for _, _, ids, _ in d.rows("Bonds")}
    impropers = d.rows("Impropers")
    icoef = {t: rest.partition("#")[0].split() for t, rest in d.coeffs("Improper Coeffs")}
    bad_imp, n_imp, where = [], len(impropers), {}
    for rid, t, ids, _ in impropers:
        c = [k for k, a in enumerate(ids) if all(frozenset((a, x)) in bonded for x in ids if x != a)]
        k = c[0] if len(c) == 1 else None
        where[rid] = k
        if option in ("cvff", "harmonic-converted"):
            flat = 180.0 if k in (1, 2) else 0.0
            ok = k is not None and (option == "cvff" or float(icoef[t][1]) == flat)
        else:
            ok = k == 0
        if not ok:
            bad_imp.append(rid)
    on_hinge = sum(1 for k in where.values() if k in (1, 2))
    if option in ("cvff", "harmonic-converted"):
        add("improper centres", not bad_imp,
            (f"all {n_imp} have a central atom: {on_hinge} on the hinge (position 2 or 3, LigParGen's order), "
             f"{n_imp - on_hinge} at position 1 or 4" + (", every chi0 the flat value of its hinge"
                                                         if option == "harmonic-converted" else ""))
            if not bad_imp else
            f"{len(bad_imp)} of {n_imp} impropers have no central atom"
            + (" or a chi0 that is not the flat value of their hinge (180 with the centre at position 2 or 3, "
               "0 at 1 or 4)" if option == "harmonic-converted" else "")
            + f" (first offending id: {bad_imp[0]})")
    else:
        add("improper centres", not bad_imp,
            f"all {n_imp} have the central atom at position 1"
            if not bad_imp else
            f"{len(bad_imp)} of {n_imp} impropers do NOT have their central atom at "
            f"position 1 (first offending id: {bad_imp[0]}) — wrong physics under improper_style harmonic with "
            f"chi0 = 0, which is flat only for a hinge of two neighbours")

    # Duplicate impropers: same four atoms listed twice is double-counted energy.
    seen, dup = set(), 0
    for _, _, ids, _ in impropers:
        k = (ids[0], frozenset(ids[1:]))
        if k in seen:
            dup += 1
        seen.add(k)
    add("no duplicate impropers", dup == 0,
        "none" if dup == 0 else f"{dup} duplicate quadruplet(s) — energy double-counted")

    # 7. whole route only: an independent comparison against the source
    # Only when LigParGen produced this very molecule. A chain assembled from a
    # stored basis was never given to it, so there is nothing to compare against.
    if plan.get("route") == "whole" and not plan.get("from_bundle"):
        xc = verify_crosscheck_ligpargen(work, final, option)
        if xc is not None:
            ok, detail = xc
            if ok is None:
                print(f"  (cross-check skipped: {detail})")
            else:
                add("matches LigParGen", ok, detail)
        xt = verify_ligpargen_terms(work, final, option)
        if xt is not None:
            ok, parts = xt
            add("LigParGen's dihedrals", True, parts[0])
            if len(parts) > 1:
                add("LigParGen's impropers", ok, parts[1])

    return checks, all(c[1] for c in checks)

verify_CHARGE = {}

def verify_leftover_only(checks):
    """True when every failed check is a charge total and the miss is a leftover (at most MAX_LEFTOVER)"""
    failed = [c[0] for c in checks if not c[1]]
    if not failed or any(f not in ("charges: molecule totals", "charges: system total") for f in failed):
        return False
    return "total" in verify_CHARGE and abs(verify_CHARGE["total"] - verify_CHARGE["expected"]) <= verify_MAX_LEFTOVER

def verify_quarantine(outdir):
    work = Path(outdir) / "work"
    moved = []
    for name in verify_DELIVERABLES:
        p = work / name
        if p.is_file():
            q = p.with_suffix(p.suffix + ".QUARANTINE")
            p.rename(q)
            moved.append(q.name)
    return moved

def verify_main():
    if len(sys.argv) != 2:
        print(__doc__.strip().split("\n\n")[0], file=sys.stderr)
        return 2
    outdir = sys.argv[1]
    try:
        checks, ok = verify_verify(outdir)
    except SystemExit as e:
        return e.code

    width = max(len(c[0]) for c in checks)
    left = not ok and verify_leftover_only(checks)
    print(f"VERDICT: {'PASS' if ok else ('NEEDS_DECISION' if left else 'FAIL')}")
    for label, good, detail in checks:
        print(f"  {label:<{width}}  {'ok  ' if good else 'FAIL'}  {detail}")

    if left:
        q, n = verify_CHARGE["total"], verify_CHARGE["expected"]
        n_atoms = len(lammps_full.read(Path(outdir, "work", "final.lmp")).atoms)
        (Path(outdir) / ".job" / "charge_leftover").write_text(f"{q:+.4f} {n} {n_atoms}\n")
        print("")
        plan = json.loads((Path(outdir) / ".job" / "plan.json").read_text())
        route = plan.get("route")
        source = ("the stored basis of this polymer" if plan.get("from_bundle") else
                  {"standin": "the stand-ins", "fragmented": "the fragmented route",
                   "whole": "the whole-molecule run"}.get(route, f"the {route} route"))
        print(f"NEED: final.lmp adds up to {q:+.4f} e, but the molecule's net formal charge is {n} e: a leftover of "
              f"{q - n:+.4f} e from {source}.")
        print(f"NEED: Spread it evenly over all {n_atoms} atoms ({(n - q) / n_atoms:+.6f} e each) so the molecule "
              f"adds up to exactly {n} e? (yes = spread it / no = keep it; the outputs are then not usable as "
              f"they are)")
        print(f"On yes: opls.sh neutralize {Path(outdir).resolve()}")
        print("Outputs kept in work/ (not quarantined) until the user decides.")
        return 10

    if not ok:
        moved = verify_quarantine(outdir)
        print("")
        print("Outputs quarantined; they are NOT a usable force field:")
        for m in moved:
            print(f"  work/{m}")
        print("Do not hand these to the user as finished, and do not hand-edit them.")
    return 0 if ok else 1


# ============================================================================
# tidy.py: tidy.py <outdir>
# ============================================================================

tidy_DELIVERABLES = ["final.lmp", "final.mol2", "final.FF.txt"]

def tidy_main():
    if len(sys.argv) != 2:
        print(__doc__.strip().split("\n\n")[0], file=sys.stderr)
        return 2
    out = Path(sys.argv[1]).resolve()
    # The force field sits at the top. Everything else -- the mol2 and FF.txt it
    # came with, the input it was made from, every log -- goes into one folder
    # beside it, so the directory is the answer plus one place to look.
    work, logs, jobd = out / "work", out / "details" / "logs", out / ".job"
    ff, inp = out, out / "details" / "input"
    plan_path = out / ".job" / "plan.json"

    if not work.is_dir():
        print("nothing to tidy: no work/ directory")
        return 0
    missing = [d for d in tidy_DELIVERABLES if not (work / d).is_file()]
    if missing:
        print(f"refusing to tidy: {', '.join(missing)} not in work/", file=sys.stderr)
        return 3

    plan = json.loads(plan_path.read_text()) if plan_path.is_file() else {}
    ff.mkdir(exist_ok=True)
    inp.mkdir(parents=True, exist_ok=True)
    logs.mkdir(parents=True, exist_ok=True)

    # final.lmp is what was asked for; it sits at the top on its own. final.mol2
    # and final.FF.txt are how it was made, and go with the rest.
    shutil.move(str(work / "final.lmp"), str(ff / "final.lmp"))
    option = plan.get("improper_style")
    wrote_settings = option in IMPROPER_OPTIONS and lammps_full.read(ff / "final.lmp").rows("Impropers")
    if wrote_settings:
        # lammps-run reads settings.lammps beside a data file: its improper_style replaces molagent.json's
        (ff / "settings.lammps").write_text(
            f"# forcefield-opls improper option: {option} ({IMPROPER_OPTIONS[option][1]})\n"
            f"# the improper_style the coefficients of final.lmp are for; lammps-run reads this file beside it\n"
            f"improper_style {IMPROPER_OPTIONS[option][0]}\n")
    for d in tidy_DELIVERABLES:
        if d != "final.lmp" and (work / d).is_file():
            shutil.move(str(work / d), str(inp.parent / d))

    # On the whole route LigParGen ran on the molecule itself, so its output is a
    # ready-made export of it in nine other formats. On the fragmented route the
    # same files describe fragments, which is why they are only kept here.
    kept_lpg = 0
    if plan.get("route") == "whole":
        src = work / ".ligpargen_work" / "whole"
        if src.is_dir():
            lpg = inp.parent / "ligpargen"
            lpg.mkdir(exist_ok=True)
            stem = plan.get("molname") or "molecule"
            for f in sorted(src.iterdir()):
                if not f.is_file():
                    continue
                # "whole" is LigParGen's internal name for the single-molecule
                # run. Nothing inside the files refers to it, so renaming to the
                # molecule's name is safe and makes the directory self-explanatory.
                shutil.move(str(f), str(lpg / f.name.replace("whole", stem, 1)))
                kept_lpg += 1

    # the structure that was actually parameterized, plus prep's converted file
    #
    # plan.json stores an ABSOLUTE path, which is only inside this directory if
    # the plan was made here. A plan copied from elsewhere points at the original
    # run, and moving that file would reach outside the directory being tidied
    # and damage another run. Nothing outside `out` is ever touched.
    kept_inputs = []
    struct = plan.get("structure", {}).get("path")
    if struct:
        sp = Path(struct)
        inside = out in sp.parents
        if sp.is_file() and inside:
            dest = inp / sp.name
            shutil.move(str(sp), str(dest))
            kept_inputs.append(dest)
            plan.setdefault("structure", {})["path"] = str(dest)
        elif sp.is_file():
            print(f"  not touching {sp}: outside {out}", file=sys.stderr)
    prep_mol2 = (plan.get("provenance") or {}).get("prep")
    prepared = out / "prepared"
    if prepared.is_dir():
        for f in prepared.iterdir():
            if f.is_file() and not (inp / f.name).exists():
                shutil.move(str(f), str(inp / f.name))
                kept_inputs.append(inp / f.name)
        shutil.rmtree(prepared, ignore_errors=True)

    # every log in one place. The run writes into <outdir>/logs while it is going;
    # those move here too, or the directory it wrote into stays behind holding
    # them.
    run_logs = out / "logs"
    if run_logs.is_dir() and run_logs.resolve() != logs.resolve():
        for src in sorted(run_logs.iterdir()):
            if src.is_file():
                dest = logs / src.name
                if dest.exists():
                    dest = logs / f"run_{src.name}"
                shutil.move(str(src), str(dest))

    # every log of work/ but parameterized.log ("*.log" includes "*.vmd.log")
    for src in sorted(set(work.glob("*.log"))):
        if src.name == "parameterized.log":
            continue
        dest = logs / src.name
        if dest.exists():
            dest = logs / f"work_{src.name}"
        shutil.move(str(src), str(dest))
    slurm = work / ".slurm"
    if slurm.is_dir():
        for src in slurm.glob("*.log"):
            shutil.move(str(src), str(logs / f"ligpargen_job_{src.name}"))

    shutil.rmtree(work, ignore_errors=True)

    # scheduler plumbing: keep this run's, drop earlier attempts
    if jobd.is_dir():
        (jobd / "config.local.json").unlink(missing_ok=True)
        for kind, idfile in (("job", "jobid"), ("prep", "prep_jobid")):
            cur = (jobd / idfile).read_text().strip() if (jobd / idfile).is_file() else None
            for f in jobd.glob(f"{kind}_*"):
                stem = f.name[len(kind) + 1:].split(".")[0]
                if stem.isdigit() and stem != cur:
                    f.unlink()

    # nothing in plan.json may point at something that was removed
    if plan:
        plan.pop("workdir", None)
        plan.pop("design_json", None)
        for f in plan.get("fragments", []):
            f.pop("mol2", None)
        plan["forcefield_dir"] = str(ff)
        plan["tidied"] = True
        plan_path.write_text(json.dumps(plan, indent=2) + "\n")

    n = sum(1 for _ in out.rglob("*") if _.is_file())
    print(f"tidied: {n} files remain")
    for leftover in (out / "logs", out / "work", out / "forcefield", out / "input"):
        try:
            leftover.rmdir()
        except OSError:
            pass
    print("  final.lmp" + ("  settings.lammps" if wrote_settings else ""))
    print(f"  details/     {'  '.join(d for d in tidy_DELIVERABLES if d != 'final.lmp')}  input  logs")
    print(f"  input/       {'  '.join(p.name for p in kept_inputs) or '(none)'}")
    if kept_lpg:
        print(f"  ligpargen/   {kept_lpg} files — the molecule in every format LigParGen writes")
    print(f"  logs/        {sum(1 for _ in logs.iterdir())} files")
    return 0


# ============================================================================
# report.py: report.py <outdir>
# ============================================================================

def report_human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024

def report_tail(path, n=25):
    p = Path(path)
    if not p.is_file():
        return None
    lines = p.read_text(errors="replace").splitlines()
    return "\n".join(lines[-n:])

def report_improper_terms(logs, work):
    """The improper step's count line (its log fix_imp.log, or round_trip.log of a chain from a bundle), without the
    leading '# <step>: '."""
    for f in (logs / "fix_imp.log", work / "fix_imp.log", logs / "round_trip.log"):
        if f.is_file():
            for ln in f.read_text(errors="replace").splitlines():
                if ln.startswith(("# 17_ligpargen_impropers: ", "# 17_fix_improper_centers: ")):
                    return ln.split(": ", 1)[1]
    return None


def report_improper_notes(logs, work):
    """The NOTE lines of the improper step (harmonic-optimized on impropers LigParGen gives K = 0): imp_notes.log, or
    round_trip.log of a chain from a bundle."""
    for f in (logs / "imp_notes.log", work / "imp_notes.log", logs / "round_trip.log"):
        if f.is_file():
            notes = [ln.strip() for ln in f.read_text(errors="replace").splitlines() if ln.strip().startswith("NOTE:")]
            if notes or f.name == "imp_notes.log":
                return notes
    return []


def report_main():
    if len(sys.argv) != 2:
        print(__doc__.strip().split("\n\n")[0], file=sys.stderr)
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
      + (f"{IMPROPER_OPTIONS[_imp][1]} (improper_style {IMPROPER_OPTIONS[_imp][0]})" if _imp in IMPROPER_OPTIONS
         else "no atom in this molecule has exactly three neighbours, so there is no improper to define"
         if _imp == "none"
         else "names two options: plan again with harmonic-converted or harmonic-optimized"
         if _imp == "harmonic" else str(_imp))
      + " |")
    _terms = report_improper_terms(logs, work)
    if _terms:
        A(f"| improper terms | {_terms} |")
    _notes = report_improper_notes(logs, work)
    A(f"| BOSS opt level | {plan['opt']} |")
    A("")
    for n in _notes:
        A(f"{n}  ")
    if _notes:
        A("")

    if plan["route"] == "fragmented":
        A("### Fragments")
        A("")
        A("| fragment | atoms | cuts | resname | LigParGen output |")
        A("|---|---:|---:|---|---|")
        for f in plan["fragments"]:
            lmp = work / f"{f['name']}.lammps.lmp"
            got = (report_human(lmp.stat().st_size) if lmp.is_file()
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
            got = (report_human(lmp.stat().st_size) if lmp.is_file()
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
            rows.append(f"| `{p}` | {report_human(p.stat().st_size)} | **waiting for the charge decision** |")
        elif p.is_file():
            rows.append(f"| `{p}` | {report_human(p.stat().st_size)} | ok |")
        elif q.is_file():
            rows.append(f"| `{q}` | {report_human(q.stat().st_size)} | **QUARANTINED** |")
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
        A("Its coefficients are for pair_style lj/cut/coul/long, bond_style harmonic, "
          "angle_style harmonic, dihedral_style nharmonic and "
          + (f"improper_style {IMPROPER_OPTIONS[_imp][0]} (the option {_imp}; `settings.lammps` beside final.lmp "
             f"gives lammps-run that improper_style)" if _imp in IMPROPER_OPTIONS else "no impropers")
          + f". The charges are {plan['charge_model']}"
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
            t = report_tail(path)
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
                A(f"- `{f}` ({report_human(f.stat().st_size)})")
    A("")

    (outdir / "details").mkdir(exist_ok=True)
    (outdir / "details" / "REPORT.md").write_text("\n".join(L) + "\n")
    print(f"REPORT={outdir / 'details' / 'REPORT.md'}")
    return 0


# ============================================================================
# bench_whole_vs_fragmented.py: bench_whole_vs_fragmented.py — compare two LAMMPS data files
# ============================================================================

def bench_approx_equal(a, b, tol=1e-6):
    if a is None or b is None:
        return a == b
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        try:
            if abs(float(x) - float(y)) > tol:
                return False
        except (ValueError, TypeError):
            if x != y:
                return False
    return True

def bench_build_instance_coef_map(lmp, kind):
    """For each instance, return (canonical_atom_ids_tuple) → coef_tuple."""
    coeffs_key = {'bond': 'bond_coeffs', 'angle': 'angle_coeffs',
                  'dihedral': 'dihedral_coeffs', 'improper': 'improper_coeffs'}
    inst_key = {'bond': 'bonds', 'angle': 'angles',
                'dihedral': 'dihedrals', 'improper': 'impropers'}
    canon_fn = {'bond': stitch.canon_bond, 'angle': stitch.canon_angle,
                'dihedral': stitch.canon_dih, 'improper': stitch.canon_imp}
    out = {}
    for row in lmp[inst_key[kind]]:
        tid = row[0]
        atoms = row[1:]
        coef = lmp[coeffs_key[kind]].get(tid)
        out[canon_fn[kind](atoms)] = coef
    return out

def bench_build_atom_coef_map(lmp):
    """atom_id → (mass, pair_coef_tuple)."""
    out = {}
    for aid, a in lmp['atoms'].items():
        tid = a['type']
        mass = lmp['masses'].get(tid)
        pair = lmp['pair_coeffs'].get(tid)
        out[aid] = (mass, pair)
    return out

def bench_main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument('--whole', required=True)
    ap.add_argument('--fragmented', required=True)
    ap.add_argument('--tolerance', type=float, default=1e-6)
    ap.add_argument('--detailed', action='store_true')
    args = ap.parse_args()

    W = stitch.parse_lmp_full(args.whole)
    F = stitch.parse_lmp_full(args.fragmented)

    print(f"WHOLE: atoms={len(W['atoms'])} bonds={len(W['bonds'])} "
          f"angles={len(W['angles'])} dih={len(W['dihedrals'])} "
          f"imp={len(W['impropers'])}")
    print(f"FRAG : atoms={len(F['atoms'])} bonds={len(F['bonds'])} "
          f"angles={len(F['angles'])} dih={len(F['dihedrals'])} "
          f"imp={len(F['impropers'])}")

    # Counts first
    counts_ok = True
    for key in ['atoms', 'bonds', 'angles', 'dihedrals', 'impropers']:
        if len(W[key]) != len(F[key]):
            print(f"COUNT_MISMATCH: {key} whole={len(W[key])} frag={len(F[key])}")
            counts_ok = False

    # Atom-instance comparison
    wa = bench_build_atom_coef_map(W)
    fa = bench_build_atom_coef_map(F)
    atom_mismatch = 0
    for aid in wa:
        if aid not in fa:
            atom_mismatch += 1
            continue
        (wmass, wpair) = wa[aid]
        (fmass, fpair) = fa[aid]
        if not (bench_approx_equal((wmass,), (fmass,), args.tolerance) and
                bench_approx_equal(wpair, fpair, args.tolerance)):
            atom_mismatch += 1
            if args.detailed and atom_mismatch <= 3:
                print(f"  atom {aid}: whole=(m={wmass},p={wpair}) "
                      f"vs frag=(m={fmass},p={fpair})")
    print(f"ATOM_MISMATCH: {atom_mismatch}/{len(wa)}")

    # Bond/Angle/Dihedral/Improper instance comparison
    results = {'atoms': atom_mismatch}
    for kind in ['bond', 'angle', 'dihedral', 'improper']:
        w_inst = bench_build_instance_coef_map(W, kind)
        f_inst = bench_build_instance_coef_map(F, kind)
        mismatch = 0
        only_w = 0
        only_f = 0
        for k in w_inst:
            if k not in f_inst:
                only_w += 1
                continue
            if not bench_approx_equal(w_inst[k], f_inst[k], args.tolerance):
                mismatch += 1
                if args.detailed and mismatch <= 3:
                    print(f"  {kind} {k}: whole={w_inst[k]} frag={f_inst[k]}")
        for k in f_inst:
            if k not in w_inst:
                only_f += 1
        print(f"{kind.upper()}_MISMATCH: {mismatch}/{len(w_inst)}  "
              f"only_whole={only_w}  only_frag={only_f}")
        results[kind] = mismatch + only_w + only_f

    total = sum(results.values())
    print(f"TOTAL_INSTANCE_MISMATCHES={total}")
    sys.exit(0 if total == 0 and counts_ok else 1)


# ============================================================================
# charge: the charge total of one LigParGen output against its formal charge (each stand-in, each fragment)
# ============================================================================

def charge_main():
    if len(sys.argv) != 4:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    path, formal, label = sys.argv[1:4]
    try:
        q = int(formal)
    except ValueError:
        print(f"{label}: no formal charge to compare its charges with (given: '{formal}')")
        return 1
    try:
        total = sum(a.q for a in lammps_full.read(path).atoms)
    except (OSError, lammps_full.DataError, ValueError) as e:
        print(f"{label}: {path} does not read as a LAMMPS data file: {e}")
        return 1
    if abs(total - q) <= check_charges.MOL_TOL:
        print(f"{label}: LigParGen's charges add up to {total:+.4f} e, its formal charge {q} e")
        return 0
    print(f"{label}: LigParGen's charges add up to {total:+.4f} e, but its formal charge is {q} e")
    return 1


COMMANDS = {"verify": verify_main, "tidy": tidy_main, "report": report_main, "bench": bench_main,
            "charge": charge_main}


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(__doc__.strip(), file=sys.stderr)
        sys.exit(2)
    cmd = sys.argv.pop(1)
    sys.argv[0] = f"finish.py {cmd}"
    sys.exit(COMMANDS[cmd]())
