#!/usr/bin/env python3
"""lammps_thermo.py <log> [-o <outdir>] [--timestep <dt>]: the thermo rows of a LAMMPS log, with their time.

Every thermo block of the log (one per run or minimisation), how it ended and its warnings. The time of a row: the
log's Time column when it prints one, else as LAMMPS counts it (step x timestep, summed over timestep changes and
a reset_timestep N sets it to N x timestep), in ps from the log's units (lj: in tau). Writes <outdir>/thermo.csv (every row of every block) and
<outdir>/block<k>.csv (one block, numbers only). Standard library.

In Python: sys.path.insert(0, "$MOLAGENT_SKILLS/lammps-thermo/scripts"); import lammps_thermo;
lammps_thermo.blocks(path) gives every block (index, names, rows, kind, status, error; column(name)) with no
question; lammps_thermo.read(path) also the time of each row (times) and asks (Need) what the log cannot give."""
import argparse
import csv
import gzip
import os
import re
import sys

# time unit of each units style, in ps (lj: tau, no ps)
TO_PS = {"real": 1e-3, "metal": 1.0, "si": 1e12, "cgs": 1e12, "electron": 1e-3, "micro": 1e6, "nano": 1e3, "lj": None}
# LAMMPS's timestep when the input sets none (units command doc)
DEFAULT_DT = {"lj": 0.005, "real": 1.0, "metal": 0.001, "si": 1e-8, "cgs": 1e-8, "electron": 0.001, "micro": 2.0,
              "nano": 0.00045}
UNIT_NAME = {"real": "fs", "metal": "ps", "si": "s", "cgs": "s", "electron": "fs", "micro": "us", "nano": "ns",
             "lj": "tau"}


class Block(object):
    def __init__(self, index, names):
        self.index, self.names = index, names
        self.rows, self.times, self.warnings = [], [], []
        self.kind, self.status, self.error = "run", "cut_off", None
        self.dt, self.time_from = None, None

    def column(self, name):
        k = self.names.index(name)
        return [r[k] for r in self.rows]


# first words of input lines: a log that holds one echoes its input (LAMMPS's default, echo log)
COMMANDS = {"units", "atom_style", "boundary", "read_data", "read_restart", "create_box", "pair_style", "timestep",
            "run", "minimize", "thermo", "thermo_style", "fix", "velocity", "variable", "neighbor"}


class Need(Exception):
    pass


def number(tok):
    try:
        return float(tok)
    except ValueError:
        return None


def lines(path):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as f:
        for ln in f:
            yield ln.rstrip("\n").rstrip("\r")


def blocks(path):
    """Every thermo block of the log, empty ones included, with no question: times None where the log cannot
    give them."""
    return read(path, time=False)[1]


def read(path, timestep=None, units_given=None, time=True):
    """(units, blocks, notes). The clock follows LAMMPS: time = atime + (step - atimestep) x dt. time=False: no
    Need; every block, empty ones included."""
    units, blocks, notes, echo = units_given or "lj", [], [], False
    units_seen = restart = dt_reset = False
    dt, atime, atimestep, step_now = None, None, None, None
    cur, want_header, pending, after = None, False, [], None

    def now_dt():
        """The timestep in force: the last timestep line, else LAMMPS's default (none known after a restart)."""
        return dt if dt is not None else (None if restart else DEFAULT_DT.get(units))

    def set_dt(new):
        nonlocal dt, atime, atimestep
        old = now_dt()
        if old is not None and atime is not None and step_now is not None:
            atime, atimestep = atime + (step_now - atimestep) * old, step_now
        dt = new

    for ln in lines(path):
        s = ln.strip()
        w = s.split()
        if ln.startswith("Per MPI rank memory"):
            want_header, after = True, None
            continue
        if want_header:
            if s.startswith("WARNING"):
                pending.append(s)
            if not s or s.startswith("WARNING"):
                continue
            want_header = False
            cur = Block(len(blocks) + 1, w)
            cur.warnings, pending = pending, []
            blocks.append(cur)
            if s.startswith("---"):  # thermo_style multi (------------ Step), yaml (---)
                cur.names, cur.status, cur.error = [], "error", "thermo_style multi or yaml: not read (use thermo_style one)"
                cur = None
                continue
            if dt is None and "Time" not in w and time:
                if dt_reset:
                    raise Need("the input changes the timestep during the run (fix dt/reset): the time needs "
                               "time in its thermo_style | stop")
                if timestep is not None:
                    dt = timestep
                elif restart:
                    raise Need("block %d starts after a restart file, and the log has no timestep line after it: "
                               "the timestep is inside the restart file; the timestep in the log's units, as "
                               "--timestep <dt> | stop" % cur.index)
                elif not echo:
                    raise Need("the log does not show its input (no timestep line); the timestep in the log's "
                               "units, as --timestep <dt> | stop")
                else:
                    dt = DEFAULT_DT.get(units)
                    notes.append("no timestep line before block %d: LAMMPS's default for units %s, %g %s"
                                 % (cur.index, units, dt, UNIT_NAME.get(units, "")))
            cur.dt = dt
            continue
        if cur is not None:
            if s.startswith("Loop time of"):
                cur.status, after, cur = "complete", cur, None
            elif s.startswith("WARNING"):
                cur.warnings.append(s)
            elif s.startswith("ERROR"):
                cur.status, cur.error, cur = "error", s, None
            elif len(w) == len(cur.names):
                v = [number(t) for t in w]
                if None not in v:
                    cur.rows.append(v)
                    if "Step" in cur.names:
                        step_now = v[cur.names.index("Step")]
                        if atime is None and dt is not None:
                            # after a restart file the time before it is inside the file: count from here
                            atime, atimestep = (0.0 if restart else step_now * dt), step_now
                    cur.times.append(clock(cur, v, units, dt, atime, atimestep))
            continue
        if s.startswith("WARNING"):
            pending.append(s)
            continue
        if after is not None:
            if s.startswith("Minimization stats"):
                after.kind = "minimize"
                # a minimisation takes no time: LAMMPS goes on from the time it started at
                if after.times and after.times[0] is not None and after.time_from == "step x timestep":
                    atime, atimestep = after.times[0], step_now
            elif s.startswith("ERROR") and after.error is None:
                after.error = s
        if s.startswith("Reading restart file"):
            w = ["read_restart"]
        elif s.startswith("Reading data file"):
            w = ["read_data"]
        if not w:
            continue
        # LAMMPS's own lines are indented ("  read_data CPU = ..."); an echoed command starts the line
        echo = echo or (w[0] in COMMANDS and ln[:1] not in (" ", "	") and not s.startswith("Reading"))
        if w[0] == "units" and len(w) > 1:
            if not units_given:
                units = w[1]
            units_seen = True
        elif w[0] == "timestep" and len(w) > 1 and number(w[1]) is not None:
            set_dt(number(w[1]))
        elif w[0] == "reset_timestep" and len(w) > 1 and number(w[1]) is not None:
            # LAMMPS sets the time to N x timestep, or to the time keyword's value
            step_now = atimestep = number(w[1])
            d = now_dt()
            atime = number(w[3]) if len(w) > 3 and w[2] == "time" else (step_now * d if d is not None else None)
        elif w[0] in ("read_data", "create_box"):
            step_now = atimestep = 0.0
            atime = 0.0
        elif w[0] == "read_restart":
            # the restart file sets the step, the time and the timestep; none of them is in the log
            restart, dt, atime, atimestep, step_now = True, None, None, None, None
        elif len(w) > 3 and w[0] == "fix" and w[3] == "dt/reset":
            dt_reset = True
    if blocks and pending:
        blocks[-1].warnings += pending
    if not units_seen and not units_given and time:
        if restart:
            raise Need("the log reads a restart file and has no units line: the units are inside the restart "
                       "file; the units style (real, metal, lj, ...), as --units <style> | stop")
        if not echo:
            raise Need("the log does not show its input (no units line); the units style (real, metal, lj, ...), "
                       "as --units <style> | stop")
        notes.append("no units line: LAMMPS's default, lj (time in tau)")
    if restart and any(b.time_from == "step x timestep" for b in blocks):
        notes.append("the log reads a restart file: the time counts from its first row after it (0); the time "
                     "before is inside the restart file (time in thermo_style prints LAMMPS's own)")
    return units, (blocks if not time else [b for b in blocks if b.rows or b.error]), notes


def clock(block, v, units, dt, atime, atimestep):
    """The time of one row in the log's time unit: its Time column, else LAMMPS's count; None without a Step."""
    if "Time" in block.names:
        block.time_from = "Time column"
        return v[block.names.index("Time")]
    if "Step" not in block.names or dt is None or atime is None:
        return None
    block.time_from = "step x timestep"
    return atime + (v[block.names.index("Step")] - atimestep) * dt


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False, description=__doc__.split("\n")[0])
    ap.add_argument("log", help="a LAMMPS log or a job's screen output, gzipped or not")
    ap.add_argument("-o", "--outdir", help="default: <log folder>/thermo")
    ap.add_argument("--timestep", type=float, help="the timestep in the log's units, when the log does not hold it")
    ap.add_argument("--units", choices=sorted(TO_PS), help="the units style, when the log does not hold it")
    a = ap.parse_args()
    if not os.path.isfile(a.log):
        print("ERROR: no file %s" % a.log)
        return 2
    if not any(ln.startswith(("LAMMPS (", "Per MPI rank memory")) for ln in lines(a.log)):
        print("ERROR: %s is not a LAMMPS log (no 'LAMMPS (' or 'Per MPI rank memory' line)" % a.log)
        return 2
    try:
        units, blocks, notes = read(a.log, a.timestep, a.units)
    except Need as e:
        print("STATE=NEEDS_INPUT")
        print("NEED: %s" % e)
        return 10
    if not any(b.rows for b in blocks):
        for b in blocks:
            print("BLOCK %d %s %s: %s" % (b.index, b.kind, b.status, b.error))
        print("STATE=NO_THERMO")
        print("no thermo rows in %s" % a.log)
        return 3
    conv = TO_PS.get(units)
    tname = "time_ps" if conv is not None else "time_" + UNIT_NAME.get(units, units)
    outdir = a.outdir or os.path.join(os.path.dirname(os.path.abspath(a.log)), "thermo")
    os.makedirs(outdir, exist_ok=True)
    print("LOG %s" % os.path.abspath(a.log))
    print("UNITS %s, time in %s" % (units, "ps" if conv is not None else UNIT_NAME.get(units, units)))
    allnames = []
    for b in blocks:
        allnames += [n for n in b.names if n not in allnames and b.rows]
    with open(os.path.join(outdir, "thermo.csv"), "w", newline="") as fh:
        out = csv.writer(fh)
        out.writerow(["block", "kind", tname] + allnames)
        for b in blocks:
            for t, r in zip(b.times, b.rows):
                d = dict(zip(b.names, r))
                out.writerow([b.index, b.kind, fmt(t, conv)] + [("%.10g" % d[n]) if n in d else "" for n in allnames])
    last = None
    for b in blocks:
        for wl in b.warnings:
            print("  %s" % wl)
        if not b.rows:
            print("BLOCK %d %s %s: %s" % (b.index, b.kind, b.status, b.error))
            continue
        path = os.path.join(outdir, "block%d.csv" % b.index)
        with open(path, "w", newline="") as fh:
            out = csv.writer(fh)
            out.writerow(([tname] if b.time_from else []) + b.names)
            for t, r in zip(b.times, b.rows):
                out.writerow(([fmt(t, conv)] if b.time_from else []) + ["%.10g" % x for x in r])
        step = ("Step %.10g..%.10g" % (b.rows[0][b.names.index("Step")], b.rows[-1][b.names.index("Step")])
                if "Step" in b.names else "no Step column")
        span = ("%s %s..%s (%s%s)" % (tname, fmt(b.times[0], conv), fmt(b.times[-1], conv), b.time_from,
                                      ", dt %g %s" % (b.dt, UNIT_NAME.get(units, "")) if b.time_from == "step x timestep" else "")
                if b.time_from else "no time (no Step column)")
        print("BLOCK %d %s %s rows %d %s %s CSV=%s" % (b.index, b.kind, b.status, len(b.rows), step, span, path))
        if b.error:
            print("  %s" % b.error)
        if b.kind == "run" and len(b.rows) > 1:
            last = path
    for n in notes:
        print("NOTE: %s" % n)
    print("CSV=%s" % os.path.join(outdir, "thermo.csv"))
    if last:
        print("LAST_RUN=%s" % last)
    print("STATE=DONE")
    return 0


def fmt(t, conv):
    if t is None:
        return ""
    return "%.10g" % (t * conv if conv is not None else t)


if __name__ == "__main__":
    sys.exit(main())
