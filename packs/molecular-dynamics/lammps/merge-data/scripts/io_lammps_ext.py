"""LAMMPS data I/O for merge: a data file as the dict merge_core works on, read and written through
structure-convert's molio.lammps_full. atom_style full, orthorhombic box."""
from __future__ import annotations
import re
import sys
from pathlib import Path
import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
sys.path.insert(0, str(skill_dir("structure-convert") / "scripts"))
from molio import lammps_full  # noqa: E402

COEFFS = ("Pair Coeffs", "Bond Coeffs", "Angle Coeffs", "Dihedral Coeffs", "Improper Coeffs")
# Sections the merged file cannot carry: PairIJ needs the A-B cross terms, class2 is not joined
UNJOINED = ("PairIJ Coeffs", "BondBond Coeffs", "BondAngle Coeffs", "MiddleBondTorsion Coeffs",
            "EndBondTorsion Coeffs", "AngleTorsion Coeffs", "AngleAngleTorsion Coeffs",
            "BondBond13 Coeffs", "AngleAngle Coeffs")
COUNTS = ("atoms", "bonds", "angles", "dihedrals", "impropers")
TYPES = ("atom", "bond", "angle", "dihedral", "improper")


def _style_check(text):
    """The Atoms lines must have 7 or 10 columns (id mol type q x y z [ix iy iz])."""
    on = False
    for ln in text.split("\n"):
        s = ln.split("#", 1)[0].strip()
        if not s:
            continue
        if " ".join(s.split()) in lammps_full.SECTIONS:
            on = " ".join(s.split()) == "Atoms"
            continue
        if on:
            p = s.split()
            try:
                float(p[3]); int(p[1]); int(p[2])
                style = "full" if len(p) in (7, 10) else "molecular" if len(p) in (6, 9) else "unknown"
            except (ValueError, IndexError):
                style = "atomic_or_unknown"
            if style != "full":
                raise NotImplementedError(
                    f"Only atom_style full is supported (id mol type q x y z [ix iy iz]). "
                    f"Detected style '{style}' (column count {len(p)} in Atoms line: {p}). "
                    "If this is intentional, convert the data file to atom_style full first.")
            return


def read(path):
    """The data file as a dict: title, n_* counts, box_lo/box_hi, atoms [{id, mol, type, q, x, y, z, ix, iy, iz,
    comment}], bonds [{id, type, i, j}], angles/dihedrals/impropers [{id, type, atoms}], masses {type: mass},
    <section>_coeffs [(type, rest of line)] for the five joined Coeffs sections."""
    text = Path(path).read_text()
    if not text.strip():
        raise ValueError(f"empty file: {path}")
    _style_check(text)
    try:
        d = lammps_full.parse(text)
    except lammps_full.DataError as e:
        m = re.match(r"(\w+) line (\d+) names atom (\d+), which is not in Atoms", str(e))
        if m:
            rows = lammps_full.fmt_lammps.parse(text)[3][m.group(1)][1]
            p = next(data.split() for data, _ in rows if data.split()[0] == m.group(2))
            if m.group(1) == "Bonds":
                raise ValueError(
                    f"Bond references atom ID not in Atoms section: bond id={p[0]} type={p[1]} i={p[2]} j={p[3]}. "
                    "Likely consequence of `reset_atoms id` mismatch between data and bonds. Re-merge without reset_atoms id.")
            raise ValueError(f"{m.group(1)} entry id={p[0]} type={p[1]} references atom {m.group(3)} "
                             f"not in Atoms section")
        bad = re.search(r"'(.*)'$", str(e))
        raise ValueError(f"failed to parse Atoms line: {bad.group(1)!r}" if bad else f"failed to parse Atoms line: {e}")
    if d.is_triclinic():
        raise NotImplementedError("triclinic box not supported")
    for sec in UNJOINED:
        if d.lines(sec):
            raise NotImplementedError(
                f"{sec} section in {path}: the merged file would lack it. Only Masses, Pair, Bond, Angle, "
                f"Dihedral and Improper Coeffs are joined"
                + ("; write the input with Pair Coeffs (one line per atom type)" if sec == "PairIJ Coeffs" else ""))
    out = {"title": d.title}
    for k in COUNTS:
        out[f"n_{k}"] = d.header.get(k, 0)
    for k in TYPES:
        out[f"n_{k}_types"] = d.header.get(f"{k} types", 0)
    box = [d.box.get(k, [0.0, 0.0]) for k in ("xlo xhi", "ylo yhi", "zlo zhi")]
    out["box_lo"], out["box_hi"] = [b[0] for b in box], [b[1] for b in box]
    out["atoms"] = [{"id": a.id, "mol": a.mol, "type": int(a.type), "q": a.q, "x": a.x, "y": a.y, "z": a.z,
                     "ix": a.img[0] if a.img else 0, "iy": a.img[1] if a.img else 0, "iz": a.img[2] if a.img else 0,
                     "comment": ("#" + a.comment) if a.comment else ""} for a in d.atoms]
    out["bonds"] = [{"id": r, "type": int(t), "i": ids[0], "j": ids[1]} for r, t, ids, _ in d.rows("Bonds")]
    for sec, key in (("Angles", "angles"), ("Dihedrals", "dihedrals"), ("Impropers", "impropers")):
        out[key] = [{"id": r, "type": int(t), "atoms": tuple(ids)} for r, t, ids, _ in d.rows(sec)]
    out["masses"] = {}
    for tid, rest in d.coeffs("Masses"):
        try:
            out["masses"][int(tid)] = float(rest.split("#")[0].split()[0])
        except (ValueError, IndexError):
            pass
    for sec in COEFFS:
        out[sec.lower().replace(" ", "_")] = [(int(t), rest.rstrip()) for t, rest in d.coeffs(sec) if t.lstrip("-").isdigit()]
    out["velocities_raw"] = d.lines("Velocities")
    out["improper_style"] = improper_style(d)
    return out


def improper_style(d):
    """(style, how it is known) of a data file's impropers: the style written after "Improper Coeffs" (as
    forcefield-opls and LAMMPS's write_data write it), else the number of values of its coefficient lines
    ("3 values", "2 values"); None without impropers."""
    if not d.rows("Impropers"):
        return None
    named = d.sections.get("Improper Coeffs", ("", []))[0].split()
    if named:
        return named[0], "named"
    counts = sorted({len(rest.partition("#")[0].split()) for _, rest in d.coeffs("Improper Coeffs")})
    return " or ".join(f"{n} values" for n in counts) or "no coefficients", "counted"


def fixed10(v):
    """v as "%.10f" writes it: positions and box are written with 10 decimals."""
    return float("%.10f" % v)


def write(d, path, drop_velocities=True):
    """Write the merged dict: header counts, box, Masses, the five Coeffs sections, Atoms with image flags
    and inline comments, Bonds, Angles, Dihedrals, Impropers; charges as read, positions with 10 decimals."""
    f = lammps_full.DataFile()
    f.title = (d.get("title") or "merged structure").rstrip()
    f.header = {f"{k} types": d[f"n_{k}_types"] for k in TYPES if d[f"n_{k}_types"] or k == "atom"}
    for k in COUNTS[1:]:
        if d[f"n_{k}"]:
            f.header[k] = d[f"n_{k}"]
    f.box = {k: [fixed10(d["box_lo"][i]), fixed10(d["box_hi"][i])] for i, k in enumerate(("xlo xhi", "ylo yhi", "zlo zhi"))}
    if d.get("masses"):
        f.set_lines("Masses", [f"{t} {d['masses'][t]}" for t in sorted(d["masses"])])
    for sec in COEFFS:
        entries = d.get(sec.lower().replace(" ", "_"), [])
        if entries:
            f.set_lines(sec, [f"{t}{rest}" for t, rest in entries])
    style = d.get("improper_style")
    if style and style[1] == "named" and "Improper Coeffs" in f.sections:
        f.sections["Improper Coeffs"] = (style[0], f.lines("Improper Coeffs"))
    f.atoms = [lammps_full.Atom(a["id"], a["mol"], a["type"], a["q"], fixed10(a["x"]), fixed10(a["y"]), fixed10(a["z"]),
                                (a["ix"], a["iy"], a["iz"]), a.get("comment", "").lstrip("#").strip())
               for a in d["atoms"]]
    if not drop_velocities and d.get("velocities_raw"):
        f.set_lines("Velocities", d["velocities_raw"])
    f.set_rows("Bonds", [(b["id"], b["type"], [b["i"], b["j"]], "") for b in d.get("bonds", [])])
    for sec, key in (("Angles", "angles"), ("Dihedrals", "dihedrals"), ("Impropers", "impropers")):
        f.set_rows(sec, [(e["id"], e["type"], list(e["atoms"]), "") for e in d.get(key, [])])
    lammps_full.write(f, path)
