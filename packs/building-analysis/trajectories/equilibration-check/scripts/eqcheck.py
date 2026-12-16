#!/usr/bin/env python3
"""eqcheck.py <file> [--run k] [--columns a,b] [--window f]: has each column of a run's time series settled?

Reads the block from a LAMMPS log (lammps-thermo) or a CSV or whitespace table (its header row, or col1, col2, ...),
takes its last <window> fraction of rows, and
judges each column by three tests:
  drift    the least-squares slope over the window, as a change over the window: in % of the mean, or in standard
           deviations for a column whose mean is near zero or sets no scale (pressure, energy terms); its p-value
           from a t test on the effective sample count n_eff = n / s, where s is the statistical inefficiency
           of the residuals around the fitted line (1 + 2 x the sum of their autocorrelation up to its first zero;
           taken on the series itself, a trend would read as correlation and hide itself). FAIL: drift above the limit and p < 0.01.
  blocks   the standard error of 10 block means, in % of the mean (columns judged in %). DOUBT: above 1 %.
  rolling  density only: the spread of the rolling mean (width: half the window) over the window's second half.
           DOUBT: above 0.001 of the mean.
and n_eff below 20 is a DOUBT. It also finds the earliest start, in steps of a tenth of the block up to its middle,
from which every column passes the drift and sample tests: the rows to average over. Standard library."""
import argparse
import csv
import json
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
sys.path.insert(0, str(skill_dir("lammps-thermo") / "scripts"))
import lammps_thermo  # noqa: E402

DRIFT_PCT, DRIFT_SIGMA, P_LIMIT, BLOCKS, SEM_PCT, N_EFF_MIN = 1.0, 1.0, 0.01, 10, 1.0, 20
# rolling-mean spread, as a fraction of the mean (RadonPy's criterion for density); an energy has no such scale
ROLLING = {"density": 0.001}
SELF_SCALED = ("poteng", "toteng", "etotal", "pe", "press", "pxx", "pyy", "pzz", "pxy", "pxz", "pyz", "e_bond", "e_angle", "e_dihed", "e_impro", "e_vdwl",
               "e_coul", "e_long", "e_pair", "ebond", "eangle", "edihed", "eimp", "evdwl", "ecoul", "elong", "epair")
DEFAULT = ("temp", "press", "poteng", "toteng", "density", "volume")
NOT_JUDGED = ("step", "time", "elapsed", "elaplong", "dt", "cpu", "cpuremain", "part", "timeremain")
LAMMPS, TABLE = "lammps", "table"


def is_lammps(path):
    for n, ln in enumerate(lammps_thermo.lines(path), 1):
        if ln.startswith(("LAMMPS (", "Per MPI rank memory")):
            return True
        if n > 5000:
            return False
    return False


def floats(tokens):
    """The numbers of a row, an empty cell as nan; None for a row with text (a header) or with no number."""
    try:
        v = [float(t) if t else float("nan") for t in tokens]
    except ValueError:
        return None
    return v if any(tokens) else None


def read_table(path):
    """The one block of a CSV or whitespace table: its header row (or a # line before the rows), else col1, col2, ..."""
    run, header = None, None
    for ln in lammps_thermo.lines(path):
        s = ln.strip()
        if not s or s.startswith("#"):
            if s.startswith("#") and run is None:
                header = s.lstrip("#").replace(",", " ").split() or header
            continue
        p = [x.strip() for x in (next(csv.reader([s])) if "," in s else s.split())]
        v = floats(p)
        if run is None:
            if v is None:
                header = p
                continue
            run = lammps_thermo.Block(1, header if header and len(header) == len(v) else ["col%d" % (k + 1) for k in range(len(v))])
            run.kind, run.status = "series", "complete"
        if v is not None and len(v) == len(run.names):
            run.rows.append(v)
    return [run] if run else []


def read(path, fmt=None):
    """The blocks of a LAMMPS log (lammps-thermo), or the one block of a table."""
    return lammps_thermo.blocks(path) if (fmt or (LAMMPS if is_lammps(path) else TABLE)) == LAMMPS else read_table(path)


def mean(v):
    return sum(v) / len(v)


def std(v, ddof=0):
    m = mean(v)
    return math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - ddof)) if len(v) > ddof else 0.0


def inefficiency(v):
    """s = 1 + 2 sum_k c(k), the normalised autocorrelation summed to its first zero (at least 1)."""
    n, m = len(v), mean(v)
    d = [x - m for x in v]
    var = sum(x * x for x in d) / n
    if var <= 1e-300:
        return 1.0
    s = 1.0
    for k in range(1, n // 2):
        c = sum(d[i] * d[i + k] for i in range(n - k)) / ((n - k) * var)
        if c <= 0:
            break
        s += 2.0 * c
    return max(s, 1.0)


def _betacf(a, b, x):
    """The continued fraction of the incomplete beta function (modified Lentz)."""
    tiny, qab, qap, qam = 1e-300, a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        de = d * c
        h *= de
        if abs(de - 1.0) < 1e-15:
            break
    return h


def betai(a, b, x):
    """The regularised incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lb = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x)
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(lb) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lb) * _betacf(b, a, 1.0 - x) / b


def p_two_sided(t, dof):
    """Two-sided p-value of Student's t with dof degrees of freedom."""
    return betai(0.5 * dof, 0.5, dof / (dof + t * t)) if dof > 0 else 1.0


def drift(v):
    """(change over the window, its p-value corrected for autocorrelation, s, n_eff)."""
    n = len(v)
    xm, ym = (n - 1) / 2.0, mean(v)
    sxx = sum((i - xm) ** 2 for i in range(n))
    slope = sum((i - xm) * (y - ym) for i, y in enumerate(v)) / sxx
    resid = [y - ym - slope * (i - xm) for i, y in enumerate(v)]
    res = sum(e * e for e in resid)
    se = math.sqrt(res / (n - 2) / sxx) if n > 2 and res > 0 else 0.0
    s = inefficiency(resid)
    n_eff = int(n / s)
    if se <= 0:
        return slope * n, (0.0 if slope else 1.0), s, n_eff
    t = abs(slope) / se * math.sqrt(min(n_eff, n) / n)
    return slope * n, p_two_sided(t, max(n_eff - 2, 1)), s, n_eff


def self_scaled(name, v):
    """Judge the drift in standard deviations: pressure, the potential and total energy and their terms (their zero is
    set by the force field), and any column whose mean is within three standard deviations of zero."""
    return name.lower() in SELF_SCALED or abs(mean(v)) < 3.0 * std(v)


def judge(name, v):
    bad = sum(1 for x in v if not math.isfinite(x))
    if bad:
        return {"column": name, "n": len(v), "nonfinite": bad, "verdict": "FAIL", "tests": [("finite", "FAIL")]}
    m, sd = mean(v), std(v)
    r = {"column": name, "n": len(v), "mean": m, "std": sd}
    if sd <= 1e-12 * max(1.0, abs(m)):
        r.update(verdict="PASS", constant=True, tests=[])
        return r
    change, p, s, n_eff = drift(v)
    scaled = self_scaled(name, v)
    size = abs(change) / sd if scaled else abs(change) / abs(m) * 100.0
    limit = DRIFT_SIGMA if scaled else DRIFT_PCT
    r.update(change=change, p=p, s=s, n_eff=n_eff, drift=size, drift_unit="sd" if scaled else "%", drift_limit=limit)
    tests = [("drift", "FAIL" if size > limit and p < P_LIMIT else "PASS")]
    bs = len(v) // BLOCKS
    if bs >= 2:
        bm = [mean(v[i * bs:(i + 1) * bs]) for i in range(BLOCKS)]
        sem = std(bm, 1) / math.sqrt(BLOCKS)
        r["sem"] = sem
        if not scaled:
            r["sem_pct"] = sem / abs(m) * 100.0
            tests.append(("blocks", "DOUBT" if r["sem_pct"] > SEM_PCT else "PASS"))
    else:
        r["sem"] = sd / math.sqrt(max(n_eff, 1))
    crit = ROLLING.get(name.lower())
    w = len(v) // 2
    if crit is not None and w >= 2:
        sma = [mean(v[i - w + 1:i + 1]) for i in range(w - 1, len(v))]
        r["rolling_sd"], r["rolling_limit"] = std(sma), abs(m) * crit
        tests.append(("rolling", "DOUBT" if r["rolling_sd"] > r["rolling_limit"] else "PASS"))
    tests.append(("samples", "DOUBT" if n_eff < N_EFF_MIN else "PASS"))
    r["tests"] = tests
    r["verdict"] = "FAIL" if any(t[1] == "FAIL" for t in tests) else "DOUBT" if any(t[1] == "DOUBT" for t in tests) else "PASS"
    return r


def settled(res):
    """No significant drift, and enough independent samples to tell."""
    return res.get("constant") or (not res.get("nonfinite") and all(v == "PASS" for t, v in res["tests"] if t in ("drift", "samples")))


def pick_columns(names, asked):
    if asked:
        low = {n.lower(): n for n in names}
        missing = [c for c in asked if c.lower() not in low]
        return [low[c.lower()] for c in asked if c.lower() in low], missing
    got = [n for n in names if n.lower() in DEFAULT]
    return (got or [n for n in names if n.lower() not in NOT_JUDGED and not n.lower().startswith("time_")]), []


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("input")
    ap.add_argument("--run", type=int, help="the block (BLOCK line of lammps-thermo); default the last run block of two rows or more, else the last block")
    ap.add_argument("--columns", help="comma-separated column names; default Temp, Press, PotEng, TotEng, Density, Volume")
    ap.add_argument("--window", type=float, default=0.5, help="the fraction of the block's last rows judged")
    ap.add_argument("--format", choices=(LAMMPS, TABLE))
    ap.add_argument("--json", help="write the numbers to this file")
    a = ap.parse_args()
    if not os.path.isfile(a.input):
        print("ERROR: no file %s" % a.input)
        return 2
    if not 0.0 < a.window <= 1.0:
        print("ERROR: --window is a fraction between 0 and 1")
        return 2
    runs = [r for r in read(a.input, a.format) if r.rows]
    if not runs:
        print("STATE=EMPTY")
        print("no rows in %s" % a.input)
        return 2
    # by default the last dynamics block: a minimisation or a run 0 (one row) has no equilibrium to judge
    dyn = [r for r in runs if r.kind != "minimize" and len(r.rows) > 1]
    run = (dyn or runs)[-1] if a.run is None else next((r for r in runs if r.index == a.run), None)
    if run is None:
        print("ERROR: no block %d with rows; blocks with rows: %s" % (a.run, " ".join(str(r.index) for r in runs)))
        return 2
    cols, missing = pick_columns(run.names, [c for c in (a.columns or "").split(",") if c])
    if missing:
        print("ERROR: no column %s; the block has %s" % (", ".join(missing), ",".join(run.names)))
        return 2
    first = run.rows[0][0]
    n0 = len(run.rows) - min(len(run.rows), max(int(round(len(run.rows) * a.window)), 1))
    rows = run.rows[n0:]
    print("BLOCK %d %s %s rows %d..%d of %d (%s %s..%s), window %.2f" % (
        run.index, run.kind, run.status, n0 + 1, len(run.rows), len(run.rows), run.names[0],
        "%.10g" % rows[0][0], "%.10g" % rows[-1][0], a.window))
    if run.status != "complete":
        print("NOTE: the block ended %s; its rows are judged as they are" % run.status)
    if len(rows) < 2 * N_EFF_MIN:
        print("VERDICT=DOUBT")
        print("too few rows: %d in the window, at least %d needed; extend the run or write its rows more often" % (len(rows), 2 * N_EFF_MIN))
        return 3
    results = []
    for c in cols:
        v = [r[run.names.index(c)] for r in rows]
        res = judge(c, v)
        results.append(res)
        if res.get("constant"):
            print("COLUMN %s PASS constant %.10g" % (c, res["mean"]))
            continue
        if res.get("nonfinite"):
            print("COLUMN %s FAIL: %d of %d rows are empty, nan or inf" % (c, res["nonfinite"], res["n"]))
            continue
        line = "COLUMN %s %s mean %.6g sem %.2g std %.3g drift %.3g%s (limit %g) p %.2g n_eff %d s %.1f" % (
            c, res["verdict"], res["mean"], res["sem"], res["std"], res["drift"], res["drift_unit"], res["drift_limit"],
            res["p"], res["n_eff"], res["s"])
        if "sem_pct" in res:
            line += " blocks %.2g%%" % res["sem_pct"]
        if "rolling_sd" in res:
            line += " rolling %.2g (limit %.2g)" % (res["rolling_sd"], res["rolling_limit"])
        print(line)
        bad = [t for t, v in res["tests"] if v != "PASS"]
        if bad:
            print("  FAILED TESTS: %s" % ", ".join(bad))
    # the earliest start from which every column passes the drift test
    start = None
    for tenth in range(0, 6):
        k = len(run.rows) * tenth // 10
        sub = run.rows[k:]
        if len(sub) < 2 * N_EFF_MIN:
            break
        if all(settled(judge(c, [r[run.names.index(c)] for r in sub])) for c in cols):
            start = k
            break
    if start is not None:
        print("WINDOW rows %d..%d (%s %.10g..%.10g): every column is free of drift, with at least %d independent samples, from there" % (
            start + 1, len(run.rows), run.names[0], run.rows[start][0], run.rows[-1][0], N_EFF_MIN))
    else:
        print("WINDOW none: from the block's middle on, a column still drifts or has fewer than %d independent samples" % N_EFF_MIN)
    worst = "FAIL" if any(r["verdict"] == "FAIL" for r in results) else "DOUBT" if any(r["verdict"] == "DOUBT" for r in results) else "PASS"
    if a.json:
        with open(a.json, "w") as f:
            json.dump({"file": a.input, "block": run.index, "status": run.status, "window_rows": [n0 + 1, len(run.rows)],
                       "first": first, "average_from_row": None if start is None else start + 1,
                       "columns": results, "verdict": worst}, f, indent=1)
    print("VERDICT=%s" % worst)
    return {"PASS": 0, "FAIL": 1, "DOUBT": 3}[worst]


if __name__ == "__main__":
    sys.exit(main())
