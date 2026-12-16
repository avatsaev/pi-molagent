#!/usr/bin/env python3
"""check_log.py <log> [--job-out <file>]: why a LAMMPS run stopped, or whether a run that ended is sound.

Reads the log (log.lammps or the job's screen output) and, when given, the scheduler's output of the job. The thermo
blocks come from lammps-thermo. Prints CHECK lines, the error and the command it stopped on, CAUSE=, VERDICT= and NEXT=.
The causes and their next steps: references/causes.md. Standard library."""
import argparse
import math
import os
import re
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

# (cause, pattern of the ERROR line or of a scheduler line, next step); the first that matches is the cause
CAUSES = [
    ("blew_apart", r"(Bond|Angle|Dihedral|Improper) atoms \S+ \S+.* missing|Out of range atoms|Lost atoms|Non-numeric atom coords|"
                   r"Shake atoms .* missing|Shake determinant",
     "the structure blew apart: restart from a frame before the step (lammps-restart) with a smaller timestep; at once after the start: minimise first (lammps-run relax)"),
    ("neighbor_overflow", r"Neighbor list overflow|Too many neighbor bins|Too many atom sorting bins",
     "the neighbor lists overflowed: neigh_modify one <larger> page <larger>, or the system collapsed (check the density)"),
    ("dump_snapshot", r"Dump file does not contain requested snapshot|Expected integer parameter instead of .*read_dump",
     "read_dump names a step the dump does not hold: the steps it holds are its ITEM: TIMESTEP lines (lammps-restart writes this line)"),
    ("missing_file", r"Cannot open|No such file|Could not open",
     "a file the input reads is not there: the path in the Last command line"),
    ("unknown_style", r"Unrecognized \S+ style|Unknown \S+ style|Unrecognized command|Unknown command|Package \S+ is not installed",
     "this LAMMPS build lacks the style or the command: a build with its package (lammps skill, references/running.md), or another style"),
    ("kspace", r"Must use kspace_modify gewald|Must redefine kspace_style|KSpace style .* requires|kspace_style requires",
     "the kspace setup does not fit the system: lammps skill, references/crashes.md"),
    ("command_order", r"before simulation box is defined|before .* is defined|Cannot .* after simulation box is defined",
     "a command comes before the box or the style it needs: move it after read_data"),
    ("data_file", r"Unknown identifier in data file|Unexpected end of data file|Incorrect format in \S+ section",
     "read_data reads a file that is not a LAMMPS data file (a binary restart goes to read_restart), or a section with "
     "wrong lines: the file in the Last command line"),
    ("input_error", r"Illegal|Expected (integer|floating point)|Incorrect args|Invalid|Unexpected|Unknown identifier|Variable .* is not",
     "an input line is wrong: the Last command line and the LAMMPS manual page of that command"),
    ("memory", r"Failed to allocate|Out Of Memory|oom.kill|out of memory",
     "the job ran out of memory: more memory per task, or more nodes"),
    ("time_limit", r"DUE TO TIME LIMIT|TIME LIMIT|Job .* exceeded .* time limit",
     "the job hit its time limit: continue from the last frame or restart file (lammps-restart)"),
    ("cancelled", r"CANCELLED|Terminated|killed|KILLED",
     "the job was cancelled or killed: continue from the last frame or restart file (lammps-restart)"),
]
HEAT_K = 100.0   # a runaway is above 3 times the run's median temperature and above it by this many kelvin
WARN_DOUBT = re.compile(r"Dihedral problem|Angle problem|Improper problem|Bond atom missing in image check|"
                        r"Temperature.*not|Shake .* did not converge")


def text(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read().split("\n")


def first_cause(line):
    for cause, pat, nxt in CAUSES:
        if re.search(pat, line):
            return cause, nxt
    return "error", "read the error line and the LAMMPS manual page of the Last command"


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("log")
    ap.add_argument("--job-out", help="the scheduler's output of the job, when the log is a separate file")
    a = ap.parse_args()
    for p in [a.log] + ([a.job_out] if a.job_out else []):
        if not os.path.isfile(p):
            print("ERROR: no file %s" % p)
            return 2
    lines = text(a.log)
    if not any(ln.startswith(("LAMMPS (", "Per MPI rank memory", "units ", "read_data", "ERROR")) for ln in lines[:5000]):
        print("ERROR: %s is not a LAMMPS log or screen output" % a.log)
        return 2
    job = text(a.job_out) if a.job_out else []
    runs = lammps_thermo.blocks(a.log)
    done = sum(r.status == "complete" for r in runs)
    print("RUNS %d blocks (%d run, %d minimize), %d complete%s" % (
        len(runs), sum(r.kind == "run" for r in runs), sum(r.kind == "minimize" for r in runs), done,
        ", last %s at %s %.10g" % (runs[-1].status, runs[-1].names[0], runs[-1].rows[-1][0]) if runs and runs[-1].rows else ""))
    errors = [ln.strip() for ln in lines if ln.startswith("ERROR")]
    last_cmd = next((ln.split(":", 1)[1].strip() for ln in reversed(lines) if ln.startswith("Last command:")), None)
    sched = [ln.strip() for ln in job + lines if re.search(r"DUE TO TIME LIMIT|CANCELLED|oom.kill|Out Of Memory|"
                                                           r"slurmstepd.*(Killed|Terminated)", ln)]
    wall = any(ln.startswith("Total wall time") for ln in lines)
    warns = {}
    for ln in lines:
        if ln.startswith("WARNING"):
            k = re.sub(r"\(src/[^)]*\)", "", ln[8:]).strip()
            k = re.sub(r"[-+]?\d[\d.eE+-]*", "#", k)
            warns[k] = warns.get(k, 0) + 1
    bad_rows = [(r.index, row[0]) for r in runs for row in r.rows if any(not math.isfinite(v) for v in row)]
    bad_last = [b for b in bad_rows if runs and b[0] == runs[-1].index]
    hot = None
    for r in runs:
        if "Temp" in r.names and r.kind == "run" and len(r.rows) >= 5:
            t = r.column("Temp")
            med = sorted(t)[len(t) // 2]
            if med > 0 and t[-1] > 3 * med and t[-1] > med + HEAT_K:
                hot = (r.index, t[-1], med)

    print("CHECK ended: %s" % ("yes (Total wall time)" if wall else "no Total wall time line: the run stopped before its end"))
    print("CHECK errors: %d" % len(errors) + (" (first: %s)" % errors[0][:160] if errors else ""))
    if last_cmd:
        print("CHECK last command: %s" % last_cmd[:160])
    print("CHECK scheduler: %s" % (sched[0][:160] if sched else "no time-limit, cancel or memory line"))
    print("CHECK thermo: %s" % ("%d rows with nan or inf, first in block %d at %.10g" % (len(bad_rows), bad_rows[0][0], bad_rows[0][1])
                                if bad_rows else "finite"))
    if hot:
        print("CHECK temperature: block %d ends at %.4g, %.1f x its median %.4g" % (hot[0], hot[1], hot[1] / hot[2], hot[2]))
    for k, c in sorted(warns.items(), key=lambda x: -x[1])[:6]:
        print("CHECK warning x%d: %s" % (c, k[:150]))

    if errors:
        cause, nxt = first_cause(errors[0])
        step = re.search(r"at step (\d+)", errors[0])
        if step:
            print("DETAIL the error is at step %s" % step.group(1))
        verdict = "FAIL"
    elif sched and not wall:
        cause, nxt = first_cause(sched[0])
        verdict = "FAIL"
    elif bad_last:
        cause, nxt, verdict = "nonfinite", "the thermo turned nan or inf: the structure blew apart; restart before it (lammps-restart) with a smaller timestep", "FAIL"
    elif not wall:
        cause, verdict = "cut_off", "DOUBT"
        nxt = ("the log ends without an error or a Total wall time line: the job is still running, or was stopped without a "
               "message; check the job (squeue, sacct), then continue from the last frame (lammps-restart)")
    elif bad_rows:
        cause, verdict = "nonfinite_earlier", "DOUBT"
        nxt = "an earlier run of the log has nan or inf in its thermo, the last run is finite: look at that run first"
    elif hot:
        cause, verdict = "heating", "DOUBT"
        nxt = "the temperature ran away at the end: check the thermostat and the timestep before using this run"
    elif any(WARN_DOUBT.search(k) for k in warns):
        cause, verdict = "geometry_warnings", "DOUBT"
        nxt = "LAMMPS warned of distorted angles or dihedrals: look at the structure before using this run"
    else:
        cause, verdict = "none", "PASS"
        nxt = "the run ended normally: its values: lammps-thermo; is it settled: equilibration-check"
    print("CAUSE=%s" % cause)
    print("VERDICT=%s" % verdict)
    print("NEXT=%s" % nxt)
    return {"PASS": 0, "FAIL": 1, "DOUBT": 3}[verdict]


if __name__ == "__main__":
    sys.exit(main())
