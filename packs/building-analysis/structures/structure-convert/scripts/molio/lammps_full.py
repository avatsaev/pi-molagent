"""Read and write a whole LAMMPS data file, force field included.

`read(path)` gives a `DataFile`: the title, the header counts, the box, the atoms (atom_style
full, with image flags and the comment of each line) and every other section as its lines.
`write(d, path)` writes it back. An unchanged `DataFile` writes the same numbers, sections and
comments: the header counts and the box are taken from what the file holds, the Atoms lines
are rewritten from the atoms, every other section keeps its lines.

Stdlib only."""

from . import fmt_lammps

SECTIONS = fmt_lammps.SECTIONS
COUNTS = ("atoms", "bonds", "angles", "dihedrals", "impropers")
TYPES = ("atom types", "bond types", "angle types", "dihedral types", "improper types")
TOPOLOGY = {"Bonds": 2, "Angles": 3, "Dihedrals": 4, "Impropers": 4}
COUNTED = {"Atoms": "atoms", "Bonds": "bonds", "Angles": "angles", "Dihedrals": "dihedrals",
           "Impropers": "impropers"}
WRITE_ORDER = (
    "Atom Type Labels", "Bond Type Labels", "Angle Type Labels", "Dihedral Type Labels",
    "Improper Type Labels", "Masses", "Pair Coeffs", "PairIJ Coeffs", "Bond Coeffs", "Angle Coeffs",
    "Dihedral Coeffs", "Improper Coeffs", "BondBond Coeffs", "BondAngle Coeffs", "MiddleBondTorsion Coeffs",
    "EndBondTorsion Coeffs", "AngleTorsion Coeffs", "AngleAngleTorsion Coeffs", "BondBond13 Coeffs",
    "AngleAngle Coeffs", "Atoms", "Velocities", "Bonds", "Angles", "Dihedrals", "Impropers",
    "Ellipsoids", "Lines", "Triangles", "Bodies")


class DataError(ValueError):
    """The file is not an atom_style full LAMMPS data file this module reads."""


class Atom(object):
    __slots__ = ("id", "mol", "type", "q", "x", "y", "z", "img", "comment")

    def __init__(self, id, mol, type, q, x, y, z, img=None, comment=""):
        self.id, self.mol, self.type, self.q = id, mol, type, q
        self.x, self.y, self.z, self.img, self.comment = x, y, z, img, comment


class DataFile(object):
    """title: first line. header: {"atoms": n, "atom types": n, ...} as the file states them.
    box: {"xlo xhi": [lo, hi], "ylo yhi": [...], "zlo zhi": [...], "xy xz yz": [...]}.
    atoms: [Atom], in file order. atoms_comment: the style comment of the Atoms header ("" writes
    "Atoms # full", None writes a bare "Atoms"). sections: {name: (header comment, [line, ...])}
    for every section except Atoms; lines without their newline, comments kept. order: section
    names in file order."""

    def __init__(self):
        self.title, self.header, self.box = "", {}, {}
        self.atoms, self.atoms_comment, self.sections, self.order = [], "", {}, []

    def lines(self, name):
        return self.sections.get(name, ("", []))[1]

    def rows(self, name):
        """[(id, type, [atom ids], comment)] of Bonds, Angles, Dihedrals or Impropers."""
        n = TOPOLOGY[name]
        out = []
        for ln in self.lines(name):
            data, _, cmt = ln.partition("#")
            p = data.split()
            if not p:
                continue
            if len(p) < 2 + n:
                raise DataError("%s line with %d values, %d needed: %r" % (name, len(p), 2 + n, ln.strip()))
            out.append((int(p[0]), p[1], [int(v) for v in p[2:2 + n]], cmt.strip()))
        return out

    def set_rows(self, name, rows):
        """Write rows [(id, type, [atom ids], comment)] into section `name`."""
        lines = []
        for rid, rtype, ids, cmt in rows:
            ln = "%d %s %s" % (rid, rtype, " ".join(str(v) for v in ids))
            lines.append(ln + ("  # " + cmt if cmt else ""))
        self.set_lines(name, lines)

    def coeffs(self, name):
        """[(type, rest of line)] of a Masses or Coeffs section, the rest as written."""
        out = []
        for ln in self.lines(name):
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            tok = s.split()[0]
            out.append((tok, s[len(tok):]))
        return out

    def set_lines(self, name, lines):
        comment = self.sections.get(name, ("", []))[0]
        if name not in self.sections:
            self.order.append(name)
        self.sections[name] = (comment, list(lines))

    def drop(self, name):
        self.sections.pop(name, None)
        if name in self.order:
            self.order.remove(name)

    def tilt(self):
        return self.box.get("xy xz yz", [0.0, 0.0, 0.0])[:3]

    def is_triclinic(self):
        return any(abs(v) > 0.0 for v in self.tilt())


def read(path):
    with open(path) as f:
        return parse(f.read())


def parse(text):
    if not text.strip():
        raise DataError("empty file")
    title, head, box, secs = fmt_lammps.parse(text)
    if "Atoms" not in secs:
        raise DataError("no Atoms section")
    d = DataFile()
    d.title = title.rstrip("\r")
    d.header, d.box = dict(head), dict(box)
    d.order = list(secs)
    d.atoms_comment, rows = secs["Atoms"]
    style = d.atoms_comment.split()[0].lower() if d.atoms_comment.split() else ""
    if style and style != "full":
        raise DataError("atom_style %s; this reader takes atom_style full" % style)
    for name, (comment, lines) in secs.items():
        if name != "Atoms":
            d.sections[name] = (comment, [data + ("  # " + c if c else "") for data, c in lines])
    for data, cmt in rows:
        p = data.split()
        if len(p) not in (7, 10):
            raise DataError("Atoms line with %d values; atom_style full has 7, or 10 with image flags: %r"
                            % (len(p), data))
        try:
            d.atoms.append(Atom(int(p[0]), int(p[1]), p[2], float(p[3]), float(p[4]), float(p[5]),
                                float(p[6]), tuple(int(v) for v in p[7:10]) if len(p) == 10 else None, cmt))
        except ValueError:
            raise DataError("Atoms line that is not atom_style full: %r" % data)
    ids = set()
    for a in d.atoms:
        if a.id in ids:
            raise DataError("atom id %d appears twice" % a.id)
        ids.add(a.id)
    for name in TOPOLOGY:
        for rid, _, refs, _ in d.rows(name):
            missing = [r for r in refs if r not in ids]
            if missing:
                raise DataError("%s line %d names atom %d, which is not in Atoms" % (name, rid, missing[0]))
    return d


def charge_text(q):
    """6 decimals when they give the charge exactly, else the shortest exact form."""
    t = "%.6f" % q
    return t if float(t) == q else repr(q)


def coord_text(v):
    """10 decimals when they give the coordinate exactly, else the shortest exact form."""
    t = "%.10f" % v
    return t if float(t) == v else repr(v)


def _count(d, name):
    if name == "Atoms":
        return len(d.atoms)
    return sum(1 for ln in d.lines(name) if ln.split("#")[0].split())


def write(d, path):
    """Write `d`. The header counts are those of the sections written; type counts and the box
    are those of `d`."""
    out = [d.title, ""]
    for key in COUNTS:
        sec = {v: k for k, v in COUNTED.items()}[key]
        n = _count(d, sec)
        if n or key in d.header or key == "atoms":
            out.append("%d %s" % (n, key))
    for key in TYPES:
        if key in d.header:
            out.append("%d %s" % (d.header[key], key))
    out.append("")
    for key in ("xlo xhi", "ylo yhi", "zlo zhi", "xy xz yz"):
        if key in d.box:
            out.append("%s %s" % (" ".join(coord_text(v) for v in d.box[key]), key))
    out.append("")
    names = [n for n in WRITE_ORDER if n == "Atoms" or n in d.sections]
    for name in names:
        if name == "Atoms":
            out += ["Atoms" if d.atoms_comment is None else "Atoms # full" if not d.atoms_comment
                    else "Atoms # " + d.atoms_comment, ""]
            for a in d.atoms:
                ln = "%d %d %s %s %s %s %s" % (a.id, a.mol, a.type, charge_text(a.q),
                                               coord_text(a.x), coord_text(a.y), coord_text(a.z))
                if a.img is not None:
                    ln += " %d %d %d" % a.img
                if a.comment:
                    ln += "  # " + a.comment
                out.append(ln)
            out.append("")
            continue
        comment, lines = d.sections[name]
        if not any(ln.strip() for ln in lines):
            continue
        out += [name + ("  # " + comment if comment else ""), ""]
        out += [ln for ln in lines if ln.strip()]
        out.append("")
    with open(path, "w") as f:
        f.write("\n".join(out))
