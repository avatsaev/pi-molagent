#!/usr/bin/env python3
"""thermo.py <file> [-o <outdir>] [--format lammps|xvg|table]: the time series of a run, as columns.

A LAMMPS log (log.lammps or the job's screen output): every thermo block, one per run or minimisation, with its
warnings and how it ended. A GROMACS .xvg: the x column and each set's legend. A CSV or whitespace table: its header
row, or col1, col2, ... Writes <outdir>/run<k>.csv per block and prints one RUN line per block.

In Python: sys.path.insert(0, "$MOLAGENT_SKILLS/thermo-read/scripts"); import thermo; thermo.read(path) gives the
blocks as thermo.Run (names, rows, kind, status, warnings, error, stop). Standard library."""
import argparse
import csv
import gzip
import os
import sys

LAMMPS, XVG, TABLE = "lammps", "xvg", "table"


class Run(object):
    """One block of rows. kind: run, minimize or series (xvg, table). status: complete, cut_off (the file ends inside
    the block) or error (an ERROR line inside or right after it). warnings: [(rows before it, text)], -1 for one
    printed before the block (setup) and len(rows) for one after its last row. stop: the
    stopping criterion of a minimisation. skipped: the lines inside the block that are not rows."""

    def __init__(self, index, names, line):
        self.index, self.names, self.line = index, names, line
        self.rows, self.warnings, self.skipped = [], [], []
        self.kind, self.status, self.error, self.stop, self.loop = "run", "cut_off", None, None, None

    def column(self, name):
        k = self.names.index(name)
        return [r[k] for r in self.rows]


def _lines(path):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as f:
        for n, ln in enumerate(f, 1):
            yield n, ln.rstrip("\n").rstrip("\r")


def _floats(tokens):
    try:
        return tuple(float(t) for t in tokens)
    except ValueError:
        return None


def guess_format(path):
    base = path[:-3] if path.endswith(".gz") else path
    if base.lower().endswith(".xvg"):
        return XVG
    if base.lower().endswith((".csv", ".tsv", ".dat", ".txt")) and not _is_lammps(path):
        return TABLE
    return LAMMPS if _is_lammps(path) else TABLE


def _is_lammps(path):
    for n, ln in _lines(path):
        if ln.startswith(("LAMMPS (", "Per MPI rank memory")):
            return True
        if n > 5000:
            return False
    return False


def read_log(path):
    """The thermo blocks of a LAMMPS log, in order."""
    runs, cur, want_header, pending = [], None, False, []
    after = None  # the block that ended last, for the minimisation stats and an error right after it
    for n, ln in _lines(path):
        s = ln.strip()
        if ln.startswith("Per MPI rank memory"):
            want_header, after = True, None
            continue
        if want_header:
            if s.startswith("WARNING"):
                pending.append(s)
            if not s or s.startswith("WARNING"):
                continue
            want_header = False
            if s.startswith("----"):
                cur = Run(len(runs) + 1, [], n)
                cur.status, cur.error = "error", "thermo_style multi or yaml: not read (use thermo_style one)"
                runs.append(cur)
                cur = None
                continue
            cur = Run(len(runs) + 1, s.split(), n)
            cur.warnings, pending = [(-1, w) for w in pending], []
            runs.append(cur)
            continue
        if cur is not None:
            if s.startswith("Loop time of"):
                cur.status, cur.loop, after, cur = "complete", s, cur, None
                continue
            if s.startswith("WARNING"):
                cur.warnings.append((len(cur.rows), s))
                continue
            if s.startswith("ERROR"):
                cur.status, cur.error, cur = "error", s, None
                continue
            p = s.split()
            v = _floats(p) if len(p) == len(cur.names) else None
            if v is not None:
                cur.rows.append(v)
            elif s:
                cur.skipped.append(n)
            continue
        if s.startswith("WARNING"):
            pending.append(s)
            continue
        if after is not None:
            if s.startswith("Minimization stats"):
                after.kind = "minimize"
            elif s.startswith("Stopping criterion =") and after.kind == "minimize":
                after.stop = s.split("=", 1)[1].strip()
            elif s.startswith("ERROR") and after.error is None:
                after.error = s
    if runs and pending:
        runs[-1].warnings += [(len(runs[-1].rows), w) for w in pending]
    return runs


def read_xvg(path):
    names, legends, xlabel, run = [], {}, "x", None
    for n, ln in _lines(path):
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("@"):
            p = s[1:].split(None, 2)
            if len(p) >= 3 and p[0] == "xaxis" and p[1] == "label":
                xlabel = p[2].strip().strip('"')
            elif len(p) >= 3 and p[0].startswith("s") and p[0][1:].isdigit() and p[1] == "legend":
                legends[int(p[0][1:])] = p[2].strip().strip('"')
            continue
        if s == "&":
            if run is not None:
                run.error = "only the first set of the .xvg is read; the file holds more after its & line"
            break
        v = _floats(s.split())
        if v is None:
            if run is not None:
                run.skipped.append(n)
            continue
        if run is None:
            names = [xlabel] + [legends.get(k, "col%d" % (k + 2)) for k in range(len(v) - 1)]
            run = Run(1, names, n)
            run.kind, run.status = "series", "complete"
        if len(v) == len(names):
            run.rows.append(v)
        else:
            run.skipped.append(n)
    return [run] if run else []


def read_table(path):
    run, header = None, None
    for n, ln in _lines(path):
        s = ln.strip()
        if not s or s.startswith("#"):
            if s.startswith("#") and run is None:
                header = s.lstrip("#").replace(",", " ").split() or header
            continue
        p = next(csv.reader([s])) if "," in s else s.split()
        p = [t.strip() for t in p]
        v = _floats(p)
        if run is None:
            if v is None:
                header = p
                continue
            names = header if header and len(header) == len(v) else ["col%d" % (k + 1) for k in range(len(v))]
            run = Run(1, names, n)
            run.kind, run.status = "series", "complete"
        if v is not None and len(v) == len(run.names):
            run.rows.append(v)
        else:
            run.skipped.append(n)
    return [run] if run else []


def read(path, fmt=None):
    fmt = fmt or guess_format(path)
    return {LAMMPS: read_log, XVG: read_xvg, TABLE: read_table}[fmt](path)


def _short(v):
    return "%.10g" % v


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("input")
    ap.add_argument("-o", "--outdir")
    ap.add_argument("--format", choices=(LAMMPS, XVG, TABLE))
    a = ap.parse_args()
    if not os.path.isfile(a.input):
        print("ERROR: no file %s" % a.input)
        return 2
    fmt = a.format or guess_format(a.input)
    runs = read(a.input, fmt)
    if not runs or not any(r.rows for r in runs):
        print("STATE=EMPTY")
        print("no %s rows in %s" % ("thermo" if fmt == LAMMPS else "numeric", a.input))
        return 3
    if fmt != LAMMPS and len(runs[0].skipped) > len(runs[0].rows):
        print("STATE=EMPTY")
        print("the numbers of %s do not form one table: %d rows of %d columns, %d other lines" % (
            a.input, len(runs[0].rows), len(runs[0].names), len(runs[0].skipped)))
        return 3
    if a.outdir:
        os.makedirs(a.outdir, exist_ok=True)
    for r in runs:
        span = "%s %s..%s" % (r.names[0], _short(r.rows[0][0]), _short(r.rows[-1][0])) if r.rows else "no rows"
        print("RUN %d %s %s rows=%d %s columns=%s" % (r.index, r.kind, r.status, len(r.rows), span, ",".join(r.names)))
        seen = {}
        for at, w in r.warnings:
            where = "before" if at < 0 else "after" if at >= len(r.rows) else "during"
            seen[(where, w)] = seen.get((where, w), 0) + 1
        for (where, w), c in seen.items():
            print("  WARNING %s x%d: %s" % (where, c, w[len("WARNING:"):].strip() if w.startswith("WARNING:") else w))
        if r.stop:
            print("  STOP: %s" % r.stop)
        if r.error:
            print("  ERROR: %s" % r.error)
        if r.skipped:
            print("  SKIPPED %d lines that are not rows (first: line %d)" % (len(r.skipped), r.skipped[0]))
        if a.outdir and r.rows:
            path = os.path.join(a.outdir, "run%d.csv" % r.index)
            with open(path, "w", newline="") as f:
                w = csv.writer(f, lineterminator="\n")
                w.writerow(r.names)
                w.writerows([[_short(v) for v in row] for row in r.rows])
    last = runs[-1]
    print("STATE=DONE")
    print("FORMAT %s, %d blocks, %d complete, last block %s" % (fmt, len(runs), sum(r.status == "complete" for r in runs),
                                                                last.status))
    return 0


if __name__ == "__main__":
    sys.exit(main())
