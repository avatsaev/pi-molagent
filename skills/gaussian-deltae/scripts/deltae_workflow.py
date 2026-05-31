#!/usr/bin/env python3
"""
Step 2-5: complex/fragment Delta-E workflow builder for Gaussian.

Definition
----------
DeltaE = E(complex) - sum_i E(fragment_i)

This script prepares Gaussian input files and a manifest for later analysis.
It does not run Gaussian and does not compute the final DeltaE.

Main safety updates in v6
-------------------------
1. geom=connectivity is kept only when a valid Gaussian connectivity block is
   actually present after the coordinate section and is compatible with the
   molecule being written. If geom=connectivity is present but the connectivity
   block is missing, the keyword is removed and a warning is written.

2. If auto fragment detection finds only one fragment, production writing stops.
   This usually means a stacked/close-contact complex was merged into one
   connected component. Provide explicit fragment atom lists, including
   non-contiguous lists such as:

       --fragment "frag1:2-12,18"
       --fragment "frag2:1,13-17,19-24"

3. Counterpoise/BSSE is never used unless explicitly requested with
   --mode counterpoise, --bsse, or --counterpoise.

4. Counterpoise charge/multiplicity lines include the complex and each
   fragment, e.g. 0 1 0 1 0 1 for a neutral singlet dimer.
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
    atom_indices: List[int] = field(default_factory=list)
    file_path: Optional[str] = None
    charge: int = 0
    multiplicity: int = 1


@dataclass
class WrittenJob:
    role: str
    label: str
    file: str
    job: str
    charge: int
    multiplicity: int
    route: str
    factor: int = 1
    notes: List[str] = field(default_factory=list)


@dataclass
class WorkflowManifest:
    workflow: str
    definition: str
    complex_source: str
    mode: str
    thermo: str
    counterpoise: bool
    jobs: List[WrittenJob] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    next_steps: List[str] = field(default_factory=list)


def sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name).strip())
    return cleaned.strip("_") or "job"


def strip_route_prefix(route: str) -> str:
    return re.sub(r"^\s*#\s*[PNTHpnth]*\b\s*", "", str(route).strip()).strip()


def route_with_hash(route_body: str) -> str:
    return "#P " + strip_route_prefix(route_body)


def split_route_tokens(route_body: str) -> List[str]:
    """Whitespace tokenizer that keeps parenthesized route options together."""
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


def route_has_geom_connectivity(route_body: str) -> bool:
    for tok in split_route_tokens(route_body):
        if _route_keyword_name(tok) == "geom" and "connectivity" in tok.lower():
            return True
    return False


def remove_geom_connectivity(route_body: str) -> str:
    kept: List[str] = []
    for tok in split_route_tokens(route_body):
        if _route_keyword_name(tok) == "geom" and "connectivity" in tok.lower():
            continue
        kept.append(tok)
    return route_with_hash(" ".join(kept))


def remove_job_keywords(route_body: str) -> str:
    remove_names = {"sp", "opt", "optfreq", "freq", "counterpoise"}
    kept: List[str] = []
    for tok in split_route_tokens(route_body):
        if _route_keyword_name(tok) in remove_names:
            continue
        kept.append(tok)
    return " ".join(kept)


def append_unique(route_body: str, keyword: str, pattern: str) -> str:
    body = strip_route_prefix(route_body)
    if re.search(pattern, body, flags=re.IGNORECASE):
        return body
    return (body + " " + keyword).strip()


def replace_or_add_method_basis(route_body: str, method: Optional[str], basis: Optional[str]) -> str:
    body = strip_route_prefix(route_body)
    if not method and not basis:
        return body
    if not method or not basis:
        raise ValueError("Both method and basis are required when overriding method/basis.")
    new_mb = f"{method}/{basis}"
    tokens = split_route_tokens(body)
    out: List[str] = []
    replaced = False
    for tok in tokens:
        if "/" in tok and not tok.lower().startswith("iop("):
            out.append(new_mb)
            replaced = True
        else:
            out.append(tok)
    if not replaced:
        out.insert(0, new_mb)
    return " ".join(out)


def parse_link0(lines: Iterable[str]) -> Dict[str, str]:
    link0: Dict[str, str] = {}
    for line in lines:
        if not line.strip().startswith("%"):
            continue
        if "=" in line:
            key, val = line.strip().split("=", 1)
            link0[key.lower()] = val.strip()
    return link0


def normalize_symbol(symbol: str) -> str:
    symbol = re.sub(r"\(.*\)", "", symbol.strip())
    if symbol.lower() == "bq":
        return "Bq"
    if symbol.upper() == "X":
        return "X"
    return symbol[0].upper() + symbol[1:].lower()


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
                if not lines[j].strip():
                    break
                if lines[j].lstrip().startswith("#"):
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
        raise ValueError(f"No Cartesian coordinates were found in Gaussian input {path}.")
    return MoleculeData(
        name=sanitize_name(path.stem),
        atoms=atoms,
        charge=charge,
        multiplicity=mult,
        route=route,
        link0=link0,
        title=title,
        post_text=post_text,
    )


def parse_xyz(path: Path) -> MoleculeData:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) < 2:
        raise ValueError(f"XYZ file too short: {path}")
    try:
        nat = int(lines[0].split()[0])
    except Exception as exc:
        raise ValueError(f"First line of XYZ must be atom count: {path}") from exc
    title = lines[1].strip() or path.stem
    atoms: List[Atom] = []
    for idx, line in enumerate(lines[2:2 + nat], start=1):
        parts = line.split()
        if len(parts) < 4:
            raise ValueError(f"Bad XYZ coordinate line: {line}")
        sym = normalize_symbol(parts[0])
        if sym not in SYMBOL_TO_Z:
            raise ValueError(f"Unsupported atom symbol '{parts[0]}' in {path}.")
        atoms.append(Atom(sym, float(parts[1]), float(parts[2]), float(parts[3]), idx))
    return MoleculeData(name=sanitize_name(path.stem), atoms=atoms, title=title)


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
                    atoms.append(Atom("X", x, y, z, idx))
                    idx += 1
                elif 0 < atomic_num < len(ELEMENT_SYMBOLS):
                    atoms.append(Atom(ELEMENT_SYMBOLS[atomic_num], x, y, z, idx))
                    idx += 1
            j += 1
        if atoms:
            blocks.append(atoms)
    return blocks


def extract_route_from_output(text: str) -> str:
    candidates: List[str] = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("#"):
            continue
        block = [line.strip()]
        for j in range(i + 1, len(lines)):
            if not lines[j].strip() or lines[j].lstrip().startswith("#"):
                break
            block.append(lines[j].strip())
        route = " ".join(block)
        body = strip_route_prefix(route)
        if re.match(r"^\d+/", body):
            continue
        if "/" in body or re.search(r"\b(opt|freq|sp|td|tda|counterpoise)\b", body, re.IGNORECASE):
            candidates.append(route)
    return candidates[0] if candidates else ""


def parse_charge_mult_from_output(text: str) -> Tuple[int, int]:
    matches = re.findall(r"Charge\s*=\s*([-+]?\d+)\s+Multiplicity\s*=\s*(\d+)", text)
    if matches:
        if re.search(r"Counterpoise\s*=\s*\d+", text, flags=re.IGNORECASE):
            ch, mult = matches[0]
        else:
            ch, mult = matches[-1]
        return int(ch), int(mult)
    return 0, 1


def parse_gaussian_output(path: Path) -> MoleculeData:
    text = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    blocks = (
        parse_orientation_blocks(text, "Standard orientation")
        or parse_orientation_blocks(text, "Input orientation")
        or parse_orientation_blocks(text, "Z-Matrix orientation")
    )
    if not blocks:
        raise ValueError(f"No usable geometry found in Gaussian output {path}.")
    charge, mult = parse_charge_mult_from_output(text)
    return MoleculeData(
        name=sanitize_name(path.stem),
        atoms=blocks[-1],
        charge=charge,
        multiplicity=mult,
        route=extract_route_from_output(text),
        link0=parse_link0(text.splitlines()),
        title=f"{path.stem} final geometry from Gaussian output",
    )


def read_molecule(path_text: str) -> MoleculeData:
    path = Path(path_text)
    if not path.exists():
        raise FileNotFoundError(path)
    suffix = path.suffix.lower()
    if suffix == ".xyz":
        return parse_xyz(path)
    if suffix in {".com", ".gjf"}:
        return parse_gaussian_input(path)
    if suffix in {".log", ".out"}:
        return parse_gaussian_output(path)
    raise ValueError(f"Unsupported file type for {path}. Use .xyz, .com/.gjf, .log/.out.")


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
            seen.add(i)
            out.append(i)
    return out


def parse_fragment_specs(
    fragment_ranges: Optional[Sequence[str]],
    fragment_files: Optional[Sequence[str]],
    frag_charges: Optional[Sequence[str]],
    frag_mults: Optional[Sequence[str]],
) -> Dict[str, FragmentSpec]:
    specs: Dict[str, FragmentSpec] = {}

    for item in fragment_ranges or []:
        if ":" in item:
            label, rng = item.split(":", 1)
        elif "=" in item:
            label, rng = item.split("=", 1)
        else:
            raise ValueError(f"Fragment range must look like A:1-10,15 or A=1-10. Got: {item}")
        label = sanitize_name(label.strip())
        spec = specs.get(label, FragmentSpec(label=label))
        spec.atom_indices = parse_range_list(rng)
        specs[label] = spec

    for item in fragment_files or []:
        if "=" not in item:
            raise ValueError(f"Fragment file must look like A=fragA.xyz. Got: {item}")
        label, fp = item.split("=", 1)
        label = sanitize_name(label.strip())
        spec = specs.get(label, FragmentSpec(label=label))
        spec.file_path = fp.strip()
        specs[label] = spec

    for item in frag_charges or []:
        if "=" not in item:
            raise ValueError(f"Fragment charge must look like A=0. Got: {item}")
        label, val = item.split("=", 1)
        label = sanitize_name(label.strip())
        spec = specs.get(label, FragmentSpec(label=label))
        spec.charge = int(val)
        specs[label] = spec

    for item in frag_mults or []:
        if "=" not in item:
            raise ValueError(f"Fragment multiplicity must look like A=1. Got: {item}")
        label, val = item.split("=", 1)
        label = sanitize_name(label.strip())
        spec = specs.get(label, FragmentSpec(label=label))
        spec.multiplicity = int(val)
        specs[label] = spec

    return specs


def format_ranges(indices: Sequence[int]) -> str:
    if not indices:
        return ""
    vals = sorted(set(indices))
    ranges: List[str] = []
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
    radii = {
        "H": 0.31, "C": 0.76, "N": 0.71, "O": 0.66, "F": 0.57,
        "P": 1.07, "S": 1.05, "Cl": 1.02, "Br": 1.20, "I": 1.39,
        "Si": 1.11,
    }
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
        ri = radii.get(ai.symbol, 0.85)
        for j in range(i + 1, n):
            aj = mol.atoms[j]
            rj = radii.get(aj.symbol, 0.85)
            dx, dy, dz = ai.x - aj.x, ai.y - aj.y, ai.z - aj.z
            d = math.sqrt(dx * dx + dy * dy + dz * dz)
            if d <= scale * (ri + rj):
                union(i, j)

    groups: Dict[int, List[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i + 1)
    return sorted(groups.values(), key=lambda g: min(g))


def fragment_formula(atoms: Sequence[Atom]) -> str:
    counts: Dict[str, int] = {}
    for a in atoms:
        counts[a.symbol] = counts.get(a.symbol, 0) + 1
    return "".join(f"{k}{counts[k]}" for k in sorted(counts))


def connectivity_signature(mol: MoleculeData, scale: float = 1.25) -> Tuple:
    """Approximate topology-sensitive connectivity signature.

    This is stronger than formula + bond-type counts: it builds an approximate
    graph from covalent-radius distances and performs a few rounds of
    Weisfeiler-Lehman-style neighborhood refinement.  It is still an
    approximation, not a full RDKit graph-isomorphism check.
    """
    radii = {
        "H": 0.31, "C": 0.76, "N": 0.71, "O": 0.66, "F": 0.57,
        "P": 1.07, "S": 1.05, "Cl": 1.02, "Br": 1.20, "I": 1.39,
        "Si": 1.11,
    }
    atoms = mol.atoms
    neigh: List[List[int]] = [[] for _ in atoms]
    for i, ai in enumerate(atoms):
        ri = radii.get(ai.symbol, 0.85)
        for j in range(i + 1, len(atoms)):
            aj = atoms[j]
            rj = radii.get(aj.symbol, 0.85)
            d = math.sqrt((ai.x - aj.x) ** 2 + (ai.y - aj.y) ** 2 + (ai.z - aj.z) ** 2)
            if d <= scale * (ri + rj):
                neigh[i].append(j)
                neigh[j].append(i)

    labels = [a.symbol for a in atoms]
    for _ in range(4):
        new_labels: List[str] = []
        for i, lab in enumerate(labels):
            env = ",".join(sorted(labels[j] for j in neigh[i]))
            new_labels.append(f"{lab}({env})")
        labels = new_labels

    node_sig = tuple(sorted(labels))
    edge_sig: List[Tuple[str, str]] = []
    for i, ns in enumerate(neigh):
        for j in ns:
            if i < j:
                edge_sig.append(tuple(sorted((labels[i], labels[j]))))
    return (mol.charge, mol.multiplicity, fragment_formula(atoms), node_sig, tuple(sorted(edge_sig)))


def atoms_from_indices(mol: MoleculeData, indices: Sequence[int]) -> List[Atom]:
    if not indices:
        raise ValueError("Empty atom index list.")
    n = len(mol.atoms)
    atoms: List[Atom] = []
    for new_idx, old_idx in enumerate(indices, start=1):
        if old_idx < 1 or old_idx > n:
            raise ValueError(f"Atom index {old_idx} is outside 1..{n}.")
        a = mol.atoms[old_idx - 1]
        atoms.append(Atom(a.symbol, a.x, a.y, a.z, new_idx))
    return atoms


def build_fragment_molecule_from_spec(spec: FragmentSpec, complex_mol: MoleculeData) -> MoleculeData:
    if spec.file_path:
        frag_mol = read_molecule(spec.file_path)
        frag_mol.charge = spec.charge
        frag_mol.multiplicity = spec.multiplicity
        frag_mol.name = spec.label
        return frag_mol
    if not spec.atom_indices:
        raise ValueError(f"Fragment {spec.label} has no atom range and no file.")
    return MoleculeData(
        name=spec.label,
        atoms=atoms_from_indices(complex_mol, spec.atom_indices),
        charge=spec.charge,
        multiplicity=spec.multiplicity,
        title=f"Fragment {spec.label} extracted from {complex_mol.name}",
        post_text="",
    )


def is_connectivity_line(line: str) -> bool:
    parts = line.split()
    return bool(parts and re.fullmatch(r"\d+", parts[0]))


def extract_leading_connectivity_block(post_text: str) -> Tuple[List[str], List[str]]:
    """Return (leading_connectivity_like_lines, remaining_lines).

    A Gaussian connectivity block appears immediately after coordinates and has
    lines whose first token is an atom index.  This helper removes a leading
    integer-indexed block even when it is not valid for the current molecule,
    which prevents dangling connectivity from template/full-complex post blocks.
    """
    lines = post_text.splitlines()
    start = 0
    while start < len(lines) and not lines[start].strip():
        start += 1
    if start >= len(lines) or not is_connectivity_line(lines[start]):
        return [], lines

    conn: List[str] = []
    i = start
    while i < len(lines) and lines[i].strip() and is_connectivity_line(lines[i]):
        conn.append(lines[i])
        i += 1
    remaining = lines[:start] + lines[i:]
    while remaining and not remaining[0].strip():
        remaining.pop(0)
    return conn, remaining


def extract_valid_connectivity_block(post_text: str, natoms: int) -> Tuple[bool, List[str], List[str]]:
    """Return (valid, connectivity_lines, remaining_lines).

    A valid block must contain exactly one leading connectivity line per atom,
    with first tokens 1, 2, ..., natoms.  A full-complex connectivity block must
    not be treated as valid for an extracted fragment with fewer atoms.
    """
    conn, remaining = extract_leading_connectivity_block(post_text)
    if not conn:
        return False, [], post_text.splitlines()
    nums: List[int] = []
    for ln in conn:
        try:
            nums.append(int(ln.split()[0]))
        except Exception:
            return False, [], post_text.splitlines()
    valid = len(nums) == natoms and nums == list(range(1, natoms + 1))
    if not valid:
        return False, [], post_text.splitlines()
    return True, conn, remaining


def strip_connectivity_block(post_text: str, natoms: int) -> str:
    valid, _conn, remaining = extract_valid_connectivity_block(post_text, natoms)
    if valid:
        return "\n".join(remaining).strip("\n")
    # If a leading integer-indexed block is present but invalid for this molecule,
    # remove it when geom=connectivity is not being used.  This avoids writing a
    # dangling full-complex connectivity block into extracted fragment inputs.
    conn_like, rem_like = extract_leading_connectivity_block(post_text)
    if conn_like:
        return "\n".join(rem_like).strip("\n")
    return post_text.strip("\n")


def join_post_sections(*sections: str) -> str:
    return "\n\n".join(s.strip("\n") for s in sections if s and s.strip()).strip("\n")


def finalize_route_and_post(
    route: str,
    mol: MoleculeData,
    extra_post: str,
    notes: List[str],
    context: str,
) -> Tuple[str, str]:
    """Clean geom=connectivity consistently with the combined post block.

    The combined block is mol.post_text + template/SCRF post text.  This matters
    because a connectivity block may come from either the molecule file or a
    template.  If geom=connectivity is removed, any leading connectivity-like
    block is removed too so Gaussian does not read unexpected dangling lines.
    """
    route_clean = route_with_hash(route)
    combined_post = join_post_sections(mol.post_text or "", extra_post or "")
    has_geom_conn = route_has_geom_connectivity(route_clean)
    valid_conn, _conn, _remaining = extract_valid_connectivity_block(combined_post, len(mol.atoms))

    if has_geom_conn and valid_conn:
        notes.append(f"{context}: kept geom=connectivity because a valid connectivity block is present.")
        return route_clean, combined_post

    if has_geom_conn and not valid_conn:
        route_clean = remove_geom_connectivity(route_clean)
        notes.append(
            f"{context}: removed geom=connectivity because no valid connectivity block is present after the coordinates."
        )
        return route_clean, strip_connectivity_block(combined_post, len(mol.atoms))

    if (not has_geom_conn) and extract_leading_connectivity_block(combined_post)[0]:
        notes.append(
            f"{context}: removed dangling connectivity block because the generated route does not use geom=connectivity."
        )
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


def make_route(
    base_route: str,
    method: Optional[str],
    basis: Optional[str],
    job: str,
    solvent: Optional[str],
    scrf_model: str,
    eps: Optional[float],
    extra_keywords: Optional[Sequence[str]] = None,
    counterpoise_n: Optional[int] = None,
) -> Tuple[str, str]:
    body = remove_job_keywords(base_route or "")
    if (method is None) ^ (basis is None):
        raise ValueError("Both --method and --basis are required when overriding method/basis.")
    if not body.strip() and not (method and basis):
        raise ValueError("No route/method-basis found. Provide --method and --basis, or use a Gaussian input/template containing a route section.")
    body = replace_or_add_method_basis(body, method, basis)
    if not body.strip():
        raise ValueError("Gaussian route became empty; provide --method and --basis.")
    if job:
        body = append_unique(body, job, rf"\b{re.escape(job.lower())}\b")
    if counterpoise_n is not None:
        body = append_unique(body, f"Counterpoise={counterpoise_n}", r"\bcounterpoise\b")

    scrf, scrf_post = build_scrf(solvent, scrf_model, eps)
    if scrf:
        tokens = [t for t in split_route_tokens(body) if not re.match(r"^scrf\b", t, flags=re.IGNORECASE)]
        body = " ".join(tokens + [scrf])

    for kw in extra_keywords or []:
        kw = str(kw).strip()
        if kw:
            body = append_unique(body, kw, re.escape(kw))
    return route_with_hash(body), scrf_post


def format_atom_line(atom: Atom, fragment: Optional[int] = None) -> str:
    if fragment is None:
        return f"{atom.symbol:<3} {atom.x:>16.8f} {atom.y:>16.8f} {atom.z:>16.8f}"
    return f"{atom.symbol}(Fragment={fragment}) {atom.x:>16.8f} {atom.y:>16.8f} {atom.z:>16.8f}"


def ensure_can_write(path: Path, force: bool) -> None:
    if path.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite existing file {path}. Use --force to overwrite.")


def _finish_lines(lines: List[str]) -> str:
    while len(lines) >= 2 and lines[-1] == "" and lines[-2] == "":
        lines.pop()
    lines.append("")
    return "\n".join(lines)


def write_gaussian_input(
    path: Path,
    mol: MoleculeData,
    route: str,
    job_title: str,
    chk_name: Optional[str],
    mem: str,
    nproc: int,
    post_text: str = "",
    overwrite: bool = False,
) -> None:
    lines: List[str] = []
    if chk_name:
        lines.append(f"%chk={chk_name}")
    if mem:
        lines.append(f"%mem={mem}")
    if nproc:
        lines.append(f"%nprocshared={nproc}")
    lines.append(route_with_hash(route))
    lines.append("")
    lines.append(job_title)
    lines.append("")
    lines.append(f"{mol.charge} {mol.multiplicity}")
    for atom in mol.atoms:
        lines.append(format_atom_line(atom))
    lines.append("")
    if post_text.strip():
        lines.append(post_text.strip("\n"))
        lines.append("")
    ensure_can_write(path, overwrite)
    path.write_text(_finish_lines(lines), encoding="utf-8")


def validate_fragment_coverage_for_counterpoise(mol: MoleculeData, fragments: Sequence[FragmentSpec]) -> Dict[int, int]:
    atom_to_frag: Dict[int, int] = {}
    n = len(mol.atoms)
    for frag_id, spec in enumerate(fragments, start=1):
        if spec.file_path:
            raise ValueError("Counterpoise mode requires atom ranges from the complex, not separate fragment files.")
        if not spec.atom_indices:
            raise ValueError(f"Counterpoise fragment {spec.label} has no atom indices.")
        for idx in spec.atom_indices:
            if idx < 1 or idx > n:
                raise ValueError(f"Fragment {spec.label} atom index {idx} is outside 1..{n}.")
            if idx in atom_to_frag:
                raise ValueError(f"Atom {idx} appears in more than one fragment.")
            atom_to_frag[idx] = frag_id
    missing = [i for i in range(1, n + 1) if i not in atom_to_frag]
    if missing:
        raise ValueError(f"Counterpoise requires every atom in exactly one fragment. Missing atoms: {format_ranges(missing)}")
    return atom_to_frag


def write_counterpoise_input(
    path: Path,
    mol: MoleculeData,
    fragments: Sequence[FragmentSpec],
    route: str,
    job_title: str,
    chk_name: Optional[str],
    mem: str,
    nproc: int,
    post_text: str = "",
    overwrite: bool = False,
) -> None:
    atom_to_frag = validate_fragment_coverage_for_counterpoise(mol, fragments)
    lines: List[str] = []
    if chk_name:
        lines.append(f"%chk={chk_name}")
    if mem:
        lines.append(f"%mem={mem}")
    if nproc:
        lines.append(f"%nprocshared={nproc}")
    lines.append(route_with_hash(route))
    lines.append("")
    lines.append(job_title)
    lines.append("")
    charge_mult = [str(mol.charge), str(mol.multiplicity)]
    for frag in fragments:
        charge_mult.extend([str(frag.charge), str(frag.multiplicity)])
    lines.append(" ".join(charge_mult))
    for idx, atom in enumerate(mol.atoms, start=1):
        lines.append(format_atom_line(atom, atom_to_frag[idx]))
    lines.append("")
    if post_text.strip():
        lines.append(post_text.strip("\n"))
        lines.append("")
    ensure_can_write(path, overwrite)
    path.write_text(_finish_lines(lines), encoding="utf-8")


def job_from_mode(mode: str, thermo: str, freq_fragments_only: bool, role: str) -> str:
    needs_freq = thermo in {"zpe", "enthalpy", "gibbs", "all"}

    if mode == "same-geometry":
        # Fragment SP at extracted complex geometry; fragment frequencies are
        # not meaningful because extracted fragments are not stationary points.
        return "Opt Freq" if (needs_freq and role == "complex") else "SP"

    if mode == "complex-opt-fragment-sp":
        if role == "complex":
            return "Opt Freq" if needs_freq else "Opt"
        return "SP"

    if role == "fragment" and freq_fragments_only:
        return "Opt Freq"
    if needs_freq:
        return "Opt Freq"
    return "Opt"


def exact_geometry_key(mol: MoleculeData) -> Tuple:
    return (
        mol.charge,
        mol.multiplicity,
        tuple((a.symbol, round(a.x, 8), round(a.y, 8), round(a.z, 8)) for a in mol.atoms),
    )


def write_summary(
    path: Path,
    manifest: WorkflowManifest,
    complex_mol: MoleculeData,
    fragments: Sequence[FragmentSpec],
    dry_run: bool,
    force: bool,
) -> str:
    lines: List[str] = []
    lines.append("========================================================================")
    lines.append("DELTA-E / INTERACTION ENERGY WORKFLOW")
    lines.append("========================================================================")
    lines.append(f"Definition : {manifest.definition}")
    lines.append(f"Mode       : {manifest.mode}")
    lines.append(f"Thermo     : {manifest.thermo}")
    lines.append(f"Complex    : {manifest.complex_source}")
    lines.append("")
    lines.append("Fragments")
    lines.append("------------------------------------------------------------------------")
    for spec in fragments:
        src = spec.file_path if spec.file_path else f"atoms {format_ranges(spec.atom_indices)}"
        lines.append(f"- {spec.label}: {src}; q/m {spec.charge} {spec.multiplicity}")
    lines.append("")
    lines.append("Planned jobs")
    lines.append("------------------------------------------------------------------------")
    for job in manifest.jobs:
        lines.append(f"- {job.role} {job.label}: {job.file}")
        lines.append(f"  job: {job.job}; q/m: {job.charge} {job.multiplicity}; factor: {job.factor}")
        lines.append(f"  route: {job.route}")
        for note in job.notes:
            lines.append(f"  note: {note}")
    lines.append("")
    lines.append("Notes")
    lines.append("------------------------------------------------------------------------")
    for note in manifest.notes:
        lines.append(f"- {note}")
    if not manifest.notes:
        lines.append("- None")
    lines.append("")
    lines.append("Next steps")
    lines.append("------------------------------------------------------------------------")
    for step in manifest.next_steps:
        lines.append(f"- {step}")
    if not manifest.next_steps:
        lines.append("- None")
    lines.append("")
    if dry_run:
        lines.append("Dry run")
        lines.append("------------------------------------------------------------------------")
        lines.append("No files written because --write was not used.")
    text = "\n".join(lines) + "\n"
    if not dry_run:
        ensure_can_write(path, force)
        path.write_text(text, encoding="utf-8")
    return text


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Prepare Gaussian inputs for complex/fragment DeltaE workflows.",
        formatter_class=argparse.RawTextHelpFormatter,
    )

    src = parser.add_argument_group("Source geometry")
    src.add_argument("--complex-input", help="Complex structure/input file (.xyz/.com/.gjf).")
    src.add_argument("--complex-output", help="Gaussian output/log for optimized complex; final geometry will be used.")
    src.add_argument("--template-input", help="Gaussian input template whose route/post blocks should be reused.")

    frag = parser.add_argument_group("Fragment definition")
    frag.add_argument("--fragment", action="append", help="Fragment atom range, e.g. A:1-40 or B:41-56,78,80-86. Repeatable.")
    frag.add_argument("--fragment-file", action="append", help="Separate fragment file, e.g. A=fragA.xyz. Repeatable.")
    frag.add_argument("--fragment-charge", action="append", help="Fragment charge, e.g. A=0. Repeatable.")
    frag.add_argument("--fragment-multiplicity", action="append", help="Fragment multiplicity, e.g. A=1. Repeatable.")
    frag.add_argument("--auto-detect-fragments", action="store_true", help="Propose disconnected fragments by simple distance connectivity.")
    frag.add_argument("--confirm-fragments", action="store_true", help="Confirm that supplied/auto-detected fragments are intentional.")

    calc = parser.add_argument_group("Calculation setup")
    calc.add_argument("--mode", choices=["optimized-fragments", "same-geometry", "complex-opt-fragment-sp", "counterpoise"], default="same-geometry")
    calc.add_argument("--bsse", action="store_true", help="Alias for --mode counterpoise. Never used unless explicitly requested.")
    calc.add_argument("--counterpoise", action="store_true", help="Alias for --mode counterpoise.")
    calc.add_argument("--method", help="Functional/method, e.g. wB97XD, M062X.")
    calc.add_argument("--basis", help="Basis, e.g. 6-31G(d,p), def2SVP, Gen/GenECP via template.")
    calc.add_argument("--solvent", help="Named solvent. Omit/none/gas for gas phase.")
    calc.add_argument("--scrf-model", default="IEFPCM", help="IEFPCM, PCM, CPCM, SMD. Default: IEFPCM.")
    calc.add_argument("--eps", type=float, help="Use SCRF=(model,Read) with Eps=<value>.")
    calc.add_argument("--extra-keyword", action="append", default=[], help="Extra Gaussian route keyword. Repeatable.")
    calc.add_argument("--complex-charge", type=int, default=None)
    calc.add_argument("--complex-multiplicity", type=int, default=None)
    calc.add_argument("--mem", default="24GB")
    calc.add_argument("--nprocshared", type=int, default=max(1, min(8, os.cpu_count() or 1)))
    calc.add_argument("--no-deduplicate-identical-fragments", action="store_true")
    calc.add_argument("--deduplicate-sp-exact", action="store_true")

    thermo = parser.add_argument_group("Thermochemistry / frequency policy")
    thermo.add_argument("--thermo", choices=["none", "zpe", "enthalpy", "gibbs", "all"], default="none")
    thermo.add_argument("--freq-fragments-only", action="store_true")

    outg = parser.add_argument_group("Output")
    outg.add_argument("--output-prefix")
    outg.add_argument("--write", action="store_true")
    outg.add_argument("--summary")
    outg.add_argument("--manifest-json")
    outg.add_argument("--force", action="store_true", help="Overwrite files and allow unconfirmed explicit fragments. Does not allow one-fragment auto-detection.")

    args = parser.parse_args(argv)

    if args.bsse or args.counterpoise:
        args.mode = "counterpoise"
    if not args.complex_input and not args.complex_output:
        raise ValueError("Provide --complex-input or --complex-output.")

    complex_source = args.complex_output or args.complex_input
    complex_mol = read_molecule(complex_source)
    if args.complex_charge is not None:
        complex_mol.charge = args.complex_charge
    if args.complex_multiplicity is not None:
        complex_mol.multiplicity = args.complex_multiplicity

    template = read_molecule(args.template_input) if args.template_input else None
    base_route = template.route if template and template.route else complex_mol.route
    base_post = template.post_text if template and template.post_text else ""

    base = sanitize_name(args.output_prefix or complex_mol.name)
    summary_path = Path(args.summary or f"{base}_deltaE_workflow_summary.txt")
    manifest_path = Path(args.manifest_json or f"{base}_deltaE_manifest.json")

    notes: List[str] = []
    next_steps: List[str] = []

    specs = parse_fragment_specs(args.fragment, args.fragment_file, args.fragment_charge, args.fragment_multiplicity)
    auto_detected = False
    if not specs and args.auto_detect_fragments:
        auto_detected = True
        groups = infer_fragments_by_distance(complex_mol)
        if len(groups) <= 1:
            notes.append(
                "Auto-detection found only one fragment. This is unsafe for DeltaE/interaction-energy work and often means a stacked or close-contact complex was merged by the distance rule. Provide explicit fragment atom lists, including non-contiguous lists if needed."
            )
            if args.write:
                raise ValueError(
                    "Auto-detection found only one fragment; refusing to write production inputs. Provide explicit --fragment definitions such as --fragment 'frag1:2-12,18' --fragment 'frag2:1,13-17,19-24'."
                )
        for i, group in enumerate(groups, start=1):
            label = f"frag{i}"
            specs[label] = FragmentSpec(label=label, atom_indices=group)
        notes.append("Fragments were auto-detected by simple distance connectivity; user confirmation is required before production use.")

    if not specs:
        raise ValueError("No fragments were specified. Provide --fragment/--fragment-file or use --auto-detect-fragments for a proposal.")

    if not args.confirm_fragments and not args.force:
        notes.append("Fragment definitions have not been explicitly confirmed. Use --confirm-fragments after checking atom ranges, or --force.")
        if args.write:
            raise ValueError("Refusing to write production inputs until fragments are confirmed. Use --confirm-fragments or --force.")

    fragments = list(specs.values())
    if auto_detected and len(fragments) <= 1 and args.write:
        raise ValueError("Auto-detection produced only one fragment; explicit fragment definitions are required.")

    if args.mode in {"same-geometry", "complex-opt-fragment-sp"}:
        notes.append("Fragment single-point jobs are not deduplicated by connectivity by default because identical molecules can have different conformations/geometries inside the complex.")

    if args.mode != "counterpoise":
        notes.append("BSSE/counterpoise correction is not included by default. Use --mode counterpoise, --bsse, or --counterpoise only when the user explicitly requests it.")
    else:
        notes.append("Counterpoise/BSSE correction was explicitly requested. A Gaussian Counterpoise=N input will be prepared.")

    if args.thermo != "none":
        notes.append("Thermochemistry requested. DeltaG/DeltaH/ZPE require frequency calculations consistently for all stationary species used in the thermochemical cycle.")
        if args.mode == "same-geometry":
            notes.append("Warning: same-geometry fragment frequencies are generally not meaningful because extracted fragments are not stationary points. Only the complex job is upgraded to Opt Freq.")
        if args.mode == "complex-opt-fragment-sp":
            notes.append("Warning: complex-opt-fragment-sp with thermochemistry gives an Opt Freq complex but fragment SP energies only. This is not a complete DeltaG/DeltaH cycle for isolated fragments.")
    if args.freq_fragments_only and args.thermo in {"zpe", "enthalpy", "gibbs", "all"}:
        notes.append("Warning: --freq-fragments-only is not sufficient for a thermochemical Delta value because the complex also needs frequency corrections.")

    manifest = WorkflowManifest(
        workflow="complex_fragment_deltaE",
        definition="DeltaE = E(complex) - sum_i E(fragment_i)",
        complex_source=str(complex_source),
        mode=args.mode,
        thermo=args.thermo,
        counterpoise=(args.mode == "counterpoise"),
        notes=notes,
    )
    written_files: List[str] = []

    if args.mode == "counterpoise":
        cp_route, scrf_post = make_route(
            base_route=base_route,
            method=args.method,
            basis=args.basis,
            job="SP",
            solvent=args.solvent,
            scrf_model=args.scrf_model,
            eps=args.eps,
            extra_keywords=args.extra_keyword,
            counterpoise_n=len(fragments),
        )
        # For counterpoise, the source complex post block is used only when it is compatible
        # with the route. If geom=connectivity is absent or invalid, dangling connectivity is stripped.
        cp_route, cp_post = finalize_route_and_post(cp_route, complex_mol, join_post_sections(base_post, scrf_post), notes, "counterpoise complex")
        out_file = Path(f"{base}_counterpoise.com")
        title = f"{base} Counterpoise={len(fragments)} interaction-energy input"
        if args.write:
            write_counterpoise_input(out_file, complex_mol, fragments, cp_route, title, f"{base}_counterpoise.chk", args.mem, args.nprocshared, post_text=cp_post, overwrite=args.force)
            written_files.append(str(out_file))
        manifest.jobs.append(WrittenJob(
            role="counterpoise_complex",
            label="complex",
            file=str(out_file),
            job="Counterpoise SP",
            charge=complex_mol.charge,
            multiplicity=complex_mol.multiplicity,
            route=cp_route,
            notes=["Gaussian Counterpoise=N input. Fragment labels are written on every atom."],
        ))
        next_steps.append("Run the counterpoise Gaussian input. Later parse the Gaussian counterpoise/BSSE energy output directly.")

    else:
        complex_job = job_from_mode(args.mode, args.thermo, args.freq_fragments_only, "complex")
        complex_route, scrf_post = make_route(
            base_route=base_route,
            method=args.method,
            basis=args.basis,
            job=complex_job,
            solvent=args.solvent,
            scrf_model=args.scrf_model,
            eps=args.eps,
            extra_keywords=args.extra_keyword,
        )
        complex_route, complex_post = finalize_route_and_post(complex_route, complex_mol, join_post_sections(base_post, scrf_post), notes, "complex job")
        complex_suffix = "complex_sp" if complex_job == "SP" else "complex_opt"
        out_file = Path(f"{base}_deltaE_{complex_suffix}.com")
        if args.write:
            write_gaussian_input(out_file, complex_mol, complex_route, f"{base} {complex_job} for DeltaE complex", f"{base}_{complex_suffix}.chk", args.mem, args.nprocshared, post_text=complex_post, overwrite=args.force)
            written_files.append(str(out_file))
        manifest.jobs.append(WrittenJob(
            role="complex",
            label="complex",
            file=str(out_file),
            job=complex_job,
            charge=complex_mol.charge,
            multiplicity=complex_mol.multiplicity,
            route=complex_route,
        ))

        frag_jobs_to_write: List[Tuple[FragmentSpec, MoleculeData, int, str, str]] = []
        if args.mode in {"same-geometry", "complex-opt-fragment-sp"} and args.deduplicate_sp_exact:
            seen_exact: Dict[Tuple, int] = {}
            for spec in fragments:
                fm = build_fragment_molecule_from_spec(spec, complex_mol)
                key = exact_geometry_key(fm)
                if key in seen_exact:
                    seen_exact[key] += 1
                else:
                    seen_exact[key] = 1
                    frag_jobs_to_write.append((spec, fm, 1, "SP", "exact-geometry SP representative"))
            # Update factors after counting
            for idx, (spec, fm, _factor, job, note) in enumerate(frag_jobs_to_write):
                frag_jobs_to_write[idx] = (spec, fm, seen_exact[exact_geometry_key(fm)], job, note)
        elif args.mode == "optimized-fragments" and not args.no_deduplicate_identical_fragments:
            seen_conn: Dict[Tuple, int] = {}
            reps: Dict[Tuple, Tuple[FragmentSpec, MoleculeData]] = {}
            for spec in fragments:
                fm = build_fragment_molecule_from_spec(spec, complex_mol)
                key = connectivity_signature(fm)
                seen_conn[key] = seen_conn.get(key, 0) + 1
                reps.setdefault(key, (spec, fm))
            for key, (spec, fm) in reps.items():
                frag_jobs_to_write.append((spec, fm, seen_conn[key], job_from_mode(args.mode, args.thermo, args.freq_fragments_only, "fragment"), "optimized-fragment connectivity representative"))
        else:
            for spec in fragments:
                fm = build_fragment_molecule_from_spec(spec, complex_mol)
                frag_jobs_to_write.append((spec, fm, 1, job_from_mode(args.mode, args.thermo, args.freq_fragments_only, "fragment"), ""))

        for spec, fm, factor, frag_job, rep_note in frag_jobs_to_write:
            frag_route, frag_scrf_post = make_route(
                base_route=base_route,
                method=args.method,
                basis=args.basis,
                job=frag_job,
                solvent=args.solvent,
                scrf_model=args.scrf_model,
                eps=args.eps,
                extra_keywords=args.extra_keyword,
            )
            # Extracted fragments have no valid inherited connectivity block, so geom=connectivity
            # is automatically removed for them if it came from the complex route.
            frag_route, frag_post = finalize_route_and_post(frag_route, fm, join_post_sections(base_post, frag_scrf_post), notes, f"fragment {spec.label}")
            suffix = "sp" if frag_job == "SP" else "opt"
            frag_file = Path(f"{base}_deltaE_{spec.label}_{suffix}.com")
            if args.write:
                write_gaussian_input(frag_file, fm, frag_route, f"{base} fragment {spec.label} {frag_job} for DeltaE", f"{base}_{spec.label}_{suffix}.chk", args.mem, args.nprocshared, post_text=frag_post, overwrite=args.force)
                written_files.append(str(frag_file))
            job_notes: List[str] = []
            if spec.atom_indices:
                job_notes.append(f"Fragment atom range from complex: {format_ranges(spec.atom_indices)}.")
            if rep_note:
                job_notes.append(rep_note)
            if factor > 1:
                job_notes.append(f"Representative fragment calculation; multiply this energy by factor {factor} in final analysis.")
            manifest.jobs.append(WrittenJob(
                role="fragment",
                label=spec.label,
                file=str(frag_file),
                job=frag_job,
                charge=fm.charge,
                multiplicity=fm.multiplicity,
                route=frag_route,
                factor=factor,
                notes=job_notes,
            ))

        if args.mode == "same-geometry":
            next_steps.append("Run the complex SP and fragment SP jobs extracted from the same complex geometry.")
            next_steps.append("Later compute interaction DeltaE = E_complex_at_complex_geometry - sum(E_fragment_at_complex_geometry).")
        elif args.mode == "complex-opt-fragment-sp":
            next_steps.append("Run the complex optimization and fragment SP jobs. For strict optimized-complex fragment SP, rerun with --complex-output after the complex optimization finishes.")
        elif args.mode == "optimized-fragments":
            next_steps.append("Run the complex and fragment optimization jobs. Later compute DeltaE using optimized complex and optimized isolated-fragment energies.")

    manifest.next_steps = next_steps

    summary_text = write_summary(summary_path, manifest, complex_mol, fragments, dry_run=(not args.write), force=args.force)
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
