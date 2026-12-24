"""GROMACS (.gro): residues, atom names and numbers, positions in nm, and the box. It holds no
elements: they are read from the atom names. Concatenated frames are frames. Atom and
residue numbers wrap at 100000, as GROMACS writes them; they are unwrapped on reading."""

from . import elements
from .model import Atom, Structure, Cell, standard_cell, zero_origin, renumber, mols_as_residues

NAME, LABEL, EXTS = "gro", "GROMACS gro", ("gro",)
CARRIES = {"ids", "names", "residues", "cell"}
TOL = 5.1e-3


def _frames(lines):
    """(first line, atom count) of each frame; a frame's title line may be empty."""
    out, i, n = [], 0, len(lines)
    while i < n:
        if not any(x.strip() for x in lines[i:i + 2]):
            break
        try:
            count = int(lines[i + 1].strip())
        except (IndexError, ValueError):
            raise ValueError("line %d should hold the atom count" % (i + 2))
        if i + 3 + count > n:
            raise ValueError("the frame at line %d lists %d atoms but the file ends first" % (i + 1, count))
        out.append((i, count))
        i += count + 3
    if not out:
        raise ValueError("no atoms")
    return out


def _unwrap(values):
    out, add, prev = [], 0, None
    for v in values:
        if prev is not None and v + add < prev - 50000:
            add += 100000
        prev = v + add
        out.append(prev)
    return out


def read(text, frame=-1, path=None):
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    frames = _frames(lines)
    k = len(frames) - 1 if frame == -1 else frame - 1
    if not 0 <= k < len(frames):
        raise ValueError("frame %d asked, the file has %d" % (frame, len(frames)))
    start, count = frames[k]
    s = Structure()
    s.frame, s.title = (k + 1, len(frames)), lines[start].strip()
    rows = lines[start + 2:start + 2 + count]
    first = rows[0]
    dots = [i for i, c in enumerate(first[20:], 20) if c == "."]
    width = dots[1] - dots[0] if len(dots) >= 2 else 8
    resid, ids, ambiguous = [], [], set()
    for ln in rows:
        x, y, z = (float(ln[20 + m * width:20 + (m + 1) * width]) * 10.0 for m in range(3))
        resname, name = ln[5:10].strip(), ln[10:15].strip()
        el, amb = elements.from_atom_name(name, resname)
        if el is None:
            raise ValueError("no element for atom name %r in residue %r" % (name, resname))
        if amb:
            ambiguous.add("%s (%s)" % (name, resname))
        a = Atom(el, x, y, z)
        a.name, a.resname = name, resname
        resid.append(int(ln[0:5]))
        ids.append(int(ln[15:20]))
        s.atoms.append(a)
    for a, r, i in zip(s.atoms, _unwrap(resid), _unwrap(ids)):
        a.resid, a.id = r, i
    s.carries |= {"ids", "names", "residues"}
    s.notes.append("elements read from the atom names: gro files hold no elements")
    if ambiguous:
        s.notes.append("NEED_ELEMENTS: names read as one element but also an element of their own: %s"
                       % ", ".join(sorted(ambiguous)[:12]))
    box = [float(v) * 10.0 for v in lines[start + 2 + count].split()]
    if len(box) >= 3 and any(box[:3]):
        if len(box) >= 9:
            vec = [[box[0], box[3], box[4]], [box[5], box[1], box[6]], [box[7], box[8], box[2]]]
        else:
            vec = [[box[0], 0, 0], [0, box[1], 0], [0, 0, box[2]]]
        s.cell = Cell(vec)
        s.carries.add("cell")
    return s


def name_for(a, counters):
    """The atom's name when it is at most 5 characters and reads back as its element,
    else element + number within the residue."""
    name = a.name or ""
    el, amb = elements.from_atom_name(name, a.resname)
    if name and len(name) <= 5 and not any(c.isspace() for c in name) and el == a.el and not amb:
        return name
    key = (a.resid, a.el)
    counters[key] = counters.get(key, 0) + 1
    sym = a.el if a.el != elements.DUMMY else "X"
    return ("%s%d" % (sym, counters[key]))[:5]


def write(s, padding=20.0):
    w = s.copy()
    changes = []
    standard_cell(w, changes, padding, need=True, origin=False)
    zero_origin(w, changes, "gro")
    renumber(w, changes)
    mols_as_residues(w, changes)
    counters, renamed, cut = {}, 0, 0
    for a in w.atoms:
        a.resname = (a.resname or "MOL").replace(" ", "")
        cut += len(a.resname) > 5
        a.resname = a.resname[:5]
        a.resid = a.resid if isinstance(a.resid, int) else 1
    for a in w.atoms:
        name = name_for(a, counters)
        renamed += name != (a.name or "")
        a.name = name
        if elements.from_atom_name(a.name, a.resname)[0] != a.el:
            raise ValueError("atom %d (%s) has no gro name that reads back as its element" % (a.id, a.el))
    if renamed:
        changes.append("%d atom names replaced by element + number: gro names have at most 5 characters "
                       "and must read back as the element" % renamed)
    if cut:
        changes.append("%d residue names cut to 5 characters" % cut)
    changes.append("positions rounded to 0.001 nm: gro stores 3 decimals")
    out = [(w.title or "structure").split("\n")[0], "%5d" % len(w.atoms)]
    for a in w.atoms:
        out.append("%5d%-5s%5s%5d%8.3f%8.3f%8.3f" % (a.resid % 100000, a.resname, a.name, a.id % 100000,
                                                    a.x / 10.0, a.y / 10.0, a.z / 10.0))
    v = [[x / 10.0 for x in row] for row in w.cell.vectors]
    box = [v[0][0], v[1][1], v[2][2]]
    if not w.cell.is_orthogonal():
        box += [v[0][1], v[0][2], v[1][0], v[1][2], v[2][0], v[2][1]]
    out.append(" ".join("%10.5f" % x for x in box))
    w.cell = Cell(w.cell.vectors)
    w.carries = {"ids", "names", "residues", "cell"}
    w.bonds = []
    return "\n".join(out) + "\n", w, changes
