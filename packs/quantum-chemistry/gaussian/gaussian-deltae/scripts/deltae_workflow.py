#!/usr/bin/env python3
"""deltae_workflow.py -- the Gaussian inputs of a complex/fragment energy difference,
DeltaE = E(complex) - sum_i factor_i * E(fragment_i): the complex job and one job per fragment (or one
Counterpoise=N job), a summary and the manifest gaussian-deltae-analysis reads. It never runs Gaussian.

The complex comes from an .xyz (molio), a .com (gaussian-input-builder's read_gaussian_input, its atoms by molio, the
options of each atom such as Iso=2 kept) or a log (gaussian-parse-output: the last geometry as given, its route, Link
0, charge and multiplicity); every input is written by gaussian_input.com_text. One route serves every job; only the
job word differs. The blocks after the atoms of every job are the template's, else the complex .com's; a connectivity
table is the molecule's own (the complex .com's, a fragment file's), else the template's, kept only where it fits.
An Opt Freq job whose route has IOp words is an Opt and a --Link1-- Freq step on its checkpoint that repeats them
(Gaussian passes no route IOp to the Freq step of Opt Freq). %mem and %nprocshared: the user's, else the
template's, then the complex source's (%nproc counts); none: --write stops."""

from __future__ import annotations

import argparse
import errno
import json
import math
import os
import re
import sys
from dataclasses import asdict, dataclass, field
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
sys.path.insert(0, str(skill_dir("gaussian-scan") / "scripts"))
import molio  # noqa: E402
from molio import elements, fmt_qc, fmt_xyz  # noqa: E402
from gaussian_input import (  # noqa: E402  (gaussian-input-builder: the text of a Gaussian input)
    com_text, has_scrf_read_lines, input_atoms, link0_lines, normalize_route_prefix, read_gaussian_input, remove_job_tokens,
    replace_method_basis, resources, split_post_blocks, split_route_tokens, strip_route_hash)
from parse_output import log_source  # noqa: E402  (gaussian-parse-output)
from scan_workflow import modredundant_line  # noqa: E402  (gaussian-scan: a line of an Opt=ModRedundant section)

# Covalent radii of the distance rule that finds the fragments and compares them; other elements 0.85 A.
RADII = {"H": 0.31, "C": 0.76, "N": 0.71, "O": 0.66, "F": 0.57, "P": 1.07, "S": 1.05, "Cl": 1.02, "Br": 1.20, "I": 1.39, "Si": 1.11}
# Job words a source route loses before the job of each input is added.
JOB_WORDS = [rf"{w}(?:[^a-z0-9_\-].*)?" for w in ("sp", "opt", "optfreq", "freq", "counterpoise")]
# An IOp word of a route: IOp(3/107=...), IOp=(...), or IOP alone before its parenthesized values.
IOP_WORD = re.compile(r"iop\s*(?:[(=]|$)", re.IGNORECASE)
# The Geom and Guess words the Freq step of a two-step job replaces with Geom=AllCheck Guess=Read.
GEOM_GUESS_WORD = re.compile(r"(?:geom|guess)\b", re.IGNORECASE)
GUESS_NOTE = ("Guess=Read of the source route is left out of every job that writes a new checkpoint, which holds no wavefunction "
              "to read (Gaussian stops with 'No data on chk file.').")
IOP_NOTE = ("IOp words in the route: each Opt Freq job is an Opt step and a --Link1-- Freq step on its checkpoint (Geom=AllCheck "
            "Guess=Read) that repeats them, because Gaussian passes no route IOp to the Freq step of Opt Freq.")


@dataclass
class Atom:
    symbol: str
    x: float
    y: float
    z: float
    index: int = 0
    options: str = ""  # the atom's options of a .com as written (Iso=2, ...), Fragment= left out


@dataclass
class MoleculeData:
    name: str
    atoms: List[Atom]
    charge: int = 0
    multiplicity: int = 1
    route: str = ""
    link0: Dict[str, str] = field(default_factory=dict)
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


# ----------------------------- the route -----------------------------

def _route_keyword_name(token: str) -> str:
    m = re.match(r"^([A-Za-z][A-Za-z0-9_-]*)", token.strip())
    return m.group(1).lower() if m else ""


def _is_geom_connectivity(token: str) -> bool:
    return _route_keyword_name(token) == "geom" and "connectivity" in token.lower()


def route_has_geom_connectivity(route_body: str) -> bool:
    return any(_is_geom_connectivity(tok) for tok in split_route_tokens(route_body))


def remove_geom_connectivity(route_body: str) -> str:
    return normalize_route_prefix(" ".join(tok for tok in split_route_tokens(route_body) if not _is_geom_connectivity(tok)))


def append_unique(route_body: str, keyword: str, pattern: str) -> str:
    body = strip_route_hash(route_body)
    if re.search(pattern, body, flags=re.IGNORECASE):
        return body
    return (body + " " + keyword).strip()


def has_iop_word(route: str) -> bool:
    return any(IOP_WORD.match(tok) for tok in split_route_tokens(route))


def without_guess_read(route: str) -> Tuple[str, bool]:
    """(the route without the Read option of its Guess word, whether it had one): Guess=Read and Guess(Read) go,
    Guess=(Read,Mix) becomes Guess=Mix."""
    out: List[str] = []
    found = False
    for tok in split_route_tokens(route):
        m = re.fullmatch(r"(guess)\s*(?:=\s*)?\(?\s*([^()]*?)\s*\)?", tok, re.IGNORECASE)
        if m and re.search(r"\bread\b", m.group(2), re.IGNORECASE):
            found = True
            rest = [o for o in re.split(r"[,\s]+", m.group(2)) if o and o.lower() != "read"]
            if rest:
                out.append(f"{m.group(1)}=" + (rest[0] if len(rest) == 1 else f"({','.join(rest)})"))
            continue
        out.append(tok)
    return " ".join(out), found


def freq_step_route(freq_route: str) -> str:
    """The route of the Freq step on the checkpoint of an Opt step: the Freq job's route (its IOp words, method,
    basis, solvent and extra words as in the Opt step's) with Geom=AllCheck Guess=Read for its Geom and Guess words."""
    tokens = [tok for tok in split_route_tokens(freq_route) if not GEOM_GUESS_WORD.match(tok)]
    return normalize_route_prefix(" ".join(tokens + ["Geom=AllCheck", "Guess=Read"]))


# ----------------------------- reading the structures -----------------------------

def atom_label(label: str, path: Path, what: str) -> Tuple[str, str]:
    """(element, options) of an atom label as written: the element symbol (any case), X or Bq, and the options in
    its parentheses (Iso=2, Spin=...) without Fragment=n, which the skill writes itself; anything else stops with
    `what`."""
    text = label.strip()
    m = re.match(r"^([^()]*)\((.*)\)$", text)
    sym, inner = (m.group(1), m.group(2)) if m else (re.sub(r"\(.*\)", "", text), "")
    if sym.lower() == "bq":
        sym = "Bq"
    else:
        sym = sym[:1].upper() + sym[1:].lower()
        if sym not in elements.SYMBOLS:
            raise ValueError(f"{what} '{label}' in {path}.")
    options = [o.strip() for o in inner.split(",") if o.strip() and not re.match(r"fragment\s*=", o.strip(), flags=re.IGNORECASE)]
    return sym, ",".join(options)


def written_label(atom: Atom, fragment: Optional[int] = None) -> str:
    """The label an input gets: the element and its options, with Fragment=n in a counterpoise input."""
    options = [o for o in atom.options.split(",") if o] + ([f"Fragment={fragment}"] if fragment is not None else [])
    return atom.symbol + (f"({','.join(options)})" if options else "")


def read_xyz(path: Path) -> MoleculeData:
    """The first frame of an .xyz: positions by molio, each label an element symbol (options in parentheses dropped)."""
    lines = molio.read_text(str(path)).splitlines()
    if len(lines) < 2:
        raise ValueError(f"XYZ file too short: {path}")
    try:
        nat = int(lines[0].split()[0])
    except (ValueError, IndexError) as exc:
        raise ValueError(f"First line of XYZ must be atom count: {path}") from exc
    labels = []
    for line in lines[2:2 + nat]:
        parts = line.split()
        if len(parts) < 4:
            raise ValueError(f"Bad XYZ coordinate line: {line}")
        labels.append(atom_label(parts[0], path, "Unsupported atom symbol")[0])
    frame = fmt_xyz.read("\n".join(lines), 1, str(path))
    atoms = [Atom(lab, a.x, a.y, a.z, k) for k, (lab, a) in enumerate(zip(labels, frame.atoms), 1)]
    return MoleculeData(name=sanitize_name(path.stem), atoms=atoms)


def read_com(path: Path) -> MoleculeData:
    """A Gaussian input: route, Link 0, charge and multiplicity (of a counterpoise or Guess=Fragment line the whole
    system's pair; the fragments' pairs are not read) and the blocks after the atoms by read_gaussian_input, the atoms
    by molio."""
    ginp = read_gaussian_input(path, fragments=True)
    cm, coords = ginp.charge_mult, ginp.coordinates
    if cm is None:
        raise ValueError(f"Could not find charge/multiplicity line in {path}.")
    if not coords:
        raise ValueError(f"No Cartesian coordinates were found in Gaussian input {path}.")
    what = "Unsupported or malformed atom symbol"
    for line in coords:
        atom_label(line.split()[0], path, what)
    atoms = []
    for k, (lab, x, y, z) in enumerate(input_atoms(ginp), 1):
        sym, options = atom_label(lab, path, what)
        atoms.append(Atom(sym, x, y, z, k, options))
    return MoleculeData(name=sanitize_name(path.stem), atoms=atoms, charge=cm[0], multiplicity=cm[1], route=ginp.route,
                        link0=dict(ginp.link0), post_text="\n\n".join(ginp.post_blocks))


def log_charge_mult(text: str, last: Optional[Tuple[int, int]]) -> Tuple[int, int]:
    """The log's last Charge = ... Multiplicity = ...; of a Counterpoise=N log the first (the whole complex's);
    none: 0 1."""
    if re.search(r"Counterpoise\s*=\s*\d+", text, flags=re.IGNORECASE):
        m = re.search(r"Charge\s*=\s*([-+]?\d+)\s+Multiplicity\s*=\s*(\d+)", text)
        if m:
            return int(m.group(1)), int(m.group(2))
    return last or (0, 1)


def read_log(path: Path) -> MoleculeData:
    """A finished Gaussian job by gaussian-parse-output: the last geometry as given, the route (its first route
    card), Link 0 and charge."""
    try:
        src = log_source(path)
    except ValueError as exc:
        raise ValueError(f"No usable geometry found in Gaussian output {path}.") from exc
    charge, mult = log_charge_mult(molio.read_text(str(path)), src.charge_mult)
    return MoleculeData(name=sanitize_name(path.stem), atoms=[Atom(s, x, y, z, k) for k, (s, x, y, z) in enumerate(src.atoms, 1)],
                        charge=charge, multiplicity=mult, route=src.route or "", link0=dict(src.link0))


def read_molecule(path_text: str) -> MoleculeData:
    path = Path(path_text)
    if not path.exists():
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(path))
    suffix = path.suffix.lower()
    if suffix == ".xyz":
        return read_xyz(path)
    if suffix in {".com", ".gjf"}:
        return read_com(path)
    if suffix in {".log", ".out"}:
        return read_log(path)
    raise ValueError(f"Unsupported file type for {path}. Use .xyz, .com/.gjf, .log/.out.")


# ----------------------------- the fragments -----------------------------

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


def bonded(a: Atom, b: Atom, scale: float = 1.25) -> bool:
    d = math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2)
    return d <= scale * (RADII.get(a.symbol, 0.85) + RADII.get(b.symbol, 0.85))


def infer_fragments_by_distance(mol: MoleculeData) -> List[List[int]]:
    n = len(mol.atoms)
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for i in range(n):
        for j in range(i + 1, n):
            if bonded(mol.atoms[i], mol.atoms[j]):
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[rj] = ri

    groups: Dict[int, List[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i + 1)
    return sorted(groups.values(), key=lambda g: min(g))


def fragment_formula(atoms: Sequence[Atom]) -> str:
    counts: Dict[str, int] = {}
    for a in atoms:
        counts[written_label(a)] = counts.get(written_label(a), 0) + 1
    return "".join(f"{k}{counts[k]}" for k in sorted(counts))


def connectivity_signature(mol: MoleculeData) -> Tuple:
    """Charge, multiplicity, formula and an approximate bond graph (the distance rule, four rounds of
    Weisfeiler-Lehman neighbourhood labels, each atom with its options): equal for identical molecules, not a full
    graph-isomorphism check."""
    atoms = mol.atoms
    neigh: List[List[int]] = [[] for _ in atoms]
    for i in range(len(atoms)):
        for j in range(i + 1, len(atoms)):
            if bonded(atoms[i], atoms[j]):
                neigh[i].append(j)
                neigh[j].append(i)

    labels = [written_label(a) for a in atoms]
    for _ in range(4):
        labels = [f"{lab}({','.join(sorted(labels[j] for j in neigh[i]))})" for i, lab in enumerate(labels)]

    node_sig = tuple(sorted(labels))
    edge_sig = [tuple(sorted((labels[i], labels[j]))) for i, ns in enumerate(neigh) for j in ns if i < j]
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
        atoms.append(Atom(a.symbol, a.x, a.y, a.z, new_idx, a.options))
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
    return MoleculeData(name=spec.label, atoms=atoms_from_indices(complex_mol, spec.atom_indices), charge=spec.charge,
                        multiplicity=spec.multiplicity)


# ----------------------------- the connectivity block -----------------------------

def is_connectivity_line(line: str) -> bool:
    parts = line.split()
    return bool(parts and re.fullmatch(r"\d+", parts[0]))


def extract_leading_connectivity_block(post_text: str) -> Tuple[List[str], List[str]]:
    """(the leading lines that start with an atom number, the other lines): such a block is taken off even when it
    does not fit the molecule, so no full-complex block reaches a fragment."""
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
    """(valid, block, other lines): valid is a leading connectivity table of the molecule by molio's
    fmt_qc.connectivity_table (one line per atom, numbered 1..natoms, each the atom then pairs of a neighbour in
    1..natoms and a bond order, a blank line after it)."""
    conn, remaining = extract_leading_connectivity_block(post_text)
    lines = post_text.splitlines()
    first = next((i for i, ln in enumerate(lines) if ln.strip()), len(lines))
    if not conn or fmt_qc.connectivity_table(lines[first:], natoms) is None:
        return False, [], lines
    return True, conn, remaining


def split_connectivity(post_text: str) -> Tuple[str, str]:
    """(the leading connectivity block, the other blocks) of the text after a molecule's atoms."""
    conn, remaining = extract_leading_connectivity_block(post_text)
    return "\n".join(conn), "\n".join(remaining).strip("\n")


def strip_connectivity_block(post_text: str, natoms: int) -> str:
    valid, _conn, remaining = extract_valid_connectivity_block(post_text, natoms)
    if valid:
        return "\n".join(remaining).strip("\n")
    conn_like, rem_like = extract_leading_connectivity_block(post_text)
    if conn_like:
        return "\n".join(rem_like).strip("\n")
    return post_text.strip("\n")


def join_post_sections(*sections: str) -> str:
    return "\n\n".join(s.strip("\n") for s in sections if s and s.strip()).strip("\n")


def finalize_route_and_post(route: str, natoms: int, combined_post: str, notes: List[str], context: str) -> Tuple[str, str]:
    """geom=connectivity only with a leading connectivity block that fits the molecule of natoms atoms (the
    molecule's own or the template's); without the keyword a leading connectivity block is taken off."""
    route_clean = normalize_route_prefix(route)
    has_geom_conn = route_has_geom_connectivity(route_clean)
    valid_conn, _conn, _remaining = extract_valid_connectivity_block(combined_post, natoms)

    if has_geom_conn and valid_conn:
        notes.append(f"{context}: kept geom=connectivity because a valid connectivity block is present.")
        return route_clean, combined_post

    if has_geom_conn and not valid_conn:
        route_clean = remove_geom_connectivity(route_clean)
        notes.append(f"{context}: removed geom=connectivity because no valid connectivity block is present after the coordinates.")
        return route_clean, strip_connectivity_block(combined_post, natoms)

    if (not has_geom_conn) and extract_leading_connectivity_block(combined_post)[0]:
        notes.append(f"{context}: removed dangling connectivity block because the generated route does not use geom=connectivity.")
        return route_clean, strip_connectivity_block(combined_post, natoms)

    return route_clean, combined_post


def without_scrf_read_blocks(post_text: str) -> Tuple[str, List[str]]:
    """(the blocks without the SCRF Read ones (Eps=, EpsInf=, Solvent...= lines), the SCRF Read blocks)."""
    blocks = split_post_blocks(post_text)
    scrf = [b for b in blocks if has_scrf_read_lines([b])]
    return "\n\n".join(b for b in blocks if not has_scrf_read_lines([b])), scrf


def route_has_modredundant(route: str) -> bool:
    return any(re.search(r"modredundant|addredundant", tok, re.IGNORECASE) for tok in split_route_tokens(route))


def without_modredundant_blocks(post_text: str) -> Tuple[str, List[str]]:
    """(the blocks without those made only of ModRedundant lines, the lines left out), by gaussian-scan's rule: every
    line of the block is a ModRedundant line and one of them names a type, an action or a '*'."""
    kept, dropped = [], []
    for block in split_post_blocks(post_text):
        kinds = [modredundant_line(ln) for ln in block.splitlines() if ln.strip()]
        if kinds and None not in kinds and any(kinds):
            dropped += [ln.strip() for ln in block.splitlines() if ln.strip()]
        else:
            kept.append(block)
    return "\n\n".join(kept), dropped


def center_number_basis_header(post_text: str) -> Optional[str]:
    """The first header of a basis or ECP section that names its atoms by center number ('1 2 3 0'), else None: a line
    of atom numbers ending in 0, first in its block or after a '****' line, followed by a line that starts with no
    number (a basis name or a shell)."""
    for block in split_post_blocks(post_text):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        for k, line in enumerate(lines[:-1]):
            words = line.split()
            if (k == 0 or lines[k - 1] == "****") and len(words) >= 2 and words[-1] == "0" \
                    and all(re.fullmatch(r"[1-9]\d*", w) for w in words[:-1]) and not re.fullmatch(r"[-+]?\d+", lines[k + 1].split()[0]):
                return line
    return None


# ----------------------------- the inputs -----------------------------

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
    """The route of one job: the source route without its job words, the method/basis, the job, the solvent, the
    extra keywords; and the SCRF Read block (Eps=) when --eps is given."""
    tokens = remove_job_tokens(split_route_tokens(base_route or ""), JOB_WORDS)
    if (method is None) ^ (basis is None):
        raise ValueError("Both --method and --basis are required when overriding method/basis.")
    if not tokens and not (method and basis):
        raise ValueError("No route/method-basis found. Provide --method and --basis, or use a Gaussian input/template containing a route section.")
    if method or basis:
        if not method or not basis:
            raise ValueError("Both method and basis are required when overriding method/basis.")
        tokens = replace_method_basis(tokens, method, basis)
    body = " ".join(tokens)
    if job:
        body = append_unique(body, job, rf"\b{re.escape(job.lower())}\b")
    if counterpoise_n is not None:
        body = append_unique(body, f"Counterpoise={counterpoise_n}", r"\bcounterpoise\b")

    scrf, scrf_post = build_scrf(solvent, scrf_model, eps)
    if scrf:
        body = " ".join([t for t in split_route_tokens(body) if not re.match(r"^scrf\b", t, flags=re.IGNORECASE)] + [scrf])

    for kw in extra_keywords or []:
        kw = str(kw).strip()
        if kw:
            body = append_unique(body, kw, re.escape(kw))
    return normalize_route_prefix(body), scrf_post


def ensure_can_write(path: Path, force: bool) -> None:
    if path.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite existing file {path}. Use --force to overwrite.")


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


def write_input(path: Path, mol: MoleculeData, route: str, title: str, chk: str, mem: str, nproc: str, post_text: str,
                overwrite: bool, fragments: Optional[Sequence[FragmentSpec]] = None,
                freq_step: Optional[Tuple[str, str]] = None) -> None:
    """One input by com_text, each atom with its options; with fragments the counterpoise form: every atom tagged
    (Fragment=n), the charge line the complex's pair and then one pair per fragment. freq_step (route, blocks): a
    second job step after --Link1-- on the same checkpoint, Geom=AllCheck (no title, charge or atoms)."""
    pairs: List[Tuple[int, int]] = []
    if fragments is None:
        atoms = [(written_label(a), a.x, a.y, a.z) for a in mol.atoms]
    else:
        atom_to_frag = validate_fragment_coverage_for_counterpoise(mol, fragments)
        atoms = [(written_label(a, atom_to_frag[k]), a.x, a.y, a.z) for k, a in enumerate(mol.atoms, 1)]
        pairs = [(f.charge, f.multiplicity) for f in fragments]
    link0 = link0_lines(None, chk, mem, nproc)
    text = com_text(link0, normalize_route_prefix(route), title, mol.charge, mol.multiplicity, atoms,
                    [post_text] if post_text.strip() else [], fragment_pairs=pairs)
    if freq_step:
        text += "--Link1--\n" + com_text(link0, freq_step[0], None, mol.charge, mol.multiplicity, [], [freq_step[1]] if freq_step[1].strip() else [])
    ensure_can_write(path, overwrite)
    path.write_text(text, encoding="utf-8")


def job_from_mode(mode: str, thermo: str, freq_fragments_only: bool, role: str) -> str:
    needs_freq = thermo in {"zpe", "enthalpy", "gibbs", "all"}
    if mode == "same-geometry":
        # fragments cut from the complex are no stationary points: only the complex gets frequencies
        return "Opt Freq" if (needs_freq and role == "complex") else "SP"
    if mode == "complex-opt-fragment-sp":
        if role == "complex":
            return "Opt Freq" if needs_freq else "Opt"
        return "SP"
    if role == "fragment" and freq_fragments_only:
        return "Opt Freq"
    return "Opt Freq" if needs_freq else "Opt"


def exact_geometry_key(mol: MoleculeData) -> Tuple:
    return (mol.charge, mol.multiplicity, tuple((written_label(a), round(a.x, 8), round(a.y, 8), round(a.z, 8)) for a in mol.atoms))


def write_summary(path: Path, manifest: WorkflowManifest, fragments: Sequence[FragmentSpec], dry_run: bool, force: bool) -> str:
    rule = "-" * 72
    lines = ["=" * 72, "DELTA-E / INTERACTION ENERGY WORKFLOW", "=" * 72,
             f"Definition : {manifest.definition}", f"Mode       : {manifest.mode}", f"Thermo     : {manifest.thermo}",
             f"Complex    : {manifest.complex_source}", "", "Fragments", rule]
    for spec in fragments:
        src = spec.file_path if spec.file_path else f"atoms {format_ranges(spec.atom_indices)}"
        lines.append(f"- {spec.label}: {src}; q/m {spec.charge} {spec.multiplicity}")
    lines += ["", "Planned jobs", rule]
    for job in manifest.jobs:
        lines.append(f"- {job.role} {job.label}: {job.file}")
        lines.append(f"  job: {job.job}; q/m: {job.charge} {job.multiplicity}; factor: {job.factor}")
        lines.append(f"  route: {job.route}")
        lines += [f"  note: {note}" for note in job.notes]
    lines += ["", "Notes", rule] + [f"- {note}" for note in manifest.notes] + ([] if manifest.notes else ["- None"])
    lines += ["", "Next steps", rule] + [f"- {step}" for step in manifest.next_steps] + ([] if manifest.next_steps else ["- None"])
    lines.append("")
    if dry_run:
        lines += ["Dry run", rule, "No files written because --write was not used."]
    text = "\n".join(lines) + "\n"
    if not dry_run:
        ensure_can_write(path, force)
        path.write_text(text, encoding="utf-8")
    return text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(allow_abbrev=False, description="Prepare Gaussian inputs for complex/fragment DeltaE workflows.",
                                     formatter_class=argparse.RawTextHelpFormatter)

    src = parser.add_argument_group("Source geometry")
    src.add_argument("--complex-input", help="Complex structure/input file (.xyz/.com/.gjf).")
    src.add_argument("--complex-output", help="Gaussian output/log for optimized complex; its last geometry as given will be used.")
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
    calc.add_argument("--mem", help="Memory of every job, e.g. 32GB. Default: the template's, then the complex source's %%mem; none: required with --write.")
    calc.add_argument("--nprocshared", type=int, help="Cores of every job. Default: the template's, then the complex source's %%nprocshared (%%nproc counts); none: required with --write.")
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
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)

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
    # A source whose route is a ModRedundant job loses its ModRedundant lines: no job here reads them (Gaussian would
    # take them for a basis or PCM section that follows).
    modred_notes: List[str] = []
    for mol, path in ((complex_mol, complex_source), (template, args.template_input)):
        if mol is not None and mol.post_text and route_has_modredundant(mol.route):
            kept, dropped = without_modredundant_blocks(mol.post_text)
            if dropped:
                mol.post_text = kept
                modred_notes.append(f"{path}: left out its ModRedundant lines, which no job here reads: " + "; ".join(dropped))
    blocks_mol, blocks_path = (template, args.template_input) if template and template.post_text else (complex_mol, complex_source)
    header = center_number_basis_header(blocks_mol.post_text)
    if header:
        raise ValueError(f"the basis set section of {blocks_path} gives its atoms by center number ('{header}'); give them by element "
                         "(such as 'O H 0') and run again.")
    # The blocks after the atoms of every job (Gen/GenECP basis, SCRF Read, ...): the template's, else the complex
    # .com's; a connectivity table: the job's molecule's own (the complex .com's, a fragment file's), else the template's.
    tpl_table, tpl_rest = split_connectivity(template.post_text if template else "")
    shared_post = tpl_rest if template and template.post_text else split_connectivity(complex_mol.post_text)[1]

    base = sanitize_name(args.output_prefix or complex_mol.name)
    summary_path = Path(args.summary or f"{base}_deltaE_workflow_summary.txt")
    manifest_path = Path(args.manifest_json or f"{base}_deltaE_manifest.json")

    notes: List[str] = []
    next_steps: List[str] = []

    specs = parse_fragment_specs(args.fragment, args.fragment_file, args.fragment_charge, args.fragment_multiplicity)
    if not specs and args.auto_detect_fragments:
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
            specs[f"frag{i}"] = FragmentSpec(label=f"frag{i}", atom_indices=group)
        notes.append("Fragments were auto-detected by simple distance connectivity; user confirmation is required before production use.")

    if not specs:
        raise ValueError("No fragments were specified. Provide --fragment/--fragment-file or use --auto-detect-fragments for a proposal.")

    if not args.confirm_fragments and not args.force:
        notes.append("Fragment definitions have not been explicitly confirmed. Use --confirm-fragments after checking atom ranges, or --force.")
        if args.write:
            raise ValueError("Refusing to write production inputs until fragments are confirmed. Use --confirm-fragments or --force.")

    fragments = list(specs.values())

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
    notes += modred_notes
    if args.eps is not None:
        shared_post, replaced = without_scrf_read_blocks(shared_post)
        if replaced:
            source = "template" if template and template.post_text else "complex input"
            notes.append(f"--eps {args.eps:g} replaces the SCRF Read block of the {source} ({' / '.join(' '.join(b.split()) for b in replaced)}): "
                         f"every job reads Eps={args.eps:g}.")

    mem, nproc = resources(args.mem, args.nprocshared, args.write, template, complex_mol)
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

    # A Guess=Read of the source route reads the source's checkpoint: a job that writes a new one goes without it.
    route_src = template if template and template.route else complex_mol
    src_chk = Path(route_src.link0.get("chk", "")).name
    route_noguess, has_guess_read = without_guess_read(base_route)

    def route_of(job: str, chk: str, counterpoise_n: Optional[int] = None) -> Tuple[str, str]:
        drop = has_guess_read and Path(chk).name != src_chk
        if drop and GUESS_NOTE not in notes:
            notes.append(GUESS_NOTE)
        return make_route(base_route=route_noguess if drop else base_route, method=args.method, basis=args.basis, job=job,
                          solvent=args.solvent, scrf_model=args.scrf_model, eps=args.eps, extra_keywords=args.extra_keyword,
                          counterpoise_n=counterpoise_n)

    def job_post(mol: MoleculeData, scrf_post: str) -> str:
        return join_post_sections(split_connectivity(mol.post_text)[0] or tpl_table, shared_post, scrf_post)

    def job_routes(job: str, mol: MoleculeData, context: str, chk: str) -> Tuple[str, str, Optional[Tuple[str, str]], List[str]]:
        """(route, blocks, the Freq step (route, blocks) after --Link1-- or None, the job's notes) of the job that writes
        the checkpoint chk: an Opt Freq job whose route has IOp words is an Opt step and a Freq step on its checkpoint
        that repeats them."""
        route, scrf_post = route_of(job, chk)
        two_steps = job == "Opt Freq" and has_iop_word(route)
        if two_steps:
            route, scrf_post = route_of("Opt", chk)
        route, post = finalize_route_and_post(route, len(mol.atoms), job_post(mol, scrf_post), notes, context)
        if not two_steps:
            return route, post, None, []
        freq = (freq_step_route(route_of("Freq", chk)[0]), join_post_sections(shared_post, scrf_post))
        if IOP_NOTE not in notes:
            notes.append(IOP_NOTE)
        return route, post, freq, [f"Freq is a second job step after --Link1-- on the Opt step's checkpoint: {freq[0]}"]

    if args.mode == "counterpoise":
        cp_route, scrf_post = route_of("SP", f"{base}_counterpoise.chk", len(fragments))
        cp_route, cp_post = finalize_route_and_post(cp_route, len(complex_mol.atoms), job_post(complex_mol, scrf_post), notes, "counterpoise complex")
        out_file = Path(f"{base}_counterpoise.com")
        if args.write:
            write_input(out_file, complex_mol, cp_route, f"{base} Counterpoise={len(fragments)} interaction-energy input", f"{base}_counterpoise.chk",
                        mem, nproc, cp_post, args.force, fragments)
            written_files.append(str(out_file))
        manifest.jobs.append(WrittenJob(role="counterpoise_complex", label="complex", file=str(out_file), job="Counterpoise SP",
                                        charge=complex_mol.charge, multiplicity=complex_mol.multiplicity, route=cp_route,
                                        notes=["Gaussian Counterpoise=N input. Fragment labels are written on every atom."]))
        next_steps.append("Run the counterpoise Gaussian input. Later parse the Gaussian counterpoise/BSSE energy output directly.")

    else:
        complex_job = job_from_mode(args.mode, args.thermo, args.freq_fragments_only, "complex")
        complex_suffix = "complex_sp" if complex_job == "SP" else "complex_opt"
        complex_route, complex_post, complex_freq, complex_notes = job_routes(complex_job, complex_mol, "complex job", f"{base}_{complex_suffix}.chk")
        out_file = Path(f"{base}_deltaE_{complex_suffix}.com")
        if args.write:
            write_input(out_file, complex_mol, complex_route, f"{base} {complex_job} for DeltaE complex", f"{base}_{complex_suffix}.chk",
                        mem, nproc, complex_post, args.force, freq_step=complex_freq)
            written_files.append(str(out_file))
        manifest.jobs.append(WrittenJob(role="complex", label="complex", file=str(out_file), job=complex_job, charge=complex_mol.charge,
                                        multiplicity=complex_mol.multiplicity, route=complex_route, notes=complex_notes))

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
            frag_jobs_to_write = [(spec, fm, seen_exact[exact_geometry_key(fm)], job, note) for spec, fm, _f, job, note in frag_jobs_to_write]
        elif args.mode == "optimized-fragments" and not args.no_deduplicate_identical_fragments:
            seen_conn: Dict[Tuple, int] = {}
            reps: Dict[Tuple, Tuple[FragmentSpec, MoleculeData]] = {}
            for spec in fragments:
                fm = build_fragment_molecule_from_spec(spec, complex_mol)
                key = connectivity_signature(fm)
                seen_conn[key] = seen_conn.get(key, 0) + 1
                reps.setdefault(key, (spec, fm))
            for key, (spec, fm) in reps.items():
                frag_jobs_to_write.append((spec, fm, seen_conn[key], job_from_mode(args.mode, args.thermo, args.freq_fragments_only, "fragment"),
                                           "optimized-fragment connectivity representative"))
        else:
            for spec in fragments:
                fm = build_fragment_molecule_from_spec(spec, complex_mol)
                frag_jobs_to_write.append((spec, fm, 1, job_from_mode(args.mode, args.thermo, args.freq_fragments_only, "fragment"), ""))

        for spec, fm, factor, frag_job, rep_note in frag_jobs_to_write:
            # a fragment cut from the complex has no connectivity table of its own: geom=connectivity goes
            suffix = "sp" if frag_job == "SP" else "opt"
            frag_route, frag_post, frag_freq, freq_notes = job_routes(frag_job, fm, f"fragment {spec.label}", f"{base}_{spec.label}_{suffix}.chk")
            frag_file = Path(f"{base}_deltaE_{spec.label}_{suffix}.com")
            if args.write:
                write_input(frag_file, fm, frag_route, f"{base} fragment {spec.label} {frag_job} for DeltaE", f"{base}_{spec.label}_{suffix}.chk",
                            mem, nproc, frag_post, args.force, freq_step=frag_freq)
                written_files.append(str(frag_file))
            job_notes: List[str] = []
            if spec.atom_indices:
                job_notes.append(f"Fragment atom range from complex: {format_ranges(spec.atom_indices)}.")
            if rep_note:
                job_notes.append(rep_note)
            if factor > 1:
                job_notes.append(f"Representative fragment calculation; multiply this energy by factor {factor} in final analysis.")
            job_notes += freq_notes
            manifest.jobs.append(WrittenJob(role="fragment", label=spec.label, file=str(frag_file), job=frag_job, charge=fm.charge,
                                            multiplicity=fm.multiplicity, route=frag_route, factor=factor, notes=job_notes))

        if args.mode == "same-geometry":
            next_steps.append("Run the complex SP and fragment SP jobs extracted from the same complex geometry.")
            next_steps.append("Later compute interaction DeltaE = E_complex_at_complex_geometry - sum(E_fragment_at_complex_geometry).")
        elif args.mode == "complex-opt-fragment-sp":
            next_steps.append("Run the complex optimization and fragment SP jobs. For strict optimized-complex fragment SP, rerun with --complex-output after the complex optimization finishes.")
        elif args.mode == "optimized-fragments":
            next_steps.append("Run the complex and fragment optimization jobs. Later compute DeltaE using optimized complex and optimized isolated-fragment energies.")

    manifest.next_steps = next_steps

    summary_text = write_summary(summary_path, manifest, fragments, dry_run=(not args.write), force=args.force)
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
