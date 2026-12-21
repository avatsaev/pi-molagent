#!/usr/bin/env python3
"""msd.py <trajectory> -o <outdir> --dt <time per step> [--time-unit fs|ps] [--topology <file>] [--atoms]
[--min-atoms n] [--mols a,b] [--fit a,b] [--keep-drift] [--first/--last/--every]:
the mean-squared displacement of the molecules' centres of mass (or of the atoms) over every time origin, and the
diffusion coefficient from a straight-line fit where the motion is diffusive.

Positions without jumps across frames (traj-rg's trajmol, mode follow; image flags or xu columns when the file has
them). MSD(t) = <|r(t0 + t) - r(t0)|^2>, over every origin t0 and every molecule, by FFT; the motion of the whole
system's centre of mass is taken out unless --keep-drift. D = slope / 6 over the fit window, which by default runs
from 10 % to 50 % of the longest lag; alpha, the slope of log MSD against log t there, must be near 1. numpy."""
import argparse
import csv
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
_up = os.path.dirname(os.path.realpath(__file__))
while os.path.dirname(_up) != _up and not os.path.isfile(os.path.join(_up, "lib", "molagent_paths.py")):
    _up = os.path.dirname(_up)
if not os.path.isfile(os.path.join(_up, "lib", "molagent_paths.py")):
    _up = os.environ.get("MOLAGENT_PKG_ROOT") or sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
sys.path.insert(0, os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
sys.path.insert(0, str(skill_dir("traj-rg") / "scripts"))
import trajmol  # noqa: E402

ALPHA_TOL, GROUPS = 0.1, 5
PS = {"fs": 1e-3, "ps": 1.0, "ns": 1e3}


def msd_fft(r):
    """r: (n_series, T, 3). The MSD per series over every origin, shape (n_series, T)."""
    import numpy as np
    n, T, _ = r.shape
    d2 = (r ** 2).sum(axis=2)                                   # (n, T)
    d2 = np.concatenate([d2, np.zeros((n, 1))], axis=1)
    q = 2.0 * d2[:, :T].sum(axis=1)
    s1 = np.zeros((n, T))
    for m in range(T):
        q = q - (d2[:, m - 1] if m else 0.0) - (d2[:, T - m] if m else 0.0)
        s1[:, m] = q / (T - m)
    f = np.fft.rfft(r, n=2 * T, axis=1)
    acf = np.fft.irfft((f * f.conj()).real, n=2 * T, axis=1)[:, :T, :].sum(axis=2)
    s2 = acf / (T - np.arange(T))[None, :]
    return s1 - 2.0 * s2


def fit_line(t, y):
    n = len(t)
    tm, ym = sum(t) / n, sum(y) / n
    sxx = sum((x - tm) ** 2 for x in t)
    b = sum((x - tm) * (v - ym) for x, v in zip(t, y)) / sxx
    return b, ym - b * tm


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("input")
    ap.add_argument("-o", "--outdir", required=True)
    ap.add_argument("--dt", type=float, help="the time of one step of a LAMMPS dump; for frames without a time, the time between two frames; gro, xtc, trr and nc frames take their own")
    ap.add_argument("--time-unit", choices=sorted(PS), default="fs", help="the unit of --dt")
    ap.add_argument("--topology")
    ap.add_argument("--box")
    ap.add_argument("--atoms", action="store_true", help="the MSD of the atoms, not of the molecules' centres of mass")
    ap.add_argument("--min-atoms", type=int, default=1)
    ap.add_argument("--mols")
    ap.add_argument("--fit", help="the fit window as two fractions of the longest lag, default 0.1,0.5")
    ap.add_argument("--keep-drift", action="store_true", help="keep the motion of the whole system's centre of mass")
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
    lo_f, hi_f = (0.1, 0.5) if not a.fit else [float(x) for x in a.fit.split(",")]
    if not 0.0 <= lo_f < hi_f <= 1.0:
        print("ERROR: --fit takes two fractions, 0 <= a < b <= 1")
        return 2
    box = ([0.0, 0.0, 0.0], [float(x) for x in a.box.split(",")]) if a.box else None
    try:
        t = trajmol.Trajectory(a.input, a.topology, box, a.first, a.last, a.every)
    except trajmol.NeedInput as e:
        print("\n".join(trajmol.need_lines(str(e), "traj-msd")))
        return 10
    except ValueError as e:
        print("ERROR: %s" % e)
        return 1
    pick = range(len(t.molecules))
    if a.mols:
        pick = [int(x) - 1 for x in a.mols.split(",")]
        if any(not 0 <= m < len(t.molecules) for m in pick):
            print("ERROR: a molecule number is out of 1..%d" % len(t.molecules))
            return 2
    pick = [m for m in pick if len(t.molecules[m]) >= a.min_atoms]
    if not pick:
        print("ERROR: no molecule of at least %d atoms" % a.min_atoms)
        return 2
    m_all = np.array(t.masses)
    groups = [[i] for m in pick for i in t.molecules[m]] if a.atoms else [t.molecules[m] for m in pick]
    steps, places, pos, com_sys = [], [], [], []
    try:
        for s, xyz in t.frames("follow"):
            x = np.asarray(xyz)
            steps.append(trajmol.step_of(s))
            places.append(s.frame[0])
            pos.append([np.average(x[g], axis=0, weights=m_all[g]) for g in groups])
            com_sys.append(np.average(x, axis=0, weights=m_all))
    except ValueError as e:
        print("ERROR: frame %d: %s" % (len(steps) + 1, e))
        return 1
    T = len(steps)
    if T < 10:
        print("ERROR: %d frames; the MSD needs at least 10" % T)
        return 2
    # the time of each frame: its own in ps (gro, xtc, trr, nc); its step times --dt (a LAMMPS dump); else the
    # frame's place in the file times --dt, the time between two frames of the file (a frame left out keeps its gap)
    in_ps = t.time_in_ps and None not in steps
    if None in steps:
        if a.dt is None:
            print("STATE=NEEDS_INPUT")
            print("NEED: the frames carry no time: the time between two frames of the file as --dt <value> "
                  "--time-unit fs|ps | stop")
            return 10
        steps = [k - places[0] for k in places]
    elif not in_ps and a.dt is None:
        print("STATE=NEEDS_INPUT")
        print("NEED: the time of one step (the timestep command of the LAMMPS input, its unit from the units command: "
              "real is fs, metal is ps) as --dt <value> --time-unit fs|ps | stop")
        return 10
    tp = np.array(steps) * (1.0 if in_ps else a.dt * PS[a.time_unit])   # ps
    gaps = np.diff(tp)
    if np.any(gaps <= 0) or np.max(np.abs(gaps - gaps[0])) > 1e-3 * abs(gaps[0]):     # float32 times (xtc) pass
        print("ERROR: the frames are not evenly spaced in time (steps %s ...); give a part that is, with --first/--last/--every"
              % ", ".join("%g" % v for v in steps[:4]))
        return 1
    r = np.asarray(pos).transpose(1, 0, 2)          # (groups, T, 3)
    drift = np.asarray(com_sys) - com_sys[0]
    if not a.keep_drift:
        r = r - drift[None, :, :]
    msd = msd_fft(r)                                # (groups, T)
    lag = tp - tp[0]
    mean = msd.mean(axis=0)
    per_dim = np.stack([msd_fft(r[:, :, k:k + 1]).mean(axis=0) for k in range(3)])
    os.makedirs(a.outdir, exist_ok=True)
    with open(os.path.join(a.outdir, "msd.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["lag_frames", "time_ps", "msd_A2", "msd_x", "msd_y", "msd_z", "origins"])
        for k in range(T):
            w.writerow([k, "%.10g" % lag[k], "%.8g" % mean[k]] + ["%.8g" % per_dim[d][k] for d in range(3)] + [T - k])
    i0, i1 = max(1, int(round(lo_f * (T - 1)))), int(round(hi_f * (T - 1)))
    if i1 - i0 < 3:
        print("ERROR: the fit window holds %d lags; give more frames or a wider --fit" % (i1 - i0 + 1))
        return 2
    tw, yw = list(lag[i0:i1 + 1]), list(mean[i0:i1 + 1])
    slope, icept = fit_line(tw, yw)
    alpha = fit_line([math.log(v) for v in tw], [math.log(max(v, 1e-300)) for v in yw])[0] if min(yw) > 0 else float("nan")
    D = slope / 6.0                                  # A2/ps
    dims = [fit_line(tw, list(per_dim[d][i0:i1 + 1]))[0] / 2.0 for d in range(3)]
    gd = []
    if len(groups) >= GROUPS:
        for g in range(GROUPS):
            sub = msd[g::GROUPS].mean(axis=0)
            gd.append(fit_line(tw, list(sub[i0:i1 + 1]))[0] / 6.0)
    err = (np.std(gd, ddof=1) / math.sqrt(GROUPS)) if gd else float("nan")
    print("TRAJECTORY %s: %d frames, %d atoms, %d %s (%s)" % (a.input, T, t.n_atoms, len(groups),
                                                            "atoms" if a.atoms else "molecules", t.source))
    print("TIME %.6g ps between frames, longest lag %.6g ps; system centre of mass moved %.4g A%s" % (
        gaps[0], lag[-1], float(np.linalg.norm(drift[-1])), " (kept)" if a.keep_drift else " (taken out)"))
    if getattr(t, "largest_step", 0.0) > 0.25:
        print("WARNING: an atom moved %.2f of the box between two frames: the frames are too far apart to follow the atoms"
              % t.largest_step)
    print("FIT lags %.6g..%.6g ps (%d points): alpha %.3f" % (tw[0], tw[-1], len(tw), alpha))
    print("D %.6g A2/ps = %.6g cm2/s = %.6g m2/s, error %.2g A2/ps (%d groups of molecules); Dx %.4g Dy %.4g Dz %.4g A2/ps"
          % (D, D * 1e-4, D * 1e-8, err, GROUPS if gd else 0, dims[0], dims[1], dims[2]))
    verdict = "PASS" if abs(alpha - 1.0) <= ALPHA_TOL and not getattr(t, "largest_step", 0.0) > 0.25 else "DOUBT"
    if verdict == "DOUBT":
        print("NOTE: alpha %.3f is not within %.1f of 1: the motion in the fit window is %s, so D is not a diffusion "
              "coefficient yet" % (alpha, ALPHA_TOL, "slower than diffusive (caged, or too short)" if alpha < 1 else "faster than diffusive (ballistic)"))
    print("VERDICT=%s" % verdict)
    return 0 if verdict == "PASS" else 3


if __name__ == "__main__":
    sys.exit(main())
