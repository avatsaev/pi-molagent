"""Tripos mol2: atoms with ids, names, SYBYL types, residues and partial charges; bonds with
orders; an optional CRYSIN cell. Several MOLECULE records are several frames."""

import re

from . import elements
from .model import Atom, Structure, Cell, standard_cell, zero_origin, renumber, mols_as_residues, charge_text

NAME, LABEL, EXTS = "mol2", "Tripos mol2", ("mol2", "ml2", "sy2")
CARRIES = {"ids", "names", "types", "charges", "residues", "bonds", "orders", "cell"}
TOL = 1e-4
ORDERS = ("1", "2", "3", "ar", "am", "du", "un", "nc")
_QUERY = {"LP", "DU", "ANY", "HAL", "HET", "HEV"}


def element_of(atype, name):
    """Element of a SYBYL type ('C.ar', 'Cl', 'Du'); a type that is no element in exact case
    (GAFF 'ca', 'c3') gives way to the atom name. Returns (element, how)."""
    base = (atype or "").split(".")[0]
    if base in elements.Z and base not in ("D", "T"):
        return base, "type"
    if base.upper() in _QUERY:
        return elements.DUMMY, "type"
    el, _ = elements.from_label(name)
    if el:
        return el, "name"
    el = elements.symbol(base)
    return (el, "type") if el else (None, "none")


def _is_int(t):
    try:
        int(t)
        return True
    except ValueError:
        return False


def _records(text):
    out, cur = [], None
    for raw in text.split("\n"):
        line = raw.rstrip("\r")
        if line.startswith("@<TRIPOS>MOLECULE"):
            cur = []
            out.append(cur)
        if cur is not None:
            cur.append(line)
    return out


def _sections(lines):
    """Lines of each section without comments; the MOLECULE record keeps its empty lines, as
    its fields are read by line position."""
    sec, name = {}, None
    for line in lines:
        if line.startswith("@<TRIPOS>"):
            name = line[9:].strip().upper()
            sec.setdefault(name, [])
            continue
        if name and (line.strip() or name == "MOLECULE") and not line.lstrip().startswith("#"):
            sec[name].append(line)
    return sec


def molecule_record(text, frame=-1):
    """The lines of a MOLECULE record's header as written, from the line after @<TRIPOS>MOLECULE to
    the next section, for `write(..., molecule=...)`."""
    recs = _records(text)
    k = len(recs) - 1 if frame == -1 else frame - 1
    out = []
    for line in recs[k][1:] if 0 <= k < len(recs) else []:
        if line.startswith("@<TRIPOS>"):
            break
        out.append(line)
    return out


def read(text, frame=-1, path=None, dangling="error"):
    """dangling: "error" refuses a bond that names an atom the file lacks; "drop" leaves it out
    with a note."""
    recs = _records(text)
    if not recs:
        raise ValueError("no @<TRIPOS>MOLECULE record")
    k = len(recs) - 1 if frame == -1 else frame - 1
    if not 0 <= k < len(recs):
        raise ValueError("frame %d asked, the file has %d" % (frame, len(recs)))
    sec = _sections(recs[k])
    head = sec.get("MOLECULE", [])
    s = Structure()
    s.frame = (k + 1, len(recs))
    s.title = head[0].strip() if head else ""
    charge_type = head[3].strip().upper() if len(head) > 3 else ""
    rows = [ln.split() for ln in sec.get("ATOM", [])]
    if not rows:
        raise ValueError("no atoms in the @<TRIPOS>ATOM section")
    by_name = no_subst = 0
    for r in rows:
        if len(r) < 6:
            raise ValueError("atom line with fewer than 6 fields: %s" % " ".join(r))
        el, how = element_of(r[5], r[1])
        if el is None:
            raise ValueError("no element for atom %s (type %s, name %s)" % (r[0], r[5], r[1]))
        by_name += how == "name"
        a = Atom(el, r[2], r[3], r[4])
        a.id, a.name, a.type = int(r[0]), r[1], r[5]
        if len(r) > 6 and not _is_int(r[6]):
            no_subst += 1
        else:
            if len(r) > 7:
                a.resid, a.resname = int(r[6]), r[7]
            elif len(r) > 6:
                a.resid = int(r[6])
            if len(r) > 8:
                a.q = float(r[8])
        s.atoms.append(a)
    s.carries |= {"ids", "names", "types"}
    placeholder = lambda r: r is None or r in ("****", "<0>", "<1>", "UNK0")
    if not all(placeholder(a.resname) and (a.resid or 0) <= 1 for a in s.atoms):
        s.carries.add("residues")
        for a in s.atoms:
            a.resname = "MOL" if placeholder(a.resname) else a.resname
            a.resid = a.resid if a.resid is not None else 1
    if charge_type != "NO_CHARGES" and all(a.q is not None for a in s.atoms):
        s.carries.add("charges")
    if by_name:
        s.notes.append("elements of %d atoms read from their names: their types are not SYBYL types" % by_name)
    if no_subst:
        s.notes.append("%d atom lines have a substructure id that is not a number (column 7); their substructure "
                       "and charge columns are not read" % no_subst)
    index = {}
    for i, a in enumerate(s.atoms):
        if a.id in index:
            raise ValueError("atom id %d appears twice" % a.id)
        index[a.id] = i
    dropped = 0
    for ln in sec.get("BOND", []):
        p = ln.split()
        if len(p) < 4:
            continue
        i, j = int(p[1]), int(p[2])
        if i not in index or j not in index:
            if dangling != "drop":
                raise ValueError("bond %s names an atom that is not in the file" % p[0])
            dropped += 1
            continue
        order = p[3].lower()
        s.bonds.append((index[i], index[j], order if order in ORDERS else "un"))
    s.carries |= {"bonds", "orders"}
    if dropped:
        s.notes.append("%d bonds name atoms that are not in the file; they are left out" % dropped)
    crys = sec.get("CRYSIN", [])
    if crys:
        p = crys[0].split()
        s.cell = Cell.from_params(*[float(x) for x in p[:6]])
        s.carries.add("cell")
        if len(p) > 6 and p[6] not in ("0", "1"):
            s.notes.append("the CRYSIN record names space group %s; only the listed atoms are kept" % p[6])
    return s


def write(s, padding=20.0, decimals=4, molecule=None):
    """Atom positions with `decimals` decimals (4, or more for a file that keeps finer ones).
    molecule: the MOLECULE header lines to write as read (molecule_record); its atom and bond
    counts are set to the ones written."""
    w = s.copy()
    changes = []
    if w.cell is not None:
        standard_cell(w, changes, padding, need=False)
        zero_origin(w, changes, "mol2")
    renumber(w, changes)
    mols_as_residues(w, changes)
    iso = 0
    for k, a in enumerate(w.atoms, 1):
        if a.el in ("D", "T"):
            a.el, iso = "H", iso + 1
        if not a.name or any(c.isspace() for c in a.name):
            a.name = "%s%d" % (a.el, k)
        if "types" not in w.carries or not a.type or element_of(a.type, a.name)[0] != a.el:
            a.type = "Du" if a.el == elements.DUMMY else a.el
        a.resid = a.resid if a.resid is not None else 1
        a.resname = (a.resname or "MOL").replace(" ", "_")
        if "charges" not in w.carries:
            a.q = None
    if iso:
        changes.append("%d deuterium/tritium atoms written as H: mol2 has no isotopes" % iso)
    if "orders" not in w.carries:
        w.bonds = [(i, j, "un") for i, j, _ in w.bonds]
    w.carries |= {"ids", "names", "types", "residues"}
    w.carries &= CARRIES
    if molecule is not None:
        head = list(molecule)
        if len(head) > 1 and head[1].split()[:2] != [str(len(w.atoms)), str(len(w.bonds))]:
            head[1] = " ".join([str(len(w.atoms)), str(len(w.bonds))] + head[1].split()[2:])
        lines = ["@<TRIPOS>MOLECULE"] + head + ["@<TRIPOS>ATOM"]
    else:
        lines = ["@<TRIPOS>MOLECULE", (w.title or "molecule").split("\n")[0] or "molecule",
                 " %d %d 0 0 0" % (len(w.atoms), len(w.bonds)), "SMALL",
                 "USER_CHARGES" if "charges" in w.carries else "NO_CHARGES", "", "@<TRIPOS>ATOM"]
    charges = "charges" in w.carries
    for a in w.atoms:
        xyz = " ".join("%*.*f" % (6 + decimals, decimals, v) for v in (a.x, a.y, a.z))
        line = "%7d %-8s %s %-6s %5d %-8s" % (a.id, a.name, xyz, a.type, a.resid, a.resname)
        lines.append(line + (" %10s" % charge_text(a.q) if charges else ""))
    lines.append("@<TRIPOS>BOND")
    for k, (i, j, o) in enumerate(w.bonds, 1):
        lines.append("%6d %6d %6d %s" % (k, w.atoms[i].id, w.atoms[j].id, o))
    if w.cell is not None:
        p = [round(v, 4) for v in w.cell.params()]
        lines += ["@<TRIPOS>CRYSIN", "%10.4f %10.4f %10.4f %8.4f %8.4f %8.4f 1 1" % tuple(p)]
        w.cell = Cell.from_params(*p)
    return "\n".join(lines) + "\n", w, changes


def replace_coords(text, coords):
    """The same mol2 text with new atom positions; every other field stays as it is."""
    out, inside, k = [], False, 0
    for raw in text.split("\n"):
        line = raw.rstrip("\r")
        if line.startswith("@<TRIPOS>"):
            inside = line.startswith("@<TRIPOS>ATOM")
            out.append(line)
            continue
        p = line.split()
        if inside and len(p) >= 6 and not line.lstrip().startswith("#"):
            x, y, z = coords[k]
            k += 1
            out.append("%7s %-8s %10.4f %10.4f %10.4f %s" % (p[0], p[1], x, y, z, " ".join(p[5:])))
        else:
            out.append(line)
    if k != len(coords):
        raise ValueError("the template has %d atoms, the coordinates %d" % (k, len(coords)))
    return "\n".join(out)


def replace_charges(text, charges):
    """The same mol2 text with new partial charges, each written exactly (charge_text): the charge field of an
    atom line is replaced in place; a line without one gets it, with subst_id 1 and subst_name MOL where those
    are missing too; a NO_CHARGES record becomes USER_CHARGES. Every other character stays as it is."""
    out, inside, k, head = [], False, 0, -1
    for raw in text.split("\n"):
        line = raw.rstrip("\r")
        if line.startswith("@<TRIPOS>"):
            inside = line.startswith("@<TRIPOS>ATOM")
            head = 0 if line.startswith("@<TRIPOS>MOLECULE") else -1
            out.append(line)
            continue
        if head >= 0:
            head += 1
            if head == 4 and line.strip().upper() == "NO_CHARGES":
                line = line.replace(line.strip(), "USER_CHARGES")
        p = line.split()
        if inside and len(p) >= 6 and not line.lstrip().startswith("#"):
            q = charge_text(charges[k])
            k += 1
            if len(p) >= 9:
                m = list(re.finditer(r"\S+", line))[8]
                line = line[:m.start()] + q.rjust(m.end() - m.start()) + line[m.end():] if len(q) < m.end() - m.start() \
                    else line[:m.start()] + q + line[m.end():]
            else:
                line = line.rstrip() + " " + " ".join((["1"] if len(p) < 7 else []) + (["MOL"] if len(p) < 8 else []) + [q])
        out.append(line)
    if k != len(charges):
        raise ValueError("the template has %d atoms, the charges %d" % (k, len(charges)))
    return "\n".join(out)

