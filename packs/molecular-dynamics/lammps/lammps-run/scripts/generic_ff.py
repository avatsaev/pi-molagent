#!/usr/bin/env python3
"""
generic_ff.py <structure.mol2> <out.data> [--json <info.json>]

Write a LAMMPS data file carrying a deliberately crude force field, for cleaning
up a geometry.

This exists to break a circularity. A chain built by placing units geometrically
can end up with atoms on top of each other; a real force field cannot be computed
for such a structure, because parameterization perceives bonds from coordinates
and a fused pair breaks it. So the geometry has to be fixed first, and fixing it
needs *some* force field.

The topology is taken from the mol2 and is correct -- only the coordinates are
wrong. So bonds, angles and connectivity come straight from the file, and the
numbers attached to them are generic:

    bonds    harmonic, k = 300, r0 = the sum of the two atoms' covalent radii for
             the bond's order, from its mol2 bond type: 1 single, 2 double,
             3 triple, ar and am aromatic (the mean of the single and the double
             radius), any other type single (RADII)
    angles   harmonic, k = 50,  theta0 from hybridisation (sp3 109.5, sp2 120, sp 180)
    pair     lj/cut with UFF element parameters, no charges
    dihedrals, impropers   omitted -- they do not help separate overlapping atoms

**These numbers never reach a delivered force field**: the deck writes the
relaxed structure without them. Its coordinates go on, in results/relaxed.mol2:
forcefield-opls writes them into a chain's final.lmp and final.mol2, and on its
DEFERRED route parameterizes the relaxed chain itself; dft-charges-v2 starts its
Gaussian optimisation from them. So each bond is held at the length of its order.
"""

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
sys.path.insert(0, str(skill_dir("structure-convert") / "scripts"))
from molio import lammps_full  # noqa: E402
from molio.mol2_rows import rows as mol2_rows  # noqa: E402

# Covalent radii (angstrom) of a single, a double and a triple bond: P. Pyykko and M. Atsumi, Chem. Eur. J. 2009, 15,
# 186-197 (single) and 12770-12779 (double); P. Pyykko, S. Riedel and M. Patzschke, Chem. Eur. J. 2005, 11, 3511-3520
# (triple). H has a single-bond radius only.
RADII = {"H": (0.32, None, None), "B": (0.85, 0.78, 0.73), "C": (0.75, 0.67, 0.60), "N": (0.71, 0.60, 0.54),
         "O": (0.63, 0.57, 0.53), "F": (0.64, 0.59, 0.53), "SI": (1.16, 1.07, 1.02), "P": (1.11, 1.02, 0.94),
         "S": (1.03, 0.94, 0.95), "CL": (0.99, 0.95, 0.93), "BR": (1.14, 1.09, 1.10), "I": (1.33, 1.29, 1.25)}
# The order of a mol2 bond type; any other type (du, un, nc) is single.
ORDER = {"1": "single", "2": "double", "3": "triple", "ar": "aromatic", "am": "aromatic"}
MASS = {"H": 1.008, "B": 10.811, "C": 12.011, "N": 14.007, "O": 15.999,
        "F": 18.998, "SI": 28.086, "P": 30.974, "S": 32.06, "CL": 35.45,
        "BR": 79.904, "I": 126.904}
# UFF: x is the distance at the LJ minimum, D the well depth (kcal/mol).
UFF = {"H": (2.886, 0.044), "B": (4.083, 0.180), "C": (3.851, 0.105),
       "N": (3.660, 0.069), "O": (3.500, 0.060), "F": (3.364, 0.050),
       "SI": (4.295, 0.402), "P": (4.147, 0.305), "S": (4.035, 0.274),
       "CL": (3.947, 0.227), "BR": (4.189, 0.251), "I": (4.500, 0.339)}
SIGMA_FROM_X = 2 ** (-1 / 6)

BOND_K, ANGLE_K = 300.0, 50.0
# Angle at the central atom, from its Sybyl hybridisation.
THETA = {"3": 109.5, "2": 120.0, "AR": 120.0, "1": 180.0, "PL3": 120.0, "AM": 120.0, "CAT": 120.0}


def radius(el, order):
    """The covalent radius of an element for a bond order: aromatic is the mean of the single and the double radius;
    an order the element has no radius for takes its single radius; an element without radii takes carbon's."""
    single, double, triple = RADII.get(el, RADII["C"])
    double = single if double is None else double
    triple = single if triple is None else triple
    return {"single": single, "double": double, "triple": triple, "aromatic": (single + double) / 2}[order]


def parse_mol2(path):
    """The atoms (id, SYBYL type, element and hybridisation from it, position) and bonds (ids, order) of a mol2."""
    rows, bonds = mol2_rows(path)
    atoms = [{"id": r["id"], "sybyl": r["type"], "el": r["type"].split(".")[0].upper(),
              "hyb": (r["type"].split(".")[1].upper() if "." in r["type"] else ""),
              "x": r["x"], "y": r["y"], "z": r["z"]} for r in rows]
    return atoms, [(r["a"], r["b"], ORDER.get(r["order"].lower(), "single")) for r in bonds]


def build(mol2):
    atoms, bonds = parse_mol2(mol2)
    by_id = {a["id"]: a for a in atoms}
    adj = defaultdict(list)
    for a, b, _ in bonds:
        adj[a].append(b); adj[b].append(a)

    # One atom type per element: the crude field does not distinguish more.
    els = sorted({a["el"] for a in atoms})
    et = {e: i + 1 for i, e in enumerate(els)}

    # One bond type per element pair and bond order.
    bt, blist = {}, []
    for a, b, order in bonds:
        key = (*sorted((by_id[a]["el"], by_id[b]["el"])), order)
        if key not in bt:
            bt[key] = len(bt) + 1
        blist.append((bt[key], a, b))

    at, alist = {}, []
    for c in sorted(adj):
        nb = sorted(adj[c])
        for i in range(len(nb)):
            for j in range(i + 1, len(nb)):
                hyb = by_id[c]["hyb"]
                key = (by_id[c]["el"], hyb, tuple(sorted((by_id[nb[i]]["el"],
                                                          by_id[nb[j]]["el"]))))
                if key not in at:
                    at[key] = len(at) + 1
                alist.append((at[key], nb[i], c, nb[j]))

    # A box that comfortably contains the structure. Relaxation moves atoms, so
    # leave room; the caller re-boxes afterwards if it matters.
    pad = 40.0
    lo = {k: min(a[k] for a in atoms) - pad for k in "xyz"}
    hi = {k: max(a[k] for a in atoms) + pad for k in "xyz"}

    return {"atoms": atoms, "by_id": by_id, "et": et, "bt": bt, "blist": blist,
            "at": at, "alist": alist, "lo": lo, "hi": hi, "els": els}


def write_data(m, out):
    """The cleanup data file, through molio.lammps_full; positions and box with 4 decimals."""
    f4 = lambda v: float(f"{v:.4f}")
    d = lammps_full.DataFile()
    d.title = "Generic cleanup force field -- geometry only, never a deliverable"
    d.header = {"bonds": 0, "angles": 0, "atom types": len(m["et"]), "bond types": len(m["bt"]),
                "angle types": len(m["at"])}
    d.box = {f"{k}lo {k}hi": [f4(m["lo"][k]), f4(m["hi"][k])] for k in "xyz"}
    types = sorted(m["et"].items(), key=lambda kv: kv[1])
    d.set_lines("Masses", [f"{i} {MASS.get(e, 12.011):.4f}  # {e}" for e, i in types])
    d.set_lines("Pair Coeffs", [f"{i} {UFF.get(e, UFF['C'])[1]:.5f} {UFF.get(e, UFF['C'])[0] * SIGMA_FROM_X:.5f}  # {e}"
                                for e, i in types])
    # a section without entries is left out: LAMMPS refuses an empty one
    if m["bt"]:
        d.set_lines("Bond Coeffs", [f"{i} {BOND_K:.1f} {radius(e1, o) + radius(e2, o):.4f}  # {e1}-{e2} {o}"
                                    for (e1, e2, o), i in sorted(m["bt"].items(), key=lambda kv: kv[1])])
    if m["at"]:
        d.set_lines("Angle Coeffs", [f"{i} {ANGLE_K:.1f} {THETA.get(hyb, 109.5):.1f}  # {ec}.{hyb or '3'}"
                                     for (ec, hyb, _), i in sorted(m["at"].items(), key=lambda kv: kv[1])])
    d.atoms = [lammps_full.Atom(a["id"], 1, m["et"][a["el"]], 0.0, f4(a["x"]), f4(a["y"]), f4(a["z"]))
               for a in m["atoms"]]
    d.set_rows("Bonds", [(n, t, [a, b], "") for n, (t, a, b) in enumerate(m["blist"], 1)])
    d.set_rows("Angles", [(n, t, [a, b, c], "") for n, (t, a, b, c) in enumerate(m["alist"], 1)])
    lammps_full.write(d, out)


def pair_info(m):
    """What the deck needs to re-declare pair coefficients after the soft phase."""
    pair = []
    for e, i in sorted(m["et"].items(), key=lambda kv: kv[1]):
        x, d = UFF.get(e, UFF["C"])
        pair.append({"type": i, "el": e, "eps": round(d, 5),
                     "sigma": round(x * SIGMA_FROM_X, 5)})
    return {"atoms": len(m["atoms"]), "bonds": len(m["blist"]),
            "angles": len(m["alist"]), "atom_types": len(m["et"]),
            "bond_types": len(m["bt"]), "angle_types": len(m["at"]),
            "elements": m["els"], "pair": pair}


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("structure")
    ap.add_argument("out")
    ap.add_argument("--json")
    args = ap.parse_args()
    if not Path(args.structure).is_file():
        print(f"no such file: {args.structure}", file=sys.stderr)
        return 2
    m = build(args.structure)
    write_data(m, args.out)
    info = pair_info(m)
    if args.json:
        Path(args.json).write_text(json.dumps(info, indent=2) + "\n")
    print(f"# generic field: {info['atoms']} atoms, {info['bonds']} bonds, "
          f"{info['angles']} angles, elements {' '.join(m['els'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
