"""The atoms and bonds of a mol2 file as rows, for scripts of other skills that work on the
records themselves.

`rows(path)` gives (atoms, bonds): atoms in file order as dicts with id, name, x, y, z, type
(the SYBYL type as written), resid, resname, charge (None when the line has no charge column),
comment (the text after '#' on the line, '' when none) and line (its index in `lines(path)`);
bonds as dicts with id, a, b (atom ids), order (as written) and line. Every atom and bond line of
the first MOLECULE record is read; a line that is not one is skipped, as by the scripts these
rows replaced. `rows(path, min_fields=5)` also reads atom lines of 5 fields (no type), with type
None. `lines(path)` is the file as lines, line ends normalised to LF, for editing in place.

Stdlib only."""

from . import read_text


def lines(path):
    return read_text(path).replace("\r\n", "\n").replace("\r", "\n").split("\n")


def rows(path, min_fields=6):
    atoms, bonds, sec = [], [], None
    for k, raw in enumerate(lines(path)):
        s = raw.strip()
        if s.startswith("@<TRIPOS>"):
            if s.startswith("@<TRIPOS>MOLECULE") and (atoms or bonds):
                break
            sec = s[9:].strip()
            continue
        if not s:
            continue
        data, _, comment = s.partition("#")
        p = data.split()
        if sec == "ATOM":
            if len(p) < min_fields or not p[0].isdigit():
                continue
            try:
                xyz = (float(p[2]), float(p[3]), float(p[4]))
            except ValueError:
                continue
            atoms.append({"id": int(p[0]), "name": p[1], "x": xyz[0], "y": xyz[1], "z": xyz[2],
                          "type": p[5] if len(p) > 5 else None,
                          "resid": int(p[6]) if len(p) > 6 and p[6].lstrip("-").isdigit() else None,
                          "resname": p[7] if len(p) > 7 else None,
                          "charge": float(p[8]) if len(p) > 8 and _isfloat(p[8]) else None,
                          "comment": comment.strip(), "line": k})
        elif sec == "BOND":
            if len(p) < 4 or not (p[0].isdigit() and p[1].isdigit() and p[2].isdigit()):
                continue
            bonds.append({"id": int(p[0]), "a": int(p[1]), "b": int(p[2]), "order": p[3], "line": k})
    return atoms, bonds


def _isfloat(t):
    try:
        float(t)
        return True
    except ValueError:
        return False
