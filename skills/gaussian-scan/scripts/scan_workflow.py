#!/usr/bin/env python3
"""
Step 2-6: Gaussian scan workflow builder.

This script prepares Gaussian input files for several scan workflows.  It does
not run Gaussian and does not analyze completed scan outputs.

Supported scan modes, in the intended priority/order
---------------------------------------------------
1. relaxed
   Gaussian relaxed ModRedundant scan in one Gaussian job:
       #P method/basis Opt=ModRedundant NoSymm
       B 1 2 S 10 0.05
       D 1 2 3 4 S 36 10.0

2. rigid-gaussian
   Gaussian route-section Scan keyword.  This is legacy/less common and should
   only be used when the user explicitly requests Gaussian's rigid Scan keyword.

3. external-rigid
   Generate many Gaussian inputs by rigidly translating one fragment relative to
   another.  Usually run SP jobs.  Good for interaction-energy/separation scans.

4. external-relaxed
   Generate many displaced structures and run separate Opt/Opt=ModRedundant jobs.
   Optional constraint lines can be supplied as pass-through ModRedundant lines.

5. gic-relaxed
   Pass-through Gaussian GIC scan.  The user supplies exact GIC definitions and
   scan line(s).  The script places them safely after coordinates.

6. auto-gic-relaxed
   Experimental automatic centroid/COM-distance GIC generator for two fragments.
   It writes GIC definitions using X(i), Y(i), Z(i) expressions and a scan command.

Fragment logic is intentionally general and follows the same safety ideas as the
2-5 DeltaE workflow: explicit fragments are preferred; auto-detected fragments
are only proposals; one-fragment auto-detection is unsafe; non-contiguous atom
lists are supported; geom=connectivity is kept only when a compatible block is
present.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple


ELEMENT_SYMBOLS = [
    "", "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne",
    "Na", "Mg", "Al", "Si", "P", "S", "Cl", "Ar", "K", "Ca",
    "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn",
    "Ga", "Ge", "As", "Se", "Br", "Kr", "Rb", "Sr", "Y", "Zr",
    "Nb", "Mo", "Tc", "Ru", "Rh", "Pd", "Ag", "Cd", "In", "Sn",
    "Sb", "Te", "I", "Xe", "Cs", "Ba", "La", "Ce", "Pr", "Nd",
    "Pm", "Sm", "Eu", "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb",
    "Lu", "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au", "Hg",
    "Tl", "Pb", "Bi", "Po", "At", "Rn", "Fr", "Ra", "Ac", "Th",
    "Pa", "U", "Np", "Pu", "Am", "Cm", "Bk", "Cf", "Es", "Fm",
    "Md", "No", "Lr", "Rf", "Db", "Sg", "Bh", "Hs", "Mt", "Ds",
    "Rg", "Cn", "Nh", "Fl", "Mc", "Lv", "Ts", "Og",
]
SYMBOL_TO_Z = {s: i for i, s in enumerate(ELEMENT_SYMBOLS) if s}
SYMBOL_TO_Z.update({"X": 0, "Bq": 0})

ATOMIC_MASSES = {
    "H": 1.00784, "He": 4.00260, "Li": 6.94, "Be": 9.01218, "B": 10.81,
    "C": 12.011, "N": 14.007, "O": 15.999, "F": 18.998, "Ne": 20.180,
    "Na": 22.990, "Mg": 24.305, "Al": 26.982, "Si": 28.085, "P": 30.974,
    "S": 32.06, "Cl": 35.45, "Ar": 39.948, "K": 39.098, "Ca": 40.078,
    "Br": 79.904, "I": 126.904, "Fe": 55.845, "Ni": 58.693, "Cu": 63.546,
    "Zn": 65.38, "Ag": 107.868, "Au": 196.967, "Hg": 200.592, "Pb": 207.2,
}

COVALENT_RADII = {
    "H": 0.31, "C": 0.76, "N": 0.71, "O": 0.66, "F": 0.57,
    "P": 1.07, "S": 1.05, "Cl": 1.02, "Br": 1.20, "I": 1.39, "Si": 1.11,
}


@dataclass
class Atom:
    symbol: str
    x: float
    y: float
    z: float
    index: int = 0


@dataclass
class MoleculeData:
    name: str
    atoms: List[Atom]
    charge: int = 0
    multiplicity: int = 1
    route: str = ""
    link0: Dict[str, str] = field(default_factory=dict)
    title: str = ""
    post_text: str = ""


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


def normalize_symbol(symbol: str) -> str:
    symbol = re.sub(r"\(.*\)", "", symbol.strip())
    if symbol.lower() == "bq":
        return "Bq"
    if symbol.upper() == "X":
        return "X"
    if not symbol:
        raise ValueError("Empty atom symbol.")
    return symbol[0].upper() + symbol[1:].lower()


def strip_route_prefix(route: str) -> str:
    return re.sub(r"^\s*#\s*[PNTHpnth]*\b\s*", "", str(route).strip()).strip()


def route_with_hash(route_body: str) -> str:
    return "#P " + strip_route_prefix(route_body)


def split_route_tokens(route_body: str) -> List[str]:
    text = strip_route_prefix(route_body)
    tokens: List[str] = []
    cur: List[str] = []
    depth = 0
    for ch in text:
        if ch == "(":
            depth += 1
            cur.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            cur.append(ch)
        elif ch.isspace() and depth == 0:
            if cur:
                tokens.append("".join(cur))
                cur = []
        else:
            cur.append(ch)
    if cur:
        tokens.append("".join(cur))
    return tokens


def _route_keyword_name(token: str) -> str:
    m = re.match(r"^([A-Za-z][A-Za-z0-9_-]*)", token.strip())
    return m.group(1).lower() if m else ""


def remove_route_keywords(route_body: str, names: Sequence[str]) -> str:
    remove = {n.lower() for n in names}
    kept: List[str] = []
    for tok in split_route_tokens(route_body):
        if _route_keyword_name(tok) in remove:
            continue
        kept.append(tok)
    return " ".join(kept)


def remove_scan_job_keywords(route_body: str) -> str:
    return remove_route_keywords(route_body, ["sp", "opt", "optfreq", "freq", "scan", "irc"])


def append_unique(route_body: str, keyword: str, keyword_name: Optional[str] = None) -> str:
    body = strip_route_prefix(route_body)
    name = (keyword_name or _route_keyword_name(keyword) or keyword).lower()
    if any(_route_keyword_name(tok) == name for tok in split_route_tokens(body)):
        return body
    return (body + " " + keyword).strip()


BASIS_ONLY_ROUTE_WORDS = {"gen", "genecp", "chkbas", "chkbasis", "extrabasis", "extradensitybasis"}


def looks_like_method_basis_token(token: str) -> bool:
    """Conservatively identify Gaussian method/basis tokens.

    This avoids replacing standalone/custom-basis tokens such as Gen/GenECP.
    It is intentionally conservative: if the token is ambiguous, preserve it
    and add a new method/basis token at the beginning instead of corrupting
    the existing route/post-basis setup.
    """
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
    # ONIOM and other composite method expressions may contain slashes inside
    # parentheses; do not rewrite them here.
    if "(" in left or ")" in left:
        return False
    return bool(re.match(r"^[A-Za-z][A-Za-z0-9_+\-]*$", left))


def has_method_basis_token(route_body: str) -> bool:
    return any(looks_like_method_basis_token(tok) for tok in split_route_tokens(route_body))


def replace_or_add_method_basis(route_body: str, method: Optional[str], basis: Optional[str]) -> str:
    body = strip_route_prefix(route_body)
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


def route_has_geom_connectivity(route_body: str) -> bool:
    for tok in split_route_tokens(route_body):
        if _route_keyword_name(tok) == "geom" and "connectivity" in tok.lower():
            return True
    return False


def remove_geom_connectivity(route_body: str) -> str:
    kept = []
    for tok in split_route_tokens(route_body):
        if _route_keyword_name(tok) == "geom" and "connectivity" in tok.lower():
            continue
        kept.append(tok)
    return route_with_hash(" ".join(kept))


def parse_link0(lines: Iterable[str]) -> Dict[str, str]:
    link0: Dict[str, str] = {}
    for line in lines:
        if not line.strip().startswith("%"):
            continue
        if "=" in line:
            key, val = line.strip().split("=", 1)
            link0[key.lower()] = val.strip()
    return link0


def parse_gaussian_input(path: Path) -> MoleculeData:
    text = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.splitlines()
    link0 = parse_link0(lines)

    route_lines: List[str] = []
    route_start = None
    for i, line in enumerate(lines):
        if line.lstrip().startswith("#"):
            route_start = i
            route_lines.append(line.strip())
            for j in range(i + 1, len(lines)):
                if not lines[j].strip() or lines[j].lstrip().startswith("#"):
                    break
                route_lines.append(lines[j].strip())
            break
    if route_start is None:
        raise ValueError(f"No Gaussian route section found in {path}.")
    route = " ".join(route_lines)

    i = route_start + len(route_lines)
    while i < len(lines) and lines[i].strip():
        i += 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    title = lines[i].strip() if i < len(lines) else path.stem
    i += 1
    while i < len(lines) and lines[i].strip():
        i += 1
    while i < len(lines) and not lines[i].strip():
        i += 1

    if i >= len(lines):
        raise ValueError(f"Could not find charge/multiplicity line in {path}.")
    m = re.match(r"^\s*([-+]?\d+)\s+(\d+)(?:\s+.*)?$", lines[i])
    if not m:
        raise ValueError(f"Could not find charge/multiplicity line in {path}.")
    charge, mult = int(m.group(1)), int(m.group(2))
    i += 1

    atoms: List[Atom] = []
    idx = 1
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            break
        if line.lstrip().startswith(("!", "//")):
            i += 1
            continue
        parts = line.split()
        if len(parts) < 4:
            break
        sym = normalize_symbol(parts[0])
        if sym not in SYMBOL_TO_Z:
            raise ValueError(f"Unsupported or malformed atom symbol '{parts[0]}' in {path}.")
        try:
            x, y, z = float(parts[1]), float(parts[2]), float(parts[3])
        except Exception:
            break
        atoms.append(Atom(sym, x, y, z, idx))
        idx += 1
        i += 1

    post_text = "\n".join(lines[i:]).strip("\n")
    if not atoms:
        raise ValueError(f"No Cartesian coordinates found in Gaussian input {path}.")
    return MoleculeData(sanitize_name(path.stem), atoms, charge, mult, route, link0, title, post_text)


def parse_xyz(path: Path) -> MoleculeData:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) < 2:
        raise ValueError(f"XYZ file too short: {path}")
    try:
        nat = int(lines[0].split()[0])
    except Exception as exc:
        raise ValueError(f"First line of XYZ must be atom count: {path}") from exc
    atoms: List[Atom] = []
    for idx, line in enumerate(lines[2:2 + nat], start=1):
        parts = line.split()
        if len(parts) < 4:
            raise ValueError(f"Bad XYZ coordinate line: {line}")
        sym = normalize_symbol(parts[0])
        if sym not in SYMBOL_TO_Z:
            raise ValueError(f"Unsupported atom symbol '{parts[0]}' in {path}.")
        atoms.append(Atom(sym, float(parts[1]), float(parts[2]), float(parts[3]), idx))
    return MoleculeData(sanitize_name(path.stem), atoms, 0, 1, "", {}, lines[1].strip() or path.stem, "")


def parse_orientation_blocks(text: str, orientation_name: str) -> List[List[Atom]]:
    lines = text.splitlines()
    blocks: List[List[Atom]] = []
    for i, line in enumerate(lines):
        if orientation_name.lower() not in line.lower():
            continue
        j = i + 1
        dash_count = 0
        while j < len(lines):
            if re.match(r"\s*-{5,}\s*$", lines[j]):
                dash_count += 1
                if dash_count == 2:
                    j += 1
                    break
            j += 1
        atoms: List[Atom] = []
        idx = 1
        while j < len(lines):
            if re.match(r"\s*-{5,}\s*$", lines[j]):
                break
            parts = lines[j].split()
            if len(parts) >= 6:
                try:
                    atomic_num = int(parts[1])
                    x, y, z = float(parts[3]), float(parts[4]), float(parts[5])
                except Exception:
                    j += 1
                    continue
                if atomic_num == 0:
                    atoms.append(Atom("X", x, y, z, idx)); idx += 1
                elif 0 < atomic_num < len(ELEMENT_SYMBOLS):
                    atoms.append(Atom(ELEMENT_SYMBOLS[atomic_num], x, y, z, idx)); idx += 1
            j += 1
        if atoms:
            blocks.append(atoms)
    return blocks


def _looks_like_gaussian_output_not_route(line: str) -> bool:
    """Return True for Gaussian output/archive lines that must not enter a route.

    Gaussian outputs often echo the route and then continue with Link 1 archive
    records, dashed separators, symbolic Z-matrix text, and coordinate tables
    without a blank line.  Those lines are output records, not route
    continuation lines.
    """
    s = line.strip()
    if not s:
        return True
    if re.match(r"^-{5,}$", s):
        return True
    if re.match(r"^\d+/", s):
        return True
    if re.search(r"\b(Leave Link|Enter |Symbolic Z-matrix|Charge\s*=|Multiplicity\s*=|Standard orientation|Input orientation|Z-Matrix orientation)\b", s, re.I):
        return True
    if re.match(r"^[A-Z][a-z]?\s+[-+]?\d+(?:\.\d*)?(?:[DEde][-+]?\d+)?\s+[-+]?\d", s):
        return True
    return False


def _repair_gaussian_route_wraps(route: str) -> str:
    """Repair common Gaussian output line wraps inside route keywords."""
    repaired = re.sub(r"\bN\s+oSymm\b", "NoSymm", route, flags=re.I)
    repaired = re.sub(r"\bN\s+oVarAcc\b", "NoVarAcc", repaired, flags=re.I)
    repaired = re.sub(r"\bN\s+oGuess\b", "NoGuess", repaired, flags=re.I)
    return repaired


def extract_route_from_output(text: str) -> str:
    candidates: List[str] = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("#"):
            continue
        block = [line.strip()]
        for j in range(i + 1, len(lines)):
            nxt = lines[j]
            if not nxt.strip() or nxt.lstrip().startswith("#") or _looks_like_gaussian_output_not_route(nxt):
                break
            block.append(nxt.strip())
        route = _repair_gaussian_route_wraps(" ".join(block))
        body = strip_route_prefix(route)
        if re.match(r"^\d+/", body):
            continue
        if "/" in body or re.search(r"\b(opt|freq|sp|td|tda|scan)\b", body, re.IGNORECASE):
            candidates.append(route)
    return candidates[-1] if candidates else ""


def parse_charge_mult_from_output(text: str) -> Tuple[int, int]:
    matches = re.findall(r"Charge\s*=\s*([-+]?\d+)\s+Multiplicity\s*=\s*(\d+)", text)
    if matches:
        ch, mult = matches[-1]
        return int(ch), int(mult)
    return 0, 1


def parse_gaussian_output(path: Path) -> MoleculeData:
    text = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    blocks = (parse_orientation_blocks(text, "Standard orientation")
              or parse_orientation_blocks(text, "Input orientation")
              or parse_orientation_blocks(text, "Z-Matrix orientation"))
    if not blocks:
        raise ValueError(f"No usable geometry found in Gaussian output {path}.")
    charge, mult = parse_charge_mult_from_output(text)
    return MoleculeData(sanitize_name(path.stem), blocks[-1], charge, mult, extract_route_from_output(text), parse_link0(text.splitlines()), f"{path.stem} final geometry", "")


def read_molecule(path_text: str) -> MoleculeData:
    path = Path(path_text)
    if not path.exists():
        raise FileNotFoundError(path)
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
        ri = COVALENT_RADII.get(ai.symbol, 0.85)
        for j in range(i + 1, n):
            aj = mol.atoms[j]
            rj = COVALENT_RADII.get(aj.symbol, 0.85)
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
    return sorted({a.symbol for a in atoms if a.symbol not in ATOMIC_MASSES})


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
            m = ATOMIC_MASSES[a.symbol]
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


def parse_xyz_vector(text: str) -> Tuple[float, float, float]:
    parts = [float(x.strip()) for x in text.split(",")]
    if len(parts) != 3:
        raise ValueError("XYZ vector must be like 0,0,1")
    return norm_vec((parts[0], parts[1], parts[2]))


def parse_atom_pair(text: str, mol: MoleculeData) -> Tuple[float, float, float]:
    parts = [int(x.strip()) for x in text.replace(":", ",").split(",") if x.strip()]
    if len(parts) != 2:
        raise ValueError("Atom-pair direction must be i,j")
    a = mol.atoms[parts[0] - 1]
    b = mol.atoms[parts[1] - 1]
    return norm_vec((b.x - a.x, b.y - a.y, b.z - a.z))


def is_connectivity_line(line: str) -> bool:
    """Return True for a likely Gaussian connectivity line.

    Connectivity lines have an atom index followed by zero or more
    (bonded_atom, bond_order) pairs, e.g.
        1 2 1.0 6 1.0
        5
    This is stricter than checking only the first token and avoids confusing
    Gen/GenECP basis or ECP blocks with connectivity data.
    """
    parts = line.split()
    if not parts or not re.fullmatch(r"\d+", parts[0]):
        return False
    if len(parts) == 1:
        return True
    if (len(parts) - 1) % 2 != 0:
        return False
    for j in range(1, len(parts), 2):
        if not re.fullmatch(r"\d+", parts[j]):
            return False
        try:
            float(parts[j + 1].replace("D", "E").replace("d", "E"))
        except Exception:
            return False
    return True


def extract_valid_connectivity_block(post_text: str, natoms: int) -> Tuple[bool, List[str], List[str]]:
    lines = post_text.splitlines()
    if not lines:
        return False, [], lines
    start = 0
    while start < len(lines) and not lines[start].strip():
        start += 1
    if start >= len(lines) or not is_connectivity_line(lines[start]):
        return False, [], lines
    conn: List[str] = []
    i = start
    while i < len(lines) and lines[i].strip() and is_connectivity_line(lines[i]):
        conn.append(lines[i]); i += 1
    nums = []
    for ln in conn:
        try:
            nums.append(int(ln.split()[0]))
        except Exception:
            return False, [], lines
    valid = len(nums) >= natoms and nums[:natoms] == list(range(1, natoms + 1))
    if not valid:
        return False, [], lines
    remaining = lines[:start] + lines[start + len(conn):]
    while remaining and not remaining[0].strip():
        remaining.pop(0)
    return True, conn, remaining


def strip_connectivity_block(post_text: str, natoms: int) -> str:
    valid, _conn, remaining = extract_valid_connectivity_block(post_text, natoms)
    if valid:
        return "\n".join(remaining).strip("\n")
    return post_text.strip("\n")


def join_post_sections(*sections: str) -> str:
    return "\n\n".join(s.strip("\n") for s in sections if s and s.strip()).strip("\n")


SCRF_READ_LINE_RE = re.compile(
    r"^\s*(eps|epsilon|dielectric|rsolv|rs\s*olv|solvent|nonels|dis|rep|cav)\s*=",
    flags=re.IGNORECASE,
)


def split_scrf_read_lines(post_text: str) -> Tuple[str, str]:
    """Split common SCRF=Read lines from other post-coordinate text."""
    core: List[str] = []
    scrf: List[str] = []
    for line in (post_text or "").splitlines():
        if SCRF_READ_LINE_RE.match(line):
            scrf.append(line)
        else:
            core.append(line)
    return "\n".join(core).strip("\n"), "\n".join(scrf).strip("\n")


def prepare_post_sections(base_post: str, scan_or_constraint_post: str, scrf_post: str, override_scrf: bool) -> str:
    """Place scan/GIC/constraint lines before SCRF=Read data and avoid duplicate SCRF Read blocks."""
    base_core, base_scrf = split_scrf_read_lines(base_post)
    trailing_scrf = scrf_post.strip("\n") if override_scrf else join_post_sections(base_scrf, scrf_post)
    return join_post_sections(base_core, scan_or_constraint_post, trailing_scrf)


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
    route_clean = route_with_hash(route)
    # extra_post must already contain any source/template post-coordinate text.
    # This avoids accidentally placing SCRF=Read data before ModRedundant/GIC scan lines.
    combined_post = (extra_post or "").strip("\n")
    has_geom_conn = route_has_geom_connectivity(route_clean)
    valid_conn, _conn, _remaining = extract_valid_connectivity_block(combined_post, len(mol.atoms))
    if has_geom_conn and valid_conn:
        add_unique_note(notes, f"{context}: kept geom=connectivity because a valid connectivity block is present.")
        return route_clean, combined_post
    if has_geom_conn and not valid_conn:
        route_clean = remove_geom_connectivity(route_clean)
        add_unique_note(notes, f"{context}: removed geom=connectivity because no valid compatible connectivity block is present.")
        return route_clean, strip_connectivity_block(combined_post, len(mol.atoms))
    if (not has_geom_conn) and valid_conn:
        add_unique_note(notes, f"{context}: removed dangling connectivity block because route does not use geom=connectivity.")
        return route_clean, strip_connectivity_block(combined_post, len(mol.atoms))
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
    original_body = strip_route_prefix(base_route or "")
    replaced_job_tokens = [tok for tok in split_route_tokens(original_body)
                           if _route_keyword_name(tok) in {"sp", "opt", "optfreq", "freq", "scan", "irc"}
                           and ("(" in tok or "=" in tok)]
    if replaced_job_tokens and notes is not None:
        add_unique_note(notes, f"{context}: replaced existing job keyword option(s): " + ", ".join(replaced_job_tokens))
    body = remove_scan_job_keywords(original_body)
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
    return route_with_hash(body), scrf_post


def format_atom_line(atom: Atom) -> str:
    return f"{atom.symbol:<3} {atom.x:>16.8f} {atom.y:>16.8f} {atom.z:>16.8f}"


def ensure_can_write(path: Path, force: bool) -> None:
    if path.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite existing file {path}. Use --force to overwrite.")


def _finish_lines(lines: List[str]) -> str:
    while len(lines) >= 2 and lines[-1] == "" and lines[-2] == "":
        lines.pop()
    lines.append("")
    return "\n".join(lines)


def write_gaussian_input(path: Path, mol: MoleculeData, route: str, title: str,
                         chk_name: Optional[str], mem: str, nproc: int,
                         post_text: str = "", force: bool = False) -> None:
    lines: List[str] = []
    if chk_name:
        lines.append(f"%chk={chk_name}")
    if mem:
        lines.append(f"%mem={mem}")
    if nproc:
        lines.append(f"%nprocshared={nproc}")
    lines.append(route_with_hash(route))
    lines.append("")
    lines.append(title)
    lines.append("")
    lines.append(f"{mol.charge} {mol.multiplicity}")
    for atom in mol.atoms:
        lines.append(format_atom_line(atom))
    lines.append("")
    if post_text.strip():
        lines.append(post_text.strip("\n"))
        lines.append("")
    ensure_can_write(path, force)
    path.write_text(_finish_lines(lines), encoding="utf-8")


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
    """Format a ModRedundant step size so Gaussian reads it as a real number.

    `:g` drops a trailing `.0`, so 20.0 was written as `20`. Gaussian's
    ModRedundant parser rejects an integer token where it expects a real and
    the job dies in link 101 before any SCF:
        Wanted a floating point number as input.
        Found an integer as input.
        D 21 22 23 24 S 18 20
    Seen on a PM6 relaxed torsion scan. The documented output has always been
    `D 1 2 3 4 S 36 10.0`; this restores it. Non-integral values are unchanged.
    """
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
            atoms.append(Atom(a.symbol, a.x + direction[0]*displacement, a.y + direction[1]*displacement, a.z + direction[2]*displacement, a.index))
        else:
            atoms.append(Atom(a.symbol, a.x, a.y, a.z, a.index))
    return MoleculeData(name, atoms, mol.charge, mol.multiplicity, mol.route, mol.link0, mol.title, mol.post_text)


def build_gic_center_lines(label: str, indices: Sequence[int], mode: str, mol: MoleculeData) -> List[str]:
    if mode == "mass":
        missing = sorted({mol.atoms[i-1].symbol for i in indices if mol.atoms[i-1].symbol not in ATOMIC_MASSES})
        if missing:
            raise ValueError("Cannot build mass-center GIC; missing atomic masses for: " + ", ".join(missing))
        weights = [ATOMIC_MASSES[mol.atoms[i-1].symbol] for i in indices]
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
    parser = argparse.ArgumentParser(description="Prepare Gaussian scan workflow inputs.", formatter_class=argparse.RawTextHelpFormatter)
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
    parser.add_argument("--mem", default="24GB")
    parser.add_argument("--nprocshared", type=int, default=max(1, min(8, os.cpu_count() or 1)))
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
    if args.charge is not None:
        mol.charge = args.charge
    if args.multiplicity is not None:
        mol.multiplicity = args.multiplicity
    template = read_molecule(args.template_input) if args.template_input else None
    base_route = template.route if template and template.route else mol.route
    base_post = template.post_text if template and template.post_text else ""
    solvent_override = bool(args.solvent or args.eps is not None)

    if args.output_prefix and ("/" in args.output_prefix or os.sep in args.output_prefix):
        # sanitize_name() below turns every "/" into "_", so a path such as
        # /a/b/scans/PM6 became one long file name dropped into the current
        # directory instead of files inside /a/b/scans. Refuse it rather than
        # write the outputs somewhere the user did not ask for.
        raise SystemExit(
            f"ERROR: --output-prefix must be a file name, not a path. Got: {args.output_prefix}\n"
            f"Outputs are written to the current directory: cd into the target "
            f"directory first and pass only the name, e.g. --output-prefix "
            f"{Path(args.output_prefix).name}")
    base = sanitize_name(args.output_prefix or f"{mol.name}_{args.scan_mode}")
    summary_path = Path(args.summary or f"{base}_scan_workflow_summary.txt")
    manifest_path = Path(args.manifest_json or f"{base}_scan_manifest.json")
    notes: List[str] = []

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
            write_gaussian_input(outfile, mol, route, f"{base} relaxed ModRedundant scan", f"{base}_relaxed_scan.chk", args.mem, args.nprocshared, post, args.force)
            written_files.append(str(outfile))
        manifest.scan_lines = scan_lines
        manifest.route_basis = route
        manifest.jobs.append(ScanJob(0, None, str(outfile), outfile.with_suffix(".log").name, route))
        manifest.next_steps.append("Run the single Gaussian relaxed scan input. Later parse the scan profile.")

    elif args.scan_mode == "rigid-gaussian":
        notes.append("Gaussian Scan keyword mode is legacy/rigid. Use only when the user explicitly asks for it; relaxed ModRedundant is usually preferred for internal-coordinate PES scans.")
        route, scrf_post = make_route(base_route, args.method, args.basis, "Scan", args.solvent, args.scrf_model, args.eps, args.extra_keyword, add_nosymm=False, notes=notes, context="rigid Gaussian Scan")
        # Cartesian Scan inputs need Geom=ModRedundant so Gaussian reads post-coordinate scan variables.
        route_body = strip_route_prefix(route)
        route = route_with_hash(append_unique(remove_route_keywords(route_body, ["geom"]), "Geom=ModRedundant", "geom"))
        add_unique_note(notes, "rigid-gaussian: added Geom=ModRedundant so scan variables after Cartesian coordinates are read correctly.")
        extra_post = prepare_post_sections(join_post_sections(mol.post_text, base_post), "\n".join(scan_lines), scrf_post, solvent_override)
        route, post = finalize_route_and_post(route, mol, extra_post, notes, "rigid Gaussian Scan")
        outfile = Path(f"{base}_rigid_gaussian_scan.com")
        if args.write:
            write_gaussian_input(outfile, mol, route, f"{base} rigid Gaussian Scan keyword job", f"{base}_rigid_scan.chk", args.mem, args.nprocshared, post, args.force)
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
            direction = parse_xyz_vector(args.direction_vector)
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
                write_gaussian_input(outfile, point_mol, route, f"{point_name} displacement={disp:g} Angstrom", f"{point_name}.chk", args.mem, args.nprocshared, post, args.force)
                written_files.append(str(outfile))
            manifest.jobs.append(ScanJob(idx, disp, str(outfile), outfile.with_suffix(".log").name, route, notes=point_notes))
        manifest.route_basis = job_kw
        manifest.next_steps.append("Run the generated scan-point inputs. Later combine energies vs displacement with 4-4_scan_analysis.py.")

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
            write_gaussian_input(outfile, mol, route, f"{base} GIC relaxed scan", f"{base}_gic_scan.chk", args.mem, args.nprocshared, post, args.force)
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
            write_gaussian_input(outfile, mol, route, f"{base} automatic centroid/COM GIC relaxed scan", f"{base}_auto_gic_scan.chk", args.mem, args.nprocshared, post, args.force)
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
