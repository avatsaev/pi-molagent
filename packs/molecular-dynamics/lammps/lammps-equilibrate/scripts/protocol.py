#!/usr/bin/env python3
"""protocol.py [21step|anneal] [--temperature T] [--tmax T] [--pressure P] [--pmax P] [--timestep fs]
[--hold steps] [--anneal-steps steps]: the stages of a multi-stage equilibration, and the LAMMPS lines that run them.

The stages are RadonPy's (radonpy/sim/preset/eq.py, BSD-3): eq21step, the 21-step compression and decompression
(7 cycles of NVT at Tmax, NVT at T, NPT at 0.02, 0.60, 1.00, 0.50, 0.10, 0.01 of Pmax, then 1 atm), and annealing
(NVT at Tmax with a 0.2 fs step, NVT and NPT at Tmax, then NPT cooling to T in 100000-step segments), here closed by an
NPT hold at T and P. lammps-run imports stages() and body() for its equilibrate mode; run alone it prints the stages.
Standard library."""
import argparse
import sys

PROTOCOLS = ("21step", "anneal")
TMAX = {"21step": 600.0, "anneal": 700.0}
STEPS_21 = [(50000, 50000, 50000), (50000, 100000, 50000), (50000, 100000, 50000), (50000, 100000, 5000),
            (5000, 10000, 5000), (5000, 10000, 5000), (5000, 10000, 800000)]
PRESS_RATIO = (0.02, 0.60, 1.00, 0.50, 0.10, 0.01)
SEGMENT = 100000


def stages(protocol, temp=300.0, tmax=None, press=1.0, pmax=50000.0, timestep=1.0, hold=800000, anneal_steps=5000000):
    """[{name, ens, steps, t0, t1, p, dt}] of the protocol; the last is the NPT hold at temp and press."""
    tmax = TMAX[protocol] if tmax is None else tmax
    out = []
    if protocol == "21step":
        levels = [r * pmax for r in PRESS_RATIO] + [press]
        for c, ((a, b, n), p) in enumerate(zip(STEPS_21, levels), 1):
            out.append(dict(name="c%d_hot" % c, ens="nvt", steps=a, t0=tmax, t1=tmax, p=None, dt=timestep))
            out.append(dict(name="c%d_cool" % c, ens="nvt", steps=b, t0=temp, t1=temp, p=None, dt=timestep))
            out.append(dict(name="c%d_press" % c if c < 7 else "hold", ens="npt", steps=n, t0=temp, t1=temp, p=p, dt=timestep))
        out[-1]["steps"] = hold
    else:
        out.append(dict(name="hot_short", ens="nvt", steps=20000, t0=tmax, t1=tmax, p=None, dt=0.2 * timestep))
        out.append(dict(name="hot", ens="nvt", steps=100000, t0=tmax, t1=tmax, p=None, dt=timestep))
        out.append(dict(name="hot_npt", ens="npt", steps=20000, t0=tmax, t1=tmax, p=press, dt=timestep))
        n = int(anneal_steps // SEGMENT)
        for k in range(n):
            out.append(dict(name="cool_%d" % (k + 1), ens="npt", steps=SEGMENT, t0=tmax + (temp - tmax) * k / n,
                            t1=tmax + (temp - tmax) * (k + 1) / n, p=press, dt=timestep))
        out.append(dict(name="hold", ens="npt", steps=hold, t0=temp, t1=temp, p=press, dt=timestep))
    return out


def body(st, restart_dir, seed=48291):
    """LAMMPS lines: velocities at the first stage's temperature, then per stage its fix, timestep, run, unfix and
    a restart file, by turns <restart_dir>/stage_a.restart and stage_b.restart (the newest two stages)."""
    L = ["velocity        all create %g %d mom yes rot yes dist gaussian" % (st[0]["t0"], seed),
         "neigh_modify    delay 0 every 1 check yes"]
    dt = None
    for k, s in enumerate(st, 1):
        L.append("")
        L.append("# stage %d %s: %s %g -> %g K%s, %d steps" % (k, s["name"], s["ens"].upper(), s["t0"], s["t1"],
                                                             ", %g atm" % s["p"] if s["p"] is not None else "", s["steps"]))
        if s["dt"] != dt:
            L.append("timestep        %g" % s["dt"])
            dt = s["dt"]
        if s["ens"] == "nvt":
            L.append("fix             eq all nvt temp %g %g 100.0" % (s["t0"], s["t1"]))
        else:
            L.append("fix             eq all npt temp %g %g 100.0 iso %g %g 1000.0" % (s["t0"], s["t1"], s["p"], s["p"]))
        L.append("run             %d" % s["steps"])
        L.append("unfix           eq")
        L.append("write_restart   %s/stage_%s.restart" % (restart_dir, "ab"[(k - 1) % 2]))
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("protocol", choices=PROTOCOLS)
    ap.add_argument("--temperature", type=float, default=300.0)
    ap.add_argument("--tmax", type=float)
    ap.add_argument("--pressure", type=float, default=1.0)
    ap.add_argument("--pmax", type=float, default=50000.0)
    ap.add_argument("--timestep", type=float, default=1.0)
    ap.add_argument("--hold", type=int, default=800000)
    ap.add_argument("--anneal-steps", type=int, default=5000000)
    a = ap.parse_args()
    st = stages(a.protocol, a.temperature, a.tmax, a.pressure, a.pmax, a.timestep, a.hold, a.anneal_steps)
    total_fs = 0.0
    for k, s in enumerate(st, 1):
        total_fs += s["steps"] * s["dt"]
        print("STAGE %2d %-10s %s %7g -> %-7g K %10s %8d steps dt %g fs" % (
            k, s["name"], s["ens"].upper(), s["t0"], s["t1"], "%g atm" % s["p"] if s["p"] is not None else "-", s["steps"], s["dt"]))
    print("TOTAL %d stages, %d steps, %.4g ns" % (len(st), sum(s["steps"] for s in st), total_fs / 1e6))
    return 0


if __name__ == "__main__":
    sys.exit(main())
