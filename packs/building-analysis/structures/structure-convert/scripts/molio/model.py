"""The structure every format reads into and writes from, the cell geometry, and the
check that compares a written file with what was meant to be written. Standard library."""

import math

# What a file can hold besides elements and positions, and how the report names it.
FIELD_NAMES = {
    "ids": "atom ids", "names": "atom names", "types": "atom types",
    "charges": "partial charges", "formal": "formal charges", "residues": "residues",
    "chains": "chains", "mols": "molecule ids", "bonds": "bonds", "orders": "bond orders",
    "cell": "cell", "images": "image flags", "occupancy": "occupancies",
    "bfactor": "B-factors", "het": "HETATM flags", "flags": "fixed-atom flags",
}
FIELD_ORDER = list(FIELD_NAMES)


class Atom(object):
    __slots__ = ("id", "name", "el", "x", "y", "z", "q", "formal", "type", "resid", "resname",
                 "chain", "mol", "occ", "bfac", "het", "img", "flags")

    def __init__(self, el, x, y, z):
        self.el, self.x, self.y, self.z = el, float(x), float(y), float(z)
        self.id = self.name = self.q = self.formal = self.type = None
        self.resid = self.resname = self.chain = self.mol = self.occ = self.bfac = None
        self.het = self.img = self.flags = None

    def copy(self):
        a = Atom(self.el, self.x, self.y, self.z)
        for k in Atom.__slots__:
            setattr(a, k, getattr(self, k))
        return a

    @property
    def xyz(self):
        return (self.x, self.y, self.z)


class Structure(object):
    def __init__(self):
        self.title = ""
        self.atoms = []
        self.bonds = []        # (i, j, order): 0-based atom indices; order 1 2 3 ar am du un nc
        self.cell = None       # Cell
        self.carries = set()   # keys of FIELD_NAMES the file really had
        self.extra = []        # other content no format but its own holds ("angles", ...)
        self.notes = []        # what the reader had to guess, one sentence each
        self.frame = (1, 1)    # (this frame, frames in the file)
        self.charge = None     # total charge and multiplicity, from quantum-chemistry files
        self.mult = None
        self.order_note = None  # set when the reader sorted the atoms (LAMMPS: by atom id)

    def copy(self):
        s = Structure()
        s.title, s.carries, s.extra, s.notes = self.title, set(self.carries), list(self.extra), list(self.notes)
        s.atoms = [a.copy() for a in self.atoms]
        s.bonds = list(self.bonds)
        s.cell = self.cell.copy() if self.cell else None
        s.frame, s.charge, s.mult, s.order_note = self.frame, self.charge, self.mult, self.order_note
        return s


# ---------------- 3x3 algebra ----------------

def det3(m):
    return (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
            - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
            + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))


def inv3(m):
    d = det3(m)
    if abs(d) < 1e-12:
        raise ValueError("the cell vectors are not independent")
    c = [[(m[(j + 1) % 3][(i + 1) % 3] * m[(j + 2) % 3][(i + 2) % 3]
           - m[(j + 1) % 3][(i + 2) % 3] * m[(j + 2) % 3][(i + 1) % 3]) / d for j in range(3)] for i in range(3)]
    return c


def matmul3(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def transpose3(m):
    return [[m[j][i] for j in range(3)] for i in range(3)]


def apply3(m, v):
    return [m[i][0] * v[0] + m[i][1] * v[1] + m[i][2] * v[2] for i in range(3)]


def _clean(v):
    return 0.0 if abs(v) < 1e-10 else v


class Cell(object):
    """Three cell vectors (rows a, b, c, in A), the origin of the cell and the periodic axes."""

    def __init__(self, vectors, origin=(0.0, 0.0, 0.0), pbc=(True, True, True)):
        self.vectors = [[float(x) for x in v] for v in vectors]
        self.origin = [float(x) for x in origin]
        self.pbc = tuple(bool(p) for p in pbc)

    def copy(self):
        return Cell(self.vectors, self.origin, self.pbc)

    @classmethod
    def from_params(cls, a, b, c, alpha, beta, gamma, origin=(0.0, 0.0, 0.0)):
        """Lengths and angles to vectors in the standard orientation: a along x, b in the xy plane."""
        al, be, ga = (math.radians(t) for t in (alpha, beta, gamma))
        ca, cb, cg, sg = math.cos(al), math.cos(be), math.cos(ga), math.sin(ga)
        if abs(alpha - 90.0) < 1e-9:
            ca = 0.0
        if abs(beta - 90.0) < 1e-9:
            cb = 0.0
        if abs(gamma - 90.0) < 1e-9:
            cg, sg = 0.0, 1.0
        cx = c * cb
        cy = c * (ca - cb * cg) / sg
        cz2 = c * c - cx * cx - cy * cy
        if cz2 <= 0:
            raise ValueError("cell angles %.3f %.3f %.3f do not make a cell" % (alpha, beta, gamma))
        vec = [[a, 0.0, 0.0], [_clean(b * cg), _clean(b * sg), 0.0], [_clean(cx), _clean(cy), math.sqrt(cz2)]]
        return cls(vec, origin)

    @classmethod
    def around(cls, atoms, padding):
        """An orthogonal cell of the atoms' bounding box plus `padding` on each side."""
        lo = [min(getattr(a, k) for a in atoms) - padding for k in "xyz"]
        hi = [max(getattr(a, k) for a in atoms) + padding for k in "xyz"]
        return cls([[hi[0] - lo[0], 0, 0], [0, hi[1] - lo[1], 0], [0, 0, hi[2] - lo[2]]], lo)

    def params(self):
        a, b, c = self.vectors
        la, lb, lc = (math.sqrt(sum(x * x for x in v)) for v in (a, b, c))
        ang = lambda u, v, lu, lv: math.degrees(math.acos(max(-1.0, min(1.0, sum(p * q for p, q in zip(u, v)) / (lu * lv)))))
        return la, lb, lc, ang(b, c, lb, lc), ang(a, c, la, lc), ang(a, b, la, lb)

    def is_standard(self, tol=1e-6):
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = self.vectors
        return abs(ay) < tol and abs(az) < tol and abs(bz) < tol and ax > 0 and by > 0 and cz > 0

    def is_orthogonal(self, tol=1e-6):
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = self.vectors
        return self.is_standard(tol) and abs(bx) < tol and abs(cx) < tol and abs(cy) < tol

    def standard(self):
        """The same cell in the standard orientation, and the rotation that takes positions
        there (about the origin). Raises ValueError for a left-handed cell."""
        if det3(self.vectors) <= 0:
            raise ValueError("the cell vectors are left-handed")
        new = Cell.from_params(*self.params(), origin=self.origin)
        new.pbc = self.pbc
        rot = matmul3(transpose3(new.vectors), inv3(transpose3(self.vectors)))
        return new, rot

    def to_frac(self, r):
        m = inv3(transpose3(self.vectors))
        return apply3(m, [r[i] - self.origin[i] for i in range(3)])

    def to_cart(self, f):
        v = apply3(transpose3(self.vectors), f)
        return [v[i] + self.origin[i] for i in range(3)]

    def same(self, other, tol=1e-4):
        return all(abs(p - q) <= tol * max(1.0, abs(p)) for u, v in zip(self.vectors, other.vectors) for p, q in zip(u, v)) \
            and all(abs(p - q) <= tol * max(1.0, abs(p)) for p, q in zip(self.origin, other.origin))


def rotate(s, rot):
    """Rotate every atom of s about its cell origin."""
    o = s.cell.origin if s.cell else [0.0, 0.0, 0.0]
    for a in s.atoms:
        r = apply3(rot, [a.x - o[0], a.y - o[1], a.z - o[2]])
        a.x, a.y, a.z = r[0] + o[0], r[1] + o[1], r[2] + o[2]


def standard_cell(s, changes, padding, need, origin=True):
    """Make s.cell present (when `need`) and in the standard orientation, rotating the atoms
    with it. A cell added for a format without a cell origin (`origin` False) starts at 0.
    Appends what was done to `changes`."""
    if s.cell is None:
        if not need:
            return
        s.cell = Cell.around(s.atoms, padding)
        if not origin:
            s.cell.origin = [0.0, 0.0, 0.0]
        a, b, c = (s.cell.vectors[k][k] for k in range(3))
        changes.append("cell added: %.2f x %.2f x %.2f A, the extent of the atoms plus %g A on each side%s; "
                       "positions unchanged" % (a, b, c, padding, "" if origin else ", starting at 0"))
        return
    if not s.cell.is_standard():
        new, rot = s.cell.standard()
        rotate(s, rot)
        s.cell = new
        changes.append("atoms rotated with the cell into the standard orientation (a along x, b in the xy plane)")


def charge_text(q):
    """A partial charge as text: 6 decimals when they give the charge exactly, else the shortest
    exact form."""
    t = "%.6f" % q
    return t if float(t) == q else repr(q)


# ---------------- check ----------------

def bond_key(bonds):
    return {(min(i, j), max(i, j)): o for i, j, o in bonds}


def compare(want, got, carries, tol, limit=5):
    """Differences between the structure meant to be written (want) and the one read back
    (got), over elements, positions and every field in `carries`; charges must be equal.
    Empty when they agree."""
    bad = []
    if len(want.atoms) != len(got.atoms):
        return ["atom count %d written, %d read back" % (len(want.atoms), len(got.atoms))]
    checks = [("el", None)]
    for field, attrs in (("ids", ("id",)), ("names", ("name",)), ("residues", ("resid", "resname")),
                         ("chains", ("chain",)), ("mols", ("mol",)), ("types", ("type",)),
                         ("formal", ("formal",)), ("images", ("img",)), ("het", ("het",)), ("flags", ("flags",))):
        if field in carries:
            checks += [(k, None) for k in attrs]
    for k, (a, b) in enumerate(zip(want.atoms, got.atoms)):
        for attr, _ in checks:
            va, vb = getattr(a, attr), getattr(b, attr)
            if va != vb and not (attr == "formal" and not va and not vb):
                bad.append("atom %d: %s %r written, %r read back" % (k + 1, attr, va, vb))
                break
        d = max(abs(a.x - b.x), abs(a.y - b.y), abs(a.z - b.z))
        if d > tol:
            bad.append("atom %d: moved %.2g A" % (k + 1, d))
        if "charges" in carries and (a.q or 0.0) != (b.q or 0.0):
            bad.append("atom %d: charge %r written, %r read back" % (k + 1, a.q, b.q))
        for attr in ("occ", "bfac"):
            if (attr == "occ" and "occupancy" in carries) or (attr == "bfac" and "bfactor" in carries):
                if abs((getattr(a, attr) or 0.0) - (getattr(b, attr) or 0.0)) > 0.006:
                    bad.append("atom %d: %s differs" % (k + 1, attr))
        if len(bad) >= limit:
            return bad
    if "bonds" in carries:
        kw, kg = bond_key(want.bonds), bond_key(got.bonds)
        if set(kw) != set(kg):
            bad.append("bonds: %d written, %d read back, %d differ" % (len(kw), len(kg), len(set(kw) ^ set(kg))))
        elif "orders" in carries:
            diff = [p for p in kw if kw[p] != kg[p]]
            if diff:
                i, j = diff[0]
                bad.append("bond orders: %d differ (atoms %d-%d: %s written, %s read back)"
                           % (len(diff), i + 1, j + 1, kw[diff[0]], kg[diff[0]]))
    if "cell" in carries:
        if (want.cell is None) != (got.cell is None):
            bad.append("cell written %s, read back %s" % (want.cell is not None, got.cell is not None))
        elif want.cell is not None and not want.cell.same(got.cell, tol=max(tol, 1e-5)):
            bad.append("cell differs")
    return bad[:limit]


def zero_origin(s, changes, label):
    """Formats whose cells start at 0: keep the positions, drop the cell origin."""
    if s.cell is not None and any(abs(v) > 1e-9 for v in s.cell.origin):
        changes.append("%s cells start at 0: the cell origin (%.4g %.4g %.4g) is dropped, positions unchanged"
                       % ((label,) + tuple(s.cell.origin)))
        s.cell.origin = [0.0, 0.0, 0.0]


def renumber(s, changes):
    """Atom ids for formats that store them: the input ids when they are unique positive
    numbers, else 1..N."""
    ids = [a.id for a in s.atoms]
    ok = "ids" in s.carries and None not in ids and len(set(ids)) == len(ids) and min(ids) >= 1
    if not ok:
        if "ids" in s.carries:
            changes.append("atom ids renumbered 1..N: the input ids are not unique positive numbers")
        for k, a in enumerate(s.atoms, 1):
            a.id = k
    s.carries.add("ids")


def mols_as_residues(s, changes):
    """Formats with residues but no molecule ids: molecule ids become residue numbers."""
    if "residues" in s.carries:
        return
    if "mols" in s.carries:
        for a in s.atoms:
            a.resid, a.resname = a.mol if a.mol is not None else 1, "MOL"
        changes.append("molecule ids written as residue numbers (residue name MOL)")
    else:
        for a in s.atoms:
            a.resid, a.resname = 1, "MOL"
    s.carries.add("residues")


def residues_as_mols(s, changes):
    """Formats with molecule ids but no residues: residue numbers become molecule ids."""
    if "mols" in s.carries:
        return
    if "residues" in s.carries:
        for a in s.atoms:
            a.mol = a.resid if isinstance(a.resid, int) else 1
        changes.append("residue numbers written as molecule ids")
    else:
        for a in s.atoms:
            a.mol = 1
    s.carries.add("mols")
