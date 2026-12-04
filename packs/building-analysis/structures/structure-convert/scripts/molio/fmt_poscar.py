"""VASP POSCAR / CONTCAR (POSCAR*, CONTCAR*, .vasp, .poscar): cell, elements and positions,
selective-dynamics flags. Atoms keep their order: each run of one element is one species
block, so an element can appear in several blocks."""

from . import elements
from .model import Atom, Structure, Cell, zero_origin, standard_cell

NAME, LABEL, EXTS = "poscar", "VASP POSCAR", ("vasp", "poscar", "contcar")
CARRIES = {"cell", "flags"}
TOL = 1e-8


def _symbol(tok):
    base = tok.split("_")[0].split("/")[0]
    return elements.symbol(base) if base.isalpha() else None


def read(text, frame=-1, path=None):
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    if len(lines) < 8:
        raise ValueError("too short for a POSCAR")
    s = Structure()
    s.title = lines[0].strip()
    scale = [float(x) for x in lines[1].split()[:3]]
    raw = [[float(x) for x in lines[2 + m].split()[:3]] for m in range(3)]
    if len(scale) == 3:
        factor = scale
    elif scale[0] < 0:
        factor = [(abs(scale[0]) / _volume(raw)) ** (1.0 / 3.0)] * 3
    else:
        factor = [scale[0]] * 3
    vec = [[v[i] * factor[i] for i in range(3)] for v in raw]
    line = 5
    toks = lines[line].split()
    if all(_symbol(t) for t in toks):
        syms = [_symbol(t) for t in toks]
        line += 1
        counts = [int(x) for x in lines[line].split()[:len(syms)]]
    else:
        counts = [int(x) for x in toks]
        syms = [_symbol(t) for t in lines[0].split()]
        if len(syms) != len(counts) or None in syms:
            raise ValueError("this POSCAR names no elements (VASP 4 format); give --template with the same atoms")
        s.notes.append("elements read from the comment line: the file has no element line")
    line += 1
    selective = lines[line].strip()[:1].lower() == "s"
    if selective:
        line += 1
    mode = lines[line].strip()[:1].lower()
    cart = mode in ("c", "k")
    line += 1
    cell = Cell(vec)
    els = [e for e, n in zip(syms, counts) for _ in range(n)]
    for k, el in enumerate(els):
        p = lines[line + k].split()
        r = [float(x) for x in p[:3]]
        if cart:
            r = [r[i] * factor[i] for i in range(3)]
        else:
            r = cell.to_cart(r)
        a = Atom(el, *r)
        if selective:
            a.flags = "".join(x[:1].upper() for x in p[3:6])
        s.atoms.append(a)
    s.cell = cell
    s.carries |= {"cell"} | ({"flags"} if selective else set())
    return s


def _volume(v):
    return abs(v[0][0] * (v[1][1] * v[2][2] - v[1][2] * v[2][1]) - v[0][1] * (v[1][0] * v[2][2] - v[1][2] * v[2][0])
               + v[0][2] * (v[1][0] * v[2][1] - v[1][1] * v[2][0]))


def write(s, padding=20.0):
    w = s.copy()
    changes = []
    if w.cell is None:
        standard_cell(w, changes, padding, need=True, origin=False)
    zero_origin(w, changes, "POSCAR")
    iso = 0
    for a in w.atoms:
        if a.el in ("D", "T"):
            a.el, iso = "H", iso + 1
        if a.el == elements.DUMMY:
            raise ValueError("POSCAR has no dummy atoms; atom %d is one" % (w.atoms.index(a) + 1))
    if iso:
        changes.append("%d deuterium/tritium atoms written as H" % iso)
    runs = []
    for a in w.atoms:
        if runs and runs[-1][0] == a.el:
            runs[-1][1] += 1
        else:
            runs.append([a.el, 1])
    if len(runs) > len(set(e for e, _ in runs)):
        changes.append("atom order kept: %d species blocks for %d elements; the POTCAR lists the same blocks"
                       % (len(runs), len(set(e for e, _ in runs))))
    flags = "flags" in w.carries and all(a.flags and len(a.flags) == 3 for a in w.atoms)
    out = [(w.title or "structure").split("\n")[0], "1.0"]
    out += ["  %.12f %.12f %.12f" % tuple(v) for v in w.cell.vectors]
    out += ["  " + " ".join(e for e, _ in runs), "  " + " ".join(str(n) for _, n in runs)]
    if flags:
        out.append("Selective dynamics")
    out.append("Cartesian")
    for a in w.atoms:
        out.append("  %.12f %.12f %.12f" % (a.x, a.y, a.z) + (" %s %s %s" % tuple(a.flags) if flags else ""))
    w.carries = {"cell"} | ({"flags"} if flags else set())
    w.bonds = []
    return "\n".join(out) + "\n", w, changes
