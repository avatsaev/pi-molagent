"""The molecules of a trajectory, frame by frame: their atoms, masses and whole positions, through structure-convert's
molio (frames) and wrap-unwrap's pbc_traj (bonds, molecules, unwrapping). Positions in angstrom (gro is read from nm).
Standard library; a binary trajectory (xtc, trr, dcd, nc) is read through MDAnalysis (molio.stream). traj-msd and
traj-rdf import it from here.

    t = Trajectory(path, topology=None, box=None, first=1, last=None, every=1, molecules=True)
    t.molecules  [[atom index, ...], ...]      t.masses  [mass per atom]      t.source  where the bonds came from
    t.time_in_ps the frames' titles carry their time in ps ("t= "), as gro and binary xtc, trr and nc frames do
    for s, xyz in t.frames(mode): ...          mode "follow" (no jumps across frames), "per_frame" (each frame whole
                                               on its own) or "raw" (the frame's real positions, as written)
    molecules=False: no bonds, molecules or masses (mode raw only)."""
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
sys.path.insert(0, str(skill_dir("wrap-unwrap") / "scripts"))
import pbc_traj  # noqa: E402
import molio  # noqa: E402
from molio import elements, lammps_full, stream  # noqa: E402

class NeedInput(Exception):
    """A missing input the user must give: the NEED line of the script that catches it."""


class _Binary(object):
    NAME = "binary"


class Trajectory(object):

    def __init__(self, path, topology=None, box=None, first=1, last=None, every=1, molecules=True):
        if stream.binary(path):
            fmt = _Binary
            self.time_in_ps = os.path.splitext(path)[1].lower().lstrip(".") in stream.TIMED
        else:
            fmt = molio.for_read(path)
            if fmt is None or fmt.NAME not in stream.STREAMED:
                raise ValueError("%s is not a trajectory molio reads (%s, and through MDAnalysis %s)"
                                 % (path, ", ".join(stream.STREAMED), ", ".join(stream.BINARY)))
            self.time_in_ps = fmt.NAME == "gro"
        self.path, self.fmt, self.box, self.span = path, fmt, box, (first, last, every)
        try:
            head = next(self._raw(1, None, 1), None)  # the first whole frame: a cut one is left out
        except stream.NeedMDAnalysis:
            raise NeedInput("BINARY")
        if head is None:
            raise ValueError("%s holds no frame" % path)
        self.n_atoms, self.head = len(head.atoms), head
        if fmt is _Binary and topology:
            _label(head, topology)
        if not molecules:
            self.bonds = self.molecules = self.masses = None
            self.source = "no molecules"
            return
        try:
            bonds, self.molecules, self.source = pbc_traj.topology(head, topology)
        except ValueError as e:
            if str(e).startswith("NEED_TOPOLOGY"):
                raise NeedInput("TOPOLOGY")
            raise
        self.bonds = bonds
        self.masses = self._masses(head, topology)

    def _raw(self, first, last, every):
        for s in stream.frames(self.path, None if self.fmt is _Binary else self.fmt, first, last, every):
            if s.cell is None and self.box is not None:
                lo, hi = self.box
                s.cell = molio.model.Cell([[hi[0] - lo[0], 0, 0], [0, hi[1] - lo[1], 0], [0, 0, hi[2] - lo[2]]], origin=lo)
            if len(s.atoms) != getattr(self, "n_atoms", len(s.atoms)):
                raise ValueError("frame %d has %d atoms, frame 1 has %d" % (s.frame[0], len(s.atoms), self.n_atoms))
            yield s

    def _masses(self, head, topology):
        """Per atom: the data file's Masses by type, else the element's mass."""
        if topology and molio.for_read(topology) is molio.Data:
            d = lammps_full.read(topology)
            by_type = {t: float(rest.split()[0]) for t, rest in d.coeffs("Masses")}
            by_id = {a.id: by_type.get(str(a.type)) for a in d.atoms}
            out = [by_id.get(a.id) for a in head.atoms]
            if None not in out:
                return out
        out = [elements.MASS.get(a.el) for a in head.atoms]
        if None in out or any(a.el == elements.DUMMY for a in head.atoms):
            raise NeedInput("MASSES")
        return out

    def frames(self, mode="follow"):
        """(Structure, [[x, y, z] per atom]) per frame."""
        follow = pbc_traj.Continuous(self.bonds, strict=False) if mode == "follow" else None
        for s in self._raw(*self.span):
            if mode == "raw":
                yield s, pbc_traj.real_positions(s)[0]
            elif mode == "per_frame":
                yield s, pbc_traj.per_frame(s, self.bonds, strict=False)
            else:
                yield s, follow(s)
        self.largest_step = follow.largest_step if follow else 0.0

    def ends(self):
        """Per molecule, the two heavy atoms farthest apart along the bonds (the chain ends of a linear chain); the
        first and last atom of a molecule without bonds."""
        nb = {}
        for i, j in self.bonds:
            nb.setdefault(i, []).append(j)
            nb.setdefault(j, []).append(i)
        heavy = [m > 1.5 for m in self.masses]
        out = []
        for mol in self.molecules:
            atoms = [a for a in mol if heavy[a]] or mol
            if len(atoms) < 2 or not any(a in nb for a in atoms):
                out.append((mol[0], mol[-1]))
                continue
            u = _farthest(atoms[0], nb, set(atoms))
            out.append(tuple(sorted((u, _farthest(u, nb, set(atoms))))))
        return out


def _label(head, topology):
    """A binary frame's atoms carry no type or element: the types of a data file (by atom id), or the elements,
    names and types of a structure file with the same atoms in order."""
    if molio.for_read(topology) is molio.Data:
        by_id = {a.id: a for a in lammps_full.read(topology).atoms}
        for a in head.atoms:
            src = by_id.get(a.id)
            if src is not None:
                a.type = src.type
        return
    ref = molio.read(topology)
    if len(ref.atoms) == len(head.atoms):
        for a, src in zip(head.atoms, ref.atoms):
            a.el, a.name, a.type = src.el, src.name, src.type


def _farthest(start, nb, allowed):
    seen, front, last = {start}, [start], start
    while front:
        nxt = []
        for a in front:
            for b in nb.get(a, ()):
                if b in allowed and b not in seen:
                    seen.add(b)
                    nxt.append(b)
        if nxt:
            last = min(nxt)
        front = nxt
    return last


def step_of(s):
    """The frame's timestep (a dump's TIMESTEP, a gro's t=), else None."""
    m = re.match(r"timestep\s+(\S+)", s.title or "") or re.search(r"\bt=\s*(\S+)", s.title or "")
    try:
        return float(m.group(1)) if m else None
    except ValueError:
        return None


def need_lines(kind, script):
    """The STATE and NEED lines of a missing input."""
    if kind == "TOPOLOGY":
        return ["STATE=NEEDS_INPUT",
                "NEED: the trajectory names no elements, so its molecules cannot be found: the LAMMPS data file of the "
                "run (or a mol2 or pdb with the same atoms in order), as --topology <file> | stop"]
    if kind == "MASSES":
        return ["STATE=NEEDS_INPUT",
                "NEED: the masses of the atoms: the LAMMPS data file of the run as --topology <file> | stop"]
    return ["STATE=NEEDS_INPUT",
            "NEED: %s reads a binary trajectory (xtc, trr, dcd, nc) through MDAnalysis, which this Python lacks: "
            "set it up as tools/mdanalysis.md says (an install only with the user's yes), or write the trajectory as "
            "text (LAMMPS dump, xyz, gro, pdb; gmx trjconv -o <name>.gro), then run again | stop" % script]
