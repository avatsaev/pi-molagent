"""LAMMPS data files (.data, .lmp, data.*) and text dump files (.lammpstrj, .dump, dump.*).
Atoms are put in atom-id order. Elements come from the Masses section (data) or an element or
mass column (dump). Data files are written as atom_style full."""

from . import elements
from .model import (Atom, Structure, Cell, standard_cell, renumber, residues_as_mols, charge_text)

SECTIONS = (
    "Atoms", "Velocities", "Masses", "Ellipsoids", "Lines", "Triangles", "Bodies", "Bonds", "Angles",
    "Dihedrals", "Impropers", "Pair Coeffs", "PairIJ Coeffs", "Bond Coeffs", "Angle Coeffs",
    "Dihedral Coeffs", "Improper Coeffs", "BondBond Coeffs", "BondAngle Coeffs", "MiddleBondTorsion Coeffs",
    "EndBondTorsion Coeffs", "AngleTorsion Coeffs", "AngleAngleTorsion Coeffs", "BondBond13 Coeffs",
    "AngleAngle Coeffs", "Atom Type Labels", "Bond Type Labels", "Angle Type Labels",
    "Dihedral Type Labels", "Improper Type Labels")
STYLES = {
    "full": ("id", "mol", "type", "q", "x", "y", "z"),
    "molecular": ("id", "mol", "type", "x", "y", "z"),
    "bond": ("id", "mol", "type", "x", "y", "z"),
    "angle": ("id", "mol", "type", "x", "y", "z"),
    "atomic": ("id", "type", "x", "y", "z"),
    "charge": ("id", "type", "q", "x", "y", "z"),
}
HEADER = ("atoms", "bonds", "angles", "dihedrals", "impropers", "atom types", "bond types",
          "angle types", "dihedral types", "improper types")


def _isint(t):
    return t.lstrip("+-").isdigit()


def parse(text):
    """Title, header counts, box values and sections {name: (comment, [(data, comment)])}."""
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    head, box, secs, cur = {}, {}, {}, None
    for ln in lines[1:]:
        data, _, comment = ln.partition("#")
        s = " ".join(data.split())
        if not s:
            continue
        if s in SECTIONS:
            cur = s
            secs[cur] = (comment.strip(), [])
            continue
        if cur is None:
            p = s.split()
            for key in ("xlo xhi", "ylo yhi", "zlo zhi", "xy xz yz"):
                if s.endswith(key):
                    box[key] = [float(v) for v in p[:len(p) - len(key.split())]]
                    break
            else:
                for key in HEADER:
                    if s.endswith(" " + key) and _isint(p[0]):
                        head[key] = int(p[0])
                        break
            continue
        secs[cur][1].append((s, comment.strip()))
    return lines[0] if lines else "", head, box, secs


def _style(comment):
    word = comment.split()[0].lower() if comment.split() else ""
    if word in STYLES:
        return word
    if word:
        raise ValueError("atom_style %s is not read; the styles read are %s" % (word, ", ".join(STYLES)))
    return None


def _cell(box):
    if not all(k in box for k in ("xlo xhi", "ylo yhi", "zlo zhi")):
        return None
    (xl, xh), (yl, yh), (zl, zh) = box["xlo xhi"][:2], box["ylo yhi"][:2], box["zlo zhi"][:2]
    xy, xz, yz = box.get("xy xz yz", [0.0, 0.0, 0.0])[:3]
    return Cell([[xh - xl, 0, 0], [xy, yh - yl, 0], [xz, yz, zh - zl]], (xl, yl, zl))


def read_data(text, frame=-1, path=None):
    title, head, box, secs = parse(text)
    if "Atoms" not in secs:
        raise ValueError("no Atoms section")
    s = Structure()
    s.title = title.strip()
    labels = {}
    for data, _ in secs.get("Atom Type Labels", ("", []))[1]:
        p = data.split()
        labels[p[1]] = p[0]
    tkey = lambda t: labels.get(t, t)
    comment, rows = secs["Atoms"]
    style = _style(comment)
    elem, how, loose = {}, [], []
    for data, cmt in secs.get("Masses", ("", []))[1]:
        p = data.split()
        t, mass = tkey(p[0]), float(p[1])
        el, exact = elements.from_mass(mass)
        word = cmt.split()[0] if cmt.split() else ""
        named = elements.symbol(word) if word and word.isalpha() and len(word) <= 2 else None
        if not exact:
            if named and (el is None or abs(elements.MASS.get(named, 0.0) - mass) <= 0.1
                          or elements.united_atom(mass)):
                el = named
                how.append("type %s (mass %g) is %s from its comment" % (t, mass, el))
            elif el and elements.united_atom(mass):
                loose.append("type %s (mass %g, that of CH%d) is written as %s (%g), the nearest standard mass"
                             % (t, mass, elements.united_atom(mass), el, elements.MASS[el]))
            elif el:
                how.append("type %s (mass %g) taken as %s, the nearest standard mass" % (t, mass, el))
        elem[t] = el or elements.DUMMY
    parsed = []
    for data, cmt in rows:
        p = data.split()
        if style is None:
            n = len(p)
            style = "full" if n in (7, 10) else "atomic" if n in (5, 8) else \
                ("molecular" if _isint(p[1]) and _isint(p[2]) else "charge") if n in (6, 9) else None
            if style is None:
                raise ValueError("cannot tell the atom style of a %d-column Atoms line; name it: 'Atoms # full'" % n)
        cols = STYLES[style]
        if len(p) < len(cols):
            raise ValueError("Atoms line with %d columns, atom_style %s needs %d" % (len(p), style, len(cols)))
        v = dict(zip(cols, p))
        a = Atom(elem.get(tkey(v["type"]), None), v["x"], v["y"], v["z"])
        if a.el is None:
            a.el = elements.DUMMY
            s.notes.append("NEED_TEMPLATE: atom type %s has no Masses line" % v["type"])
        a.id, a.type = int(v["id"]), tkey(v["type"])
        a.mol = int(v["mol"]) if "mol" in v else None
        a.q = float(v["q"]) if "q" in v else None
        if len(p) >= len(cols) + 3:
            a.img = tuple(int(x) for x in p[len(cols):len(cols) + 3])
        a.name = cmt.split()[0] if cmt.split() else None
        parsed.append(a)
    order = sorted(range(len(parsed)), key=lambda k: parsed[k].id)
    if order != list(range(len(parsed))):
        s.order_note = "atoms put in atom-id order: the file lists them in another order"
    s.atoms = [parsed[k] for k in order]
    s.carries |= {"ids"}
    s.carries |= {"mols"} if "mol" in STYLES[style] else set()
    s.carries |= {"charges"} if "q" in STYLES[style] else set()
    if all(a.img is not None for a in s.atoms):
        s.carries.add("images")
    if all(a.name for a in s.atoms):
        s.carries.add("names")
    if how:
        s.notes.append("elements from the Masses section: " + "; ".join(how[:6]))
    if loose:
        s.notes.append("NEED_MASSES: the Masses section gives united-atom masses, and no comment names the "
                       "element: " + "; ".join(loose[:6]))
    if elements.DUMMY in elem.values() and not any(n.startswith("NEED_TEMPLATE") for n in s.notes):
        s.notes.append("NEED_TEMPLATE: atom types %s have masses of no element"
                       % ", ".join(t for t, e in elem.items() if e == elements.DUMMY))
    index = {}
    for i, a in enumerate(s.atoms):
        if a.id in index:
            raise ValueError("atom id %d appears twice" % a.id)
        index[a.id] = i
    for data, _ in secs.get("Bonds", ("", []))[1]:
        p = data.split()
        i, j = int(p[2]), int(p[3])
        if i not in index or j not in index:
            raise ValueError("bond %s names an atom that is not in the file" % p[0])
        s.bonds.append((index[i], index[j], "un"))
    if "Bonds" in secs:
        s.carries.add("bonds")
    s.cell = _cell(box)
    if s.cell is not None:
        s.carries.add("cell")
    s.extra.append("LAMMPS atom types")
    if any(k.endswith("Coeffs") for k in secs):
        s.extra.append("force-field coefficients")
    for key, label in (("Angles", "angles"), ("Dihedrals", "dihedrals"), ("Impropers", "impropers"),
                       ("Velocities", "velocities")):
        if secs.get(key, ("", []))[1]:
            s.extra.append(label)
    return s


def _box_lines(cell):
    (ax, _, _), (bx, by, _), (cx, cy, cz) = cell.vectors
    o = cell.origin
    out = [" %.8f %.8f xlo xhi" % (o[0], o[0] + ax), " %.8f %.8f ylo yhi" % (o[1], o[1] + by),
           " %.8f %.8f zlo zhi" % (o[2], o[2] + cz)]
    if not cell.is_orthogonal():
        out.append(" %.8f %.8f %.8f xy xz yz" % (bx, cx, cy))
    return out


def write_data(s, padding=20.0):
    """atom_style full, atoms and bonds only: one atom type per element, one bond type per
    element pair, the input cell or the atoms' bounding box plus `padding` on each side."""
    w = s.copy()
    changes = []
    standard_cell(w, changes, padding, need=True)
    renumber(w, changes)
    residues_as_mols(w, changes)
    els = list(dict.fromkeys(a.el for a in w.atoms))
    tid = {e: k for k, e in enumerate(els, 1)}
    pairs = list(dict.fromkeys(tuple(sorted((tid[w.atoms[i].el], tid[w.atoms[j].el]))) for i, j, _ in w.bonds))
    bid = {p: k for k, p in enumerate(pairs, 1)}
    names = "names" in w.carries and all(a.name and not any(c.isspace() for c in a.name) for a in w.atoms)
    out = ["LAMMPS data file (%s)" % (w.title or "structure").split("\n")[0], "",
           " %d atoms" % len(w.atoms), " %d bonds" % len(w.bonds), "",
           " %d atom types" % len(els), " %d bond types" % len(pairs), ""]
    out += _box_lines(w.cell) + ["", "Masses", ""]
    for e in els:
        out.append(" %d %.4f # %s" % (tid[e], elements.MASS.get(e, 0.0) or 1.0, e))
    out += ["", "Atoms # full", ""]
    img = "images" in w.carries
    for a in w.atoms:
        line = " %d %d %d %s %.8f %.8f %.8f" % (a.id, a.mol, tid[a.el], charge_text(a.q or 0.0), a.x, a.y, a.z)
        if img:
            line += " %d %d %d" % a.img
        if names:
            line += " # %s" % a.name
        out.append(line)
    if w.bonds:
        out += ["", "Bonds", ""]
        for k, (i, j, _) in enumerate(w.bonds, 1):
            out.append(" %d %d %d %d" % (k, bid[tuple(sorted((tid[w.atoms[i].el], tid[w.atoms[j].el])))],
                                         w.atoms[i].id, w.atoms[j].id))
    if elements.DUMMY in els:
        changes.append("dummy atoms get mass 1.0")
    if "orders" in w.carries:
        changes.append("bond orders dropped: LAMMPS bonds have types, not orders")
    w.carries = (w.carries & {"ids", "mols", "charges", "bonds", "images", "names", "cell"}) | {"ids", "mols", "charges", "cell"}
    if not names:
        w.carries.discard("names")
    for a in w.atoms:
        a.q = a.q or 0.0
    w.bonds = [(i, j, "un") for i, j, _ in w.bonds]
    return "\n".join(out) + "\n", w, changes


def replace_coords(text, atoms, cell=None):
    """The same data file with the positions (and image flags, and the box when `cell` is
    given) of `atoms`, matched by atom id; every other line stays as it is."""
    title, head, box, secs = parse(text)
    style = _style(secs["Atoms"][0]) if "Atoms" in secs else None
    new = {a.id: a for a in atoms}
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    out, inside, done = [], False, 0
    for ln in lines:
        data, sep, comment = ln.partition("#")
        s = data.strip()
        if s in SECTIONS:
            inside = s == "Atoms"
            out.append(ln)
            continue
        if cell is not None and not inside and s and s.split()[-2:] in (["xlo", "xhi"], ["ylo", "yhi"], ["zlo", "zhi"], ["xz", "yz"]):
            if s.endswith("xlo xhi"):
                out += _box_lines(cell)
            continue
        if inside and s:
            p = s.split()
            if style is None:
                n = len(p)
                style = "full" if n in (7, 10) else "atomic" if n in (5, 8) else \
                    ("molecular" if _isint(p[1]) and _isint(p[2]) else "charge")
            cols = STYLES[style]
            a = new.get(int(p[0]))
            if a is None:
                raise ValueError("atom id %s of the template is not in the coordinates" % p[0])
            k = cols.index("x")
            p[k:k + 3] = ["%.8f" % a.x, "%.8f" % a.y, "%.8f" % a.z]
            if len(p) >= len(cols) + 3:
                p[len(cols):len(cols) + 3] = ["%d" % v for v in (a.img or (0, 0, 0))]
            out.append(" " + " ".join(p) + ((" #" + comment) if sep else ""))
            done += 1
            continue
        out.append(ln)
    if done != len(atoms):
        raise ValueError("the template has %d atoms, the coordinates %d" % (done, len(atoms)))
    return "\n".join(out)


# ---------------- dump ----------------

def _dump_frames(lines):
    starts = [i for i, ln in enumerate(lines) if ln.startswith("ITEM: TIMESTEP")]
    if not starts:
        raise ValueError("no ITEM: TIMESTEP")
    return starts


def read_dump(text, frame=-1, path=None):
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    starts = _dump_frames(lines)
    k = len(starts) - 1 if frame == -1 else frame - 1
    if not 0 <= k < len(starts):
        raise ValueError("frame %d asked, the file has %d" % (frame, len(starts)))
    i = starts[k]
    s = Structure()
    s.frame = (k + 1, len(starts))
    s.title = "timestep %s" % lines[i + 1].strip()
    n, cols, cell, rows = None, None, None, []
    j = i + 2
    while j < len(lines):
        ln = lines[j]
        if ln.startswith("ITEM: NUMBER OF ATOMS"):
            n = int(lines[j + 1])
            j += 2
        elif ln.startswith("ITEM: BOX BOUNDS"):
            flags = ln.split()[3:]
            tilt = flags[:3] == ["xy", "xz", "yz"]
            b = [[float(v) for v in lines[j + m].split()] for m in (1, 2, 3)]
            pbc = [f == "pp" for f in (flags[3:] if tilt else flags)] or [True] * 3
            if tilt:
                xy, xz, yz = b[0][2], b[1][2], b[2][2]
                xlo = b[0][0] - min(0.0, xy, xz, xy + xz)
                xhi = b[0][1] - max(0.0, xy, xz, xy + xz)
                ylo, yhi = b[1][0] - min(0.0, yz), b[1][1] - max(0.0, yz)
            else:
                xy = xz = yz = 0.0
                (xlo, xhi), (ylo, yhi) = b[0][:2], b[1][:2]
            zlo, zhi = b[2][:2]
            cell = Cell([[xhi - xlo, 0, 0], [xy, yhi - ylo, 0], [xz, yz, zhi - zlo]], (xlo, ylo, zlo),
                        pbc=(pbc + [True] * 3)[:3])
            j += 4
        elif ln.startswith("ITEM: ATOMS"):
            cols = ln.split()[2:]
            rows = lines[j + 1:j + 1 + (n or 0)]
            break
        else:
            j += 1
    if cols is None or n is None:
        raise ValueError("frame %d has no ITEM: ATOMS block" % (k + 1))
    c = {name: m for m, name in enumerate(cols)}
    pos = next((t for t in (("xu", "yu", "zu"), ("x", "y", "z"), ("xsu", "ysu", "zsu"), ("xs", "ys", "zs"))
                if all(q in c for q in t)), None)
    if pos is None:
        raise ValueError("the dump has no x y z, xu yu zu or xs ys zs columns")
    parsed, loose = [], {}
    for row in rows:
        p = row.split()
        xyz = [float(p[c[q]]) for q in pos]
        if pos[0].startswith("xs"):
            xyz = cell.to_cart(xyz)
        el = None
        if "element" in c:
            el = elements.symbol(p[c["element"]])
        elif "mass" in c:
            mass = float(p[c["mass"]])
            el, exact = elements.from_mass(mass)
            if el and not exact and elements.united_atom(mass):
                loose[mass] = el
        a = Atom(el or elements.DUMMY, *xyz)
        a.id = int(p[c["id"]]) if "id" in c else len(parsed) + 1
        a.type = p[c["type"]] if "type" in c else None
        a.mol = int(p[c["mol"]]) if "mol" in c else None
        a.q = float(p[c["q"]]) if "q" in c else None
        # xu and xsu already hold the box crossings: image flags beside them would count these twice
        if pos[0] not in ("xu", "xsu") and all(q in c for q in ("ix", "iy", "iz")):
            a.img = tuple(int(p[c[q]]) for q in ("ix", "iy", "iz"))
        parsed.append(a)
    if "element" not in c and "mass" not in c:
        s.notes.append("NEED_TEMPLATE: the dump has no element or mass column")
    if loose:
        s.notes.append("NEED_MASSES: the mass column gives united-atom masses: " + "; ".join(
            "mass %g (that of CH%d) is written as %s (%g), the nearest standard mass"
            % (m, elements.united_atom(m), e, elements.MASS[e]) for m, e in sorted(loose.items())[:6]))
    listed = [a.id for a in parsed]
    parsed.sort(key=lambda a: a.id)
    if listed != [a.id for a in parsed]:
        s.order_note = "atoms put in atom-id order: the dump lists them in another order"
    s.atoms = parsed
    s.cell = cell
    s.carries |= {"ids", "cell"} | ({"mols"} if "mol" in c else set()) | ({"charges"} if "q" in c else set()) \
        | ({"images"} if all(a.img is not None for a in parsed) else set())
    if pos[0] in ("xu", "xsu"):
        s.notes.append("unwrapped positions (%s) are used" % " ".join(pos))
    return s


def write_dump(s, padding=20.0):
    w = s.copy()
    changes = []
    standard_cell(w, changes, padding, need=True)
    renumber(w, changes)
    residues_as_mols(w, changes)
    iso = 0
    for a in w.atoms:
        if a.el in ("D", "T"):
            a.el, iso = "H", iso + 1
    if iso:
        changes.append("%d deuterium/tritium atoms written as H" % iso)
    els = list(dict.fromkeys(a.el for a in w.atoms))
    tid = {e: k for k, e in enumerate(els, 1)}
    cl = w.cell
    (ax, _, _), (bx, by, _), (cx, cy, cz) = cl.vectors
    o = cl.origin
    xlo, xhi, ylo, yhi, zlo, zhi = o[0], o[0] + ax, o[1], o[1] + by, o[2], o[2] + cz
    pbc = " ".join("pp" if p else "ff" for p in cl.pbc)
    img = "images" in w.carries
    out = ["ITEM: TIMESTEP", "0", "ITEM: NUMBER OF ATOMS", str(len(w.atoms))]
    if cl.is_orthogonal():
        out += ["ITEM: BOX BOUNDS %s" % pbc, "%.8f %.8f" % (xlo, xhi), "%.8f %.8f" % (ylo, yhi), "%.8f %.8f" % (zlo, zhi)]
    else:
        xy, xz, yz = bx, cx, cy
        out += ["ITEM: BOX BOUNDS xy xz yz %s" % pbc,
                "%.8f %.8f %.8f" % (xlo + min(0.0, xy, xz, xy + xz), xhi + max(0.0, xy, xz, xy + xz), xy),
                "%.8f %.8f %.8f" % (ylo + min(0.0, yz), yhi + max(0.0, yz), xz), "%.8f %.8f %.8f" % (zlo, zhi, yz)]
    out.append("ITEM: ATOMS id mol type element q x y z" + (" ix iy iz" if img else ""))
    for a in w.atoms:
        line = "%d %d %d %s %s %.8f %.8f %.8f" % (a.id, a.mol, tid[a.el], a.el if a.el != elements.DUMMY else "X",
                                                charge_text(a.q or 0.0), a.x, a.y, a.z)
        if img:
            line += " %d %d %d" % a.img
        out.append(line)
    for a in w.atoms:
        a.q = a.q or 0.0
    w.carries = (w.carries & {"ids", "mols", "charges", "images", "cell"}) | {"ids", "mols", "charges", "cell"}
    w.bonds = []
    return "\n".join(out) + "\n", w, changes


class Data(object):
    NAME, LABEL, EXTS = "data", "LAMMPS data", ("data", "lmp")
    CARRIES = {"ids", "mols", "charges", "bonds", "images", "names", "cell"}
    TOL = 1e-7
    read = staticmethod(read_data)
    write = staticmethod(write_data)


class Dump(object):
    NAME, LABEL, EXTS = "dump", "LAMMPS text dump", ("lammpstrj", "dump")
    CARRIES = {"ids", "mols", "charges", "images", "cell"}
    TOL = 1e-7
    read = staticmethod(read_dump)
    write = staticmethod(write_dump)
