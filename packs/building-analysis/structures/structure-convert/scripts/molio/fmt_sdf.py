"""MDL molfile (.mol) and SD file (.sdf): elements, positions, bonds with orders, formal
charges and isotopes; V2000 up to 999 atoms and bonds, V3000 above. Each SD record is a frame."""

from . import elements
from .model import Atom, Structure

NAME, LABEL, EXTS = "sdf", "MDL molfile / SD file", ("sdf", "sd", "mol", "mdl")
CARRIES = {"bonds", "orders", "formal"}
TOL = 1e-4
_TO_ORDER = {1: "1", 2: "2", 3: "3", 4: "ar"}
_FROM_ORDER = {"1": 1, "2": 2, "3": 3, "ar": 4, "am": 1}
_CHG_CODE = {1: 3, 2: 2, 3: 1, -1: 5, -2: 6, -3: 7}
_CODE_CHG = {v: k for k, v in _CHG_CODE.items()}


def _records(text):
    recs, cur = [], []
    for raw in text.split("\n"):
        line = raw.rstrip("\r")
        if line.startswith("$$$$"):
            if any(x.strip() for x in cur):
                recs.append(cur)
            cur = []
        else:
            cur.append(line)
    if any(x.strip() for x in cur):
        recs.append(cur)
    return recs


def _element(sym, iso):
    el = elements.symbol(sym)
    if el is None:
        el = elements.DUMMY if sym else None
    if el == "H" and iso in (2, 3):
        el = "D" if iso == 2 else "T"
    return el


def _v3000(lines, s):
    body, buf = [], ""
    for ln in lines:
        if not ln.startswith("M  V30 "):
            continue
        part = ln[7:]
        if part.endswith("-"):
            buf += part[:-1]
            continue
        body.append(buf + part)
        buf = ""
    where = None
    for ln in body:
        p = ln.split()
        if not p:
            continue
        if p[0] == "BEGIN":
            where = p[1]
            continue
        if p[0] == "END":
            where = None
            continue
        if where == "ATOM":
            opts = dict(x.split("=", 1) for x in p[6:] if "=" in x)
            a = Atom(None, p[2], p[3], p[4])
            a.el = _element(p[1], int(opts.get("MASS", "0").split(".")[0] or 0))
            a.formal = int(opts.get("CHG", 0))
            s.atoms.append(a)
            if a.el is None:
                raise ValueError("atom %s has no element symbol" % p[0])
        elif where == "BOND":
            s.bonds.append((int(p[2]) - 1, int(p[3]) - 1, _TO_ORDER.get(int(p[1]), "un")))


def read(text, frame=-1, path=None):
    recs = _records(text)
    if not recs:
        raise ValueError("no molfile record")
    k = len(recs) - 1 if frame == -1 else frame - 1
    if not 0 <= k < len(recs):
        raise ValueError("frame %d asked, the file has %d" % (frame, len(recs)))
    lines = recs[k]
    if len(lines) < 4:
        raise ValueError("the record is shorter than the molfile header")
    s = Structure()
    s.frame = (k + 1, len(recs))
    s.title = lines[0].strip()
    counts = lines[3]
    if "V3000" in counts:
        _v3000(lines[4:], s)
    else:
        na, nb = int(counts[0:3]), int(counts[3:6])
        for ln in lines[4:4 + na]:
            try:
                x, y, z, sym = float(ln[0:10]), float(ln[10:20]), float(ln[20:30]), ln[31:34].strip()
                code = int(ln[36:39] or 0) if len(ln) >= 39 else 0
            except ValueError:
                p = ln.split()
                x, y, z, sym, code = float(p[0]), float(p[1]), float(p[2]), p[3], 0
            a = Atom(_element(sym, 0), x, y, z)
            if a.el is None:
                raise ValueError("atom line without an element symbol: %s" % ln)
            a.formal = _CODE_CHG.get(code, 0)
            s.atoms.append(a)
        for ln in lines[4 + na:4 + na + nb]:
            i, j, t = int(ln[0:3]), int(ln[3:6]), int(ln[6:9])
            s.bonds.append((i - 1, j - 1, _TO_ORDER.get(t, "un")))
        chg_seen = False
        for ln in lines[4 + na + nb:]:
            if ln.startswith("M  END"):
                break
            if ln.startswith("M  CHG") or ln.startswith("M  ISO"):
                p = ln[6:].split()
                pairs = [(int(p[1 + 2 * m]), int(p[2 + 2 * m])) for m in range(int(p[0]))]
                if ln.startswith("M  CHG"):
                    if not chg_seen:
                        for a in s.atoms:
                            a.formal = 0
                        chg_seen = True
                    for idx, v in pairs:
                        s.atoms[idx - 1].formal = v
                else:
                    for idx, v in pairs:
                        a = s.atoms[idx - 1]
                        a.el = _element(a.el, v) if a.el == "H" else a.el
    for i, j, _ in s.bonds:
        if not (0 <= i < len(s.atoms) and 0 <= j < len(s.atoms)):
            raise ValueError("a bond names an atom that is not in the record")
    s.carries |= {"bonds", "orders", "formal"}
    return s


def write(s, padding=20.0, record_end=True):
    w = s.copy()
    changes = []
    am = sum(o == "am" for _, _, o in w.bonds)
    unk = sum(o not in _FROM_ORDER for _, _, o in w.bonds)
    if "orders" not in w.carries:
        w.bonds = [(i, j, "un") for i, j, _ in w.bonds]
        unk = len(w.bonds)
    elif am:
        changes.append("%d amide bonds (am) written as single bonds: molfiles have no amide order" % am)
    if unk:
        changes.append("%d bonds of unknown order written as order 8 (any)" % unk)
    w.bonds = [(i, j, "1" if o == "am" else (o if o in _FROM_ORDER else "un")) for i, j, o in w.bonds]
    for a in w.atoms:
        a.formal = a.formal or 0
    w.carries = (w.carries & CARRIES) | {"formal", "orders"}
    na, nb = len(w.atoms), len(w.bonds)
    sym = lambda a: "H" if a.el in ("D", "T") else ("*" if a.el == elements.DUMMY else a.el)
    out = [(w.title or "molecule").split("\n")[0][:80], "  molagent          3D", ""]
    if na <= 999 and nb <= 999:
        out.append("%3d%3d  0  0  0  0  0  0  0  0999 V2000" % (na, nb))
        for a in w.atoms:
            out.append("%10.4f%10.4f%10.4f %-3s 0%3d  0  0  0  0  0  0  0  0  0  0"
                       % (a.x, a.y, a.z, sym(a), _CHG_CODE.get(a.formal, 0)))
        for i, j, o in w.bonds:
            out.append("%3d%3d%3d  0  0  0  0" % (i + 1, j + 1, _FROM_ORDER.get(o, 8)))
        for key, vals in (("CHG", [(k + 1, a.formal) for k, a in enumerate(w.atoms) if a.formal]),
                          ("ISO", [(k + 1, 2 if a.el == "D" else 3) for k, a in enumerate(w.atoms) if a.el in ("D", "T")])):
            for m in range(0, len(vals), 8):
                chunk = vals[m:m + 8]
                out.append("M  %s%3d" % (key, len(chunk)) + "".join(" %3d %3d" % p for p in chunk))
    else:
        out.append("  0  0  0     0  0            999 V3000")
        out += ["M  V30 BEGIN CTAB", "M  V30 COUNTS %d %d 0 0 0" % (na, nb), "M  V30 BEGIN ATOM"]
        for k, a in enumerate(w.atoms, 1):
            opt = (" CHG=%d" % a.formal if a.formal else "") + \
                  (" MASS=%d" % (2 if a.el == "D" else 3) if a.el in ("D", "T") else "")
            out.append("M  V30 %d %s %.4f %.4f %.4f 0%s" % (k, sym(a), a.x, a.y, a.z, opt))
        out += ["M  V30 END ATOM", "M  V30 BEGIN BOND"]
        for k, (i, j, o) in enumerate(w.bonds, 1):
            out.append("M  V30 %d %d %d %d" % (k, _FROM_ORDER.get(o, 8), i + 1, j + 1))
        out += ["M  V30 END BOND", "M  V30 END CTAB"]
    out.append("M  END")
    if record_end:
        out.append("$$$$")
    return "\n".join(out) + "\n", w, changes
