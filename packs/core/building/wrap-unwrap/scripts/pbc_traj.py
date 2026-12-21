"""Trajectories under periodic boundaries, frame by frame through molio.stream: the bonds and molecules of a
trajectory's atoms, the real positions of a frame, a continuous unwrap across frames, and the writer of the
output trajectory. Orthorhombic boxes only (pbc_core). Standard library."""
import gzip
import itertools
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pbc_core import autodetect_bonds, connected_components, real_coords, unwrap_atoms, wrap_atoms  # noqa: E402
import pbc_io  # noqa: E402,F401  (puts molio on the path)
import molio  # noqa: E402
from molio import elements, fmt_xyz, lammps_full, model, stream  # noqa: E402

TRAJECTORY = ("dump", "xyz", "extxyz", "gro", "pdb")


def is_trajectory(path):
    """A LAMMPS dump, a gro or an extended xyz, or an xyz or pdb with more than one frame (the formats the
    single-structure path does not read)."""
    fmt = molio.for_read(path)
    if fmt is None or fmt.NAME not in TRAJECTORY:
        return False
    if fmt.NAME in ("dump", "gro", "extxyz"):
        return True
    return len(list(itertools.islice(stream._CHUNKS[fmt.NAME](path), 2))) > 1


def box_of(s):
    """(lo, hi) of a frame's orthorhombic cell; ValueError for none or a triclinic one."""
    c = s.cell
    if c is None:
        raise ValueError("frame %d has no box" % s.frame[0])
    if not c.is_orthogonal():
        raise ValueError("TRICLINIC: frame %d has a triclinic box; only boxes with right angles are taken" % s.frame[0])
    lo = list(c.origin)
    return lo, [lo[k] + c.vectors[k][k] for k in range(3)]


def frames_with_box(path, box=None):
    """The frames of a trajectory; box (lo, hi) is given to frames that have none (xyz without a Lattice)."""
    fmt = molio.for_read(path)
    for s in stream.frames(path, fmt):
        if s.cell is None and box is not None:
            lo, hi = box
            s.cell = model.Cell([[hi[0] - lo[0], 0, 0], [0, hi[1] - lo[1], 0], [0, 0, hi[2] - lo[2]]], origin=lo)
        yield s


def real_positions(s):
    """The positions a frame stands for: x + image flags times the box when the file has image flags; else the
    positions as written (unwrapped columns xu yu zu stay as they are)."""
    xyz = [[a.x, a.y, a.z] for a in s.atoms]
    if "images" in s.carries:
        lo, hi = box_of(s)
        return real_coords(xyz, lo, hi, [list(a.img) for a in s.atoms]), True
    return xyz, any("unwrapped positions" in n for n in s.notes)


def topology(first, topo=None):
    """(bonds as 0-based pairs in the frame's atom order, molecules as lists of indices, source text).
    topo: a LAMMPS data file (atoms matched by id), or a mol2/pdb/xyz-free structure file with bonds (atoms in
    the same order); else the frame's molecule ids with bonds from the distances, else bonds from the distances."""
    n = len(first.atoms)
    if topo:
        if molio.for_read(topo) is molio.Data:
            d = lammps_full.read(topo)
            idx = {a.id: k for k, a in enumerate(first.atoms)}
            if len(d.atoms) != n or any(a.id not in idx for a in d.atoms):
                raise ValueError("the data file %s has %d atoms, the trajectory %d, or other atom ids" % (topo, len(d.atoms), n))
            bonds = [(idx[ids[0]], idx[ids[1]]) for _, _, ids, _ in d.rows("Bonds")]
            mol_of = {idx[a.id]: a.mol for a in d.atoms}
            return bonds, _molecules(n, bonds, mol_of), "bonds and molecules of %s" % os.path.basename(topo)
        s = molio.read(topo, molio.for_read(topo), 1)
        if len(s.atoms) != n:
            raise ValueError("%s has %d atoms, the trajectory %d" % (topo, len(s.atoms), n))
        bonds = [(i, j) for i, j, _ in s.bonds]
        if not bonds:
            raise ValueError("%s holds no bonds" % topo)
        return bonds, _molecules(n, bonds, None), "bonds of %s" % os.path.basename(topo)
    lo, hi = box_of(first)
    els = [a.el for a in first.atoms]
    if any(e in (elements.DUMMY, None) for e in els):
        raise ValueError("NEED_TOPOLOGY: the trajectory names no elements (no element or mass column): give a "
                         "topology file with the bonds (--topology <LAMMPS data, mol2 or pdb>)")
    xyz, _ = real_positions(first)
    wrapped, _ = wrap_atoms(xyz, lo, hi)
    bonds = autodetect_bonds(wrapped, els, lo, hi)
    mol_of = {k: a.mol for k, a in enumerate(first.atoms)} if "mols" in first.carries else None
    if mol_of:
        bonds = [(i, j) for i, j in bonds if mol_of[i] == mol_of[j]]
    return bonds, _molecules(n, bonds, mol_of), "bonds from the distances of frame %d" % first.frame[0] + (
        " within each molecule id" if mol_of else "")


def _molecules(n, bonds, mol_of):
    if mol_of and all(v is not None for v in mol_of.values()):
        groups = {}
        for k in range(n):
            groups.setdefault(mol_of[k], []).append(k)
        return [groups[m] for m in sorted(groups)]
    comps, _ = connected_components(n, bonds)
    return sorted(comps, key=min)


class Continuous(object):
    """Positions without jumps across frames: frame 1 whole along the bonds, every later atom moved from its
    last position by the shortest periodic step (box of the new frame). A file with image flags or unwrapped
    columns is taken as it is. `largest_step` is the largest step of an atom between two frames as a fraction
    of the box: above 0.25 the frames are too far apart to follow the atoms."""

    def __init__(self, bonds, strict=True):
        self.bonds, self.strict, self.prev, self.largest_step = bonds, strict, None, 0.0

    def __call__(self, s):
        xyz, real = real_positions(s)
        lo, hi = box_of(s)
        L = [hi[k] - lo[k] for k in range(3)]
        if self.prev is None:
            out = xyz if real else unwrap_atoms(xyz, lo, hi, self.bonds, strict=self.strict)
        elif real:
            out = xyz
        else:
            out = []
            for p, q in zip(self.prev, xyz):
                r = []
                for k in range(3):
                    d = q[k] - p[k]
                    d -= L[k] * round(d / L[k])
                    self.largest_step = max(self.largest_step, abs(d) / L[k])
                    r.append(p[k] + d)
                out.append(r)
        self.prev = out
        return out


def per_frame(s, bonds, strict=True):
    """Each molecule of the frame whole along the bonds, from the frame's own positions."""
    xyz, _ = real_positions(s)
    lo, hi = box_of(s)
    return unwrap_atoms(xyz, lo, hi, bonds, strict=strict)


def wrapped(s):
    """The frame's real positions folded into its box."""
    xyz, _ = real_positions(s)
    lo, hi = box_of(s)
    return wrap_atoms(xyz, lo, hi)[0]


class Writer(object):
    """The output trajectory: a LAMMPS dump for a dump (its timestep, id, mol, type and, by `unwrapped`, xu yu zu
    or x y z columns), extended xyz for every other format (element, position, box)."""

    def __init__(self, path, src_fmt, unwrapped):
        self.dump = src_fmt.NAME == "dump"
        self.cols = ("xu", "yu", "zu") if unwrapped else ("x", "y", "z")
        self.f = gzip.open(path, "wt") if molio.ext_of(path)[1] else open(path, "w")
        self.frames = 0

    def write(self, s, xyz):
        if self.dump:
            lo, hi = box_of(s)
            step = s.title.split()[-1] if s.title.startswith("timestep") else str(self.frames)
            mol = "mols" in s.carries
            out = ["ITEM: TIMESTEP", step, "ITEM: NUMBER OF ATOMS", str(len(s.atoms)), "ITEM: BOX BOUNDS pp pp pp"]
            out += ["%.10g %.10g" % (lo[k], hi[k]) for k in range(3)]
            out.append("ITEM: ATOMS id%s type %s" % (" mol" if mol else "", " ".join(self.cols)))
            for a, p in zip(s.atoms, xyz):
                out.append("%d%s %s %.8f %.8f %.8f" % (a.id, " %d" % a.mol if mol else "", a.type if a.type is not None else 1,
                                                    p[0], p[1], p[2]))
            self.f.write("\n".join(out) + "\n")
        else:
            w = s.copy()
            for a, p in zip(w.atoms, xyz):
                a.x, a.y, a.z = p
            self.f.write(fmt_xyz.write_extended(w)[0])
        self.frames += 1

    def close(self):
        self.f.close()
