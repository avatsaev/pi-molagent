"""CIF (.cif): crystal structures (cell, fractional positions, symmetry) and PDBx/mmCIF
(.cif with _atom_site. tags, .mmcif): macromolecular atom sites. One CIF 1.1 tokenizer."""

import math
import re

from . import elements
from .model import Atom, Structure, Cell, standard_cell, zero_origin, renumber, mols_as_residues

_NUM = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")


def tokens(text):
    """(kind, value): kind is data, loop, tag, value or ctrl; quotes, ;-text fields and
    comments are handled as CIF 1.1 defines them."""
    lines = text.split("\n")
    i, n_lines = 0, len(lines)
    while i < n_lines:
        line = lines[i].rstrip("\r")
        if line.startswith(";"):
            buf = [line[1:]]
            i += 1
            while i < n_lines and not lines[i].startswith(";"):
                buf.append(lines[i].rstrip("\r"))
                i += 1
            yield "value", "\n".join(buf).strip()
            i += 1
            continue
        pos, n = 0, len(line)
        while pos < n:
            c = line[pos]
            if c.isspace():
                pos += 1
                continue
            if c == "#":
                break
            if c in "'\"":
                end = pos + 1
                while True:
                    end = line.find(c, end)
                    if end == -1:
                        end = n
                        break
                    if end + 1 >= n or line[end + 1].isspace():
                        break
                    end += 1
                yield "value", line[pos + 1:end]
                pos = end + 1
                continue
            end = pos
            while end < n and not line[end].isspace():
                end += 1
            word, pos = line[pos:end], end
            low = word.lower()
            if low.startswith("data_"):
                yield "data", word[5:]
            elif low == "loop_":
                yield "loop", None
            elif word.startswith("_"):
                yield "tag", word
            elif low in ("global_", "stop_") or low.startswith("save_"):
                yield "ctrl", word
            else:
                yield "value", word
        i += 1


def blocks(text):
    """Data blocks: (name, items {tag: value}, loops [(tags, rows)]); tags in lower case."""
    out, cur = [], None
    toks = list(tokens(text))
    k, n = 0, len(toks)
    while k < n:
        kind, val = toks[k]
        if kind == "data":
            cur = (val, {}, [])
            out.append(cur)
            k += 1
            continue
        if cur is None:
            cur = ("", {}, [])
            out.append(cur)
        if kind == "loop":
            k += 1
            tags, vals = [], []
            while k < n and toks[k][0] == "tag":
                tags.append(toks[k][1].lower())
                k += 1
            while k < n and toks[k][0] == "value":
                vals.append(toks[k][1])
                k += 1
            if tags:
                w = len(tags)
                cur[2].append((tags, [vals[m:m + w] for m in range(0, len(vals) - w + 1, w)]))
            continue
        if kind == "tag":
            if k + 1 < n and toks[k + 1][0] == "value":
                cur[1][val.lower()] = toks[k + 1][1]
                k += 2
            else:
                cur[1][val.lower()] = None
                k += 1
            continue
        k += 1
    return out


def num(v):
    """A CIF number without its uncertainty: '1.234(5)' -> 1.234; '?' and '.' -> None."""
    if v is None:
        return None
    m = _NUM.match(v.strip())
    return float(m.group(0)) if m else None


def quote(v):
    v = "" if v is None else str(v)
    if v == "":
        return "."
    if any(c.isspace() for c in v) or v[0] in "_#$'\"[];" or v.lower() in ("loop_", "stop_", "global_") \
            or v.lower().startswith(("data_", "save_")):
        return '"%s"' % v if "'" in v else "'%s'" % v
    return v


def _table(block, key):
    for tags, rows in block[2]:
        if key in tags:
            return tags, rows
    return None, None


def _symbol(v):
    m = re.match(r"[A-Za-z]+", v or "")
    return elements.symbol(m.group(0)) if m else None


# ---------------- symmetry ----------------

def parse_op(op):
    """'-x+1/2, y, z' -> (3x3 rotation, translation) acting on fractional coordinates."""
    rows = []
    for part in op.replace(" ", "").lower().split(","):
        coef, shift = [0.0, 0.0, 0.0], 0.0
        for sign, term in re.findall(r"([+-]?)([^+-]+)", part):
            s = -1.0 if sign == "-" else 1.0
            if term in "xyz":
                coef["xyz".index(term)] += s
            elif term[-1] in "xyz" and term[:-1].replace(".", "").replace("/", "").isdigit():
                coef["xyz".index(term[-1])] += s * _frac(term[:-1])
            else:
                shift += s * _frac(term)
        rows.append((coef, shift))
    if len(rows) != 3:
        raise ValueError("not a symmetry operation: %s" % op)
    return [r[0] for r in rows], [r[1] for r in rows]


def _frac(t):
    if "/" in t:
        a, b = t.split("/")
        return float(a) / float(b)
    return float(t)


def fill_cell(s, ops, tol=0.01):
    """Every symmetry copy of the listed atoms without duplicates (closer than `tol` A).
    The listed atoms come first, unchanged and in their order; copies are put in the cell."""
    eye = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    is_eye = lambda op: op[0] == eye and not any(op[1])
    lengths = s.cell.params()[:3]
    res = [tol / L for L in lengths]
    nb = [int(math.ceil(1.0 / r)) for r in res]
    bins = {}
    base = [(a, s.cell.to_frac(a.xyz)) for a in s.atoms]
    out = []
    for n, (rot, tr) in enumerate([(eye, [0.0, 0.0, 0.0])] + [op for op in ops if not is_eye(op)]):
        for a, f in base:
            g = [sum(rot[i][j] * f[j] for j in range(3)) + tr[i] for i in range(3)]
            if n:
                g = [x - math.floor(x) for x in g]
            w = [x - math.floor(x) for x in g]
            key = tuple(min(int(w[i] / res[i]), nb[i] - 1) for i in range(3))
            dup = False
            for dk in ((i, j, k) for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1)):
                for h in bins.get(tuple((key[m] + dk[m]) % nb[m] for m in range(3)), ()):
                    d = [((w[m] - h[m]) + 0.5) % 1.0 - 0.5 for m in range(3)]
                    c = [sum(s.cell.vectors[q][m] * d[q] for q in range(3)) for m in range(3)]
                    if math.sqrt(sum(x * x for x in c)) < tol:
                        dup = True
                        break
                if dup:
                    break
            if dup:
                continue
            bins.setdefault(key, []).append(w)
            b = a.copy()
            b.x, b.y, b.z = s.cell.to_cart(g)
            out.append(b)
    s.atoms = out


# ---------------- crystal CIF ----------------

class Crystal(object):
    NAME, LABEL, EXTS = "cif", "Crystallographic Information File", ("cif",)
    CARRIES = {"names", "occupancy", "cell"}
    TOL = 1e-5

    @staticmethod
    def sniff(text):
        return "_atom_site_fract_" in text.lower() or "_atom_site_cartn_" in text.lower().replace(".", "")

    @staticmethod
    def read(text, frame=-1, path=None, fill=False):
        bl = [b for b in blocks(text) if _table(b, "_atom_site_label")[0] or _table(b, "_atom_site_fract_x")[0]]
        if not bl:
            raise ValueError("no _atom_site loop")
        k = len(bl) - 1 if frame == -1 else frame - 1
        if not 0 <= k < len(bl):
            raise ValueError("frame %d asked, the file has %d data blocks" % (frame, len(bl)))
        name, items, _ = bl[k]
        s = Structure()
        s.frame, s.title = (k + 1, len(bl)), name
        par = [num(items.get("_cell_length_" + x)) for x in "abc"] + \
              [num(items.get("_cell_angle_" + x)) for x in ("alpha", "beta", "gamma")]
        if None in par:
            raise ValueError("the cell lengths or angles are missing")
        s.cell = Cell.from_params(*par)
        tags, rows = _table(bl[k], "_atom_site_fract_x")
        frac = tags is not None
        if not frac:
            tags, rows = _table(bl[k], "_atom_site_cartn_x")
        if tags is None:
            raise ValueError("the _atom_site loop has no positions")
        col = {t: i for i, t in enumerate(tags)}
        guessed = 0
        for r in rows:
            label = r[col["_atom_site_label"]] if "_atom_site_label" in col else ""
            el = _symbol(r[col["_atom_site_type_symbol"]]) if "_atom_site_type_symbol" in col else None
            if el is None:
                el, _ = elements.from_label(label)
                guessed += 1
            if el is None:
                raise ValueError("no element for atom site %s" % label)
            if frac:
                f = [num(r[col["_atom_site_fract_" + x]]) for x in "xyz"]
                if None in f:
                    raise ValueError("atom site %s has no position" % label)
                xyz = s.cell.to_cart(f)
            else:
                xyz = [num(r[col["_atom_site_cartn_" + x]]) for x in "xyz"]
            a = Atom(el, *xyz)
            a.name = label or None
            occ = num(r[col["_atom_site_occupancy"]]) if "_atom_site_occupancy" in col else None
            a.occ = 1.0 if occ is None else occ
            s.atoms.append(a)
        s.carries |= {"cell", "occupancy"} | ({"names"} if "_atom_site_label" in col else set())
        if guessed:
            s.notes.append("elements of %d atoms read from their labels: the file has no type symbols" % guessed)
        if any(a.occ < 0.999 for a in s.atoms):
            s.notes.append("%d atom sites are partly occupied (disorder); all are kept"
                           % sum(a.occ < 0.999 for a in s.atoms))
        ops = []
        for key in ("_symmetry_equiv_pos_as_xyz", "_space_group_symop_operation_xyz"):
            t, rw = _table(bl[k], key)
            if t:
                ops = [rr[t.index(key)] for rr in rw]
                break
            if items.get(key):
                ops = [items[key]]
                break
        parsed = [parse_op(o) for o in ops] or [parse_op("x,y,z")]
        ident = len(parsed) == 1 and parsed[0][0] == [[1, 0, 0], [0, 1, 0], [0, 0, 1]] and not any(parsed[0][1])
        if not ident:
            if fill:
                n0 = len(s.atoms)
                fill_cell(s, parsed)
                s.notes.append("the cell is filled with %d symmetry operations: %d listed atoms give %d"
                               % (len(parsed), n0, len(s.atoms)))
            else:
                s.notes.append("NEED_SYMMETRY: the file lists %d symmetry operations; only its %d listed atoms "
                               "are written, not the full cell" % (len(parsed), len(s.atoms)))
        return s

    @staticmethod
    def write(s, padding=20.0):
        w = s.copy()
        changes = []
        standard_cell(w, changes, padding, need=True, origin=False)
        zero_origin(w, changes, "CIF")
        names = [a.name for a in w.atoms]
        if "names" not in w.carries or None in names or len(set(names)) != len(names) \
                or any(not n or any(c.isspace() for c in n) for n in names):
            counters = {}
            for a in w.atoms:
                counters[a.el] = counters.get(a.el, 0) + 1
                a.name = "%s%d" % (a.el, counters[a.el])
            if "names" in w.carries:
                changes.append("atom labels replaced by element + number: CIF labels must be unique")
        iso = 0
        for a in w.atoms:
            a.occ = 1.0 if a.occ is None else a.occ
            if a.el in ("D", "T"):
                iso += 1
        par = w.cell.params()
        out = ["data_%s" % re.sub(r"\s+", "_", (w.title or "structure").split("\n")[0]) or "structure",
               "_symmetry_space_group_name_H-M 'P 1'", "_symmetry_Int_Tables_number 1",
               "loop_", "_symmetry_equiv_pos_as_xyz", "'x, y, z'"]
        out += ["_cell_length_%s %.8f" % (x, v) for x, v in zip("abc", par[:3])]
        out += ["_cell_angle_%s %.8f" % (x, v) for x, v in zip(("alpha", "beta", "gamma"), par[3:])]
        out += ["loop_", "_atom_site_label", "_atom_site_type_symbol", "_atom_site_fract_x",
                "_atom_site_fract_y", "_atom_site_fract_z", "_atom_site_occupancy"]
        for a in w.atoms:
            f = w.cell.to_frac(a.xyz)
            el = "X" if a.el == elements.DUMMY else a.el
            out.append("%s %s %.10f %.10f %.10f %.4f" % (quote(a.name), el, f[0], f[1], f[2], a.occ))
        w.carries = {"names", "occupancy", "cell"}
        w.bonds = []
        return "\n".join(out) + "\n", w, changes


# ---------------- PDBx / mmCIF ----------------

class MMCIF(object):
    NAME, LABEL, EXTS = "mmcif", "PDBx/mmCIF", ("mmcif", "mcif", "pdbx")
    CARRIES = {"ids", "names", "residues", "chains", "formal", "occupancy", "bfactor", "het", "cell"}
    TOL = 6e-5

    @staticmethod
    def sniff(text):
        return "_atom_site.cartn_x" in text.lower()

    @staticmethod
    def read(text, frame=-1, path=None):
        bl = [b for b in blocks(text) if _table(b, "_atom_site.cartn_x")[0]]
        if not bl:
            raise ValueError("no _atom_site. loop")
        b = bl[0]
        tags, rows = _table(b, "_atom_site.cartn_x")
        col = {t[len("_atom_site."):]: i for i, t in enumerate(tags)}
        get = lambda r, *keys: next((r[col[k]] for k in keys if k in col and r[col[k]] not in ("?", ".")), None)
        models = []
        for r in rows:
            m = get(r, "pdbx_pdb_model_num") or "1"
            if not models or models[-1][0] != m:
                models.append((m, []))
            models[-1][1].append(r)
        k = len(models) - 1 if frame == -1 else frame - 1
        if not 0 <= k < len(models):
            raise ValueError("frame %d asked, the file has %d models" % (frame, len(models)))
        s = Structure()
        s.frame, s.title = (k + 1, len(models)), b[0]
        guessed = 0
        for n, r in enumerate(models[k][1], 1):
            el = _symbol(get(r, "type_symbol"))
            name = get(r, "label_atom_id", "auth_atom_id") or ""
            resname = get(r, "label_comp_id", "auth_comp_id") or ""
            if el is None:
                el, _ = elements.from_atom_name(name, resname)
                guessed += 1
            if el is None:
                raise ValueError("no element for atom %s" % name)
            a = Atom(el, num(get(r, "cartn_x")), num(get(r, "cartn_y")), num(get(r, "cartn_z")))
            ident = get(r, "id")
            a.id = int(ident) if ident and ident.lstrip("-").isdigit() else n
            a.name, a.resname = name, resname
            seq = get(r, "auth_seq_id", "label_seq_id")
            a.resid = int(seq) if seq and seq.lstrip("-").isdigit() else 0
            a.chain = get(r, "auth_asym_id", "label_asym_id") or ""
            occ, bf = num(get(r, "occupancy")), num(get(r, "b_iso_or_equiv"))
            a.occ, a.bfac = (1.0 if occ is None else occ), (0.0 if bf is None else bf)
            fc = get(r, "pdbx_formal_charge")
            a.formal = int(fc) if fc and fc.lstrip("+-").isdigit() else 0
            a.het = (get(r, "group_pdb") or "ATOM").upper() == "HETATM"
            s.atoms.append(a)
        s.carries |= {"ids", "names", "residues", "chains", "formal", "occupancy", "bfactor", "het"}
        if guessed:
            s.notes.append("elements of %d atoms guessed from their names: the file has no type symbols" % guessed)
        items = b[1]
        par = [num(items.get("_cell.length_" + x)) for x in "abc"] + \
              [num(items.get("_cell.angle_" + x)) for x in ("alpha", "beta", "gamma")]
        if None not in par and par[:3] != [1.0, 1.0, 1.0]:
            s.cell = Cell.from_params(*par)
            s.carries.add("cell")
        return s

    @staticmethod
    def write(s, padding=20.0):
        w = s.copy()
        changes = []
        if w.cell is not None:
            standard_cell(w, changes, padding, need=False)
            zero_origin(w, changes, "mmCIF")
        renumber(w, changes)
        mols_as_residues(w, changes)
        out = ["data_%s" % (re.sub(r"\s+", "_", (w.title or "structure").split("\n")[0]) or "structure")]
        if w.cell is not None:
            par = w.cell.params()
            out += ["_cell.length_%s %.6f" % (x, v) for x, v in zip("abc", par[:3])]
            out += ["_cell.angle_%s %.6f" % (x, v) for x, v in zip(("alpha", "beta", "gamma"), par[3:])]
            out.append("_symmetry.space_group_name_H-M 'P 1'")
        cols = ["group_PDB", "id", "type_symbol", "label_atom_id", "label_comp_id", "label_asym_id",
                "label_seq_id", "Cartn_x", "Cartn_y", "Cartn_z", "occupancy", "B_iso_or_equiv",
                "pdbx_formal_charge", "auth_seq_id", "auth_asym_id", "pdbx_PDB_model_num"]
        out += ["loop_"] + ["_atom_site.%s" % c for c in cols]
        for k, a in enumerate(w.atoms, 1):
            a.name = a.name or "%s%d" % (a.el, k)
            a.resname = a.resname or "MOL"
            a.chain = a.chain if a.chain else "A"
            a.resid = a.resid if isinstance(a.resid, int) else 1
            a.occ = 1.0 if a.occ is None else a.occ
            a.bfac = 0.0 if a.bfac is None else a.bfac
            a.formal = a.formal or 0
            a.het = bool(a.het) if "het" in w.carries else not (a.resname.upper() in elements.AMINO
                                                                or a.resname.upper() in elements.NUCLEIC)
            el = "X" if a.el == elements.DUMMY else a.el
            out.append(" ".join(quote(v) for v in (
                "HETATM" if a.het else "ATOM", a.id, el, a.name, a.resname, a.chain, a.resid,
                "%.5f" % a.x, "%.5f" % a.y, "%.5f" % a.z, "%.4f" % a.occ, "%.4f" % a.bfac,
                a.formal, a.resid, a.chain, 1)))
        w.carries = (w.carries & MMCIF.CARRIES) | {"ids", "names", "residues", "chains", "formal",
                                                   "occupancy", "bfactor", "het"}
        w.bonds = []
        return "\n".join(out) + "\n", w, changes
