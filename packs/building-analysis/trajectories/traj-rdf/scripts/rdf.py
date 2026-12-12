#!/usr/bin/env python3
"""rdf.py <trajectory> -o <outdir> [--a sel] [--b sel] [--inter --topology <file>] [--rmax r] [--bin dr]
[--first/--last/--every]: the radial distribution function g(r) of the B atoms around the A atoms, and the running
coordination number n(r), averaged over the frames.

A selection is a comma list of elements (O,H) or LAMMPS types (type:1,type:3); default every atom. Distances by the
minimum image of each frame's orthorhombic box, up to half its shortest side. g(r) counts the pairs in each shell
over what the B density would give there: <N_B candidates per A atom> / V, the A atom itself left out, and with
--inter its own molecule too, so g(r) tends to 1 at long range. n(r) is the mean count of B atoms within r of an A
atom. Prints the first peak (the first maximum of g, smoothed over 3 shells, above 1), the first minimum after it
and n(r) there. numpy."""
import argparse
import csv
import math
import os
import sys

_up = os.path.dirname(os.path.realpath(__file__))
while os.path.dirname(_up) != _up and not os.path.isfile(os.path.join(_up, "lib", "molagent_paths.py")):
    _up = os.path.dirname(_up)
if not os.path.isfile(os.path.join(_up, "lib", "molagent_paths.py")):
    _up = os.environ.get("MOLAGENT_PKG_ROOT") or sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
sys.path.insert(0, os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
sys.path.insert(0, str(skill_dir("traj-rg") / "scripts"))
import trajmol  # noqa: E402
import pbc_traj  # noqa: E402

CHUNK = 4_000_000


def select(atoms, spec):
    """Indices of the atoms a selection names; ([], bad token) when a token matches nothing."""
    if not spec:
        return list(range(len(atoms))), None
    out = set()
    for tok in spec.split(","):
        tok = tok.strip()
        if tok.lower().startswith("type:"):
            hit = {i for i, a in enumerate(atoms) if str(a.type) == tok[5:]}
        else:
            hit = {i for i, a in enumerate(atoms) if (a.el or "").lower() == tok.lower()}
        if not hit:
            return [], tok
        out |= hit
    return sorted(out), None


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("input")
    ap.add_argument("-o", "--outdir", required=True)
    ap.add_argument("--a", help="the centre atoms: elements or type:<n>, comma-separated; default all")
    ap.add_argument("--b", help="the neighbour atoms, as --a; default all")
    ap.add_argument("--inter", action="store_true", help="leave out pairs within one molecule (needs the molecules)")
    ap.add_argument("--topology")
    ap.add_argument("--box")
    ap.add_argument("--rmax", type=float, help="default half the shortest box side")
    ap.add_argument("--bin", type=float, default=0.05, help="the shell width, angstrom")
    ap.add_argument("--first", type=int, default=1)
    ap.add_argument("--last", type=int)
    ap.add_argument("--every", type=int, default=1)
    a = ap.parse_args()
    try:
        import numpy as np
    except ImportError:
        print("STATE=NEEDS_INPUT")
        print("NEED: this Python (%s) has no numpy: a Python with numpy as binaries.python (tools/numpy.md) | stop" % sys.executable)
        return 10
    if not os.path.isfile(a.input):
        print("ERROR: no file %s" % a.input)
        return 2
    if a.bin <= 0:
        print("ERROR: --bin must be above 0")
        return 2
    box = ([0.0, 0.0, 0.0], [float(x) for x in a.box.split(",")]) if a.box else None
    try:
        t = trajmol.Trajectory(a.input, a.topology, box, a.first, a.last, a.every, molecules=a.inter)
    except trajmol.NeedInput as e:
        print("\n".join(trajmol.need_lines(str(e), "traj-rdf")))
        return 10
    except ValueError as e:
        print("ERROR: %s" % e)
        return 1
    ia, bad = select(t.head.atoms, a.a)
    ib, bad_b = select(t.head.atoms, a.b) if not bad else ([], None)
    if bad or bad_b:
        els = sorted({x.el for x in t.head.atoms if x.el})
        types = sorted({str(x.type) for x in t.head.atoms if x.type is not None})
        print("ERROR: no atom is %s; the elements are %s, the types %s" % (bad or bad_b, ",".join(els) or "none",
                                                                          ",".join(types) or "none"))
        return 2
    ia, ib = np.array(ia), np.array(ib)
    mol_of = None
    if a.inter:
        mol_of = np.empty(t.n_atoms, dtype=int)
        for k, m in enumerate(t.molecules):
            mol_of[m] = k
    in_b = np.zeros(t.n_atoms, dtype=bool)
    in_b[ib] = True
    # B candidates per A atom: B less the atom itself, and with --inter less its own molecule's B atoms
    same = np.array([in_b[i] for i in ia], dtype=float)
    if a.inter:
        nb_mol = np.bincount(mol_of[ib], minlength=len(t.molecules))
        same = nb_mol[mol_of[ia]].astype(float)
    cand = len(ib) - same.mean()
    hist, frames, vol, rmax_used, nbins = None, 0, [], None, None
    try:
        for s, xyz in t.frames("raw"):
            lo, hi = pbc_traj.box_of(s)
            L = np.array(hi) - np.array(lo)
            if rmax_used is None:
                rmax_used = a.rmax if a.rmax else float(L.min()) / 2.0
                nbins = int(rmax_used / a.bin)
                rmax_used = nbins * a.bin
                hist = np.zeros(nbins)
            if rmax_used > L.min() / 2.0 + 1e-9:
                print("ERROR: frame %d: rmax %.4g A is more than half the box side %.4g A" % (s.frame[0], rmax_used, L.min()))
                return 1
            x = np.asarray(xyz)
            xa, xb = x[ia], x[ib]
            step = max(1, CHUNK // max(len(ib), 1))
            for c in range(0, len(ia), step):
                d = xb[None, :, :] - xa[c:c + step, None, :]
                d -= L * np.round(d / L)
                r = np.sqrt((d * d).sum(axis=2))
                keep = ib[None, :] != ia[c:c + step, None]
                if a.inter:
                    keep &= mol_of[ib][None, :] != mol_of[ia[c:c + step]][:, None]
                h, _ = np.histogram(r[keep], bins=nbins, range=(0.0, rmax_used))
                hist += h
            vol.append(float(L.prod()))
            frames += 1
    except ValueError as e:
        print("ERROR: frame %d: %s" % (frames + 1, e))
        return 1
    edges = np.linspace(0.0, rmax_used, nbins + 1)
    shell = 4.0 / 3.0 * math.pi * (edges[1:] ** 3 - edges[:-1] ** 3)
    rho = cand / np.mean(vol)
    per_a = hist / (len(ia) * frames)
    g = per_a / (rho * shell)
    n_r = np.cumsum(per_a)
    rc = 0.5 * (edges[1:] + edges[:-1])
    os.makedirs(a.outdir, exist_ok=True)
    with open(os.path.join(a.outdir, "rdf.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["r_A", "g", "n_r"])
        for k in range(nbins):
            w.writerow(["%.6g" % rc[k], "%.6g" % g[k], "%.6g" % n_r[k]])
    print("TRAJECTORY %s: %d frames, %d A atoms, %d B atoms%s, mean volume %.6g A3" % (
        a.input, frames, len(ia), len(ib), ", pairs within a molecule left out" if a.inter else "", np.mean(vol)))
    gs = np.convolve(g, np.ones(3) / 3.0, mode="same")
    kp = next((k for k in range(1, nbins - 1) if gs[k] > 1.0 and gs[k] >= gs[k - 1] and gs[k] > gs[k + 1]), None)
    if kp is None:
        print("PEAK none: g stays at or below 1 within %.4g A" % rmax_used)
    else:
        print("PEAK r %.4g A, g %.4g" % (rc[kp], g[kp]))
        km = next((k for k in range(kp + 1, nbins - 1) if gs[k] <= gs[k - 1] and gs[k] < gs[k + 1] and gs[k] < gs[kp]), None)
        if km is None:
            print("MINIMUM none before %.4g A" % rmax_used)
        else:
            print("MINIMUM r %.4g A, g %.4g; coordination number n(r) there %.4g" % (rc[km], g[km], n_r[km]))
    tail = g[int(nbins * 0.8):]
    print("TAIL g over the last fifth of the range: %.4g" % float(tail.mean()))
    print("STATE=DONE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
