"""Quantum-chemistry files, read only: Gaussian input (.com, .gjf, .gau), Gaussian output
(.log, .out), Gaussian formatted checkpoint (.fchk, .fch), ORCA input (.inp) and ORCA
output (.out). Outputs give one frame per printed geometry."""

import os
import re

from . import elements
from .model import Atom, Structure, Cell

BOHR = 0.529177210903
_FLOAT = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eEdD][+-]?\d+)?$")


def _isfloat(t):
    return bool(_FLOAT.match(t))


def _f(t):
    return float(t.replace("D", "E").replace("d", "e"))


def _pick(frames, frame, what):
    if not frames:
        raise ValueError("no %s in the file" % what)
    k = len(frames) - 1 if frame == -1 else frame - 1
    if not 0 <= k < len(frames):
        raise ValueError("frame %d asked, the file has %d %s" % (frame, len(frames), what))
    return k


# ---------------- Gaussian input ----------------

def _gauss_element(spec):
    base = re.split(r"[(\-]", spec, 1)[0]
    iso = re.search(r"iso\s*=\s*(\d+)", spec, re.I)
    el, _ = elements.from_label(base)
    if el == "H" and iso and iso.group(1) in ("2", "3"):
        el = "D" if iso.group(1) == "2" else "T"
    return el


def read_gaussian_input(text, frame=-1, path=None):
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    job = []
    for ln in lines:
        if ln.strip().lower() == "--link1--":
            break
        if ln.lstrip().startswith("!"):
            continue
        job.append(ln.split("!")[0].rstrip() if "!" in ln and not ln.lstrip().startswith("%") else ln)
    i = 0
    while i < len(job) and (job[i].strip().startswith("%") or not job[i].strip()):
        i += 1
    route = []
    while i < len(job) and job[i].strip():
        route.append(job[i].strip())
        i += 1
    route_text = " ".join(route).lower()
    if not route_text.startswith("#"):
        raise ValueError("no route line starting with #")
    i += 1
    title = [job[i].strip()] if i < len(job) else []
    i += 1
    while i < len(job) and job[i].strip():
        title.append(job[i].strip())
        i += 1
    i += 1
    if "allcheck" in route_text or re.search(r"geom\s*=\s*\(?\s*(check|allcheck)", route_text):
        raise ValueError("the geometry is read from a checkpoint (geom=check); convert the .fchk or .log instead")
    s = Structure()
    s.title = " ".join(title)
    cm = job[i].replace(",", " ").split() if i < len(job) else []
    if len(cm) >= 2 and all(t.lstrip("+-").isdigit() for t in cm[:2]):
        s.charge, s.mult = int(cm[0]), int(cm[1])
        i += 1  # no charge line: the first atom is on this line, the charge stays unknown
    cell = []
    mm_charges = []
    while i < len(job) and job[i].strip():
        p = re.sub(r",(?![^()]*\))", " ", job[i]).split()  # a comma between atom options, H(Iso=2,Fragment=1), stays
        i += 1
        while len(p) > 1 and p[1].startswith("(") and ")" not in p[0]:
            p[0:2] = [p[0] + p[1]]
        rest = p[1:]
        # an integer after the label followed by three numbers: a freeze code (0 optimized, -1 frozen, another
        # negative number a rigid fragment) before x y z; a positive one starts a Z-matrix line (atom, distance, atom..)
        code = rest[0] if len(rest) >= 4 and re.fullmatch(r"[+-]?\d+", rest[0]) and all(_isfloat(t) for t in rest[1:4]) else None
        if code is not None and int(code) <= 0:
            xyz = rest[1:4]
        elif code is None and len(rest) >= 3 and all(_isfloat(t) for t in rest[:3]):
            xyz = rest[:3]
        else:
            raise ValueError("a Z-matrix or a line that is no Cartesian atom: %s" % " ".join(p)
                             + "; convert it with Gaussian or OpenBabel first")
        if p[0].lower() == "tv":
            cell.append([_f(t) for t in xyz])
            continue
        el = _gauss_element(p[0])
        if el is None:
            raise ValueError("no element in atom spec %s" % p[0])
        a = Atom(el, *[_f(t) for t in xyz])
        a.name = p[0] if p[0] != el else None
        parts = p[0].split("-")
        if len(parts) >= 3:
            try:
                mm_charges.append(float("-".join(parts[2:])))
                a.q = mm_charges[-1]
            except ValueError:
                pass
        s.atoms.append(a)
    if not s.atoms:
        raise ValueError("no atoms after the charge and multiplicity line")
    if mm_charges and len(mm_charges) == len(s.atoms):
        s.carries.add("charges")
    if cell:
        vec = cell + [[0.0, 0.0, 0.0]] * (3 - len(cell))
        pbc = [True] * len(cell) + [False] * (3 - len(cell))
        if len(cell) == 3:
            s.cell = Cell(vec, pbc=pbc)
            s.carries.add("cell")
        else:
            s.notes.append("the %d translation vectors (%dD periodic) are not kept" % (len(cell), len(cell)))
    if re.search(r"geom\s*=\s*\(?[^ ]*connect", route_text):
        i += 1
        seen = set()
        while i < len(job) and job[i].strip():
            p = job[i].split()
            i += 1
            if not p[0].isdigit():
                break
            a = int(p[0]) - 1
            for m in range(1, len(p) - 1, 2):
                b, o = int(p[m]) - 1, _f(p[m + 1])  # an order may carry a D exponent (1.0D0)
                key = (min(a, b), max(a, b))
                if key in seen:
                    continue
                seen.add(key)
                order = {1.0: "1", 1.5: "ar", 2.0: "2", 3.0: "3"}.get(o, "un")
                s.bonds.append((key[0], key[1], order))
        s.carries |= {"bonds", "orders"}
    else:
        table = connectivity_table(job[i + 1:], len(s.atoms))
        if table:
            s.bonds = table
            s.carries |= {"bonds", "orders"}
            s.notes.append("a connectivity table after the coordinates was read; the route has no geom=connectivity")
    return s


def connectivity_table(lines, n):
    """Bonds of a block that is a connectivity table without doubt: n lines numbered 1..n in order, each the atom
    then (neighbour, order) pairs of atoms 1..n. None for anything else."""
    rows = []
    for ln in lines:
        if not ln.strip():
            break
        rows.append(ln.split())
    if len(rows) != n or n == 0:
        return None
    bonds, seen = [], set()
    for k, p in enumerate(rows, 1):
        if p[0] != str(k) or len(p) % 2 == 0:
            return None
        for m in range(1, len(p), 2):
            if not p[m].isdigit() or not 1 <= int(p[m]) <= n or not _isfloat(p[m + 1]):
                return None
            key = (min(k, int(p[m])) - 1, max(k, int(p[m])) - 1)
            if key[0] != key[1] and key not in seen:
                seen.add(key)
                bonds.append((key[0], key[1], {1.0: "1", 1.5: "ar", 2.0: "2", 3.0: "3"}.get(_f(p[m + 1]), "un")))
    return bonds


# ---------------- Gaussian output ----------------

def is_gaussian_output(text):
    head = text[:20000]
    return "Entering Gaussian System" in head or "Gaussian, Inc." in head


JOB_STARTS = (" Initial command:", " Link1:  Proceeding to internal job step number")
ORIENTATIONS = {"as given": ("Input orientation:", "Z-Matrix orientation:", "Standard orientation:"),
                "standard": ("Standard orientation:", "Input orientation:", "Z-Matrix orientation:")}


def last_job_start(lines):
    """The index of the line where the last job of a Gaussian log starts: its last ' Initial command:' line (a job of
    the input) or ' Link1:  Proceeding to internal job step number' line (a step Gaussian adds: the Freq of Opt
    Freq); 0 for a log without them."""
    return max((i for i, ln in enumerate(lines) if ln.startswith(JOB_STARTS)), default=0)


def _orientation_blocks(lines):
    blocks = {k: [] for k in ORIENTATIONS["as given"]}
    for i, ln in enumerate(lines):
        t = ln.strip()
        if t in blocks:
            blocks[t].append(i)
    return blocks


def _last_kind(blocks, start, orientation):
    if orientation not in ORIENTATIONS:
        raise ValueError("orientation is 'as given' or 'standard', not %r" % (orientation,))
    order = ORIENTATIONS[orientation]
    return (next((k for k in order if blocks[k] and blocks[k][-1] >= start), None)
            or next((k for k in order if blocks[k]), None))


def last_geometry_kind(lines, orientation="as given"):
    """The kind of block ('Input orientation:', ...) the last geometry of a log is read from: the first kind of the
    orientation's order (as given: Input, Z-Matrix, Standard; standard: Standard, Input, Z-Matrix) that the last job
    prints, else the first the whole log prints; None without any."""
    return _last_kind(_orientation_blocks(lines), last_job_start(lines), orientation)


def read_gaussian_output(text, frame=-1, path=None, orientation="as given"):
    """The geometry of a Gaussian log: as given (Input, else Z-Matrix, else Standard orientation), or with
    orientation="standard" Standard first (then Input, then Z-Matrix) -- the frame of the normal modes. The last
    geometry (frame -1) is the last job's (last_geometry_kind); frame n counts the blocks of the kind the whole log
    prints first. Rows of atomic number -2 are translation vectors, no atoms: three are the cell."""
    lines = text.split("\n")
    blocks = _orientation_blocks(lines)
    charge = mult = None
    for ln in lines:
        t = ln.strip()
        if t.startswith("Charge =") and "Multiplicity" in t:
            m = re.search(r"Charge\s*=\s*(-?\d+)\s+Multiplicity\s*=\s*(\d+)", t)
            if m:
                charge, mult = int(m.group(1)), int(m.group(2))
                break
    kind = _last_kind(blocks, last_job_start(lines) if frame == -1 else len(lines), orientation)
    if kind is None:
        raise ValueError("no orientation block: the job printed no geometry")
    starts = blocks[kind]
    k = _pick(starts, frame, "geometries")
    s = Structure()
    s.frame, s.charge, s.mult = (k + 1, len(starts)), charge, mult
    s.title = os.path.splitext(os.path.basename(path))[0] if path else "gaussian"
    j = starts[k] + 5
    cell = []
    while j < len(lines) and not lines[j].strip().startswith("---"):
        p = lines[j].split()
        z = int(p[1])
        if z == -2:
            cell.append([float(x) for x in p[-3:]])
        else:
            s.atoms.append(Atom(elements.SYMBOLS[z] if 0 < z < len(elements.SYMBOLS) else elements.DUMMY,
                                *[float(x) for x in p[-3:]]))
        j += 1
    if len(cell) == 3:
        s.cell = Cell(cell)
        s.carries.add("cell")
    elif cell:
        s.notes.append("the %d translation vectors (%dD periodic) are not kept" % (len(cell), len(cell)))
    if kind != "Input orientation:":
        s.notes.append("positions from the %s blocks" % kind[:-1].lower())
    if "Normal termination" not in text[-3000:]:
        s.notes.append("the log does not end with Normal termination")
    return s


# ---------------- Gaussian formatted checkpoint ----------------

def read_fchk(text, frame=-1, path=None):
    lines = text.split("\n")
    arrays = {}
    i = 0
    while i < len(lines):
        m = re.match(r"^(\S.{0,40}?)\s+([IRC])\s+N=\s*(\d+)", lines[i])
        if m:
            name, n = m.group(1).strip(), int(m.group(3))
            vals, i = [], i + 1
            while len(vals) < n and i < len(lines):
                vals += lines[i].split()
                i += 1
            arrays[name] = vals[:n]
            continue
        m = re.match(r"^(Charge|Multiplicity)\s+I\s+(-?\d+)", lines[i])
        if m:
            arrays[m.group(1)] = int(m.group(2))
        i += 1
    if "Atomic numbers" not in arrays or "Current cartesian coordinates" not in arrays:
        raise ValueError("no Atomic numbers or Current cartesian coordinates")
    z = [int(v) for v in arrays["Atomic numbers"]]
    r = [_f(v) * BOHR for v in arrays["Current cartesian coordinates"]]
    s = Structure()
    s.title = lines[0].strip()
    s.charge, s.mult = arrays.get("Charge"), arrays.get("Multiplicity")
    for k, zz in enumerate(z):
        s.atoms.append(Atom(elements.SYMBOLS[zz] if 0 < zz < len(elements.SYMBOLS) else elements.DUMMY,
                            r[3 * k], r[3 * k + 1], r[3 * k + 2]))
    return s


# ---------------- ORCA ----------------

def is_orca_input(text):
    return bool(re.search(r"^\s*\*\s*xyz(file)?\b|^\s*%coords\b", text, re.I | re.M))


def is_orca_output(text):
    head = text[:20000]
    return "O   R   C   A" in head or "* O   R   C   A *" in head


def _orca_atom(p):
    sym = re.split(r"[(:]", p[0], 1)[0]
    el, _ = elements.from_label(sym)
    if el is None:
        raise ValueError("no element in %s" % p[0])
    return Atom(el, _f(p[1]), _f(p[2]), _f(p[3]))


def read_orca_input(text, frame=-1, path=None):
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    s = Structure()
    s.title = os.path.splitext(os.path.basename(path))[0] if path else "orca"
    for i, ln in enumerate(lines):
        m = re.match(r"^\s*\*\s*(xyzfile|xyz|int|internal|gzmt|pdbfile)\s+(-?\d+)\s+(\d+)\s*(\S*)", ln, re.I)
        if not m:
            continue
        kind = m.group(1).lower()
        s.charge, s.mult = int(m.group(2)), int(m.group(3))
        if kind == "xyzfile":
            from .fmt_xyz import read as read_xyz
            ref = os.path.join(os.path.dirname(path or "."), m.group(4))
            t = read_xyz(open(ref, encoding="utf-8", errors="replace").read(), -1, ref)
            t.charge, t.mult, t.title = s.charge, s.mult, s.title
            return t
        if kind != "xyz":
            raise ValueError("ORCA %s coordinates are not read; give Cartesian (* xyz) coordinates" % kind)
        for ln2 in lines[i + 1:]:
            t = ln2.split("#")[0].strip()
            if t.startswith("*"):
                break
            if not t:
                continue
            p = t.split()
            if p[0].upper() == "Q":
                s.notes.append("point charges (Q lines) are left out")
                continue
            s.atoms.append(_orca_atom(p))
        break
    if not s.atoms:
        raise ValueError("no '* xyz charge multiplicity' block")
    return s


def read_orca_output(text, frame=-1, path=None):
    lines = text.split("\n")
    starts = [i for i, ln in enumerate(lines) if ln.strip() == "CARTESIAN COORDINATES (ANGSTROEM)"]
    k = _pick(starts, frame, "geometries")
    s = Structure()
    s.frame = (k + 1, len(starts))
    s.title = os.path.splitext(os.path.basename(path))[0] if path else "orca"
    j = starts[k] + 2
    while j < len(lines) and lines[j].strip():
        s.atoms.append(_orca_atom(lines[j].split()))
        j += 1
    m = re.search(r"Total Charge\s+Charge\s+\.+\s+(-?\d+)", text)
    s.charge = int(m.group(1)) if m else None
    if "ORCA TERMINATED NORMALLY" not in text[-5000:]:
        s.notes.append("the output does not end with ORCA TERMINATED NORMALLY")
    return s


def _fmt(name, label, exts, reader, sniff=None):
    return type(name, (object,), {"NAME": name, "LABEL": label, "EXTS": exts, "CARRIES": set(), "TOL": 1e-6,
                                  "read": staticmethod(reader), "write": None,
                                  "sniff": staticmethod(sniff) if sniff else None})


GaussianInput = _fmt("gaussian-input", "Gaussian input", ("com", "gjf", "gau"), read_gaussian_input)
GaussianInput.CARRIES = {"bonds", "orders", "charges", "cell"}
GaussianOutput = _fmt("gaussian-output", "Gaussian output", ("log", "out"), read_gaussian_output, is_gaussian_output)
GaussianOutput.CARRIES = {"cell"}
GaussianFchk = _fmt("gaussian-fchk", "Gaussian formatted checkpoint", ("fchk", "fch"), read_fchk)
OrcaInput = _fmt("orca-input", "ORCA input", ("inp",), read_orca_input, is_orca_input)
OrcaOutput = _fmt("orca-output", "ORCA output", ("out",), read_orca_output, is_orca_output)
