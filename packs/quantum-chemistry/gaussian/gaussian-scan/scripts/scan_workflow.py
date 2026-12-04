#!/usr/bin/env python3
"""scan_workflow.py -- the Gaussian inputs of a potential-energy-surface scan from one geometry (.xyz, Gaussian input
or log), a summary and a manifest; it never runs Gaussian.

Modes: relaxed (a ModRedundant scan in one job), rigid-gaussian (the Scan keyword, Geom=ModRedundant),
external-rigid and external-relaxed (one job per displacement of the moving fragment), gic-relaxed (the user's GIC
lines), auto-gic-relaxed (the centroid or centre-of-mass distance of two fragments as a GIC). Fragments given by the
user are preferred; detected ones are a proposal and need --confirm-fragments; geom=connectivity is kept only with the
connectivity table of the atoms (molio's fmt_qc.connectivity_table).

A .xyz is read by molio; a Gaussian input by gaussian-input-builder's read_gaussian_input (its atoms by molio, each
label as written, the element for masses and radii; the blocks after the coordinates without the text from a
'--Link1--' line on and without a block of ModRedundant lines only, each named in a note); a log by molio (the last
geometry as given, its first charge line) and gaussian-parse-output (the first route card, Link 0). A counterpoise or
Guess=Fragment job keeps the source's whole charge line (the system, then each fragment) and needs atoms that name
their fragment; a periodic input (Tv lines) stops. Every input is written by gaussian_input.com_text. %mem and
%nprocshared: the user's, else the template's, then the source's; none: --write stops."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple


import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
sys.path.insert(0, str(skill_dir("structure-convert") / "scripts"))
sys.path.insert(0, str(skill_dir("gaussian-input-builder") / "scripts"))
sys.path.insert(0, str(skill_dir("gaussian-parse-output") / "scripts"))
import molio  # noqa: E402
from molio import elements, fmt_qc, fmt_xyz  # noqa: E402
from check_contacts import COVALENT  # noqa: E402  (covalent radii, angstrom)
from gaussian_input import (  # noqa: E402  (gaussian-input-builder: the text of a Gaussian input)
    GaussianInput, com_text, contains_basis_block, extract_scrf_read_blocks, input_atoms, link0_lines, normalize_route_prefix,
    read_gaussian_input, remove_job_tokens, resources, split_post_blocks, split_route_tokens, strip_route_hash)
from parse_output import parse_link0, parse_route_cards  # noqa: E402  (gaussian-parse-output: the log)


def atomic_mass(symbol: str) -> Optional[float]:
    """Standard atomic weight of an element (molio); None for a dummy atom."""
    m = elements.MASS.get(symbol)
    return m if m else None


@dataclass
class Atom:
    symbol: str  # the label written in the inputs (a .com: as written)
    x: float
    y: float
    z: float
    index: int = 0
    element: str = ""  # for masses and covalent radii: molio's element, a dummy's label


@dataclass
class MoleculeData:
    name: str
    atoms: List[Atom]
    charge: int = 0
    multiplicity: int = 1
    route: str = ""
    link0: Dict[str, str] = field(default_factory=dict)
    post_text: str = ""
    fragment_pairs: List[Tuple[int, int]] = field(default_factory=list)  # a charge line of several pairs, after its first
    fragment_columns: List[str] = field(default_factory=list)  # atom lines with a number after the coordinates
    notes: List[str] = field(default_factory=list)  # what reading left out
    periodic: bool = False  # a Gaussian input with translation vectors (Tv lines)


@dataclass
class FragmentSpec:
    label: str
    atom_indices: List[int]
    charge: int = 0
    multiplicity: int = 1


@dataclass
class ScanJob:
    scan_index: int
    coordinate_value: Optional[float]
    input_file: str
    expected_output_file: str
    route: str
    notes: List[str] = field(default_factory=list)


@dataclass
class ScanManifest:
    workflow: str
    scan_mode: str
    input_source: str
    route_basis: str
    jobs: List[ScanJob] = field(default_factory=list)
    fragments: List[Dict[str, object]] = field(default_factory=list)
    scan_lines: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    next_steps: List[str] = field(default_factory=list)


def sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name).strip())
    return cleaned.strip("_") or "job"


def add_unique_note(notes: List[str], note: str) -> None:
    if note and note not in notes:
        notes.append(note)


JOB_NAMES = ("sp", "opt", "optfreq", "freq", "scan", "irc")


def _route_keyword_name(token: str) -> str:
    m = re.match(r"^([A-Za-z][A-Za-z0-9_-]*)", token.strip())
    return m.group(1).lower() if m else ""


def remove_route_keywords(route_body: str, names: Sequence[str]) -> str:
    """The route words without those named (a name, name=..., name(...)), by gaussian_input.remove_job_tokens."""
    return " ".join(remove_job_tokens(split_route_tokens(route_body), [rf"{re.escape(n)}(?:[^a-z0-9_\-].*)?" for n in names]))


def append_unique(route_body: str, keyword: str, keyword_name: Optional[str] = None) -> str:
    body = strip_route_hash(route_body)
    name = (keyword_name or _route_keyword_name(keyword) or keyword).lower()
    if any(_route_keyword_name(tok) == name for tok in split_route_tokens(body)):
        return body
    return (body + " " + keyword).strip()


BASIS_ONLY_ROUTE_WORDS = {"gen", "genecp", "chkbas", "chkbasis", "extrabasis", "extradensitybasis"}


def looks_like_method_basis_token(token: str) -> bool:
    """A method/basis route word: method or method(options) before the slash (MP2(Full)/6-31G(d)). Not IOp(...),
    ONIOM(...) (a slash inside its parentheses), Gen/GenECP-type words or a word starting with a digit."""
    tok = token.strip()
    if "/" not in tok or tok.lower().startswith("iop("):
        return False
    left, right = tok.split("/", 1)
    left_clean = left.strip().lower()
    right_clean = right.strip().lower()
    if not left_clean or not right_clean:
        return False
    if left_clean in BASIS_ONLY_ROUTE_WORDS:
        return False
    if left_clean[0].isdigit():
        return False
    return bool(re.match(r"^[A-Za-z][A-Za-z0-9_+\-]*(?:\([^()]*\))?$", left))


def has_method_basis_token(route_body: str) -> bool:
    return any(looks_like_method_basis_token(tok) for tok in split_route_tokens(route_body))


def replace_or_add_method_basis(route_body: str, method: Optional[str], basis: Optional[str]) -> str:
    body = strip_route_hash(route_body)
    if not method and not basis:
        if not body or not has_method_basis_token(body):
            raise ValueError("No method/basis found in source route. Provide --method and --basis.")
        return body
    if not method or not basis:
        raise ValueError("Both --method and --basis are required when overriding method/basis.")
    new_mb = f"{method}/{basis}"
    tokens = split_route_tokens(body)
    out: List[str] = []
    replaced = False
    for tok in tokens:
        if looks_like_method_basis_token(tok) and not replaced:
            out.append(new_mb)
            replaced = True
        else:
            out.append(tok)
    if not replaced:
        out.insert(0, new_mb)
    return " ".join(out)


def is_geom_connectivity(token: str) -> bool:
    """A Geom word with the Connectivity option, also as Gaussian reads it shortened (Geom=Connect, Geom=(Connect,...))."""
    return _route_keyword_name(token) == "geom" and bool(re.search(r"[=(,]\s*connect", token.lower()))


def route_has_geom_connectivity(route_body: str) -> bool:
    return any(is_geom_connectivity(tok) for tok in split_route_tokens(route_body))


def remove_geom_connectivity(route_body: str) -> str:
    return normalize_route_prefix(" ".join(tok for tok in split_route_tokens(route_body) if not is_geom_connectivity(tok)))


def route_has_counterpoise(route: str) -> bool:
    """True when a route word is Counterpoise=N (Gaussian also reads it shortened down to Counter=N)."""
    return any(re.fullmatch(r"counter(?:p(?:o(?:i(?:se?)?)?)?)?", _route_keyword_name(t)) for t in split_route_tokens(route))


def route_has_guess_fragment(route: str) -> bool:
    """True when a route word is Guess=Fragment=N, Guess(Fragment=N) or Guess=(...,Fragment=N,...)."""
    return any(_route_keyword_name(t) == "guess" and re.search(r"[=(,]\s*frag[a-z]*\s*=", t.lower()) for t in split_route_tokens(route))


def fragment_job(route: str) -> Optional[str]:
    """'counterpoise' or 'Guess=Fragment' when the route asks for a job whose charge line holds the system's pair and
    then each fragment's, and whose atoms name their fragment; None for any other route."""
    if route_has_counterpoise(route):
        return "counterpoise"
    return "Guess=Fragment" if route_has_guess_fragment(route) else None


FRAGMENT_LABEL = re.compile(r"[(,]\s*frag[a-z]*\s*=", re.I)  # an atom label naming its fragment, C(Fragment=1)


CHARGE_LINE = re.compile(r"^\s*([-+]?\d+)\s+(\d+)(?:\s+.*)?$")  # also a counterpoise line: the whole system first
PAIRS_LINE = re.compile(r"\s*[-+]?\d+\s+[1-9]\d*(?:\s+[-+]?\d+\s+[1-9]\d*)+\s*")  # the system, then each fragment

# Gaussian's ModRedundant line: [Type] N1 [N2 [N3 [N4]]] [value] [Action [params]] [[min] max]
MODRED_TYPES = {"X": 1, "B": 2, "A": 3, "D": 4, "L": 4}  # L: the 4th atom may be -1
MODRED_ACTIONS = {"A": 0, "F": 0, "B": 0, "K": 0, "R": 0, "D": 0, "H": 1, "S": 2}
_MODRED_ATOM = re.compile(r"[1-9]\d*|\*")
_MODRED_NUM = re.compile(r"(?:\+=|=)?[-+]?(?:\d+\.?\d*|\.\d+)(?:[EeDd][-+]?\d+)?")


def modredundant_line(line: str) -> Optional[bool]:
    """A ModRedundant line of Gaussian's syntax: True when it names a type, an action or a '*' wildcard; False for
    atom numbers and a value only (a connectivity or basis line may look the same); None for any other line."""
    t = line.split()
    typ = t[0].upper() if t and t[0].upper() in MODRED_TYPES else None
    if typ:
        n = MODRED_TYPES[typ]
        atoms = t[1:1 + n]
        if len(atoms) != n or not all(_MODRED_ATOM.fullmatch(a) or (typ == "L" and k == 3 and a == "-1")
                                      for k, a in enumerate(atoms)):
            return None
        i = 1 + n
    else:
        i = 0
        while i < len(t) and i < 4 and _MODRED_ATOM.fullmatch(t[i]):
            i += 1
        if i == 0:
            return None
    explicit = bool(typ) or "*" in t[:i]
    if i < len(t) and _MODRED_NUM.fullmatch(t[i]):
        i += 1
    if i < len(t):
        act = t[i].upper()
        if act not in MODRED_ACTIONS:
            return None
        params, rest = t[i + 1:i + 1 + MODRED_ACTIONS[act]], t[i + 1 + MODRED_ACTIONS[act]:]
        if len(params) != MODRED_ACTIONS[act] or len(rest) > 2 or not all(_MODRED_NUM.fullmatch(p) for p in params + rest):
            return None
        if act == "S" and not params[0].isdigit():
            return None
        explicit = True
    return explicit


def source_blocks(ginp: GaussianInput, path: Path, notes: List[str]) -> List[str]:
    """The blocks after the coordinates of a Gaussian input for this job, as read_gaussian_input gives them (the
    first job's: a second job after a '--Link1--' line is left out, with a note), but every block made only of
    ModRedundant lines (Gaussian would read it instead of the scan lines), left out with a note."""
    blocks = list(ginp.post_blocks)
    if ginp.link1_line is not None:
        notes.append(f"{path}: left out everything from line {ginp.link1_line + 1} ('--Link1--', a second job) on.")
    kept, dropped = [], []
    for block in blocks:
        kinds = [modredundant_line(ln) for ln in block.splitlines() if ln.strip()]
        if kinds and None not in kinds and any(kinds):
            dropped += [ln.strip() for ln in block.splitlines() if ln.strip()]
        else:
            kept.append(block)
    if dropped:
        notes.append(f"{path}: left out its own ModRedundant lines (Gaussian would read them, not the scan lines): "
                     + "; ".join(dropped))
    return kept


def _is_float(text: str) -> bool:
    try:
        float(text)
        return True
    except ValueError:
        return False


def fragment_column_lines(atom_lines: Sequence[str]) -> List[str]:
    """The atom lines with a whole number after their coordinates (a counterpoise input's fragment number), the line
    split as molio splits it: the label, a freeze flag (0, -1, -2, -3) or none, x y z."""
    out = []
    for line in atom_lines:
        p = re.sub(r",(?![^()]*\))", " ", line).split()
        while len(p) > 1 and p[1].startswith("(") and ")" not in p[0]:
            p[0:2] = [p[0] + p[1]]
        rest = p[1:]
        flagged = len(rest) >= 4 and rest[0] in ("0", "-1", "-2", "-3") and all(_is_float(v) for v in rest[1:4])
        tail = rest[4:] if flagged else rest[3:]
        if tail and re.fullmatch(r"[-+]?\d+", tail[0]):
            out.append(line.strip())
    return out


def parse_gaussian_input(path: Path) -> MoleculeData:
    """A Gaussian input (gaussian-input-builder's read_gaussian_input): route, Link 0, charge and multiplicity (a
    counterpoise line: the system's pair, then the fragments'), the atoms (labels as written; molio's elements) and
    the blocks after them that source_blocks keeps, one blank line apart."""
    try:
        ginp = read_gaussian_input(path, fragments=True)
    except ValueError:
        raise ValueError(f"No Gaussian route section found in {path}.")
    cm = ginp.charge_mult
    pairs: List[Tuple[int, int]] = list(ginp.fragment_pairs)
    atom_lines = ginp.coordinates
    if cm is None and ginp.coordinates:
        m = CHARGE_LINE.match(ginp.coordinates[0])
        if m:
            cm = (int(m.group(1)), int(m.group(2)))
            atom_lines = ginp.coordinates[1:]
        if PAIRS_LINE.fullmatch(ginp.coordinates[0]):
            v = [int(x) for x in ginp.coordinates[0].split()]
            pairs = [(v[i], v[i + 1]) for i in range(2, len(v), 2)]
    if cm is None:
        raise ValueError(f"Could not find charge/multiplicity line in {path}.")
    labelled = input_atoms(ginp)
    els = [a.el for a in fmt_qc.read_gaussian_input("\n".join(ginp.raw_lines), 1, str(path)).atoms]
    atoms = [Atom(lab, x, y, z, k, el if el != elements.DUMMY else lab)
             for k, ((lab, x, y, z), el) in enumerate(zip(labelled, els), 1)]
    notes: List[str] = []
    post = "\n\n".join(source_blocks(ginp, path, notes))
    periodic = any(ln.split() and ln.split()[0].lower() == "tv" for ln in atom_lines)
    return MoleculeData(sanitize_name(path.stem), atoms, cm[0], cm[1], ginp.route, dict(ginp.link0), post, pairs,
                        fragment_column_lines(atom_lines[:len(atoms)]), notes, periodic)


def parse_xyz(path: Path) -> MoleculeData:
    """The first frame of an xyz file (molio)."""
    m = fmt_xyz.read(molio.read_text(str(path)), 1, str(path))
    atoms = [Atom(a.el, a.x, a.y, a.z, k, a.el) for k, a in enumerate(m.atoms, 1)]
    return MoleculeData(sanitize_name(path.stem), atoms, 0, 1, "", {}, "")


def parse_gaussian_output(path: Path) -> MoleculeData:
    """A log: the last geometry as given and the first charge line (molio; a counterpoise log: the whole system),
    the first route card and Link 0 (gaussian-parse-output)."""
    text = molio.read_text(str(path))
    try:
        m = fmt_qc.read_gaussian_output(text, -1, str(path))
    except ValueError:
        raise ValueError(f"No usable geometry found in Gaussian output {path}.")
    atoms = [Atom(a.el, a.x, a.y, a.z, k, a.el) for k, a in enumerate(m.atoms, 1)]
    charge = m.charge if m.charge is not None else 0
    mult = m.mult if m.mult is not None else 1
    cards = parse_route_cards(text.splitlines())
    link0 = {k: v for k, v in parse_link0(text).items() if v}
    return MoleculeData(sanitize_name(path.stem), atoms, charge, mult, normalize_route_prefix(cards[0]) if cards else "", link0, "")


def read_molecule(path_text: str) -> MoleculeData:
    path = Path(path_text)
    if not path.exists():
        raise FileNotFoundError(f"input file not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".xyz":
        return parse_xyz(path)
    if suffix in {".com", ".gjf", ".gau", ".inp"}:
        return parse_gaussian_input(path)
    if suffix in {".log", ".out"}:
        return parse_gaussian_output(path)
    raise ValueError(f"Unsupported input file type: {path}")


def parse_range_list(text: str) -> List[int]:
    indices: List[int] = []
    for part in str(text).split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            start, end = int(a), int(b)
            if end < start:
                start, end = end, start
            indices.extend(range(start, end + 1))
        else:
            indices.append(int(part))
    seen = set()
    out: List[int] = []
    for i in indices:
        if i < 1:
            raise ValueError("Atom indices are 1-based and must be positive.")
        if i not in seen:
            out.append(i); seen.add(i)
    return out


def parse_fragment_arg(item: str) -> FragmentSpec:
    if ":" in item:
        label, rng = item.split(":", 1)
    elif "=" in item:
        label, rng = item.split("=", 1)
    else:
        raise ValueError(f"Fragment must look like A:1-10,15. Got: {item}")
    return FragmentSpec(sanitize_name(label.strip()), parse_range_list(rng))


def format_ranges(indices: Sequence[int]) -> str:
    if not indices:
        return ""
    vals = sorted(set(indices))
    ranges = []
    start = prev = vals[0]
    for v in vals[1:]:
        if v == prev + 1:
            prev = v
        else:
            ranges.append(f"{start}-{prev}" if start != prev else str(start))
            start = prev = v
    ranges.append(f"{start}-{prev}" if start != prev else str(start))
    return ",".join(ranges)


def infer_fragments_by_distance(mol: MoleculeData, scale: float = 1.25) -> List[List[int]]:
    n = len(mol.atoms)
    parent = list(range(n))
    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra
    for i, ai in enumerate(mol.atoms):
        ri = COVALENT.get(ai.element.upper(), 0.85)
        for j in range(i + 1, n):
            aj = mol.atoms[j]
            rj = COVALENT.get(aj.element.upper(), 0.85)
            d = math.sqrt((ai.x - aj.x)**2 + (ai.y - aj.y)**2 + (ai.z - aj.z)**2)
            if d <= scale * (ri + rj):
                union(i, j)
    groups: Dict[int, List[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i + 1)
    return sorted(groups.values(), key=lambda g: min(g))


def atoms_from_indices(mol: MoleculeData, indices: Sequence[int]) -> List[Atom]:
    atoms: List[Atom] = []
    for old_idx in indices:
        if old_idx < 1 or old_idx > len(mol.atoms):
            raise ValueError(f"Atom index {old_idx} outside 1..{len(mol.atoms)}")
        a = mol.atoms[old_idx - 1]
        atoms.append(a)
    return atoms


def missing_masses(atoms: Sequence[Atom]) -> List[str]:
    return sorted({a.element for a in atoms if atomic_mass(a.element) is None})


def center_of_atoms(atoms: Sequence[Atom], mode: str = "centroid") -> Tuple[float, float, float]:
    if not atoms:
        raise ValueError("Cannot compute center of empty atom list.")
    if mode == "mass":
        missing = missing_masses(atoms)
        if missing:
            raise ValueError("Missing atomic masses for: " + ", ".join(missing))
        total = 0.0
        sx = sy = sz = 0.0
        for a in atoms:
            m = atomic_mass(a.element)
            total += m
            sx += m * a.x; sy += m * a.y; sz += m * a.z
        return sx / total, sy / total, sz / total
    sx = sum(a.x for a in atoms); sy = sum(a.y for a in atoms); sz = sum(a.z for a in atoms)
    n = float(len(atoms))
    return sx / n, sy / n, sz / n


def norm_vec(v: Tuple[float, float, float]) -> Tuple[float, float, float]:
    n = math.sqrt(v[0]*v[0] + v[1]*v[1] + v[2]*v[2])
    if n <= 1e-12:
        raise ValueError("Direction vector has zero length.")
    return v[0]/n, v[1]/n, v[2]/n


def parse_direction_vector(text: str) -> Tuple[float, float, float]:
    parts = [float(x.strip()) for x in text.split(",")]
    if len(parts) != 3:
        raise ValueError("XYZ vector must be like 0,0,1")
    return norm_vec((parts[0], parts[1], parts[2]))


def parse_atom_pair(text: str, mol: MoleculeData) -> Tuple[float, float, float]:
    parts = [int(x.strip()) for x in text.replace(":", ",").split(",") if x.strip()]
    if len(parts) != 2:
        raise ValueError("Atom-pair direction must be i,j")
    if not all(1 <= k <= len(mol.atoms) for k in parts):
        raise ValueError(f"--direction-atoms {text}: both atoms must be within 1..{len(mol.atoms)}")
    a = mol.atoms[parts[0] - 1]
    b = mol.atoms[parts[1] - 1]
    return norm_vec((b.x - a.x, b.y - a.y, b.z - a.z))


def split_connectivity_table(post_text: str, natoms: int) -> Tuple[bool, str]:
    """(table, rest): table is True when the first block of the text after the coordinates is the connectivity table of
    the natoms atoms, by molio's fmt_qc.connectivity_table (one row per atom, numbered 1..n in order, each the atom then
    pairs of a neighbour 1..n and a bond order); rest is the text after that block."""
    lines = post_text.splitlines()
    start = 0
    while start < len(lines) and not lines[start].strip():
        start += 1
    end = start
    while end < len(lines) and lines[end].strip():
        end += 1
    if fmt_qc.connectivity_table(lines[start:end], natoms) is None:
        return False, post_text.strip("\n")
    rest = lines[end:]
    while rest and not rest[0].strip():
        rest.pop(0)
    return True, "\n".join(rest).strip("\n")


def join_post_sections(*sections: str) -> str:
    return "\n\n".join(s.strip("\n") for s in sections if s and s.strip()).strip("\n")


def prepare_post_sections(base_post: str, scan_or_constraint_post: str, scrf_post: str, override_scrf: bool) -> str:
    """The text after the coordinates: the source's and template's blocks in their order, the job's scan, GIC or
    constraint lines before the first basis/ECP block (Gaussian reads them first), the SCRF=Read blocks last, one
    copy (--solvent/--eps replace the source's). Blocks by gaussian-input-builder: a basis/ECP block has '****' or
    an 'El 0' line, an SCRF=Read block an Eps=, EpsInf= or Solvent...= line."""
    blocks = split_post_blocks(base_post or "")
    scrf = extract_scrf_read_blocks(blocks)
    core = [b for b in blocks if b not in scrf]
    k = next((i for i, b in enumerate(core) if contains_basis_block([b])), len(core))
    trailing_scrf = scrf_post.strip("\n") if override_scrf else join_post_sections("\n\n".join(scrf), scrf_post)
    return join_post_sections("\n\n".join(core[:k]), scan_or_constraint_post, "\n\n".join(core[k:]), trailing_scrf)


def is_modredundant_scan_command(line: str) -> bool:
    tokens = line.split()
    if len(tokens) < 4:
        return False
    if tokens[0].upper() not in {"B", "A", "D", "L"}:
        return False
    return "S" in [tok.upper() for tok in tokens]


def validate_fragment_indices(indices: Sequence[int], natoms: int, label: str) -> None:
    seen = set()
    duplicates: List[int] = []
    bad: List[int] = []
    for idx in indices:
        if idx in seen:
            duplicates.append(idx)
        seen.add(idx)
        if idx < 1 or idx > natoms:
            bad.append(idx)
    if duplicates:
        raise ValueError(f"Fragment {label} contains duplicate atom index/indices: {duplicates}")
    if bad:
        raise ValueError(f"Fragment {label} atom index/indices outside 1..{natoms}: {bad}")


def validate_disjoint_fragments(fixed: FragmentSpec, moving: FragmentSpec, natoms: int) -> None:
    validate_fragment_indices(fixed.atom_indices, natoms, fixed.label)
    validate_fragment_indices(moving.atom_indices, natoms, moving.label)
    overlap = sorted(set(fixed.atom_indices) & set(moving.atom_indices))
    if overlap:
        raise ValueError("Fixed and moving fragments overlap at atom index/indices: " + format_ranges(overlap))


def finalize_route_and_post(route: str, mol: MoleculeData, extra_post: str, notes: List[str], context: str) -> Tuple[str, str]:
    route_clean = normalize_route_prefix(route)
    # extra_post already holds the source's and template's text, the scan lines before any SCRF=Read data
    combined_post = (extra_post or "").strip("\n")
    has_geom_conn = route_has_geom_connectivity(route_clean)
    valid_conn, rest = split_connectivity_table(combined_post, len(mol.atoms))
    if has_geom_conn and valid_conn:
        add_unique_note(notes, f"{context}: kept geom=connectivity because a valid connectivity block is present.")
        return route_clean, combined_post
    if has_geom_conn and not valid_conn:
        route_clean = remove_geom_connectivity(route_clean)
        add_unique_note(notes, f"{context}: removed geom=connectivity because no valid compatible connectivity block is present.")
        return route_clean, combined_post
    if (not has_geom_conn) and valid_conn:
        add_unique_note(notes, f"{context}: removed dangling connectivity block because route does not use geom=connectivity.")
        return route_clean, rest
    return route_clean, combined_post


def build_scrf(solvent: Optional[str], model: str, eps: Optional[float]) -> Tuple[str, str]:
    if eps is not None:
        return f"SCRF=({model},Read)", f"Eps={eps:g}"
    if not solvent:
        return "", ""
    sval = solvent.strip()
    if not sval or sval.lower() in {"none", "gas", "gas-phase", "gasphase", "vacuum"}:
        return "", ""
    return f"SCRF=({model},Solvent={sval})", ""


def make_route(base_route: str, method: Optional[str], basis: Optional[str], job_keyword: str,
               solvent: Optional[str], scrf_model: str, eps: Optional[float],
               extra_keywords: Sequence[str], add_nosymm: bool = False,
               notes: Optional[List[str]] = None, context: str = "route") -> Tuple[str, str]:
    original_body = strip_route_hash(base_route or "")
    replaced_job_tokens = [tok for tok in split_route_tokens(original_body)
                           if _route_keyword_name(tok) in JOB_NAMES and ("(" in tok or "=" in tok)]
    if replaced_job_tokens and notes is not None:
        add_unique_note(notes, f"{context}: replaced existing job keyword option(s): " + ", ".join(replaced_job_tokens))
    body = remove_route_keywords(original_body, JOB_NAMES)
    body = replace_or_add_method_basis(body, method, basis)
    body = append_unique(body, job_keyword, _route_keyword_name(job_keyword))
    if add_nosymm:
        body = append_unique(body, "NoSymm", "nosymm")
    scrf, scrf_post = build_scrf(solvent, scrf_model, eps)
    if scrf:
        tokens = [t for t in split_route_tokens(body) if _route_keyword_name(t) != "scrf"]
        body = " ".join(tokens + [scrf])
    for kw in extra_keywords or []:
        kw = kw.strip()
        if kw:
            body = append_unique(body, kw)
    return normalize_route_prefix(body), scrf_post


def ensure_can_write(path: Path, force: bool) -> None:
    if path.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite existing file {path}. Use --force to overwrite.")


def charge_line(mol: MoleculeData, route: str) -> Tuple[object, object]:
    """Charge and multiplicity as com_text writes them ('<charge> <multiplicity>'): a counterpoise or Guess=Fragment
    job (fragment_job) of a source with fragment pairs gets the whole line, the system's pair, then each fragment's."""
    if mol.fragment_pairs and fragment_job(route):
        values = [v for pair in [(mol.charge, mol.multiplicity)] + mol.fragment_pairs for v in pair]
        return " ".join(str(v) for v in values[:-1]), values[-1]
    return mol.charge, mol.multiplicity


def write_gaussian_input(path: Path, mol: MoleculeData, route: str, title: str, chk_name: Optional[str], mem: str,
                         nproc: str, post_text: str = "", force: bool = False) -> None:
    """One input by gaussian_input.com_text: %chk, %mem, %nprocshared, the route, title, charge and multiplicity
    (charge_line), the atoms, the text after them."""
    ensure_can_write(path, force)
    atoms = [(a.symbol, a.x, a.y, a.z) for a in mol.atoms]
    charge, mult = charge_line(mol, route)
    path.write_text(com_text(link0_lines(None, chk_name, mem, nproc), normalize_route_prefix(route), title, charge,
                             mult, atoms, [post_text]), encoding="utf-8")


def parse_coord_spec(item: str) -> str:
    """Parse compact coord spec into a Gaussian ModRedundant scan line.

    Examples:
        B:1,2:10:0.05       -> B 1 2 S 10 0.05
        A:1,2,3:12:2.0      -> A 1 2 3 S 12 2.0
        D:1,2,3,4:36:10.0   -> D 1 2 3 4 S 36 10.0
    """
    parts = item.split(":")
    if len(parts) != 4:
        raise ValueError(f"--coord must be TYPE:atoms:steps:step_size. Got: {item}")
    ctype = parts[0].strip().upper()
    if ctype not in {"B", "A", "D", "L"}:
        raise ValueError(f"Unsupported coordinate type {ctype}. Use B, A, D, or L.")
    atoms = [a.strip() for a in parts[1].split(",") if a.strip()]
    if ctype == "B" and len(atoms) != 2:
        raise ValueError("B scan requires two atoms.")
    if ctype == "A" and len(atoms) != 3:
        raise ValueError("A scan requires three atoms.")
    if ctype == "D" and len(atoms) != 4:
        raise ValueError("D scan requires four atoms.")
    if ctype == "L" and len(atoms) != 4:
        raise ValueError("L linear-bend scan requires exactly four atoms: L:i,j,k,l:steps:step_size.")
    steps = int(parts[2])
    step_size = float(parts[3])
    if steps <= 0:
        raise ValueError("Scan steps must be positive.")
    if abs(step_size) <= 1.0e-14:
        raise ValueError("Scan step_size must be nonzero.")
    return f"{ctype} {' '.join(atoms)} S {steps} {_gaussian_real(step_size)}"


def _gaussian_real(x: float) -> str:
    """A ModRedundant step size Gaussian reads as a real number: 20.0 is written 20.0, not 20 (an integer stops
    Gaussian's ModRedundant reader: 'Wanted a floating point number as input.')."""
    s = f"{x:g}"
    if any(c in s for c in ".eEn"):
        return s
    return s + ".0"


def job_keyword_for_external(job: str, has_constraints: bool = False) -> str:
    j = job.strip().lower().replace("_", "").replace("-", "")
    if j == "sp":
        return "SP"
    if j == "opt":
        return "Opt=ModRedundant" if has_constraints else "Opt"
    if j in {"optfreq", "optf"}:
        return "Opt Freq"
    if j == "freq":
        return "Freq"
    raise ValueError("--job must be sp, opt, optfreq, or freq")


def displaced_molecule(mol: MoleculeData, moving_indices: Sequence[int], direction: Tuple[float, float, float], displacement: float, name: str) -> MoleculeData:
    validate_fragment_indices(moving_indices, len(mol.atoms), "moving")
    moving = set(moving_indices)
    atoms: List[Atom] = []
    for a in mol.atoms:
        if a.index in moving:
            atoms.append(Atom(a.symbol, a.x + direction[0]*displacement, a.y + direction[1]*displacement, a.z + direction[2]*displacement, a.index, a.element))
        else:
            atoms.append(Atom(a.symbol, a.x, a.y, a.z, a.index, a.element))
    return MoleculeData(name, atoms, mol.charge, mol.multiplicity, mol.route, mol.link0, mol.post_text, mol.fragment_pairs)


def build_gic_center_lines(label: str, indices: Sequence[int], mode: str, mol: MoleculeData) -> List[str]:
    if mode == "mass":
        missing = sorted({mol.atoms[i-1].element for i in indices if atomic_mass(mol.atoms[i-1].element) is None})
        if missing:
            raise ValueError("Cannot build mass-center GIC; missing atomic masses for: " + ", ".join(missing))
        weights = [atomic_mass(mol.atoms[i-1].element) for i in indices]
        denom = sum(weights)
        x_terms = [f"X({i})*{w:.8g}" for i, w in zip(indices, weights)]
        y_terms = [f"Y({i})*{w:.8g}" for i, w in zip(indices, weights)]
        z_terms = [f"Z({i})*{w:.8g}" for i, w in zip(indices, weights)]
        return [
            f"{label}X = (" + " + ".join(x_terms) + f")/{denom:.8g}",
            f"{label}Y = (" + " + ".join(y_terms) + f")/{denom:.8g}",
            f"{label}Z = (" + " + ".join(z_terms) + f")/{denom:.8g}",
        ]
    denom = float(len(indices))
    return [
        f"{label}X = (" + " + ".join(f"X({i})" for i in indices) + f")/{denom:g}",
        f"{label}Y = (" + " + ".join(f"Y({i})" for i in indices) + f")/{denom:g}",
        f"{label}Z = (" + " + ".join(f"Z({i})" for i in indices) + f")/{denom:g}",
    ]


def build_auto_gic_distance_lines(name: str, fixed: Sequence[int], moving: Sequence[int], steps: int, step_size: float, center_mode: str, mol: MoleculeData) -> List[str]:
    lines: List[str] = []
    lines.extend(build_gic_center_lines("Acent", fixed, center_mode, mol))
    lines.extend(build_gic_center_lines("Bcent", moving, center_mode, mol))
    lines.append(f"{name}X = BcentX - AcentX")
    lines.append(f"{name}Y = BcentY - AcentY")
    lines.append(f"{name}Z = BcentZ - AcentZ")
    lines.append(f"{name} = SQRT({name}X**2 + {name}Y**2 + {name}Z**2)")
    lines.append(f"{name}(NSteps={steps},StepSize={step_size:g})")
    return lines


def build_summary(path: Path, manifest: ScanManifest, write: bool, force: bool) -> str:
    lines: List[str] = []
    lines.append("=" * 72)
    lines.append("GAUSSIAN SCAN WORKFLOW")
    lines.append("=" * 72)
    lines.append(f"Scan mode : {manifest.scan_mode}")
    lines.append(f"Input     : {manifest.input_source}")
    lines.append(f"Route     : {manifest.route_basis}")
    if manifest.fragments:
        lines.append("")
        lines.append("Fragments")
        lines.append("-" * 72)
        for f in manifest.fragments:
            lines.append(f"- {f['label']}: atoms {f['atoms']}")
    if manifest.scan_lines:
        lines.append("")
        lines.append("Scan/GIC lines")
        lines.append("-" * 72)
        for ln in manifest.scan_lines:
            lines.append(ln)
    lines.append("")
    lines.append("Jobs")
    lines.append("-" * 72)
    for job in manifest.jobs:
        val = "NA" if job.coordinate_value is None else f"{job.coordinate_value:.8f}"
        lines.append(f"- {job.scan_index:04d} value={val} input={job.input_file}")
        lines.append(f"  route: {job.route}")
        for note in job.notes:
            lines.append(f"  note: {note}")
    lines.append("")
    lines.append("Notes")
    lines.append("-" * 72)
    if manifest.notes:
        for n in manifest.notes:
            lines.append(f"- {n}")
    else:
        lines.append("- None")
    lines.append("")
    lines.append("Next steps")
    lines.append("-" * 72)
    for step in manifest.next_steps or ["Run the generated Gaussian input(s). Later parse outputs with the scan-analysis step."]:
        lines.append(f"- {step}")
    if not write:
        lines.append("")
        lines.append("Dry run: no files written because --write was not used.")
    text = "\n".join(lines) + "\n"
    if write:
        ensure_can_write(path, force)
        path.write_text(text, encoding="utf-8")
    return text


def get_fragment_from_args(item: Optional[str]) -> Optional[FragmentSpec]:
    return parse_fragment_arg(item) if item else None


def prepare_fragments(args: argparse.Namespace, mol: MoleculeData, notes: List[str]) -> Tuple[Optional[FragmentSpec], Optional[FragmentSpec], List[FragmentSpec]]:
    fixed = get_fragment_from_args(args.fragment_fixed)
    moving = get_fragment_from_args(args.fragment_moving)
    all_frags: List[FragmentSpec] = []
    for item in args.fragment or []:
        all_frags.append(parse_fragment_arg(item))
    if fixed:
        all_frags.append(fixed)
    if moving:
        all_frags.append(moving)

    if (not fixed or not moving) and args.auto_detect_fragments:
        groups = infer_fragments_by_distance(mol)
        if len(groups) <= 1:
            notes.append("Auto-detection found only one fragment; explicit --fragment-fixed and --fragment-moving are required for fragment scans.")
            if args.write:
                raise ValueError("Auto-detection found only one fragment; refusing to write production scan inputs.")
        elif len(groups) == 2:
            fixed = FragmentSpec("frag1", groups[0])
            moving = FragmentSpec("frag2", groups[1])
            all_frags = [fixed, moving]
            notes.append("Fragments were auto-detected as frag1/fixed and frag2/moving; user confirmation is required.")
        else:
            notes.append(f"Auto-detection found {len(groups)} fragments; choose --fragment-fixed and --fragment-moving explicitly.")
            if args.write:
                raise ValueError("More than two fragments were auto-detected; specify --fragment-fixed and --fragment-moving explicitly.")
    if (fixed or moving or args.auto_detect_fragments) and not args.confirm_fragments and not args.force:
        notes.append("Fragment definitions have not been explicitly confirmed. Use --confirm-fragments after checking atom ranges, or --force.")
        if args.write:
            raise ValueError("Refusing to write fragment-scan inputs until fragments are confirmed. Use --confirm-fragments or --force.")
    return fixed, moving, all_frags


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(allow_abbrev=False, description="Prepare Gaussian scan workflow inputs.", formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--input", required=True, help="Input structure: .com/.gjf/.xyz/.log/.out")
    parser.add_argument("--template-input", help="Optional Gaussian template; route/post blocks can be reused.")
    parser.add_argument("--scan-mode", required=True, choices=["relaxed", "rigid-gaussian", "external-rigid", "external-relaxed", "gic-relaxed", "auto-gic-relaxed"])

    parser.add_argument("--coord", action="append", help="Compact ModRedundant scan spec, e.g. B:1,2:10:0.05 or D:1,2,3,4:36:10.0")
    parser.add_argument("--scan-line", action="append", default=[], help="Raw scan line to place after coordinates. Repeatable.")
    parser.add_argument("--constraint-line", action="append", default=[], help="Raw ModRedundant constraint line for external-relaxed jobs. Repeatable.")

    parser.add_argument("--fragment-fixed", help="Fixed/reference fragment, e.g. A:1-12")
    parser.add_argument("--fragment-moving", help="Moving fragment, e.g. B:13-24")
    parser.add_argument("--fragment", action="append", help="Optional extra fragment labels for manifest only.")
    parser.add_argument("--auto-detect-fragments", action="store_true")
    parser.add_argument("--confirm-fragments", action="store_true")

    parser.add_argument("--direction", choices=["com-vector", "centroid-vector", "xyz", "atom-pair"], default="com-vector")
    parser.add_argument("--direction-vector", default="0,0,1", help="Used for --direction xyz")
    parser.add_argument("--direction-atoms", help="Used for --direction atom-pair, e.g. 1,24")
    parser.add_argument("--steps", type=int, default=10, help="Number of scan points/steps.")
    parser.add_argument("--step-size", type=float, default=0.1, help="Step size in Angstrom for external/GIC distance scan; in coordinate units for ModRedundant.")
    parser.add_argument("--start-offset", type=float, default=0.0, help="External scan displacement at point 0.")

    parser.add_argument("--gic-file", help="File containing GIC definitions/commands to append after coordinates.")
    parser.add_argument("--gic-line", action="append", default=[], help="Raw GIC definition/command line. Repeatable.")
    parser.add_argument("--gic-route-keyword", default="Opt=ReadAllGIC", help="Route keyword for GIC modes.")
    parser.add_argument("--gic-coordinate-name", default="Rfrag", help="Coordinate name for automatic centroid/GIC distance.")
    parser.add_argument("--gic-center", choices=["centroid", "mass"], default="centroid", help="Automatic GIC center type.")

    parser.add_argument("--job", default=None, help="For external modes: sp, opt, optfreq, or freq. Defaults: external-rigid=sp, external-relaxed=opt.")
    parser.add_argument("--method")
    parser.add_argument("--basis")
    parser.add_argument("--solvent")
    parser.add_argument("--scrf-model", default="IEFPCM")
    parser.add_argument("--eps", type=float)
    parser.add_argument("--extra-keyword", action="append", default=[])
    parser.add_argument("--charge", type=int)
    parser.add_argument("--multiplicity", type=int)
    parser.add_argument("--mem", help="%%mem of every input, e.g. 32GB; default: the template's, then the input's (--write stops when none has it)")
    parser.add_argument("--nprocshared", type=int, help="%%nprocshared of every input; default: the template's, then the input's (%%nproc counts)")
    parser.add_argument("--no-nosymm", action="store_true", help="Do not automatically add NoSymm to relaxed/GIC scans.")

    parser.add_argument("--output-prefix")
    parser.add_argument("--summary")
    parser.add_argument("--manifest-json")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--force", action="store_true")

    args = parser.parse_args(argv)
    if args.steps <= 0:
        raise ValueError("--steps must be positive.")
    if args.scan_mode in {"external-rigid", "external-relaxed", "auto-gic-relaxed"} and abs(args.step_size) <= 1.0e-14:
        raise ValueError("--step-size must be nonzero for external/GIC distance scans.")
    if args.scan_mode == "gic-relaxed" and args.coord:
        raise ValueError("--coord uses ModRedundant syntax and is not compatible with gic-relaxed. Use --gic-line, --gic-file, or --scan-line with valid GIC syntax.")
    if args.scan_mode == "auto-gic-relaxed" and (args.coord or args.scan_line):
        raise ValueError("--coord/--scan-line are not used in auto-gic-relaxed. The GIC scan line is generated automatically.")

    mol = read_molecule(args.input)
    if mol.periodic:
        raise ValueError(f"{args.input} has translation vectors (Tv lines, a periodic system): the scan inputs would leave "
                         f"them out; gaussian-scan writes the inputs of a molecule.")
    source_pair = (mol.charge, mol.multiplicity)
    if args.charge is not None:
        mol.charge = args.charge
    if args.multiplicity is not None:
        mol.multiplicity = args.multiplicity
    template = read_molecule(args.template_input) if args.template_input else None
    mem, nproc = resources(args.mem, str(args.nprocshared) if args.nprocshared else None, args.write, template, mol)
    base_route = template.route if template and template.route else mol.route
    base_post = template.post_text if template and template.post_text else ""
    solvent_override = bool(args.solvent or args.eps is not None)

    if args.output_prefix and ("/" in args.output_prefix or os.sep in args.output_prefix):
        # the outputs go to the working directory; sanitize_name would turn the path into one file name
        raise SystemExit(
            f"ERROR: --output-prefix must be a file name, not a path. Got: {args.output_prefix}\n"
            f"Outputs are written to the current directory: cd into the target "
            f"directory first and pass only the name, e.g. --output-prefix "
            f"{Path(args.output_prefix).name}")
    base = sanitize_name(args.output_prefix or f"{mol.name}_{args.scan_mode}")
    summary_path = Path(args.summary or f"{base}_scan_workflow_summary.txt")
    manifest_path = Path(args.manifest_json or f"{base}_scan_manifest.json")
    notes: List[str] = list(mol.notes) + (template.notes if template else [])
    route_file = args.template_input if template and template.route else args.input
    asked = [(fragment_job(t), f"{t} in the route of {route_file}") for t in split_route_tokens(base_route)]
    asked += [(fragment_job(k), f"--extra-keyword {k}") for k in args.extra_keyword]
    kind = "counterpoise" if any(k == "counterpoise" for k, _ in asked) else next((k for k, _ in asked if k), None)
    if kind:
        if mol.fragment_columns:
            raise ValueError(f"{args.input}: a {kind} job with the fragment numbers after the coordinates "
                             f"('{mol.fragment_columns[0]}'): give each atom its fragment in the label, e.g. "
                             f"C(Fragment=1), and run again.")
        if not any(FRAGMENT_LABEL.search(a.symbol) for a in mol.atoms):
            raise ValueError(f"a {kind} job ({next(w for k, w in asked if k == kind)}) needs each atom's fragment in its "
                             f"label, e.g. C(Fragment=1), and the charge line of the system and each fragment; no atom of "
                             f"{args.input} names its fragment: give a Gaussian input that has them as --input.")
        if mol.fragment_pairs:
            line = " ".join(str(v) for pair in [source_pair] + mol.fragment_pairs for v in pair)
            if (mol.charge, mol.multiplicity) != source_pair:
                raise ValueError(f"{args.input} is a {kind} input (charge line '{line}': the system, then each "
                                 f"fragment): --charge/--multiplicity would change the system's pair only; change "
                                 f"the charge line of {args.input} instead.")
            notes.append(f"{'Counterpoise' if kind == 'counterpoise' else kind} kept: every input has the whole charge "
                         f"line of {args.input}, '{line}' (the system, then each fragment), and its atom labels as written.")

    fixed, moving, all_frags = prepare_fragments(args, mol, notes)

    manifest = ScanManifest("gaussian_scan_workflow", args.scan_mode, str(args.input), "")
    manifest.notes = notes
    for frag in all_frags:
        manifest.fragments.append({"label": frag.label, "atoms": format_ranges(frag.atom_indices)})

    written_files: List[str] = []

    # Build scan lines.
    scan_lines: List[str] = []
    for item in args.coord or []:
        scan_lines.append(parse_coord_spec(item))
    scan_lines.extend(args.scan_line or [])

    if args.scan_mode in {"relaxed", "rigid-gaussian"} and not scan_lines:
        raise ValueError("Provide at least one --coord or --scan-line for relaxed/rigid Gaussian scans.")
    if args.scan_mode == "relaxed":
        active = sum(1 for ln in scan_lines if is_modredundant_scan_command(ln))
        if active > 3:
            raise ValueError("Gaussian simultaneous relaxed scans should use at most 3 active S scan coordinates in one job; script nested jobs for higher dimensions.")

    if args.scan_mode == "relaxed":
        route, scrf_post = make_route(base_route, args.method, args.basis, "Opt=ModRedundant", args.solvent, args.scrf_model, args.eps, args.extra_keyword, add_nosymm=(not args.no_nosymm), notes=notes, context="relaxed scan")
        extra_post = prepare_post_sections(join_post_sections(mol.post_text, base_post), "\n".join(scan_lines), scrf_post, solvent_override)
        route, post = finalize_route_and_post(route, mol, extra_post, notes, "relaxed scan")
        outfile = Path(f"{base}_relaxed_scan.com")
        if args.write:
            write_gaussian_input(outfile, mol, route, f"{base} relaxed ModRedundant scan", f"{base}_relaxed_scan.chk", mem, nproc, post, args.force)
            written_files.append(str(outfile))
        manifest.scan_lines = scan_lines
        manifest.route_basis = route
        manifest.jobs.append(ScanJob(0, None, str(outfile), outfile.with_suffix(".log").name, route))
        manifest.next_steps.append("Run the single Gaussian relaxed scan input. Later parse the scan profile.")

    elif args.scan_mode == "rigid-gaussian":
        notes.append("Gaussian Scan keyword mode is legacy/rigid. Use only when the user explicitly asks for it; relaxed ModRedundant is usually preferred for internal-coordinate PES scans.")
        route, scrf_post = make_route(base_route, args.method, args.basis, "Scan", args.solvent, args.scrf_model, args.eps, args.extra_keyword, add_nosymm=False, notes=notes, context="rigid Gaussian Scan")
        # Cartesian Scan inputs need Geom=ModRedundant so Gaussian reads post-coordinate scan variables.
        route_body = strip_route_hash(route)
        route = normalize_route_prefix(append_unique(remove_route_keywords(route_body, ["geom"]), "Geom=ModRedundant", "geom"))
        add_unique_note(notes, "rigid-gaussian: added Geom=ModRedundant so scan variables after Cartesian coordinates are read correctly.")
        extra_post = prepare_post_sections(join_post_sections(mol.post_text, base_post), "\n".join(scan_lines), scrf_post, solvent_override)
        route, post = finalize_route_and_post(route, mol, extra_post, notes, "rigid Gaussian Scan")
        outfile = Path(f"{base}_rigid_gaussian_scan.com")
        if args.write:
            write_gaussian_input(outfile, mol, route, f"{base} rigid Gaussian Scan keyword job", f"{base}_rigid_scan.chk", mem, nproc, post, args.force)
            written_files.append(str(outfile))
        manifest.scan_lines = scan_lines
        manifest.route_basis = route
        manifest.jobs.append(ScanJob(0, None, str(outfile), outfile.with_suffix(".log").name, route))
        manifest.next_steps.append("Run the Gaussian Scan keyword input; check carefully that Gaussian interprets the scan variables as intended.")

    elif args.scan_mode in {"external-rigid", "external-relaxed"}:
        if not fixed or not moving:
            raise ValueError("External fragment scans require --fragment-fixed and --fragment-moving, or successful two-fragment --auto-detect-fragments.")
        validate_disjoint_fragments(fixed, moving, len(mol.atoms))
        fixed_atoms = atoms_from_indices(mol, fixed.atom_indices)
        moving_atoms = atoms_from_indices(mol, moving.atom_indices)
        if args.direction == "com-vector":
            missing = sorted(set(missing_masses(fixed_atoms) + missing_masses(moving_atoms)))
            if missing:
                add_unique_note(notes, "com-vector requested but atomic masses are missing for " + ", ".join(missing) + "; using centroid-vector instead.")
                ca = center_of_atoms(fixed_atoms, "centroid")
                cb = center_of_atoms(moving_atoms, "centroid")
            else:
                ca = center_of_atoms(fixed_atoms, "mass")
                cb = center_of_atoms(moving_atoms, "mass")
            direction = norm_vec((cb[0]-ca[0], cb[1]-ca[1], cb[2]-ca[2]))
        elif args.direction == "centroid-vector":
            ca = center_of_atoms(fixed_atoms, "centroid")
            cb = center_of_atoms(moving_atoms, "centroid")
            direction = norm_vec((cb[0]-ca[0], cb[1]-ca[1], cb[2]-ca[2]))
        elif args.direction == "xyz":
            direction = parse_direction_vector(args.direction_vector)
        else:
            if not args.direction_atoms:
                raise ValueError("--direction atom-pair requires --direction-atoms i,j")
            direction = parse_atom_pair(args.direction_atoms, mol)

        default_job = "sp" if args.scan_mode == "external-rigid" else "opt"
        job_kw = job_keyword_for_external(args.job or default_job, has_constraints=bool(args.constraint_line))
        if args.scan_mode == "external-rigid" and job_kw != "SP":
            if not args.force:
                raise ValueError("external-rigid with a non-SP job is not allowed by default because optimization can undo the rigid displacement. Use --force only if this is intentional.")
            add_unique_note(notes, "external-rigid: non-SP job requested with --force; optimization may undo the rigid displacement.")
        constraint_post = "\n".join(args.constraint_line or [])
        manifest.scan_lines = [f"external displacement along {args.direction}; start={args.start_offset:g}; step={args.step_size:g}; n={args.steps}"]
        for idx in range(args.steps):
            disp = args.start_offset + idx * args.step_size
            point_name = f"{base}_scan_{idx:04d}"
            point_mol = displaced_molecule(mol, moving.atom_indices, direction, disp, point_name)
            route, scrf_post = make_route(base_route, args.method, args.basis, job_kw, args.solvent, args.scrf_model, args.eps, args.extra_keyword, add_nosymm=False, notes=notes if idx == 0 else None, context="external scan")
            point_notes: List[str] = []
            extra_post = prepare_post_sections(join_post_sections(point_mol.post_text, base_post), constraint_post, scrf_post, solvent_override)
            route, post = finalize_route_and_post(route, point_mol, extra_post, point_notes, f"external scan point {idx}")
            outfile = Path(f"{point_name}.com")
            if args.write:
                write_gaussian_input(outfile, point_mol, route, f"{point_name} displacement={disp:g} Angstrom", f"{point_name}.chk", mem, nproc, post, args.force)
                written_files.append(str(outfile))
            manifest.jobs.append(ScanJob(idx, disp, str(outfile), outfile.with_suffix(".log").name, route, notes=point_notes))
        manifest.route_basis = job_kw
        manifest.next_steps.append("Run the generated scan-point inputs. Later combine energies vs displacement with gaussian-scan-analysis (scan_analysis.py --manifest).")

    elif args.scan_mode == "gic-relaxed":
        gic_sections: List[str] = []
        if args.gic_file:
            gic_sections.append(Path(args.gic_file).read_text(encoding="utf-8", errors="replace").strip("\n"))
        gic_sections.extend(args.gic_line or [])
        # In GIC mode, --scan-line is treated as raw GIC syntax. --coord is
        # rejected earlier because it is ModRedundant syntax.
        gic_sections.extend(args.scan_line or [])
        if not gic_sections:
            raise ValueError("gic-relaxed requires --gic-file, --gic-line, and/or --scan-line containing valid GIC syntax.")
        route, scrf_post = make_route(base_route, args.method, args.basis, args.gic_route_keyword, args.solvent, args.scrf_model, args.eps, args.extra_keyword, add_nosymm=(not args.no_nosymm), notes=notes, context="GIC relaxed scan")
        extra_post = prepare_post_sections(join_post_sections(mol.post_text, base_post), "\n".join(gic_sections), scrf_post, solvent_override)
        route, post = finalize_route_and_post(route, mol, extra_post, notes, "GIC relaxed scan")
        outfile = Path(f"{base}_gic_relaxed_scan.com")
        if args.write:
            write_gaussian_input(outfile, mol, route, f"{base} GIC relaxed scan", f"{base}_gic_scan.chk", mem, nproc, post, args.force)
            written_files.append(str(outfile))
        manifest.scan_lines = gic_sections
        manifest.route_basis = route
        manifest.jobs.append(ScanJob(0, None, str(outfile), outfile.with_suffix(".log").name, route))
        manifest.next_steps.append("Run the GIC relaxed scan input and verify Gaussian accepted the user-defined GIC coordinate(s).")

    elif args.scan_mode == "auto-gic-relaxed":
        if not fixed or not moving:
            raise ValueError("auto-gic-relaxed requires --fragment-fixed and --fragment-moving, or successful two-fragment --auto-detect-fragments.")
        validate_disjoint_fragments(fixed, moving, len(mol.atoms))
        notes.append("Automatic centroid/COM GIC generation is experimental. Inspect the generated GIC section before production.")
        gic_lines = build_auto_gic_distance_lines(args.gic_coordinate_name, fixed.atom_indices, moving.atom_indices, args.steps, args.step_size, args.gic_center, mol)
        route, scrf_post = make_route(base_route, args.method, args.basis, args.gic_route_keyword, args.solvent, args.scrf_model, args.eps, args.extra_keyword, add_nosymm=(not args.no_nosymm), notes=notes, context="automatic centroid/COM GIC scan")
        extra_post = prepare_post_sections(join_post_sections(mol.post_text, base_post), "\n".join(gic_lines), scrf_post, solvent_override)
        route, post = finalize_route_and_post(route, mol, extra_post, notes, "automatic centroid/COM GIC scan")
        outfile = Path(f"{base}_auto_gic_relaxed_scan.com")
        gic_txt = Path(f"{base}_auto_gic_definition.txt")
        if args.write:
            write_gaussian_input(outfile, mol, route, f"{base} automatic centroid/COM GIC relaxed scan", f"{base}_auto_gic_scan.chk", mem, nproc, post, args.force)
            ensure_can_write(gic_txt, args.force)
            gic_txt.write_text("\n".join(gic_lines) + "\n", encoding="utf-8")
            written_files.extend([str(outfile), str(gic_txt)])
        manifest.scan_lines = gic_lines
        manifest.route_basis = route
        manifest.jobs.append(ScanJob(0, None, str(outfile), outfile.with_suffix(".log").name, route, notes=[f"GIC definition also written to {gic_txt}"]))
        manifest.next_steps.append("Inspect the auto-generated GIC definition before running Gaussian; then run the single GIC relaxed scan input.")

    summary_text = build_summary(summary_path, manifest, args.write, args.force)
    print(summary_text)
    if args.write:
        ensure_can_write(manifest_path, args.force)
        manifest_path.write_text(json.dumps(asdict(manifest), indent=2), encoding="utf-8")
        print(f"Wrote summary:  {summary_path}")
        print(f"Wrote manifest: {manifest_path}")
        for f in written_files:
            print(f"Wrote input:    {f}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
