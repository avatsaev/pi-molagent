"""XYZ (.xyz) and extended XYZ (.extxyz, or an .xyz whose comment line holds Lattice= or
Properties=): elements and positions; extended XYZ adds the cell and per-atom charges.
Several concatenated blocks are several frames."""

import re

from . import elements
from .model import Atom, Structure, Cell, charge_text

_KV = re.compile(r'(\w+)=("([^"]*)"|\{([^}]*)\}|(\S+))')


def fnum(t):
    try:
        return float(t)
    except ValueError:
        return float(t.replace("D", "E").replace("d", "e"))


def _tinker(lines):
    """Tinker xyz: no comment line, and atom lines start with the atom number."""
    p = lines[1].split() if len(lines) > 1 else []
    return len(p) >= 6 and p[0] == "1" and all(x.lstrip("-").isdigit() for x in p[5:])


def _frames(lines):
    if _tinker(lines):
        raise ValueError("this is a Tinker xyz file (no comment line, atom numbers first); name it .txyz")
    out, i, n = [], 0, len(lines)
    while i < n:
        if not lines[i].strip():
            i += 1
            continue
        try:
            count = int(lines[i].split()[0])
        except ValueError:
            raise ValueError("line %d should hold the atom count, it reads: %s" % (i + 1, lines[i].strip()[:60]))
        if i + 2 + count > n:
            raise ValueError("the frame at line %d lists %d atoms but the file ends first" % (i + 1, count))
        out.append((i, count))
        i += count + 2
    if not out:
        raise ValueError("no atoms")
    return out


def _extended(comment):
    kv = {}
    for m in _KV.finditer(comment):
        kv[m.group(1).lower()] = m.group(3) if m.group(3) is not None else (m.group(4) if m.group(4) is not None else m.group(5))
    return kv if ("lattice" in kv or "properties" in kv) else None


def _properties(spec):
    p = spec.split(":")
    cols, start = {}, 0
    for m in range(0, len(p) - 2, 3):
        name, n = p[m].lower(), int(p[m + 2])
        cols[name] = (start, n, p[m + 1].upper())
        start += n
    return cols


def read(text, frame=-1, path=None):
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    frames = _frames(lines)
    k = len(frames) - 1 if frame == -1 else frame - 1
    if not 0 <= k < len(frames):
        raise ValueError("frame %d asked, the file has %d" % (frame, len(frames)))
    start, count = frames[k]
    s = Structure()
    s.frame = (k + 1, len(frames))
    comment = lines[start + 1] if start + 1 < len(lines) else ""
    ext = _extended(comment)
    cols = {"species": (0, 1, "S"), "pos": (1, 3, "R")}
    if ext is not None:
        if "properties" in ext:
            cols = _properties(ext["properties"])
        if "lattice" in ext:
            v = [fnum(x) for x in ext["lattice"].split()]
            pbc = [x.upper().startswith("T") for x in ext.get("pbc", "T T T").split()]
            s.cell = Cell([v[0:3], v[3:6], v[6:9]], pbc=(pbc + [True] * 3)[:3])
            s.carries.add("cell")
    else:
        s.title = comment.strip()
    qcol = next((cols[c] for c in ("charges", "initial_charges", "charge", "q") if c in cols), None)
    zcol = cols.get("z") if "species" not in cols else None
    if "pos" not in cols or ("species" not in cols and zcol is None):
        raise ValueError("the Properties need species (or Z) and pos columns")
    guessed = 0
    for ln in lines[start + 2:start + 2 + count]:
        p = ln.split()
        if "species" in cols:
            tok = p[cols["species"][0]]
            el, amb = elements.from_label(tok)
            guessed += elements.symbol(tok) is None
        else:
            el = elements.symbol(p[zcol[0]])
        if el is None:
            raise ValueError("no element in line: %s" % ln.strip()[:60])
        c = cols["pos"][0]
        a = Atom(el, fnum(p[c]), fnum(p[c + 1]), fnum(p[c + 2]))
        if qcol is not None:
            a.q = fnum(p[qcol[0]])
        s.atoms.append(a)
    if qcol is not None:
        s.carries.add("charges")
    if guessed:
        s.notes.append("elements of %d atoms read from labels that are not plain element symbols" % guessed)
    return s


def _hydrogen(w, changes):
    iso = 0
    for a in w.atoms:
        if a.el in ("D", "T"):
            a.el, iso = "H", iso + 1
    if iso:
        changes.append("%d deuterium/tritium atoms written as H" % iso)


def write(s, padding=20.0):
    w = s.copy()
    changes = []
    _hydrogen(w, changes)
    w.carries, w.bonds, w.cell = set(), [], None
    out = [str(len(w.atoms)), (w.title or "").split("\n")[0]]
    for a in w.atoms:
        out.append("%-3s %16.8f %16.8f %16.8f" % (a.el, a.x, a.y, a.z))
    return "\n".join(out) + "\n", w, changes


def write_extended(s, padding=20.0, decimals=8):
    """Positions with `decimals` decimals."""
    w = s.copy()
    changes = []
    _hydrogen(w, changes)
    w.bonds = []
    w.carries &= {"charges", "cell"}
    props = "species:S:1:pos:R:3" + (":charges:R:1" if "charges" in w.carries else "")
    if w.cell is not None:
        v = w.cell.vectors
        head = 'Lattice="%s" Properties=%s pbc="%s"' % (
            " ".join("%.10f" % x for row in v for x in row), props, " ".join("T" if p else "F" for p in w.cell.pbc))
        if any(abs(o) > 1e-9 for o in w.cell.origin):
            changes.append("extended XYZ cells start at 0: the cell origin (%.4g %.4g %.4g) is dropped, positions unchanged"
                           % tuple(w.cell.origin))
            w.cell.origin = [0.0, 0.0, 0.0]
    else:
        head = 'Properties=%s pbc="F F F"' % props
    out = [str(len(w.atoms)), head]
    for a in w.atoms:
        line = "%-3s %s" % (a.el, " ".join("%*.*f" % (8 + decimals, decimals, v) for v in (a.x, a.y, a.z)))
        if "charges" in w.carries:
            line += " %12s" % charge_text(a.q or 0.0)
        out.append(line)
    return "\n".join(out) + "\n", w, changes


class XYZ(object):
    NAME, LABEL, EXTS = "xyz", "XYZ", ("xyz",)
    CARRIES = set()
    TOL = 1e-7
    read = staticmethod(read)
    write = staticmethod(write)


class ExtXYZ(object):
    NAME, LABEL, EXTS = "extxyz", "extended XYZ", ("extxyz",)
    CARRIES = {"charges", "cell"}
    TOL = 1e-7
    read = staticmethod(read)
    write = staticmethod(write_extended)
