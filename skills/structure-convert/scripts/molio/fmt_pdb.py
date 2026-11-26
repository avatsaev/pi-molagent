"""Protein Data Bank (.pdb, .ent): ATOM/HETATM records with serials, names, residues, chains,
occupancies, B-factors, elements and formal charges; CONECT bonds; CRYST1 cell; MODEL frames.
Serials above 99999 and residue numbers above 9999 use hybrid-36, as VMD, OpenMM and cctbx do."""

from . import elements
from .model import Atom, Structure, Cell, standard_cell, zero_origin, renumber, mols_as_residues

NAME, LABEL, EXTS = "pdb", "Protein Data Bank", ("pdb", "ent")
CARRIES = {"ids", "names", "residues", "chains", "bonds", "formal", "occupancy", "bfactor", "het", "cell"}
TOL = 6e-4
_DIG = "0123456789"
_UP = _DIG + "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_LO = _DIG + "abcdefghijklmnopqrstuvwxyz"


def _b36(n, width, digits):
    out = ""
    for _ in range(width):
        n, r = divmod(n, 36)
        out = digits[r] + out
    return out


def hy36_encode(n, width):
    if n < 10 ** width:
        return "%*d" % (width, n)
    n -= 10 ** width
    if n < 26 * 36 ** (width - 1):
        return _b36(n + 10 * 36 ** (width - 1), width, _UP)
    n -= 26 * 36 ** (width - 1)
    if n < 26 * 36 ** (width - 1):
        return _b36(n + 10 * 36 ** (width - 1), width, _LO)
    raise ValueError("%d does not fit hybrid-36 in %d characters" % (n, width))


def hy36_decode(s, width):
    t = s.strip()
    if not t:
        return None
    if t.lstrip("-").isdigit():
        return int(t)
    if t[0].isupper():
        return int(t, 36) - 10 * 36 ** (width - 1) + 10 ** width
    if t[0].islower():
        return int(t.upper(), 36) - 10 * 36 ** (width - 1) + 10 ** width + 26 * 36 ** (width - 1)
    raise ValueError("not a number: %r" % s)


def _models(lines):
    """Frames: the lines of each MODEL, or of the whole file."""
    models, cur, any_model = [], [], False
    for ln in lines:
        rec = ln[:6]
        if rec.startswith("MODEL"):
            any_model, cur = True, []
        elif rec.startswith("ENDMDL"):
            models.append(cur)
            cur = []
        elif rec in ("ATOM  ", "HETATM"):
            cur.append(ln)
    if cur or not any_model:
        models.append(cur)
    return [m for m in models if m] or [[]]


def _loose(ln):
    """An ATOM line whose fields are shifted out of the PDB columns: the first three numbers
    with a decimal point are the position; the line is rebuilt in columns for the rest."""
    p = ln.split()
    k = next(i for i in range(2, len(p) - 2) if all("." in t and _isnum(t) for t in p[i:i + 3]))
    a = Atom(None, p[k], p[k + 1], p[k + 2])
    rest = p[k + 3:]
    occ = rest[0] if rest and _isnum(rest[0]) else "1.00"
    bf = rest[1] if len(rest) > 1 and _isnum(rest[1]) else "0.00"
    el = rest[-1] if rest and rest[-1].isalpha() and len(rest[-1]) <= 2 else ""
    head = p[2:k]
    name = head[0][:4] if head else ""
    resname = head[1][:4] if len(head) > 1 and not head[1].isdigit() else ""
    resseq = next((t for t in reversed(head) if t.lstrip("-").isdigit()), "0")
    chain = next((t for t in head[2:] if len(t) == 1 and t.isalpha()), "")
    fixed = "%-6s%5s %-4s %-4s%1s%4s    %8s%8s%8s%6s%6s          %2s  " % (
        ln[:6], p[1][-5:], name, resname, chain, resseq[-4:], "", "", "", occ[:6], bf[:6], el)
    return a, fixed.ljust(80)


def _isnum(t):
    try:
        float(t)
        return True
    except ValueError:
        return False


def _charge(field):
    f = field.strip()
    if not f:
        return 0
    sign = -1 if "-" in f else 1
    digits = "".join(c for c in f if c.isdigit())
    return sign * int(digits or 1)


def read(text, frame=-1, path=None):
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    models = _models(lines)
    k = len(models) - 1 if frame == -1 else frame - 1
    if not 0 <= k < len(models):
        raise ValueError("frame %d asked, the file has %d" % (frame, len(models)))
    s = Structure()
    s.frame = (k + 1, len(models))
    guessed, ambiguous, elcol, has_charge, prev, loose = 0, set(), 0, False, 0, 0
    for ln in models[k]:
        ln = ln.ljust(80)
        try:
            serial = hy36_decode(ln[6:11], 5)
        except ValueError:
            serial = None
        serial = serial if serial is not None else prev + 1
        prev = serial
        try:
            a = Atom(None, ln[30:38], ln[38:46], ln[46:54])
        except ValueError:
            a, ln = _loose(ln)
            loose += 1
        a.id, a.name, a.het = serial, ln[12:16].strip(), ln[:6] == "HETATM"
        a.resname = ln[17:21].strip()
        a.chain = ln[21].strip()
        try:
            a.resid = hy36_decode(ln[22:26], 4)
        except ValueError:
            a.resid = None
        a.resid = a.resid if a.resid is not None else 0
        a.occ = float(ln[54:60]) if ln[54:60].strip() else 1.0
        a.bfac = float(ln[60:66]) if ln[60:66].strip() else 0.0
        el = elements.symbol(ln[76:78])
        if el:
            elcol += 1
        else:
            el, amb = elements.from_atom_name(ln[12:16], a.resname)
            guessed += 1
            if amb:
                ambiguous.add(a.name)
        if el is None:
            raise ValueError("no element for atom %d (%s)" % (serial, a.name))
        a.el = el
        if ln[78:80].strip():
            has_charge = True
        a.formal = _charge(ln[78:80])
        s.atoms.append(a)
    if not s.atoms:
        raise ValueError("no ATOM or HETATM records")
    if loose:
        s.notes.append("%d atom lines are not in PDB columns; they are read by their fields" % loose)
    s.carries |= {"ids", "names", "residues", "chains", "occupancy", "bfactor", "het"}
    if has_charge:
        s.carries.add("formal")
    if guessed:
        s.notes.append("elements of %d atoms guessed from their names: the element columns are empty" % guessed)
    if ambiguous:
        s.notes.append("NEED_ELEMENTS: names read as one element but also an element of their own: %s"
                       % ", ".join(sorted(ambiguous)[:12]))
    index = {}
    for i, a in enumerate(s.atoms):
        index.setdefault(a.id, i)
    seen, missing = set(), 0
    for ln in lines:
        if not ln.startswith("CONECT"):
            continue
        ln = ln.ljust(31)
        try:
            src = hy36_decode(ln[6:11], 5)
            nbrs = [hy36_decode(ln[c:c + 5], 5) for c in (11, 16, 21, 26)]
        except ValueError:
            continue
        for nb in nbrs:
            if nb is None:
                continue
            if src not in index or nb not in index:
                missing += 1
                continue
            key = (min(index[src], index[nb]), max(index[src], index[nb]))
            if key[0] != key[1] and key not in seen:
                seen.add(key)
                s.bonds.append((key[0], key[1], "un"))
        s.carries.add("bonds")
    if missing:
        s.notes.append("%d CONECT entries name atoms that are not in this model; they are left out" % missing)
    for ln in lines:
        if ln.startswith("CRYST1"):
            try:
                p = [float(ln[6:15]), float(ln[15:24]), float(ln[24:33]),
                     float(ln[33:40]), float(ln[40:47]), float(ln[47:54])]
            except ValueError:
                break
            if p[:3] != [1.0, 1.0, 1.0]:
                s.cell = Cell.from_params(*p)
                s.carries.add("cell")
                group = ln[55:66].strip()
                if group and group.replace(" ", "") not in ("P1",):
                    s.notes.append("CRYST1 names space group %s; only the listed atoms are kept" % group)
            break
    return s


def fit_name(a, k, counters):
    """An atom name of at most 4 characters, aligned the PDB way."""
    name = a.name or ""
    if not name or len(name) > 4 or any(c.isspace() for c in name):
        key = (a.resid, a.el)
        counters[key] = counters.get(key, 0) + 1
        name = "%s%d" % (a.el.upper(), counters[key])
        name = name if len(name) <= 4 else a.el.upper()
    return name


def write(s, padding=20.0):
    w = s.copy()
    changes = []
    if w.cell is not None:
        standard_cell(w, changes, padding, need=False)
        zero_origin(w, changes, "PDB")
    renumber(w, changes)
    mols_as_residues(w, changes)
    counters, renamed, cut = {}, 0, 0
    for k, a in enumerate(w.atoms):
        name = fit_name(a, k, counters)
        renamed += name != (a.name or "")
        a.name = name
        rn = (a.resname or "MOL").replace(" ", "")
        cut += len(rn) > 4
        a.resname = rn[:4]
        a.chain = (a.chain if a.chain is not None else "A")[:1]
        a.resid = a.resid if isinstance(a.resid, int) else 1
        a.occ = 1.0 if a.occ is None else a.occ
        a.bfac = 0.0 if a.bfac is None else a.bfac
        a.het = bool(a.het) if "het" in w.carries else not (a.resname.upper() in elements.AMINO
                                                            or a.resname.upper() in elements.NUCLEIC)
        a.formal = a.formal or 0
        for v in (a.x, a.y, a.z):
            if not -999.9995 < v < 9999.9995:
                raise ValueError("a position (%.1f A) does not fit the 8-character PDB field" % v)
    if renamed:
        changes.append("%d atom names empty or longer than 4 characters replaced by element + number" % renamed)
    if cut:
        changes.append("%d residue names cut to 4 characters" % cut)
    w.carries = (w.carries & CARRIES) | {"ids", "names", "residues", "chains", "occupancy", "bfactor", "het", "formal"}
    out = []
    if w.title:
        out.append("COMPND    %s" % w.title.split("\n")[0][:70])
    if w.cell is not None:
        p = w.cell.params()
        p = [round(v, 3) for v in p[:3]] + [round(v, 2) for v in p[3:]]
        out.append("CRYST1%9.3f%9.3f%9.3f%7.2f%7.2f%7.2f P 1           1" % tuple(p))
        w.cell = Cell.from_params(*p)
    for a in w.atoms:
        name = a.name if (len(a.name) == 4 or len(a.el) == 2 or not a.name[:1].isalpha()) else " " + a.name
        charge = "" if not a.formal else "%d%s" % (abs(a.formal), "+" if a.formal > 0 else "-")
        el = "X" if a.el == elements.DUMMY else a.el.upper()
        out.append("%-6s%5s %-4s %-4s%1s%4s    %8.3f%8.3f%8.3f%6.2f%6.2f          %2s%2s"
                   % ("HETATM" if a.het else "ATOM", hy36_encode(a.id, 5), name, a.resname, a.chain,
                      hy36_encode(a.resid, 4), a.x, a.y, a.z, a.occ, a.bfac, el, charge))
    nbrs = [[] for _ in w.atoms]
    if w.bonds and max(a.id for a in w.atoms) > 99999:
        changes.append("bonds not written: CONECT records hold atom serials up to 99,999 only")
        w.bonds = []
        w.carries.discard("bonds")
    for i, j, _ in w.bonds:
        nbrs[i].append(j)
        nbrs[j].append(i)
    for i, lst in enumerate(nbrs):
        for m in range(0, len(lst), 4):
            out.append("CONECT%5s" % hy36_encode(w.atoms[i].id, 5)
                       + "".join("%5s" % hy36_encode(w.atoms[j].id, 5) for j in lst[m:m + 4]))
    out.append("END")
    w.bonds = [(i, j, "un") for i, j, _ in w.bonds]
    return "\n".join(out) + "\n", w, changes
