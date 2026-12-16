#!/usr/bin/env python3
"""continue_run.py <input> --log <log> [-o <folder>] [--restart <file> | --dump <file>] [--before <steps>]
[--dt <timestep>] [--temperature <T>] [--job <job script>]: the input that continues a stopped LAMMPS run, in a
folder of its own.

The log's thermo blocks are matched, in order, to the input's run and minimize commands (its phases): that gives the
phase the run stopped in and the first and last step of each phase. The start point is the newest restart file the
input wrote (restart, write_restart) whose step is at or before the stop (less --before), else the last whole frame of
its text dump there. The new folder (default: run<k> beside the input, or the next run<k> when the input is in one)
gets the input under its own name, changed so:
  restart file:  read_data replaced by read_restart <file>; before it, the commands the restart file holds
                 (units, atom_style, boundary, *_style, special_bonds, ...) commented out
  dump frame:    read_dump <dump> <step> x y z [vx vy vz] [ix iy iz] box yes replace yes  after read_data
  the run and minimize commands of the phases before the start point, with their velocity, reset_timestep and
  write_* commands, commented out ("# continue_run: ")
  the phase of the start point run as  run <steps left> start <its first step> stop <its last step>, so a ramped fix
  goes on where it was; a minimisation is run again
  velocity all create <T> before it when the start point holds no velocities (a dump without vx vy vz)
  every file it reads pointed back to the old folder; the files it writes keep their names, in the new folder
Standard library."""
import argparse
import glob
import math
import os
import re
import shutil
import struct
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

TAG = "# continue_run: "
LOOPS = ("jump", "label", "next", "include", "if", "loop")
ONE_TIME = ("velocity", "reset_timestep", "write_data", "write_restart", "write_dump", "write_coeff")
CHANGES_ATOMS = ("create_atoms", "delete_atoms", "change_box", "replicate", "displace_atoms", "delete_bonds", "create_bonds")
IN_RESTART = ("units", "atom_style", "dimension", "boundary", "atom_modify", "pair_style", "bond_style", "angle_style",
              "dihedral_style", "improper_style", "special_bonds", "pair_modify")
AFTER_RESTART = ("kspace_style", "kspace_modify", "neighbor", "neigh_modify")   # not in a restart file: re-issued after it
TEXT_DUMPS = ("atom", "custom", "atom/gz", "custom/gz", "atom/zstd", "custom/zstd")


class Stop(Exception):
    pass


QUOTED = re.compile(r"\"\"\"[\s\S]*?\"\"\"|\"[^\"]*\"|'[^']*'")


def split_comment(line):
    """(code, '#', comment): the first # outside quotes starts the comment."""
    pos = 0
    for m in QUOTED.finditer(line):
        k = line.find("#", pos, m.start())
        if k >= 0:
            return line[:k], "#", line[k + 1:]
        pos = m.end()
    k = line.find("#", pos)
    return (line[:k], "#", line[k + 1:]) if k >= 0 else (line, "", "")


def outside_quotes(code, fn):
    """code with fn applied to its parts outside quotes."""
    out, pos = [], 0
    for m in QUOTED.finditer(code):
        out += [fn(code[pos:m.start()]), m.group(0)]
        pos = m.end()
    return "".join(out + [fn(code[pos:])])


def commands(path):
    """the input's lines, and [(first line, last line, words)] of its commands: '&' joined, comments dropped."""
    raw = open(path).read().split("\n")
    out, i = [], 0
    while i < len(raw):
        j, text = i, split_comment(raw[i])[0].rstrip()
        while text.endswith("&") and j + 1 < len(raw):
            j += 1
            text = text[:-1] + " " + split_comment(raw[j])[0].strip()
        if text.strip():
            out.append((i, j, text.split()))
        i = j + 1
    return raw, out


def plain_vars(cmds):
    v = {}
    for _, _, w in cmds:
        if w[0] == "variable" and len(w) == 4 and w[2] in ("equal", "index", "string"):
            try:
                v[w[1]] = float(w[3])
            except ValueError:
                pass
    return v


def number(tok, var):
    m = re.fullmatch(r"\$\{(\w+)\}|\$(\w)|v_(\w+)", tok)
    if m:
        name = m.group(1) or m.group(2) or m.group(3)
        if name not in var:
            raise Stop("%s is a variable that is not a plain number" % tok)
        return var[name]
    return float(tok)


def restart_step(path):
    """the step a LAMMPS binary restart file holds, from its header; None when it is not one this reads."""
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
    except OSError:
        return None
    if not head.startswith(b"LammpS RestartT\0"):
        return None
    pos, ints = 16 + 8, {}                                   # magic, then the endian and revision ints
    try:
        for _ in range(20):
            flag, = struct.unpack_from("<i", head, pos)
            pos += 4
            if flag in (0, 4):                               # VERSION, UNITS: length, then the characters
                n, = struct.unpack_from("<i", head, pos)
                pos += 4 + n
            elif flag == 5:                                  # NTIMESTEP: a bigint of the size BIGINT (3) gave
                return struct.unpack_from("<q" if ints.get(3, 8) == 8 else "<i", head, pos)[0]
            else:
                ints[flag], = struct.unpack_from("<i", head, pos)
                pos += 4
    except struct.error:
        return None
    return None


def dump_frames(path):
    """[(step, whole)] of a text dump's frames by its ITEM lines; its last column names; its atom count."""
    import gzip
    steps, n, got, state, cols = [], 0, 0, None, []
    with (gzip.open(path, "rt") if path.endswith(".gz") else open(path)) as f:
        for ln in f:
            if ln.startswith("ITEM:"):
                if ln.startswith("ITEM: TIMESTEP"):
                    if steps:
                        steps[-1][1] = got >= n
                    state = "step"
                elif ln.startswith("ITEM: NUMBER OF ATOMS"):
                    state = "n"
                elif ln.startswith("ITEM: ATOMS"):
                    cols, got, state = ln.split()[2:], 0, "atoms"
                else:
                    state = None
            elif state == "step":
                steps.append([int(ln.split()[0]), False])
                state = None
            elif state == "n":
                n, state = int(ln.split()[0]), None
            elif state == "atoms" and ln.strip():
                got += 1
    if steps:
        steps[-1][1] = got >= n
    return [(s, w) for s, w in steps], cols, n


def written_files(cmds):
    files = []
    for _, _, w in cmds:
        if w[0] == "dump" and len(w) > 5:
            files.append(w[5])
        elif w[0] in ("write_data", "write_restart", "log") and len(w) > 1:
            files.append(w[1])
        elif w[0] == "write_dump" and len(w) > 3:
            files.append(w[3])
        elif w[0] == "restart" and len(w) > 2:
            files += [x for x in w[2:4] if x not in ("fileper", "nfile")]
        elif w[0] == "fix" and len(w) > 3 and (w[3] == "print" or w[3].startswith("ave/")):
            files += [w[w.index(k) + 1] for k in ("file", "append") if k in w and w.index(k) + 1 < len(w)]
    return set(files)


def new_folder(input_path):
    here = os.path.dirname(os.path.abspath(input_path))
    m = re.fullmatch(r"run(\d+)", os.path.basename(here))
    base, k = (os.path.dirname(here), int(m.group(1)) + 1) if m else (here, 2)
    while os.path.exists(os.path.join(base, "run%d" % k)):
        k += 1
    return os.path.join(base, "run%d" % k)


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("input")
    ap.add_argument("--log", required=True, help="the log or screen output of the stopped run")
    ap.add_argument("-o", "--outdir", help="the new run folder; default run<k> beside the input")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--restart", help="the restart file to start from; default the newest the input wrote")
    src.add_argument("--dump", help="start from this text dump's last whole frame instead of a restart file")
    ap.add_argument("--before", type=int, default=0, help="start at least this many steps before the stop")
    ap.add_argument("--dt", type=float, help="a timestep for the rest of the phase the run goes on in")
    ap.add_argument("--temperature", type=float, help="T for velocity create when a dump holds no velocities")
    ap.add_argument("--seed", type=int, default=4928459)
    ap.add_argument("--job", help="the job script of the stopped run, copied into the new folder")
    a = ap.parse_args()
    for p in [a.input, a.log] + [x for x in (a.job, a.restart, a.dump) if x]:
        if not os.path.isfile(p):
            print("ERROR: no file %s" % p)
            return 2
    a.outdir = os.path.abspath(a.outdir or new_folder(a.input))
    if os.path.exists(a.outdir):
        print("ERROR: %s exists; give a new folder" % a.outdir)
        return 2
    try:
        return write(a)
    except Stop as e:
        print("STATE=NOT_WRITTEN")
        print("ERROR: %s" % e)
        return 1


def write(a):
    here = os.path.dirname(os.path.abspath(a.input))
    at = lambda f: f if os.path.isabs(f) else os.path.join(here, f)  # noqa: E731
    back = lambda f: os.path.relpath(os.path.abspath(f), a.outdir)  # noqa: E731
    raw, cmds = commands(a.input)
    loops = sorted({w[0] for _, _, w in cmds if w[0] in LOOPS})
    if loops:
        raise Stop("the input uses %s: its phases cannot be matched to the log; continue it by hand" % ", ".join(loops))
    var = plain_vars(cmds)
    phases = [k for k, (_, _, w) in enumerate(cmds) if w[0] in ("run", "minimize")]
    reads = [k for k, (_, _, w) in enumerate(cmds) if w[0] in ("read_data", "read_restart")]
    if not phases:
        raise Stop("the input has no run or minimize command")
    if len(reads) != 1:
        raise Stop("the input must read its atoms with one read_data or read_restart command")
    blocks = lammps_thermo.blocks(a.log)
    if not blocks or not blocks[0].rows:
        raise Stop("thermo block 1 has no rows: %s" % blocks[0].error if blocks and blocks[0].error
                   else "the log has no thermo rows: the run never started")
    if len(blocks) > len(phases):
        raise Stop("the log has %d thermo blocks, the input %d run and minimize commands: not the same run"
                   % (len(blocks), len(phases)))
    for b, k in zip(blocks, phases):
        w = cmds[k][2]
        # a minimisation that did not end has no Minimization stats line: its kind is known only when it ended
        if b.status == "complete" and (b.kind == "minimize") != (w[0] == "minimize"):
            raise Stop("thermo block %d is a %s, the input's %s is not" % (b.index, b.kind, " ".join(w)))
        # one step per iteration: a block longer than the minimisation's maxiter is not that minimisation
        if w[0] == "minimize" and len(w) > 3 and b.rows:
            try:
                most = number(w[3], var)
            except (Stop, ValueError):
                most = None
            if most is not None and b.rows[-1][0] - b.rows[0][0] > most:
                raise Stop("thermo block %d runs %d steps, more than the input's %s allows: not the same run"
                           % (b.index, b.rows[-1][0] - b.rows[0][0], " ".join(w)))
    if blocks[-1].status == "complete" and len(blocks) == len(phases):
        raise Stop("every phase of the input ended in the log: there is nothing to continue")
    starts = [b.rows[0][0] for b in blocks if b.rows]
    # a phase stopped before its first row (lost atoms at its setup, a log cut after the header) ends at the last row
    last_row = next(b.rows[-1][0] for b in reversed(blocks) if b.rows)

    def span(p):
        """first and last step of phase p; last None for a minimisation."""
        w = cmds[phases[p]][2]
        first = starts[p] if p < len(starts) else last_row
        if w[0] == "minimize":
            return first, None
        n = number(w[1], var)
        last = n if "upto" in w else first + n
        if "start" in w:
            first = number(w[w.index("start") + 1], var)
        if "stop" in w:
            last = number(w[w.index("stop") + 1], var)
        return first, last

    stop_step = last_row
    err = next((re.search(r"at step (\d+)", ln) for ln in lammps_thermo.lines(a.log) if ln.startswith("ERROR")), None)
    if err:
        stop_step = min(stop_step, float(err.group(1)))
    limit = stop_step - a.before

    # the start point: the newest restart file at or before the limit, else the dump's last whole frame there
    kind, vel, img = None, True, True
    if not a.dump:
        cands = [a.restart] if a.restart else []
        if not a.restart:
            for _, _, w in cmds:
                if w[0] == "restart" and len(w) > 2:
                    for f in w[2:4]:
                        cands += glob.glob(at(f).replace("*", "[0-9]*")) if "*" in f else [at(f)]
                elif w[0] == "write_restart" and len(w) > 1:
                    cands.append(at(w[1]))
        steps = [(restart_step(f), f) for f in dict.fromkeys(cands) if os.path.isfile(f)]
        if a.restart and steps[0][0] is None:
            raise Stop("%s is not a LAMMPS binary restart file this reads" % a.restart)
        ok = [(s, f) for s, f in steps if s is not None and s <= limit]
        if a.restart and not ok:
            raise Stop("%s holds step %d, after step %d" % (a.restart, steps[0][0], limit))
        if ok:
            S, start_file = max(ok)
            kind = "restart"
    if kind is None:
        dumps = [w for _, _, w in cmds if w[0] == "dump" and len(w) > 5 and w[3] in TEXT_DUMPS and not re.search(r"[*%$]", w[5])]
        start_file = a.dump or (at(dumps[0][5]) if dumps else None)
        if not start_file or not os.path.isfile(start_file):
            raise Stop("no restart file at or before step %d, and no text dump (%s): give --restart or --dump"
                       % (limit, start_file or "the input writes none"))
        frames, cols, n_atoms = dump_frames(start_file)
        ok = [s for s, whole in frames if whole and s <= limit]
        if not ok:
            raise Stop("%s has no whole frame at or before step %d" % (start_file, limit))
        S, kind = ok[-1], "dump"
        vel = all(c in cols for c in ("vx", "vy", "vz"))
        img = all(c in cols for c in ("ix", "iy", "iz"))
    if S < starts[0]:
        raise Stop("the start point, step %d, is before the first phase, step %d" % (S, starts[0]))
    # a reset_timestep between runs can give two phases the same steps: then S does not name one phase
    ends = [b.rows[-1][0] for b in blocks if b.rows]
    cands = [k for k in range(len(starts)) if starts[k] <= S <= ends[k]]
    if len(cands) > 1 and not (len(cands) == 2 and cands[1] == cands[0] + 1 and S == ends[cands[0]] == starts[cands[1]]):
        raise Stop("step %d lies in phases %s: the input resets the timestep between them; continue it by hand"
                   % (S, ", ".join(str(k + 1) for k in cands)))
    # the phase of the start point: the last that began at or before S; a phase that ended at S hands on to the next
    p = max(k for k in range(len(starts)) if starts[k] <= S)
    if blocks[p].status == "complete" and S >= blocks[p].rows[-1][0]:
        p += 1
    first, last = span(p)
    if kind == "dump" and not vel and a.temperature is None:
        print("STATE=NEEDS_INPUT")
        print("NEED: %s holds no velocities: the temperature to start the atoms at (the thermostat's target at step "
              "%d), as --temperature <T> | stop" % (start_file, S))
        return 10
    kept = phases[p]
    if kind == "dump":
        moved = sorted({w[0] for k, (_, _, w) in enumerate(cmds) if reads[0] < k < kept and w[0] in CHANGES_ATOMS})
        if moved:
            raise Stop("the input runs %s before the phase it goes on in: a dump frame cannot carry that; start from a "
                       "restart file (--restart)" % ", ".join(moved))
    old_dt = None
    if a.dt is not None:
        tok = next((w[1] for _, _, w in reversed(cmds[:kept]) if w[0] == "timestep" and len(w) > 1), None)
        if tok is None:
            raise Stop("--dt needs a timestep command in the input before the phase")
        try:
            old_dt = number(tok, var)
        except ValueError:
            raise Stop("--dt needs the input's timestep as a number; it is %s" % tok)

    # the new input
    out = list(raw)

    def comment(k):
        i, j, _ = cmds[k]
        for m in range(i, j + 1):
            out[m] = TAG + raw[m]

    for k, (_, _, w) in enumerate(cmds):
        if (k < kept and (w[0] in ("run", "minimize") or w[0] in ONE_TIME)) or \
           (kind == "restart" and k < reads[0] and w[0] in IN_RESTART) or \
           (kind == "restart" and reads[0] < k < kept and w[0] in CHANGES_ATOMS):
            comment(k)
    i_rd, j_rd, _ = cmds[reads[0]]
    moved = []
    if kind == "restart":
        comment(reads[0])
        for k, (i, j, w) in enumerate(cmds[:reads[0]]):
            if w[0] in AFTER_RESTART:
                moved.append("\n".join(raw[i:j + 1]))
                comment(k)
    written, pointed = written_files(cmds), set()
    # a file the input writes goes into the new folder: at its place relative to the old folder, else by its name
    moved_out = {}
    for f in written:
        full = os.path.normpath(at(f))
        inside = os.path.commonpath([full, here]) == here
        new = os.path.relpath(full, here) if inside else os.path.basename(full)
        if new != f:
            moved_out[f] = new
    def swap(text, old, new):
        return re.sub(r"(?<!\S)%s(?!\S)" % re.escape(old), new, text)

    def to_paths(part):
        for old, new in moved_out.items():
            part = swap(part, old, new)
        for tok in set(part.split()):
            # a file it reads: a name with a dot or a slash, that is a file of the old folder, and not one it writes
            if (("." in tok or "/" in tok) and tok not in written and tok not in moved_out.values()
                    and not os.path.isabs(tok) and not re.fullmatch(r"[-+.\deE]+", tok) and os.path.isfile(at(tok))):
                part = swap(part, tok, back(at(tok)))
                pointed.add(tok)
        return part

    for i, j, w in cmds:
        for m in range(i, j + 1):
            if not out[m].startswith(TAG):
                code, sep, note = split_comment(out[m])
                out[m] = outside_quotes(code, to_paths) + sep + note
    if kind == "restart":
        out[j_rd] += "\n" + "\n".join(["read_restart %s" % back(start_file)] + moved)
    else:
        fields = "x y z" + (" vx vy vz" if vel else "") + (" ix iy iz" if img else "")
        out[j_rd] += "\nread_dump %s %d %s box yes replace yes" % (back(start_file), S, fields)
    i0, j0, w0 = cmds[kept]
    lines = ["timestep %g" % a.dt] if a.dt is not None else []
    if not vel:
        lines.append("velocity all create %g %d dist gaussian" % (a.temperature, a.seed))
    if w0[0] == "run":
        left = int(round(last - S))
        if a.dt is not None:
            ratio = old_dt / a.dt
            left_new = int(math.ceil(left * ratio))
            start_new = S - int(round((S - first) * ratio))
            if start_new < 0:
                raise Stop("with --dt %g the phase's ramp would need a run start of step %d, and LAMMPS takes none below "
                           "0: continue without --dt, or from a later start point" % (a.dt, start_new))
            lines.append("run %d start %d stop %d" % (left_new, start_new, S + left_new))
            lines.append("timestep %g" % old_dt)
        else:
            lines.append("run %d start %d stop %d" % (left, first, last))
        print("PHASE %d of %d: %s; steps %d to %d; stopped at %d; %d steps left from %d"
              % (p + 1, len(phases), " ".join(w0), first, last, stop_step, left, S))
    else:
        lines.append(" ".join(w0))
        print("PHASE %d of %d: %s; stopped at step %d; the minimisation runs again from step %d"
              % (p + 1, len(phases), " ".join(w0), stop_step, S))
    comment(kept)
    out[j0] += "\n" + "\n".join(lines)
    os.makedirs(a.outdir)
    for f in set(moved_out.values()) | written:
        if not os.path.isabs(f) and os.path.dirname(f):
            os.makedirs(os.path.join(a.outdir, os.path.dirname(f)), exist_ok=True)
    new_in = os.path.join(a.outdir, os.path.basename(a.input))
    with open(new_in, "w") as f:
        f.write("\n".join(out).rstrip("\n") + "\n")
    if kind == "restart":
        print("START restart file %s, step %d" % (start_file, S))
    else:
        print("START dump %s, step %d (%d atoms; %s%s)" % (start_file, S, n_atoms,
              "velocities" if vel else "no velocities: created at %g K" % a.temperature, ", image flags" if img else ""))
    for m in moved:
        print("MOVED after read_restart: %s" % " ".join(m.split()))
    for old, new in sorted(moved_out.items()):
        print("WRITES %s -> %s" % (old, os.path.join(a.outdir, new)))
    for tok in sorted(pointed):
        print("READS %s -> %s" % (tok, back(at(tok))))
    if a.dt is not None:
        print("TIMESTEP %g for the rest of phase %d, then %g" % (a.dt, p + 1, old_dt))
    if a.job:
        job = open(a.job).read()
        if "job_body.sh" in job:
            print("NOTE: %s is lammps-run's: it runs the old plan; no job script written. Run the new input with "
                  "LAMMPS in %s (-in %s)" % (a.job, a.outdir, os.path.basename(a.input)))
        else:
            jo = os.path.join(a.outdir, os.path.basename(a.job))
            with open(jo, "w") as f:
                f.write(job.replace(here + "/", a.outdir + "/").replace(here + "\n", a.outdir + "\n"))
            shutil.copymode(a.job, jo)
            print("JOB %s (the old folder's path in it replaced by the new; submit it from %s)" % (jo, a.outdir))
    print("STATE=WRITTEN %s" % new_in)
    return 0


if __name__ == "__main__":
    sys.exit(main())
