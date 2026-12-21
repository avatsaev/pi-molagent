#!/usr/bin/env python3
"""rg.py <trajectory> -o <outdir> [--topology <file>] [--min-atoms n] [--mols a,b] [--first/--last/--every]:
the radius of gyration (mass-weighted) and the end-to-end distance of each molecule in each frame.

Each frame's molecules are made whole along their bonds (trajmol, mode per_frame). The ends of a molecule are its two
heavy atoms farthest apart along the bonds. Writes rg.csv (frame, step, mol, atoms, rg, ree), rg_frames.csv (per frame
the mean over the molecules of each size: a time series for equilibration-check) and prints the mean per size class.
Angstrom. Standard library."""
import argparse
import csv
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trajmol  # noqa: E402


def parse_box(v):
    if not v:
        return None
    p = [float(x) for x in v.split(",")]
    return [0.0, 0.0, 0.0], p


def rg_ree(xyz, atoms, masses, ends):
    mt = sum(masses[a] for a in atoms)
    c = [sum(masses[a] * xyz[a][k] for a in atoms) / mt for k in range(3)]
    rg2 = sum(masses[a] * sum((xyz[a][k] - c[k]) ** 2 for k in range(3)) for a in atoms) / mt
    i, j = ends
    return math.sqrt(rg2), math.sqrt(sum((xyz[i][k] - xyz[j][k]) ** 2 for k in range(3)))


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("input")
    ap.add_argument("-o", "--outdir", required=True)
    ap.add_argument("--topology", help="the LAMMPS data file of the run, or a mol2 or pdb with the atoms in order")
    ap.add_argument("--box", help="Lx,Ly,Lz for frames without a box")
    ap.add_argument("--min-atoms", type=int, default=2, help="molecules with fewer atoms are left out")
    ap.add_argument("--mols", help="comma-separated molecule numbers (1-based, in the order of their first atom)")
    ap.add_argument("--first", type=int, default=1)
    ap.add_argument("--last", type=int)
    ap.add_argument("--every", type=int, default=1)
    a = ap.parse_args()
    if not os.path.isfile(a.input):
        print("ERROR: no file %s" % a.input)
        return 2
    try:
        t = trajmol.Trajectory(a.input, a.topology, parse_box(a.box), a.first, a.last, a.every)
    except trajmol.NeedInput as e:
        print("\n".join(trajmol.need_lines(str(e), "traj-rg")))
        return 10
    except ValueError as e:
        print("ERROR: %s" % e)
        return 1
    ends = t.ends()
    pick = range(len(t.molecules))
    if a.mols:
        want = [int(x) - 1 for x in a.mols.split(",")]
        bad = [w + 1 for w in want if not 0 <= w < len(t.molecules)]
        if bad:
            print("ERROR: no molecule %s; there are %d" % (",".join(map(str, bad)), len(t.molecules)))
            return 2
        pick = want
    pick = [m for m in pick if len(t.molecules[m]) >= a.min_atoms]
    if not pick:
        print("ERROR: no molecule of at least %d atoms" % a.min_atoms)
        return 2
    sizes = sorted({len(t.molecules[m]) for m in pick})
    os.makedirs(a.outdir, exist_ok=True)
    per = {m: [] for m in pick}
    frames = 0
    try:
        with open(os.path.join(a.outdir, "rg.csv"), "w", newline="") as f1, \
                open(os.path.join(a.outdir, "rg_frames.csv"), "w", newline="") as f2:
            w1, w2 = csv.writer(f1, lineterminator="\n"), csv.writer(f2, lineterminator="\n")
            w1.writerow(["frame", "step", "mol", "atoms", "rg", "ree"])
            w2.writerow(["frame", "step"] + [c for n in sizes for c in ("rg_%d" % n, "ree_%d" % n, "ree2_%d" % n)])
            for s, xyz in t.frames("per_frame"):
                frames += 1
                step = trajmol.step_of(s)
                acc = {n: [0.0, 0.0, 0.0, 0] for n in sizes}
                for m in pick:
                    rg, ree = rg_ree(xyz, t.molecules[m], t.masses, ends[m])
                    per[m].append((rg, ree))
                    w1.writerow([s.frame[0], "%.10g" % step if step is not None else "", m + 1, len(t.molecules[m]),
                                 "%.6f" % rg, "%.6f" % ree])
                    q = acc[len(t.molecules[m])]
                    q[0] += rg
                    q[1] += ree
                    q[2] += ree * ree
                    q[3] += 1
                w2.writerow([s.frame[0], "%.10g" % step if step is not None else ""] +
                            ["%.6f" % (q[k] / q[3]) for n in sizes for q in [acc[n]] for k in range(3)])
    except ValueError as e:
        print("ERROR: frame %d: %s" % (frames + 1, e))
        return 1
    print("TRAJECTORY %s: %d frames, %d atoms, %d molecules (%s)" % (a.input, frames, t.n_atoms, len(t.molecules), t.source))
    for n in sizes:
        ms = [m for m in pick if len(t.molecules[m]) == n]
        rg_m = [sum(v[0] for v in per[m]) / len(per[m]) for m in ms]
        rg2 = sum(v[0] ** 2 for m in ms for v in per[m]) / sum(len(per[m]) for m in ms)
        ree2 = sum(v[1] ** 2 for m in ms for v in per[m]) / sum(len(per[m]) for m in ms)
        mean = sum(rg_m) / len(rg_m)
        sem = math.sqrt(sum((x - mean) ** 2 for x in rg_m) / (len(rg_m) - 1) / len(rg_m)) if len(rg_m) > 1 else float("nan")
        print("SIZE %d atoms: %d molecules, Rg %.4f +- %.4f A (sem over molecules), <Rg2> %.4f A2, <Ree2> %.4f A2, "
              "<Ree2>/<Rg2> %.2f" % (n, len(ms), mean, sem, rg2, ree2, ree2 / rg2 if rg2 else float("nan")))
    print("STATE=DONE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
