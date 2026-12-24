"""Read a trajectory one frame at a time: LAMMPS text dumps, xyz and extended xyz, gro, and multi-model pdb.
The file is read line by line and each frame's text goes to its format's own reader, so a frame is the Structure
that `molio.read(path, fmt, frame=k)` gives, with `frame` = (k, None): the count of frames is not known while
reading. Standard library.

A binary trajectory (xtc, trr, dcd, AMBER nc) is read through MDAnalysis when the running Python has it
(tools/mdanalysis.md), else NeedMDAnalysis: its frames hold positions (A) and the box, atoms with ids 1..N and no
element, and for xtc, trr and nc the time in ps as the title "t= <ps>", as a gro frame gives it. A dcd's time is
not taken: MDAnalysis reads the step of a LAMMPS dcd in other units."""

import gzip
import os
import re
import sys

from . import ext_of, for_read
from .elements import DUMMY
from .model import Atom, Cell, Structure

STREAMED = ("dump", "xyz", "extxyz", "gro", "pdb")
BINARY = ("xtc", "trr", "dcd", "nc", "ncdf")
TIMED = ("xtc", "trr", "nc", "ncdf")


class NeedMDAnalysis(ImportError):
    """A binary trajectory and no MDAnalysis in this Python."""


def binary(path):
    return os.path.splitext(path)[1].lower().lstrip(".") in BINARY


def _reader(path):
    try:
        from MDAnalysis.coordinates.core import reader
    except ImportError:
        raise NeedMDAnalysis("%s is a binary trajectory: it is read through MDAnalysis, which this Python lacks "
                             "(tools/mdanalysis.md)" % path)
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    return reader(path, format="NCDF") if ext in ("nc", "ncdf") else reader(path)


def _binary_frames(path, first, last, every):
    timed = os.path.splitext(path)[1].lower().lstrip(".") in TIMED
    r = _reader(path)
    try:
        n = r.n_frames
        stop = n if last is None else min(last, n)
        for ts in r[first - 1:stop:every]:
            s = Structure()
            for k, (x, y, z) in enumerate(ts.positions.tolist()):
                a = Atom(DUMMY, x, y, z)
                a.id = k + 1
                s.atoms.append(a)
            d = ts.dimensions
            if d is not None and all(v > 0 for v in d[:3]):
                s.cell = Cell.from_params(*[float(v) for v in d])
            s.title = "t= %r" % float(ts.time) if timed else ""
            s.frame = (ts.frame + 1, n)
            s.notes.append("read through MDAnalysis")
            yield s
    finally:
        r.close()


def _lines(path):
    opener = gzip.open if ext_of(path)[1] else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as f:
        try:
            for ln in f:
                yield ln.rstrip("\n").rstrip("\r")
        except EOFError:
            # a gzip file cut off while written ends here; its last frame is judged by _whole
            return


# the items that begin a dump frame: ITEM: UNITS (dump_modify units yes) and ITEM: TIME (time yes) come before
# its ITEM: TIMESTEP
_DUMP_START = ("ITEM: UNITS", "ITEM: TIME", "ITEM: TIMESTEP")


def _dump_chunks(path):
    cur, stepped = [], False
    for ln in _lines(path):
        k = ln.find("ITEM: ")
        # a row cut off while written, with the next frame (a restarted run's, appended) going on on its line
        for part in ([ln[:k], ln[k:]] if k > 0 else [ln]):
            if stepped and part.strip() in _DUMP_START:
                yield cur
                cur, stepped = [], False
            stepped = stepped or part.strip() == "ITEM: TIMESTEP"
            cur.append(part)
    if cur:
        yield cur


class _Back:
    """Lines with a push-back: a frame cut off inside the file gives back the next frame's first lines."""

    def __init__(self, it):
        self.it, self.back = it, []

    def __iter__(self):
        return self

    def __next__(self):
        return self.back.pop() if self.back else next(self.it)

    def push(self, *lines):
        self.back.extend(reversed(lines))


def _count_line(ln):
    """An atom count: no atom line, box line or title holds a whole number alone."""
    return bool(re.fullmatch(r"\s*\d+\s*", ln))


def _xyz_chunks(path):
    it = _Back(_lines(path))
    for ln in it:
        if not ln.strip():
            continue
        try:
            count = int(ln.split()[0])
        except ValueError:
            raise ValueError("a frame should start with the atom count, the line reads: %s" % ln.strip()[:60])
        chunk = [ln]
        for m in range(count + 1):
            nxt = next(it, None)
            if nxt is None:
                break
            if m and _count_line(nxt):
                # this frame was cut off while written; the next frame (a restarted run's, appended) starts here
                it.push(nxt)
                break
            chunk.append(nxt)
        yield chunk


def _gro_chunks(path):
    it = _Back(_lines(path))
    for title in it:
        try:
            count_line = next(it)
        except StopIteration:
            if title.strip():
                yield [title]
            return
        if not title.strip() and not count_line.strip():
            return
        try:
            count = int(count_line.strip())
        except ValueError:
            raise ValueError("a frame's second line should hold the atom count, it reads: %s" % count_line.strip()[:60])
        chunk = [title, count_line]
        for _ in range(count + 1):
            nxt = next(it, None)
            if nxt is None:
                break
            if _count_line(nxt) and len(chunk) > 2:
                # this frame was cut off while written: its last line read is the next frame's title
                it.push(chunk.pop(), nxt)
                break
            chunk.append(nxt)
        yield chunk


def _pdb_chunks(path):
    """Each MODEL block with the lines outside the blocks (header, CRYST1, CONECT) around it; one frame when the
    file has no MODEL record. A first pass collects the outside lines, a second yields the blocks."""
    before, after, n_models, inside = [], [], 0, False
    for ln in _lines(path):
        rec = ln[:6]
        if rec.startswith("MODEL"):
            inside, n_models = True, n_models + 1
        elif rec.startswith("ENDMDL"):
            inside = False
        elif not inside:
            (after if n_models else before).append(ln)
    if not n_models:
        yield list(_lines(path))
        return
    block, inside = [], False
    for ln in _lines(path):
        rec = ln[:6]
        if rec.startswith("MODEL"):
            block, inside = [ln], True
        elif rec.startswith("ENDMDL"):
            block.append(ln)
            inside = False
            yield before + block + after
        elif inside:
            block.append(ln)


_CHUNKS = {"dump": _dump_chunks, "xyz": _xyz_chunks, "extxyz": _xyz_chunks, "gro": _gro_chunks, "pdb": _pdb_chunks}


def _whole(name, chunk):
    """Does the frame hold every atom it lists? A frame cut off while written (the last of a stopped job's file,
    or one before a restarted run's frames) does not."""
    try:
        if name == "dump":
            n = int(chunk[next(i for i, ln in enumerate(chunk) if ln.startswith("ITEM: NUMBER OF ATOMS")) + 1].split()[0])
            j = next(i for i, ln in enumerate(chunk) if ln.startswith("ITEM: ATOMS"))
            return n == 0 or (len(chunk) > j + n and len(chunk[j + n].split()) == len(chunk[j].split()) - 2)
        if name in ("xyz", "extxyz"):
            return len(chunk) == int(chunk[0].split()[0]) + 2 and len(chunk[-1].split()) >= max(4, len(chunk[2].split()))
        if name == "gro":
            return len(chunk) == int(chunk[1].strip()) + 3 and len(chunk[-1].split()) in (3, 9)
    except (StopIteration, IndexError, ValueError):
        return False
    return True


_NOTED = set()  # (path, frame) of the cut frames named: a caller that reads the file twice names each once


def frames(path, fmt=None, first=1, last=None, every=1):
    """The frames first, first+every, ... up to last (1-based, last included; None: to the end) of a trajectory,
    one Structure at a time. fmt: a molio format, else the one its name gives; a binary trajectory goes through
    MDAnalysis."""
    if fmt is None and binary(path):
        if first < 1 or every < 1:
            raise ValueError("first and every start at 1")
        yield from _binary_frames(path, first, last, every)
        return
    fmt = fmt or for_read(path)
    if fmt is None or fmt.NAME not in _CHUNKS:
        raise ValueError("%s is not a trajectory format molio streams (%s)" % (path, ", ".join(STREAMED)))
    if first < 1 or every < 1:
        raise ValueError("first and every start at 1")
    for k, chunk in enumerate(_CHUNKS[fmt.NAME](path), 1):
        if last is not None and k > last:
            return
        if k < first or (k - first) % every:
            continue
        if not _whole(fmt.NAME, chunk):
            if (path, k) not in _NOTED:
                _NOTED.add((path, k))
                sys.stderr.write("NOTE: %s: frame %d does not hold all its atoms (cut off while written): left out\n" % (path, k))
            continue
        s = fmt.read("\n".join(chunk), 1, path)
        s.frame = (k, None)
        yield s


def count(path, fmt=None):
    """The number of frames that hold all their atoms (those frames() gives), by a pass that parses no atom."""
    if fmt is None and binary(path):
        r = _reader(path)
        try:
            return r.n_frames
        finally:
            r.close()
    fmt = fmt or for_read(path)
    if fmt is None or fmt.NAME not in _CHUNKS:
        raise ValueError("%s is not a trajectory format molio streams (%s)" % (path, ", ".join(STREAMED)))
    return sum(1 for chunk in _CHUNKS[fmt.NAME](path) if _whole(fmt.NAME, chunk))
