#!/usr/bin/env python3
"""
Step 1 for a future Codex-like Gaussian agent:
validate a molecular structure before Gaussian input generation.

What this script does
---------------------
1. Accepts common molecular inputs: Gaussian .com/.gjf/.gau/.inp, XYZ, PDB,
   MOL/SDF/MOL2, SMILES, and generic coordinate tables from many other
   extensions such as .dat/.txt/.coord. Unknown extensions are parsed by
   automatic fallback when Cartesian coordinates can be recognized.
2. Builds a 3D structure when the input has no coordinates, especially SMILES.
3. Builds or reads connectivity.
4. Determines how many disconnected molecules/fragments are present.
5. Checks basic element validity, close contacts, isolated atoms, and abnormal
   coordination/valence patterns.
6. Infers what can be said about charge and multiplicity, but does not blindly
   claim a state when the input format does not contain enough information.
7. Compares any user-declared state, such as neutral, cation, radical anion,
   triplet, etc., with electron-count parity and explicit file information.

Important scientific limitation
-------------------------------
For coordinate-only formats such as XYZ, the total charge, spin multiplicity,
and exact bond orders are not uniquely defined by geometry alone. This script
therefore reports a chemically reasonable candidate and flags uncertainty.
The future Gaussian-input step must ask the user to confirm charge/multiplicity
when the state is not explicit.

Examples
--------
    python 1_check_structure_connectivity.py --input molecule.xyz
    python 1_check_structure_connectivity.py --input molecule.com --state neutral
    python 1_check_structure_connectivity.py --smiles "c1ccccc1" --name benzene
    python 1_check_structure_connectivity.py --input complex.xyz --state radical-anion --tol 1.25
    python 1_check_structure_connectivity.py --input molecule.sdf --json
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

import networkx as nx
import numpy as np

# RDKit is useful for SMILES and high-quality MOL/SDF/MOL2 parsing, but it
# must not be a hard dependency for ordinary coordinate files. On some HPC
# systems, RDKit can fail because it was compiled against a different NumPy
# ABI. In that case, this script still parses Gaussian, XYZ, PDB, MOL/MOL2/SDF
# fallback, and generic coordinate tables. For SMILES, the script tries RDKit
# first, then Open Babel Python bindings, then the obabel command-line tool.
try:  # pragma: no cover - depends on local environment
    # Some broken RDKit/NumPy installations print long ABI tracebacks during
    # import even when the exception is caught. Suppress that noise by default;
    # expose the captured diagnostic only with --verbose.
    _rdkit_stderr = io.StringIO()
    with contextlib.redirect_stderr(_rdkit_stderr):
        from rdkit import Chem, RDLogger
        from rdkit.Chem import AllChem
    # Keep normal command-line output clean. RDKit parser warnings are useful
    # only during debugging, not in the default summary report.
    RDLogger.DisableLog("rdApp.*")
    PTABLE = Chem.GetPeriodicTable()
    RDKIT_AVAILABLE = True
    RDKIT_IMPORT_ERROR = None
except Exception as exc:  # pragma: no cover
    Chem = None
    AllChem = None
    RDLogger = None
    PTABLE = None
    RDKIT_AVAILABLE = False
    _captured = _rdkit_stderr.getvalue() if "_rdkit_stderr" in globals() else ""
    RDKIT_IMPORT_ERROR = (str(exc) + ("\n" + _captured if _captured else "")).strip()

# Open Babel is optional. It is used as a fallback for SMILES when RDKit is not
# available. Coordinate-file parsing does not require Open Babel.
try:  # pragma: no cover - depends on local environment
    from openbabel import openbabel as ob
    from openbabel import pybel
    OPENBABEL_PYTHON_AVAILABLE = True
    OPENBABEL_IMPORT_ERROR = None
except Exception as exc:  # pragma: no cover
    ob = None
    pybel = None
    OPENBABEL_PYTHON_AVAILABLE = False
    OPENBABEL_IMPORT_ERROR = str(exc)

ELEMENT_SYMBOLS: List[str] = [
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
FALLBACK_Z_BY_SYMBOL: Dict[str, int] = {sym: z for z, sym in enumerate(ELEMENT_SYMBOLS) if sym}

GAUSSIAN_EXTENSIONS = {".com", ".gjf", ".gau", ".inp"}
XYZ_EXTENSIONS = {".xyz"}
PDB_EXTENSIONS = {".pdb", ".ent"}
MOL_EXTENSIONS = {".mol", ".sdf", ".mol2"}
GENERIC_COORD_EXTENSIONS = {".dat", ".txt", ".coord", ".coords", ".cart", ".geometry", ".geom"}

DEFAULT_TOL = 1.20
DEFAULT_METAL_TOL = 1.35
OVERLAP_FACTOR = 0.40

# Conservative covalent radii (Angstrom) for common molecular elements.
# These values avoid under-bonding normal C-H distances (~1.09-1.10 A)
# if a toolkit installation reports unusually small covalent radii.
MANUAL_COVALENT_RADII: Dict[str, float] = {
    "H": 0.31,
    "B": 0.84,
    "C": 0.76,
    "N": 0.71,
    "O": 0.66,
    "F": 0.57,
    "Si": 1.11,
    "P": 1.07,
    "S": 1.05,
    "Cl": 1.02,
    "Br": 1.20,
    "I": 1.39,
}

# Typical allowed valences for common main-group atoms. This is intentionally
# permissive for hypervalent atoms. For metals, coordination chemistry is too
# variable, so the script reports coordination number rather than failing.
TYPICAL_VALENCES: Dict[str, Set[int]] = {
    "H": {1},
    "B": {3, 4},
    "C": {4},
    "N": {3, 4, 5},
    "O": {1, 2, 3},
    "F": {1},
    "Si": {4},
    "P": {3, 5, 6},
    "S": {2, 4, 6},
    "Cl": {1, 3, 5, 7},
    "Br": {1, 3, 5, 7},
    "I": {1, 3, 5, 7},
}

# Very loose maximum coordination sanity limits for distance-based connectivity.
# These are not formal valence rules. They are used only to flag suspicious cases.
# IMPORTANT: each ceiling must be >= the maximum value in TYPICAL_VALENCES for the
# same element, otherwise valid hypervalent compounds trigger a false
# "too_many_neighbors" error before the more informative "unusual_valence" check runs.
MAX_REASONABLE_COORDINATION: Dict[str, int] = {
    "H": 1,
    "B": 4,
    "C": 4,
    "N": 5,   # matches TYPICAL_VALENCES max; covers hypervalent N (pentacoordinate)
    "O": 3,
    "F": 1,
    "Si": 4,
    "P": 6,
    "S": 6,
    "Cl": 7,  # matches TYPICAL_VALENCES max; covers ClF3, ClF5, ClF7
    "Br": 7,  # matches TYPICAL_VALENCES max; covers BrF3, BrF5
    "I":  7,  # matches TYPICAL_VALENCES max; covers IF5, IF7
}

METAL_ATOMIC_NUMBERS = {
    # Alkali metals: Li, Na, K, Rb, Cs, Fr
    3, 11, 19, 37, 55, 87,
    # Alkaline earth metals: Be, Mg, Ca, Sr, Ba, Ra
    4, 12, 20, 38, 56, 88,
    # Post-transition / main-group metals: Al, Ga, Ge*, In, Sn, Sb*, Te*, Tl, Pb, Bi, Po
    # (*) metalloids included because they appear as coordination-chemistry centres
    13, 31, 32, 49, 50, 51, 52, 81, 82, 83, 84,
    # d-block row 1 (Sc–Zn), row 2 (Y–Cd), row 3 (Hf–Hg)
    21, 22, 23, 24, 25, 26, 27, 28, 29, 30,
    39, 40, 41, 42, 43, 44, 45, 46, 47, 48,
    72, 73, 74, 75, 76, 77, 78, 79, 80,
    # Lanthanides (La–Lu)
    57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71,
    # Actinides (Ac–Lr)
    89, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100, 101, 102, 103,
    # Transactinides / superheavy metals (Rf–Lv)
    104, 105, 106, 107, 108, 109, 110, 111, 112, 113, 114, 115, 116,
}

STATE_ALIASES: Dict[str, Tuple[int, int, str]] = {
    "neutral": (0, 1, "neutral closed-shell"),
    "closed shell": (0, 1, "neutral closed-shell"),
    "closed-shell": (0, 1, "neutral closed-shell"),
    "neutral closed shell": (0, 1, "neutral closed-shell"),
    "neutral closed-shell": (0, 1, "neutral closed-shell"),
    "cation": (+1, 1, "cation closed-shell"),
    "cation closed shell": (+1, 1, "cation closed-shell"),
    "cation closed-shell": (+1, 1, "cation closed-shell"),
    "anion": (-1, 1, "anion closed-shell"),
    "anion closed shell": (-1, 1, "anion closed-shell"),
    "anion closed-shell": (-1, 1, "anion closed-shell"),
    "radical": (0, 2, "neutral radical"),
    "neutral radical": (0, 2, "neutral radical"),
    "radical neutral": (0, 2, "neutral radical"),
    "cation radical": (+1, 2, "radical cation"),
    "radical cation": (+1, 2, "radical cation"),
    "anion radical": (-1, 2, "radical anion"),
    "radical anion": (-1, 2, "radical anion"),
    "triplet": (0, 3, "neutral triplet"),
    "neutral triplet": (0, 3, "neutral triplet"),
}


@dataclass
class AtomRecord:
    index: int  # 1-based index for reporting
    symbol: str
    atomic_num: int
    x: float
    y: float
    z: float
    formal_charge: int = 0


@dataclass
class StructureRecord:
    source: str
    source_format: str
    name: str
    atoms: List[AtomRecord]
    explicit_bonds: Optional[List[Tuple[int, int, float]]] = None  # 0-based i, j, order
    file_charge: Optional[int] = None
    file_multiplicity: Optional[int] = None
    metadata: Dict[str, object] = field(default_factory=dict)


@dataclass
class AtomIssue:
    atom_index: int
    symbol: str
    issue: str
    detail: str


@dataclass
class StructureCheckResult:
    name: str
    source: str
    source_format: str
    natoms: int
    formula: str
    total_nuclear_charge: int
    explicit_file_charge: Optional[int]
    explicit_file_multiplicity: Optional[int]
    formal_charge_sum: Optional[int]
    electron_count_if_neutral: int
    fragments: List[Dict[str, object]]
    bond_count: int
    connectivity_source: str
    isolated_atoms: List[int]
    close_contacts: List[Dict[str, object]]
    atom_issues: List[Dict[str, object]]
    declared_state: Optional[Dict[str, object]]
    inferred_state: Dict[str, object]
    status: str
    messages: List[str]


def clean_key(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower().replace("_", "-").replace("/", " "))


def sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", name.strip())
    return cleaned or "structure"


def normalize_element_token(token: str) -> str:
    """Normalize normal element tokens and simple isotope labels.

    Supported examples:
    - "6"      -> atomic number handled in symbol_to_z
    - "C"      -> "C"
    - "13C"    -> "C"
    - "C-13"   -> "C"
    - "D", "T" -> "H"

    Gaussian pseudo atoms such as Bq/Tv are intentionally not handled here
    because this Step-1 molecular validator is for real molecular atoms.
    """
    raw = str(token).strip()
    if not raw:
        raise ValueError("Empty element symbol")

    if raw in {"D", "T"}:
        return "H"

    # Isotope prefix, e.g. 13C, 2H.
    m = re.fullmatch(r"(\d+)([A-Za-z]{1,3})", raw)
    if m:
        raw = m.group(2)

    # Isotope suffix, e.g. C-13, H-2.
    m = re.fullmatch(r"([A-Za-z]{1,3})-\d+", raw)
    if m:
        raw = m.group(1)

    return raw[0].upper() + raw[1:].lower()


def symbol_to_z(token: str) -> int:
    token = str(token).strip()
    if not token:
        raise ValueError("Empty element symbol")
    if token.isdigit():
        z = int(token)
        if not 1 <= z <= 118:
            raise ValueError(f"Invalid atomic number {z}")
        return z
    symbol = normalize_element_token(token)
    if PTABLE is not None:
        z = int(PTABLE.GetAtomicNumber(symbol))
        if z != 0:
            return z
    z = FALLBACK_Z_BY_SYMBOL.get(symbol)
    if z is None:
        raise ValueError(f"Unknown element '{token}'")
    return int(z)


def z_to_symbol(z: int) -> str:
    z = int(z)
    if PTABLE is not None:
        try:
            return str(PTABLE.GetElementSymbol(z))
        except Exception:
            pass
    if 1 <= z < len(ELEMENT_SYMBOLS):
        return ELEMENT_SYMBOLS[z]
    raise ValueError(f"Invalid atomic number {z}")


def is_metal(z: int) -> bool:
    return int(z) in METAL_ATOMIC_NUMBERS


def get_rdkit_valences(symbol: str) -> Optional[Set[int]]:
    """Return RDKit's allowed valences when available.

    If RDKit is unavailable, return None and rely on manual/default rules.
    """
    if PTABLE is None:
        return None
    z = symbol_to_z(symbol)
    try:
        vals = list(PTABLE.GetValenceList(z))
    except Exception:
        vals = []
    vals = [int(v) for v in vals if int(v) > 0]
    return set(vals) if vals else None


def period_from_atomic_number(z: int) -> int:
    """Approximate periodic-table period from atomic number."""
    z = int(z)
    if z <= 2:
        return 1
    if z <= 10:
        return 2
    if z <= 18:
        return 3
    if z <= 36:
        return 4
    if z <= 54:
        return 5
    if z <= 86:
        return 6
    return 7


def default_max_reasonable_coordination(z: int) -> int:
    """Loose coordination sanity ceiling for elements not in the manual table.

    This is not a formal valence model. It only flags physically unreasonable
    connectivity, especially from bad coordinates or corrupted files.
    """
    z = int(z)
    period = period_from_atomic_number(z)

    if is_metal(z):
        # Alkali/alkaline-earth and transition/f-block complexes can have high
        # coordination, but values far above 12 are usually suspicious for a
        # molecular Gaussian input.
        return 12 if period >= 6 else 8

    # Noble gases and light main-group elements should not be highly coordinated
    # in ordinary molecular inputs. Hypervalent heavier p-block atoms are allowed
    # somewhat more flexibility.
    return 4 if period <= 2 else 6


def covalent_radius(symbol: str) -> float:
    normalized = normalize_element_token(symbol)
    if normalized in MANUAL_COVALENT_RADII:
        return MANUAL_COVALENT_RADII[normalized]

    z = symbol_to_z(normalized)
    if PTABLE is not None:
        try:
            r = float(PTABLE.GetRcovalent(z))
            if r > 0:
                return r
        except Exception:
            pass

    # Period-aware fallback for rare/superheavy elements where toolkit data may
    # be incomplete. This is deliberately approximate and conservative.
    if z <= 2:
        return 0.30
    if z <= 10:
        return 0.70
    if z <= 18:
        return 1.00
    if z <= 36:
        return 1.30
    if z <= 54:
        return 1.50
    if z <= 86:
        return 1.70
    return 1.90


def rdkit_mol_to_structure(mol, source: str, source_format: str, name: str, add_hs_for_smiles: bool = False) -> StructureRecord:
    if not RDKIT_AVAILABLE:
        raise ValueError(f"RDKit is not available in this Python environment: {RDKIT_IMPORT_ERROR}")
    if mol is None:
        raise ValueError("Could not parse molecule")

    if add_hs_for_smiles:
        mol = Chem.AddHs(mol)

    # Ensure 3D coordinates exist.
    if mol.GetNumConformers() == 0:
        mol = Chem.AddHs(mol, addCoords=True)
        params = AllChem.ETKDGv3()
        params.randomSeed = 12345
        status = AllChem.EmbedMolecule(mol, params)
        if status != 0:
            status = AllChem.EmbedMolecule(mol, randomSeed=12345, useRandomCoords=True)
        if status == 0:
            try:
                AllChem.UFFOptimizeMolecule(mol, maxIters=500)
            except Exception:
                pass
        else:
            raise ValueError("Could not generate 3D coordinates for this molecule")

    conf = mol.GetConformer()
    atoms: List[AtomRecord] = []
    for i, atom in enumerate(mol.GetAtoms()):
        p = conf.GetAtomPosition(i)
        atoms.append(
            AtomRecord(
                index=i + 1,
                symbol=atom.GetSymbol(),
                atomic_num=int(atom.GetAtomicNum()),
                x=float(p.x),
                y=float(p.y),
                z=float(p.z),
                formal_charge=int(atom.GetFormalCharge()),
            )
        )

    bonds: List[Tuple[int, int, float]] = []
    for bond in mol.GetBonds():
        bonds.append((int(bond.GetBeginAtomIdx()), int(bond.GetEndAtomIdx()), float(bond.GetBondTypeAsDouble())))

    formal_charge = int(sum(a.formal_charge for a in atoms))

    # MOL/SDF/MOL2/SMILES can carry chemically meaningful bond orders/formal
    # charges. PDB usually carries only connectivity (CONECT), not reliable
    # aromatic/double/single bond orders, and it normally does not define the
    # total molecular charge. Therefore, do not treat PDB bond orders or charge
    # as chemically exact.
    metadata: Dict[str, object] = {}
    if source_format in {"smiles", "mol", "sdf", "mol2"}:
        metadata["rdkit_formal_charge_sum"] = formal_charge
        metadata["bond_orders_reliable"] = True
        file_charge = formal_charge
    elif source_format == "pdb":
        metadata["bond_orders_reliable"] = False
        metadata["pdb_bond_orders_unreliable"] = True
        file_charge = None
    else:
        metadata["bond_orders_reliable"] = False
        file_charge = None

    return StructureRecord(
        source=source,
        source_format=source_format,
        name=sanitize_name(name),
        atoms=atoms,
        explicit_bonds=bonds if bonds else None,
        file_charge=file_charge,
        file_multiplicity=None,
        metadata=metadata,
    )


def gaussian_coordinate_line_has_xyz(line: str) -> bool:
    """Return True if a Gaussian coordinate line appears to contain x y z.

    This is used only to identify the charge/multiplicity line context. It
    accepts standard Cartesian lines like "C 0.0 0.0 0.0" and ONIOM-like lines
    where x/y/z are the last three numeric tokens. It does not validate the
    element itself here.
    """
    parts = line.split()
    if len(parts) < 4:
        return False
    vals: List[float] = []
    for token in parts[1:]:
        try:
            vals.append(float(token))
        except ValueError:
            pass
    return len(vals) >= 3


def find_gaussian_charge_mult(lines: Sequence[str]) -> Tuple[int, int, int]:
    """Find Gaussian charge/multiplicity line with coordinate-context checking.

    The old approach accepted the first line containing exactly two integers.
    That can misread a title/comment line. Here, the candidate is accepted only
    if the next non-blank line looks like a Cartesian coordinate line.
    """
    for i, line in enumerate(lines):
        m = re.fullmatch(r"\s*([+-]?\d+)\s+([1-9]\d*)\s*", line)
        if not m:
            continue

        next_nonblank = None
        for j in range(i + 1, min(i + 8, len(lines))):
            if lines[j].strip():
                next_nonblank = lines[j]
                break

        if next_nonblank is not None and gaussian_coordinate_line_has_xyz(next_nonblank):
            return int(m.group(1)), int(m.group(2)), i + 1

    raise ValueError("Could not find a valid Gaussian charge/multiplicity line followed by coordinates")


def parse_gaussian_connectivity_table(lines: Sequence[str], start_index: int, natoms: int) -> Optional[List[Tuple[int, int, float]]]:
    """Parse the optional Gaussian connectivity table after Cartesian coordinates.

    Gaussian inputs written with Geom=Connectivity contain a bond table after
    the coordinate block. Example:
        1 2 1.5 6 1.5 7 1.0
        2 3 1.5

    Atom indices in the table are 1-based. Returned bonds are 0-based and
    deduplicated. If no valid connectivity table is present, return None.
    """
    bonds: List[Tuple[int, int, float]] = []
    seen: Set[Tuple[int, int]] = set()

    i = start_index
    while i < len(lines) and not lines[i].strip():
        i += 1

    for lineno in range(i, len(lines)):
        line = lines[lineno].strip()
        if not line:
            break
        parts = line.split()
        if not parts:
            continue
        if not re.fullmatch(r"\d+", parts[0]):
            break

        atom_i = int(parts[0])
        if atom_i < 1 or atom_i > natoms:
            break

        rest = parts[1:]
        if len(rest) % 2 != 0:
            # Not a valid Gaussian connectivity line; stop rather than guessing.
            break

        for k in range(0, len(rest), 2):
            nbr_token = rest[k]
            order_token = rest[k + 1]
            if not re.fullmatch(r"\d+", nbr_token):
                break
            atom_j = int(nbr_token)
            if atom_j < 1 or atom_j > natoms:
                break
            try:
                order = float(order_token)
            except ValueError:
                break
            a = atom_i - 1
            b = atom_j - 1
            if a == b:
                continue
            key = (min(a, b), max(a, b))
            if key not in seen:
                seen.add(key)
                bonds.append((key[0], key[1], order))

    return bonds if bonds else None


def parse_gaussian_file(path: Path) -> StructureRecord:
    lines = path.read_text(errors="replace").splitlines()
    charge, mult, start = find_gaussian_charge_mult(lines)

    atoms: List[AtomRecord] = []
    coord_end = start
    for lineno in range(start, len(lines)):
        coord_end = lineno
        line = lines[lineno].strip()
        if not line:
            break
        parts = line.split()
        if len(parts) < 4:
            raise ValueError(f"Bad Gaussian coordinate line {lineno + 1}: {line}")
        z = symbol_to_z(parts[0])
        vals: List[float] = []
        for token in parts[1:]:
            try:
                vals.append(float(token))
            except ValueError:
                pass
        if len(vals) < 3:
            raise ValueError(f"Could not extract x y z from line {lineno + 1}: {line}")
        x, y, zc = vals[-3:]
        atoms.append(AtomRecord(len(atoms) + 1, z_to_symbol(z), z, x, y, zc))
    if not atoms:
        raise ValueError(f"No atoms found in Gaussian input {path}")

    explicit_bonds = parse_gaussian_connectivity_table(lines, coord_end + 1, len(atoms))
    metadata: Dict[str, object] = {}
    if explicit_bonds:
        metadata["gaussian_connectivity_bonds"] = len(explicit_bonds)
        metadata["bond_orders_reliable"] = True

    return StructureRecord(
        str(path),
        "gaussian",
        sanitize_name(path.stem),
        atoms,
        explicit_bonds,
        charge,
        mult,
        metadata,
    )


def parse_xyz_file(path: Path) -> StructureRecord:
    lines = path.read_text(errors="replace").splitlines()
    if len(lines) < 3:
        raise ValueError(f"XYZ file {path} is too short")
    try:
        natoms = int(lines[0].strip())
    except ValueError as exc:
        raise ValueError(f"First line of XYZ file must be atom count: {path}") from exc
    atoms: List[AtomRecord] = []
    for lineno, line in enumerate(lines[2:2 + natoms], start=3):
        parts = line.split()
        if len(parts) < 4:
            raise ValueError(f"Bad XYZ atom line {lineno}: {line}")
        z = symbol_to_z(parts[0])
        x, y, zc = map(float, parts[1:4])
        atoms.append(AtomRecord(len(atoms) + 1, z_to_symbol(z), z, x, y, zc))
    if len(atoms) != natoms:
        raise ValueError(f"XYZ file says {natoms} atoms, but {len(atoms)} were read")
    return StructureRecord(str(path), "xyz", sanitize_name(path.stem), atoms, None, None, None, {"comment": lines[1]})


def guess_element_from_atom_name(name: str) -> str:
    """Guess element from a PDB/MOL2 atom name/type token."""
    raw = str(name).strip()
    if not raw:
        raise ValueError("Empty atom name")
    raw = raw.split(".")[0]
    raw = re.sub(r"[^A-Za-z]", "", raw)
    if not raw:
        raise ValueError(f"Could not infer element from atom name '{name}'")
    # Try two-letter element first when it is valid, otherwise one-letter.
    if len(raw) >= 2:
        two = raw[:2].capitalize()
        if two in FALLBACK_Z_BY_SYMBOL:
            return two
    one = raw[0].upper()
    if one in FALLBACK_Z_BY_SYMBOL:
        return one
    raise ValueError(f"Could not infer element from atom name '{name}'")


def make_structure_from_atoms(
    path: Path,
    source_format: str,
    atoms: List[AtomRecord],
    bonds: Optional[List[Tuple[int, int, float]]] = None,
    metadata: Optional[Dict[str, object]] = None,
    file_charge: Optional[int] = None,
    file_multiplicity: Optional[int] = None,
) -> StructureRecord:
    if not atoms:
        raise ValueError(f"No atoms found in {path}")
    return StructureRecord(
        str(path),
        source_format,
        sanitize_name(path.stem),
        atoms,
        bonds if bonds else None,
        file_charge,
        file_multiplicity,
        metadata or {"bond_orders_reliable": False},
    )


def parse_pdb_file(path: Path) -> StructureRecord:
    """Parse PDB/HETATM coordinates without requiring RDKit."""
    lines = path.read_text(errors="replace").splitlines()
    atoms: List[AtomRecord] = []
    serial_to_idx: Dict[int, int] = {}
    bonds_seen: Set[Tuple[int, int]] = set()
    bonds: List[Tuple[int, int, float]] = []

    for line in lines:
        rec = line[:6].strip().upper()
        if rec not in {"ATOM", "HETATM"}:
            continue
        try:
            serial = int(line[6:11].strip())
        except ValueError:
            serial = len(atoms) + 1
        try:
            x = float(line[30:38])
            y = float(line[38:46])
            zc = float(line[46:54])
        except ValueError:
            parts = line.split()
            nums = []
            for token in parts:
                try:
                    nums.append(float(token))
                except ValueError:
                    pass
            if len(nums) < 3:
                raise ValueError(f"Could not parse PDB coordinates from line: {line}")
            x, y, zc = nums[-3:]
        elem = line[76:78].strip() if len(line) >= 78 else ""
        if not elem:
            elem = guess_element_from_atom_name(line[12:16].strip())
        znum = symbol_to_z(elem)
        serial_to_idx[serial] = len(atoms)
        atoms.append(AtomRecord(len(atoms) + 1, z_to_symbol(znum), znum, x, y, zc))

    for line in lines:
        if not line.startswith("CONECT"):
            continue
        fields = line.split()
        if len(fields) < 3:
            continue
        try:
            src_serial = int(fields[1])
        except ValueError:
            continue
        if src_serial not in serial_to_idx:
            continue
        i = serial_to_idx[src_serial]
        for token in fields[2:]:
            try:
                dst_serial = int(token)
            except ValueError:
                continue
            if dst_serial not in serial_to_idx:
                continue
            j = serial_to_idx[dst_serial]
            if i == j:
                continue
            key = (min(i, j), max(i, j))
            if key not in bonds_seen:
                bonds_seen.add(key)
                bonds.append((key[0], key[1], 1.0))

    metadata = {"bond_orders_reliable": False, "pdb_bond_orders_unreliable": True}
    return make_structure_from_atoms(path, "pdb", atoms, bonds, metadata)


def parse_v3000_mol_block(text: str, path: Path, source_format: str) -> StructureRecord:
    atoms: List[AtomRecord] = []
    bonds: List[Tuple[int, int, float]] = []
    atom_id_to_idx: Dict[int, int] = {}
    in_atom = False
    in_bond = False
    for line in text.splitlines():
        clean = line.strip()
        if "M  V30 BEGIN ATOM" in clean:
            in_atom = True
            continue
        if "M  V30 END ATOM" in clean:
            in_atom = False
            continue
        if "M  V30 BEGIN BOND" in clean:
            in_bond = True
            continue
        if "M  V30 END BOND" in clean:
            in_bond = False
            continue
        if not clean.startswith("M  V30"):
            continue
        parts = clean.replace("M  V30", "", 1).strip().split()
        if in_atom and len(parts) >= 5:
            atom_id = int(parts[0])
            elem = parts[1]
            znum = symbol_to_z(elem)
            x, y, zc = map(float, parts[2:5])
            atom_id_to_idx[atom_id] = len(atoms)
            atoms.append(AtomRecord(len(atoms) + 1, z_to_symbol(znum), znum, x, y, zc))
        elif in_bond and len(parts) >= 4:
            try:
                order = float(parts[1]) if parts[1].replace('.', '', 1).isdigit() else 1.0
                a1 = int(parts[2])
                a2 = int(parts[3])
            except ValueError:
                continue
            if a1 in atom_id_to_idx and a2 in atom_id_to_idx:
                i, j = atom_id_to_idx[a1], atom_id_to_idx[a2]
                bonds.append((min(i, j), max(i, j), order))
    if not atoms:
        raise ValueError("No V3000 atoms found")
    metadata = {"bond_orders_reliable": True, "mol_v3000_fallback_parser": True, "rdkit_formal_charge_sum": 0}
    return make_structure_from_atoms(path, source_format, atoms, bonds, metadata, file_charge=0)


def parse_v2000_mol_block(text: str, path: Path, source_format: str) -> StructureRecord:
    lines = text.splitlines()
    counts_idx = None
    natoms = nbonds = None
    for i, line in enumerate(lines[:25]):
        parts = line.split()
        if len(parts) >= 2:
            try:
                a = int(parts[0])
                b = int(parts[1])
            except ValueError:
                continue
            if a > 0 and b >= 0:
                counts_idx = i
                natoms, nbonds = a, b
                break
    if counts_idx is None or natoms is None or nbonds is None:
        raise ValueError("Could not find MOL/SDF counts line")

    atoms: List[AtomRecord] = []
    atom_start = counts_idx + 1
    for k in range(natoms):
        line = lines[atom_start + k]
        parts = line.split()
        if len(parts) < 4:
            raise ValueError(f"Bad MOL atom line: {line}")
        x, y, zc = map(float, parts[0:3])
        elem = parts[3]
        znum = symbol_to_z(elem)
        atoms.append(AtomRecord(len(atoms) + 1, z_to_symbol(znum), znum, x, y, zc))

    bonds: List[Tuple[int, int, float]] = []
    bond_start = atom_start + natoms
    for k in range(nbonds):
        if bond_start + k >= len(lines):
            break
        line = lines[bond_start + k]
        parts = line.split()
        if len(parts) < 3:
            continue
        try:
            i = int(parts[0]) - 1
            j = int(parts[1]) - 1
            order_raw = int(float(parts[2]))
        except ValueError:
            continue
        if 0 <= i < natoms and 0 <= j < natoms and i != j:
            order = 1.5 if order_raw == 4 else float(order_raw if order_raw > 0 else 1)
            bonds.append((min(i, j), max(i, j), order))

    metadata = {"bond_orders_reliable": True, "mol_v2000_fallback_parser": True, "rdkit_formal_charge_sum": 0}
    return make_structure_from_atoms(path, source_format, atoms, bonds, metadata, file_charge=0)


def parse_mol2_file(path: Path) -> StructureRecord:
    text = path.read_text(errors="replace")
    atoms: List[AtomRecord] = []
    bonds: List[Tuple[int, int, float]] = []
    atom_id_to_idx: Dict[int, int] = {}
    section = None
    for line in text.splitlines():
        clean = line.strip()
        if not clean:
            continue
        if clean.upper().startswith("@<TRIPOS>"):
            section = clean.upper().replace("@<TRIPOS>", "")
            continue
        if section == "ATOM":
            parts = clean.split()
            if len(parts) < 6:
                continue
            try:
                atom_id = int(parts[0])
                x, y, zc = map(float, parts[2:5])
            except ValueError:
                continue
            atom_type = parts[5]
            try:
                elem = guess_element_from_atom_name(atom_type)
            except ValueError:
                elem = guess_element_from_atom_name(parts[1])
            znum = symbol_to_z(elem)
            atom_id_to_idx[atom_id] = len(atoms)
            atoms.append(AtomRecord(len(atoms) + 1, z_to_symbol(znum), znum, x, y, zc))
        elif section == "BOND":
            parts = clean.split()
            if len(parts) < 4:
                continue
            try:
                a1 = int(parts[1]); a2 = int(parts[2])
            except ValueError:
                continue
            btype = parts[3].lower()
            if btype in {"ar", "am"}:
                order = 1.5
            else:
                try:
                    order = float(btype)
                except ValueError:
                    order = 1.0
            if a1 in atom_id_to_idx and a2 in atom_id_to_idx:
                i, j = atom_id_to_idx[a1], atom_id_to_idx[a2]
                bonds.append((min(i, j), max(i, j), order))
    if not atoms:
        raise ValueError(f"Could not parse MOL2 atoms from {path}")
    metadata = {"bond_orders_reliable": True, "mol2_fallback_parser": True, "rdkit_formal_charge_sum": 0}
    return make_structure_from_atoms(path, "mol2", atoms, bonds, metadata, file_charge=0)


def parse_mol_like_file(path: Path) -> StructureRecord:
    ext = path.suffix.lower()
    source_format = ext.lstrip(".") or "mol"

    # MOL2 has a simple robust text parser; use it first to avoid RDKit/NumPy issues.
    if ext == ".mol2":
        return parse_mol2_file(path)

    # Try RDKit when available, but fall back to text parsers if RDKit is broken
    # or rejects a slightly nonstandard MOL/SDF file.
    if RDKIT_AVAILABLE:
        try:
            if ext == ".sdf":
                supplier = Chem.SDMolSupplier(str(path), removeHs=False, sanitize=False)
                mol = next((m for m in supplier if m is not None), None)
            else:
                mol = Chem.MolFromMolFile(str(path), removeHs=False, sanitize=False)
            if mol is not None:
                try:
                    Chem.SanitizeMol(mol)
                except Exception:
                    pass
                return rdkit_mol_to_structure(mol, str(path), source_format, path.stem)
        except Exception:
            pass

    text = path.read_text(errors="replace")
    first_block = text.split("$$$$", 1)[0]
    try:
        if "V3000" in first_block or "M  V30" in first_block:
            return parse_v3000_mol_block(first_block, path, source_format)
        return parse_v2000_mol_block(first_block, path, source_format)
    except Exception:
        # Last resort for malformed MOL/SDF-like coordinate files.
        return parse_generic_coordinate_file(path, source_format=f"{source_format}_generic_fallback")


def try_parse_coordinate_line(line: str) -> Optional[Tuple[str, float, float, float]]:
    clean = line.strip().replace(",", " ")
    if not clean or clean.startswith(("#", "!", "//", ";")):
        return None
    parts = clean.split()
    if len(parts) < 4:
        return None

    # Pattern 1: Element x y z
    try:
        znum = symbol_to_z(parts[0])
        x, y, zc = map(float, parts[1:4])
        return z_to_symbol(znum), x, y, zc
    except Exception:
        pass

    # Pattern 2: x y z Element
    try:
        x, y, zc = map(float, parts[0:3])
        znum = symbol_to_z(parts[3])
        return z_to_symbol(znum), x, y, zc
    except Exception:
        pass

    # Pattern 3: index Element x y z
    if len(parts) >= 5:
        try:
            int(float(parts[0]))
            znum = symbol_to_z(parts[1])
            x, y, zc = map(float, parts[2:5])
            return z_to_symbol(znum), x, y, zc
        except Exception:
            pass

    return None


def parse_generic_coordinate_file(path: Path, source_format: str = "generic_coordinates") -> StructureRecord:
    """Parse the longest recognizable Cartesian coordinate block from any text file."""
    lines = path.read_text(errors="replace").splitlines()
    best: List[Tuple[str, float, float, float]] = []
    current: List[Tuple[str, float, float, float]] = []
    for line in lines:
        parsed = try_parse_coordinate_line(line)
        if parsed is not None:
            current.append(parsed)
        else:
            if len(current) > len(best):
                best = current
            current = []
    if len(current) > len(best):
        best = current

    # Some files have coordinate lines separated by comments; if no contiguous
    # block is found, collect all recognizable coordinate lines as a fallback.
    if not best:
        all_hits = [p for line in lines if (p := try_parse_coordinate_line(line)) is not None]
        best = all_hits

    if not best:
        raise ValueError(
            f"Could not recognize Cartesian coordinates in {path}. The file may be a binary/proprietary format, "
            "or it may need conversion to XYZ/PDB/MOL/SDF/Gaussian first."
        )

    atoms: List[AtomRecord] = []
    for sym, x, y, zc in best:
        znum = symbol_to_z(sym)
        atoms.append(AtomRecord(len(atoms) + 1, z_to_symbol(znum), znum, x, y, zc))
    metadata = {"bond_orders_reliable": False, "generic_coordinate_fallback": True}
    return make_structure_from_atoms(path, source_format, atoms, None, metadata)


def smiles_with_rdkit(smiles: str, name: Optional[str] = None) -> StructureRecord:
    if not RDKIT_AVAILABLE:
        raise ValueError(f"RDKit is not usable: {RDKIT_IMPORT_ERROR}")
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError(f"RDKit could not parse SMILES: {smiles}")
    return rdkit_mol_to_structure(mol, smiles, "smiles", name or "smiles_structure", add_hs_for_smiles=True)


def smiles_with_openbabel_python(smiles: str, name: Optional[str] = None) -> StructureRecord:
    """Build 3D coordinates from SMILES with Open Babel Python bindings."""
    if not OPENBABEL_PYTHON_AVAILABLE:
        raise ValueError(f"Open Babel Python bindings are not usable: {OPENBABEL_IMPORT_ERROR}")

    mol = pybel.readstring("smi", smiles)
    if mol is None:
        raise ValueError(f"Open Babel could not parse SMILES: {smiles}")
    mol.addh()
    try:
        mol.make3D(forcefield="mmff94", steps=250)
    except Exception:
        # Fall back to default Open Babel builder if the force field is unavailable.
        mol.make3D()

    atoms: List[AtomRecord] = []
    for i, atom in enumerate(mol.atoms):
        znum = int(atom.atomicnum)
        x, y, zc = atom.coords
        atoms.append(AtomRecord(i + 1, z_to_symbol(znum), znum, float(x), float(y), float(zc)))

    bonds: List[Tuple[int, int, float]] = []
    try:
        for bond in ob.OBMolBondIter(mol.OBMol):
            i = int(bond.GetBeginAtomIdx()) - 1
            j = int(bond.GetEndAtomIdx()) - 1
            order = float(bond.GetBondOrder())
            bonds.append((i, j, order))
    except Exception:
        bonds = None

    metadata = {
        "bond_orders_reliable": True,
        "smiles_backend": "openbabel-python",
        "rdkit_formal_charge_sum": 0,
    }
    return make_structure_from_atoms(smiles, "smiles", atoms, bonds, metadata, name or "smiles_structure")


def smiles_with_obabel_cli(smiles: str, name: Optional[str] = None) -> StructureRecord:
    """Build 3D coordinates from SMILES with the obabel command-line tool."""
    obabel_exe = shutil.which("obabel") or shutil.which("babel")
    if not obabel_exe:
        raise ValueError("Open Babel command-line tool 'obabel' was not found in PATH")

    with tempfile.TemporaryDirectory() as tmpdir:
        out_path = Path(tmpdir) / "smiles_generated.sdf"
        cmd = [obabel_exe, f"-:{smiles}", "-O", str(out_path), "--gen3d", "-h"]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if proc.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
            raise ValueError(
                "Open Babel command-line SMILES conversion failed. "
                f"Command: {' '.join(cmd)}\nSTDERR: {proc.stderr.strip()}"
            )
        structure = parse_mol_like_file(out_path)
        structure.source = smiles
        structure.source_format = "smiles"
        structure.name = sanitize_name(name or "smiles_structure")
        structure.metadata["smiles_backend"] = "obabel-cli"
        structure.metadata["bond_orders_reliable"] = True
        return structure


def parse_smiles(smiles: str, name: Optional[str] = None) -> StructureRecord:
    """Parse SMILES and generate 3D coordinates.

    SMILES does not contain Cartesian coordinates. Therefore, this path needs a
    molecule builder. The script tries, in order:
      1. RDKit
      2. Open Babel Python bindings
      3. obabel command-line executable

    If none of these is available, the user must convert the SMILES to a 3D
    coordinate file first, for example XYZ/SDF/PDB/Gaussian.
    """
    errors: List[str] = []

    for backend in (smiles_with_rdkit, smiles_with_openbabel_python, smiles_with_obabel_cli):
        try:
            return backend(smiles, name)
        except Exception as exc:
            errors.append(f"{backend.__name__}: {exc}")

    raise ValueError(
        "Could not generate a 3D structure from SMILES. SMILES has no coordinates, so RDKit or Open Babel is required.\n"
        + "\n".join(f"- {err}" for err in errors)
    )


def load_structure(path: Optional[str], smiles: Optional[str], name: Optional[str] = None) -> StructureRecord:
    if smiles:
        return parse_smiles(smiles, name)
    if not path:
        raise ValueError("Provide either --input or --smiles")
    p = Path(path)
    ext = p.suffix.lower()

    # Known formats first.
    parser_errors: List[str] = []
    known_parsers = []
    if ext in GAUSSIAN_EXTENSIONS:
        known_parsers.append(parse_gaussian_file)
    elif ext in XYZ_EXTENSIONS:
        known_parsers.append(parse_xyz_file)
    elif ext in PDB_EXTENSIONS:
        known_parsers.append(parse_pdb_file)
    elif ext in MOL_EXTENSIONS:
        known_parsers.append(parse_mol_like_file)

    # For unknown or generic extensions, try lightweight text-coordinate parsers
    # before the MOL/SDF parser. This keeps .txt/.dat Gaussian-like coordinate
    # files clean and avoids unnecessary toolkit parser warnings.
    if not known_parsers:
        known_parsers = [parse_gaussian_file, parse_xyz_file, parse_pdb_file]

    for parser_func in known_parsers:
        try:
            return parser_func(p)
        except Exception as exc:
            parser_errors.append(f"{parser_func.__name__}: {exc}")

    try:
        return parse_generic_coordinate_file(p)
    except Exception as exc:
        parser_errors.append(f"parse_generic_coordinate_file: {exc}")

    # Last resort: some users may give a MOL/SDF/MOL2 file with a nonstandard
    # extension. Try the MOL-like parser only after generic coordinate parsing.
    try:
        return parse_mol_like_file(p)
    except Exception as exc:
        parser_errors.append(f"parse_mol_like_file: {exc}")
        raise ValueError(
            f"Could not parse input file '{p}' as any supported coordinate format. "
            "Tried Gaussian, XYZ, PDB, generic Cartesian-coordinate fallback, and MOL/SDF/MOL2. "
            "Parser errors: " + " | ".join(parser_errors[-5:])
        ) from exc


def build_distance_bonds(structure: StructureRecord, tol: float, metal_tol: float, include_hh: bool = False) -> List[Tuple[int, int, float]]:
    atoms = structure.atoms
    bonds: List[Tuple[int, int, float]] = []
    for i in range(len(atoms)):
        ai = atoms[i]
        ri = covalent_radius(ai.symbol)
        xyz_i = np.array([ai.x, ai.y, ai.z], dtype=float)
        for j in range(i + 1, len(atoms)):
            aj = atoms[j]
            if not include_hh and ai.symbol == "H" and aj.symbol == "H":
                continue
            rj = covalent_radius(aj.symbol)
            xyz_j = np.array([aj.x, aj.y, aj.z], dtype=float)
            factor = metal_tol if (is_metal(ai.atomic_num) or is_metal(aj.atomic_num)) else tol
            cutoff = factor * (ri + rj)
            d = float(np.linalg.norm(xyz_i - xyz_j))
            if d <= cutoff:
                bonds.append((i, j, 1.0))
    return bonds


def build_graph(structure: StructureRecord, bonds: Sequence[Tuple[int, int, float]]) -> nx.Graph:
    G = nx.Graph()
    for atom in structure.atoms:
        G.add_node(atom.index - 1, symbol=atom.symbol, atomic_num=atom.atomic_num)
    for i, j, order in bonds:
        G.add_edge(int(i), int(j), order=float(order))
    return G


def molecular_formula(atoms: Sequence[AtomRecord]) -> str:
    counts: Dict[str, int] = {}
    for atom in atoms:
        counts[atom.symbol] = counts.get(atom.symbol, 0) + 1
    # Hill order: C, H, then alphabetical; if no C, alphabetical.
    keys: List[str] = []
    if "C" in counts:
        keys.append("C")
    if "H" in counts:
        keys.append("H")
    keys.extend(sorted(k for k in counts if k not in set(keys)))
    return "".join(k + (str(counts[k]) if counts[k] != 1 else "") for k in keys)


def parse_declared_state(text: Optional[str]) -> Optional[Tuple[int, int, str]]:
    if text is None or not str(text).strip():
        return None
    base = clean_key(str(text))

    # --- Alias lookup ---
    # Replace only word-internal hyphens (e.g. "radical-anion" -> "radical anion")
    # so that a leading minus sign in numeric charges like "-1 2" is preserved.
    alias_key = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", base)
    alias_key = re.sub(r"\s+", " ", alias_key).strip()
    if alias_key in STATE_ALIASES:
        return STATE_ALIASES[alias_key]

    # --- Numeric "charge multiplicity" lookup ---
    # Use base (not alias_key) so "-1 2" is not mangled to " 1 2".
    numeric_key = re.sub(r"\s+", " ", base).strip()
    m = re.fullmatch(r"([+-]?\d+)\s+([1-9]\d*)", numeric_key)
    if m:
        q = int(m.group(1))
        mult = int(m.group(2))
        return q, mult, f"explicit charge/multiplicity {q} {mult}"

    raise ValueError(
        f"Could not understand --state '{text}'. Try neutral, cation, anion, radical, "
        f"radical-cation, radical-anion, triplet, or 'charge multiplicity' such as '0 1' or '-1 2'."
    )


def electron_count(atoms: Sequence[AtomRecord], charge: int) -> int:
    return int(sum(a.atomic_num for a in atoms) - charge)


def spin_parity_ok(nelectrons: int, multiplicity: int) -> bool:
    # Singlet/triplet/etc require even electrons; doublet/quartet/etc require odd electrons.
    return (nelectrons % 2) == ((multiplicity - 1) % 2)


def infer_state(structure: StructureRecord, declared_state: Optional[Tuple[int, int, str]]) -> Dict[str, object]:
    total_z = int(sum(a.atomic_num for a in structure.atoms))
    formal_sum = int(sum(a.formal_charge for a in structure.atoms))

    if structure.file_charge is not None:
        q = int(structure.file_charge)
        q_source = "explicit charge from file"
    elif formal_sum != 0:
        q = formal_sum
        q_source = "sum of formal charges from molecule file/SMILES"
    elif declared_state is not None:
        q = int(declared_state[0])
        q_source = "user-declared state"
    else:
        q = 0
        q_source = "not explicit; neutral assumed only as provisional candidate"

    nelec = electron_count(structure.atoms, q)

    if structure.file_multiplicity is not None:
        mult = int(structure.file_multiplicity)
        mult_source = "explicit multiplicity from Gaussian file"
    elif declared_state is not None:
        mult = int(declared_state[1])
        mult_source = "user-declared state"
    else:
        mult = 1 if nelec % 2 == 0 else 2
        mult_source = "electron-count parity provisional guess"

    return {
        "charge": q,
        "multiplicity": mult,
        "electron_count": nelec,
        "charge_source": q_source,
        "multiplicity_source": mult_source,
        "parity_consistent": spin_parity_ok(nelec, mult),
        "needs_user_confirmation": structure.file_charge is None or structure.file_multiplicity is None,
        "note": "Geometry alone cannot uniquely determine total charge or spin; confirm before Gaussian input generation."
                if structure.file_charge is None or structure.file_multiplicity is None else "Charge and multiplicity were read from file.",
    }


def check_close_contacts(structure: StructureRecord) -> List[Dict[str, object]]:
    contacts: List[Dict[str, object]] = []
    atoms = structure.atoms
    for i, ai in enumerate(atoms):
        ri = covalent_radius(ai.symbol)
        xyz_i = np.array([ai.x, ai.y, ai.z], dtype=float)
        for j in range(i + 1, len(atoms)):
            aj = atoms[j]
            rj = covalent_radius(aj.symbol)
            xyz_j = np.array([aj.x, aj.y, aj.z], dtype=float)
            d = float(np.linalg.norm(xyz_i - xyz_j))
            if d < OVERLAP_FACTOR * (ri + rj):
                contacts.append({
                    "atom_i": i + 1,
                    "atom_j": j + 1,
                    "elements": f"{ai.symbol}-{aj.symbol}",
                    "distance_A": round(d, 4),
                    "message": "Suspiciously short atom-atom distance; possible overlap or bad geometry.",
                })
    return contacts


def atom_distance(structure: StructureRecord, i: int, j: int) -> float:
    """Distance between two 0-based atom indices in Angstrom."""
    ai = structure.atoms[i]
    aj = structure.atoms[j]
    return float(np.linalg.norm(
        np.array([ai.x, ai.y, ai.z], dtype=float) -
        np.array([aj.x, aj.y, aj.z], dtype=float)
    ))


# Conservative distance rules used only when the input format does not provide
# reliable bond orders. They are not used to decide connectivity; connectivity
# still comes from covalent-radius cutoffs or explicit file bonds. These rules
# only prevent false "missing hydrogen/bond order" warnings when a short bond
# can plausibly explain an apparently under-valent atom.
#
# The logic has two layers:
# 1. Pair-specific thresholds for very common functional groups.
# 2. A generic normalized-distance fallback for other non-metal pairs. This is
#    intentionally conservative and is used only after a possible valence
#    inconsistency is detected. It should not be interpreted as a rigorous bond
#    order assignment.
PAIR_SPECIFIC_MULTIPLE_BOND_RULES: Dict[Tuple[str, str], List[Tuple[float, float, str]]] = {
    ("C", "C"): [(3.0, 1.27, "C≡C"), (2.0, 1.36, "C=C")],
    ("C", "N"): [(3.0, 1.26, "C≡N"), (2.0, 1.34, "C=N")],
    ("C", "O"): [(3.0, 1.16, "C≡O"), (2.0, 1.26, "C=O")],
    ("C", "S"): [(2.0, 1.66, "C=S")],
    ("N", "N"): [(3.0, 1.16, "N≡N"), (2.0, 1.27, "N=N")],
    ("N", "O"): [(2.0, 1.25, "N=O")],
    ("O", "O"): [(2.0, 1.25, "O=O")],
    ("P", "O"): [(2.0, 1.55, "P=O")],
    ("S", "O"): [(2.0, 1.55, "S=O")],
    ("S", "N"): [(2.0, 1.55, "S=N")],
}

NOBLE_GAS_ATOMIC_NUMBERS = {2, 10, 18, 36, 54, 86, 118}


def generic_multiple_bond_allowed(sym1: str, sym2: str) -> bool:
    """Return True when a generic distance-based multiple-bond rescue is allowed.

    This excludes H, noble gases, and metal-involving bonds. Transition-metal
    bonding is too flexible for this simple organic/main-group validation layer,
    and metal formal valence is intentionally not enforced elsewhere.
    """
    try:
        z1 = symbol_to_z(sym1)
        z2 = symbol_to_z(sym2)
    except Exception:
        return False

    if z1 == 1 or z2 == 1:
        return False
    if z1 in NOBLE_GAS_ATOMIC_NUMBERS or z2 in NOBLE_GAS_ATOMIC_NUMBERS:
        return False
    if is_metal(z1) or is_metal(z2):
        return False
    return True


def generic_bond_order_from_distance(sym1: str, sym2: str, distance: float) -> Tuple[float, Optional[str]]:
    """Infer a likely multiple bond from normalized bond length.

    The thresholds are narrow enough to avoid classifying typical aromatic C-C
    bonds (~1.39 Å) as formal C=C bonds, but they catch clearly short bonds that
    are difficult to enumerate pair-by-pair. This function is used only as a
    validation rescue when an atom otherwise appears under-valent.
    """
    if not generic_multiple_bond_allowed(sym1, sym2):
        return 1.0, None

    single_sum = covalent_radius(sym1) + covalent_radius(sym2)
    if single_sum <= 0:
        return 1.0, None

    ratio = float(distance) / single_sum
    if ratio <= 0.80:
        return 3.0, f"likely {sym1}≡{sym2} from short distance ratio {ratio:.2f}"
    if ratio <= 0.90:
        return 2.0, f"likely {sym1}={sym2} from short distance ratio {ratio:.2f}"
    return 1.0, None


def likely_bond_order_from_distance(sym1: str, sym2: str, distance: float) -> Tuple[float, Optional[str]]:
    """Estimate an obvious multiple-bond order from distance, if present.

    Pair-specific rules are tried first. If no pair-specific rule is available,
    a generic normalized-distance fallback is used for non-metal, non-hydrogen,
    non-noble-gas pairs. If neither rule is triggered, the bond is treated as
    single for validation purposes.
    """
    key = tuple(sorted((sym1, sym2)))
    for order, cutoff, label in PAIR_SPECIFIC_MULTIPLE_BOND_RULES.get(key, []):
        if distance <= cutoff:
            return order, label
    return generic_bond_order_from_distance(sym1, sym2, distance)


def atom_has_distance_inferred_complete_valence(
    structure: StructureRecord,
    atom_index0: int,
    G: nx.Graph,
    allowed: Set[int],
) -> bool:
    """Return True if short-bond distances plausibly complete valence.

    Used only for inputs without reliable bond orders. Example: a nitrile carbon
    has degree 2 but distance-inferred valence 4 because C≡N counts as 3.
    """
    estimated = 0.0
    used_multiple_bond = False
    atom = structure.atoms[atom_index0]
    for nbr in G.neighbors(atom_index0):
        nbr = int(nbr)
        nsym = structure.atoms[nbr].symbol
        d = atom_distance(structure, atom_index0, nbr)
        order, label = likely_bond_order_from_distance(atom.symbol, nsym, d)
        estimated += order
        if label is not None:
            used_multiple_bond = True

    if not used_multiple_bond:
        return False
    return any(abs(estimated - val) <= 0.25 for val in allowed)

def check_atom_coordination(structure: StructureRecord, G: nx.Graph) -> List[AtomIssue]:
    issues: List[AtomIssue] = []
    has_reliable_bond_orders = bool(structure.explicit_bonds) and bool(
        structure.metadata.get("bond_orders_reliable", False)
    )
    explicit_hydrogens_present = any(a.symbol == "H" for a in structure.atoms)
    unreliable_bond_note = "PDB/CONECT or distance connectivity does not provide reliable bond orders."

    for atom in structure.atoms:
        idx0 = atom.index - 1
        degree = int(G.degree[idx0])
        sym = atom.symbol
        bond_order_sum = 0.0
        for _, nbr, data in G.edges(idx0, data=True):
            bond_order_sum += float(data.get("order", 1.0))

        if degree == 0 and len(structure.atoms) > 1:
            issues.append(AtomIssue(atom.index, sym, "isolated_atom", "Atom has no detected bonds."))

        # Apply a loose coordination ceiling to every real element. For metals,
        # this is the only check; we do not enforce formal valence rules.
        max_coord = MAX_REASONABLE_COORDINATION.get(sym)
        if max_coord is None:
            max_coord = default_max_reasonable_coordination(atom.atomic_num)

        if degree > max_coord:
            issue_name = "metal_overcoordination" if is_metal(atom.atomic_num) else "too_many_neighbors"
            issues.append(
                AtomIssue(
                    atom.index,
                    sym,
                    issue_name,
                    f"Detected coordination {degree}; loose maximum used here is {max_coord}. "
                    "Check whether distance-based connectivity over-bonded this atom or whether the input geometry is corrupted.",
                )
            )

        if is_metal(atom.atomic_num):
            # Transition-metal/f-block bonding is too flexible for a simple
            # organic valence model. Report only insane coordination above.
            continue

        # Prefer manual overrides for common hypervalent main-group cases; use
        # RDKit valence data for the broader periodic table when available.
        allowed = TYPICAL_VALENCES.get(sym)
        if allowed is None:
            allowed = get_rdkit_valences(sym)

        if allowed is not None and degree > 0:
            if has_reliable_bond_orders:
                rounded_valence = int(round(bond_order_sum))
                if abs(bond_order_sum - rounded_valence) < 0.2 and rounded_valence in allowed:
                    continue
                # Aromatic and delocalized systems can have fractional bond orders; only flag clear outliers.
                if not any(abs(bond_order_sum - v) < 0.35 for v in allowed):
                    issues.append(
                        AtomIssue(
                            atom.index,
                            sym,
                            "unusual_valence",
                            f"Bond-order valence is approximately {bond_order_sum:.2f}; allowed/common valence set is {sorted(allowed)}. Check charge, radicals, or unusual bonding.",
                        )
                    )
            else:
                # Without reliable bond orders, degree is only a proxy. Do not flag every
                # aromatic sp2 carbon as valence 3. Instead, flag only clear
                # overcoordination and a conservative explicit-H missing-hydrogen pattern.
                max_allowed = max(allowed)
                if sym == "C" and explicit_hydrogens_present and degree < 3:
                    if not atom_has_distance_inferred_complete_valence(structure, idx0, G, allowed):
                        issues.append(
                            AtomIssue(
                                atom.index,
                                sym,
                                "possible_missing_hydrogen_or_bond_order",
                                f"Detected only {degree} neighbors for carbon in a structure that contains explicit hydrogens. "
                                f"{unreliable_bond_note} This may indicate a missing H atom, an intended radical center, "
                                "or a multiple-bond/aromatic bond-order assignment that the input format does not encode.",
                            )
                        )
                if degree > max_allowed:
                    issues.append(
                        AtomIssue(
                            atom.index,
                            sym,
                            "unusual_coordination",
                            f"Detected {degree} neighbors from connectivity without reliable bond orders; allowed/common valence set is {sorted(allowed)}. Check for wrong bonds or close contacts.",
                        )
                    )
    return issues


def fragments_from_graph(structure: StructureRecord, G: nx.Graph) -> List[Dict[str, object]]:
    comps = sorted(nx.connected_components(G), key=lambda c: (len(c), min(c)), reverse=True)
    out: List[Dict[str, object]] = []
    for frag_id, comp in enumerate(comps, start=1):
        indices = sorted(int(i) for i in comp)
        atoms = [structure.atoms[i] for i in indices]
        out.append({
            "fragment_id": frag_id,
            "natoms": len(indices),
            "formula": molecular_formula(atoms),
            "atom_indices": [i + 1 for i in indices],
        })
    return out


def validate_structure(structure: StructureRecord, declared_state_text: Optional[str] = None, tol: float = DEFAULT_TOL,
                       metal_tol: float = DEFAULT_METAL_TOL, force_distance: bool = False) -> StructureCheckResult:
    declared_tuple = parse_declared_state(declared_state_text)
    total_z = int(sum(a.atomic_num for a in structure.atoms))
    formal_sum_raw = sum(a.formal_charge for a in structure.atoms)
    # Formal atom charges are meaningful for RDKit-derived formats. For XYZ and
    # Gaussian Cartesian inputs, the AtomRecord formal charges are placeholder zeros.
    formal_sum = int(formal_sum_raw) if "rdkit_formal_charge_sum" in structure.metadata else None

    if structure.explicit_bonds and not force_distance:
        bonds = structure.explicit_bonds
        source = "explicit bonds from input format"
    else:
        bonds = build_distance_bonds(structure, tol=tol, metal_tol=metal_tol)
        source = f"distance-based covalent radii, tol={tol}, metal_tol={metal_tol}"

    G = build_graph(structure, bonds)
    fragments = fragments_from_graph(structure, G)
    isolated = [i + 1 for i, degree in G.degree() if degree == 0]
    close_contacts = check_close_contacts(structure)
    issues = check_atom_coordination(structure, G)
    inferred = infer_state(structure, declared_tuple)

    declared_state: Optional[Dict[str, object]] = None
    messages: List[str] = []
    if declared_tuple is not None:
        dq, dm, label = declared_tuple
        dne = electron_count(structure.atoms, dq)
        parity = spin_parity_ok(dne, dm)
        declared_state = {
            "label": label,
            "charge": dq,
            "multiplicity": dm,
            "electron_count": dne,
            "parity_consistent": parity,
        }
        if not parity:
            messages.append(
                f"User-declared state {label} gives charge/multiplicity {dq} {dm}, but electron count {dne} is not consistent with multiplicity {dm}."
            )
        if structure.file_charge is not None and structure.file_charge != dq:
            messages.append(
                f"Declared charge {dq} conflicts with explicit file charge {structure.file_charge}."
            )
        if structure.file_multiplicity is not None and structure.file_multiplicity != dm:
            messages.append(
                f"Declared multiplicity {dm} conflicts with explicit file multiplicity {structure.file_multiplicity}."
            )

    if len(fragments) > 1:
        messages.append(f"Detected {len(fragments)} disconnected fragments/molecules.")
    if isolated:
        messages.append(f"Detected isolated atoms: {isolated}.")
    if close_contacts:
        messages.append(f"Detected {len(close_contacts)} suspiciously short contact(s).")
    if issues:
        messages.append(f"Detected {len(issues)} atom-level coordination/valence warning(s).")
    if not bool(inferred["parity_consistent"]):
        messages.append("Inferred/provisional charge and multiplicity are not electron-count parity consistent.")
    if bool(inferred["needs_user_confirmation"]):
        messages.append("Charge/multiplicity require user confirmation before Gaussian input generation.")

    severe = any(i.issue in {"isolated_atom", "too_many_neighbors", "metal_overcoordination"} for i in issues) or bool(close_contacts)
    if not messages:
        status = "PASS"
        messages.append("No obvious connectivity, geometry, or charge/spin consistency problems detected.")
    elif severe or (declared_state and not declared_state["parity_consistent"]):
        status = "REVIEW_REQUIRED"
    else:
        status = "WARNING"

    return StructureCheckResult(
        name=structure.name,
        source=structure.source,
        source_format=structure.source_format,
        natoms=len(structure.atoms),
        formula=molecular_formula(structure.atoms),
        total_nuclear_charge=total_z,
        explicit_file_charge=structure.file_charge,
        explicit_file_multiplicity=structure.file_multiplicity,
        formal_charge_sum=formal_sum,
        electron_count_if_neutral=electron_count(structure.atoms, 0),
        fragments=fragments,
        bond_count=G.number_of_edges(),
        connectivity_source=source,
        isolated_atoms=isolated,
        close_contacts=close_contacts,
        atom_issues=[asdict(i) for i in issues],
        declared_state=declared_state,
        inferred_state=inferred,
        status=status,
        messages=messages,
    )


def print_summary_report(result: StructureCheckResult, max_issues: int = 12) -> None:
    """Compact default report for normal interactive use.

    The detailed report remains available with --details. The goal here is to
    show the chemically important result without flooding the terminal.
    """
    inferred = result.inferred_state
    rows = [
        ("Name", result.name),
        ("Format", result.source_format),
        ("Atoms", result.natoms),
        ("Formula", result.formula),
        ("Fragments", len(result.fragments)),
        ("Bonds", result.bond_count),
        ("Connectivity", result.connectivity_source),
        ("Charge/Multiplicity", f"{inferred['charge']} {inferred['multiplicity']}"),
        ("Charge source", inferred["charge_source"]),
        ("Spin source", inferred["multiplicity_source"]),
        ("Parity OK", inferred["parity_consistent"]),
        ("Confirm q/m?", inferred["needs_user_confirmation"]),
        ("Status", result.status),
    ]
    width = max(len(k) for k, _ in rows)
    print("=" * 78)
    print("STEP 1 SUMMARY")
    print("=" * 78)
    for key, value in rows:
        print(f"{key:<{width}} : {value}")

    if result.atom_issues:
        print("")
        print("Atom-level warnings")
        print("-" * 78)
        for issue in result.atom_issues[:max_issues]:
            print(f"Atom {issue['atom_index']} {issue['symbol']}: {issue['issue']}")
        if len(result.atom_issues) > max_issues:
            print(f"... {len(result.atom_issues) - max_issues} more warning(s). Use --details for full text.")

    if result.close_contacts:
        print("")
        print("Suspicious short contacts")
        print("-" * 78)
        for contact in result.close_contacts[:max_issues]:
            print(f"Atoms {contact['atom_i']}-{contact['atom_j']} ({contact['elements']}), d={contact['distance_A']} A")
        if len(result.close_contacts) > max_issues:
            print(f"... {len(result.close_contacts) - max_issues} more contact(s). Use --details for full text.")

    if result.messages:
        print("")
        print("Messages")
        print("-" * 78)
        for msg in result.messages[:max_issues]:
            print(f"- {msg}")
        if len(result.messages) > max_issues:
            print(f"... {len(result.messages) - max_issues} more message(s). Use --details for full text.")
    print("")


def print_report(result: StructureCheckResult, max_indices: int = 25) -> None:
    print("=" * 78)
    print("STEP 1: STRUCTURE / CONNECTIVITY / STATE CHECK")
    print("=" * 78)
    print(f"Name                  : {result.name}")
    print(f"Source                : {result.source}")
    print(f"Format                : {result.source_format}")
    print(f"Atoms                 : {result.natoms}")
    print(f"Formula               : {result.formula}")
    print(f"Total nuclear charge  : {result.total_nuclear_charge}")
    print(f"Bonds                 : {result.bond_count}")
    print(f"Connectivity source   : {result.connectivity_source}")
    print(f"Status                : {result.status}")
    print("")

    print("Fragments / molecules")
    print("-" * 78)
    for frag in result.fragments:
        indices = frag["atom_indices"]
        if len(indices) > max_indices:
            shown = indices[:max_indices]
            idx_text = f"{shown} ... ({len(indices)} atoms total)"
        else:
            idx_text = str(indices)
        print(f"Fragment {frag['fragment_id']:>2}: atoms={frag['natoms']:>5}, formula={frag['formula']}, indices={idx_text}")
    print("")

    print("Charge / multiplicity information")
    print("-" * 78)
    print(f"Explicit file charge        : {result.explicit_file_charge}")
    print(f"Explicit file multiplicity  : {result.explicit_file_multiplicity}")
    print(f"Formal charge sum           : {result.formal_charge_sum}")
    print(f"Electrons if neutral        : {result.electron_count_if_neutral}")
    inferred = result.inferred_state
    print(f"Provisional charge/mult     : {inferred['charge']} {inferred['multiplicity']}")
    print(f"Electron count used         : {inferred['electron_count']}")
    print(f"Charge source               : {inferred['charge_source']}")
    print(f"Multiplicity source         : {inferred['multiplicity_source']}")
    print(f"Parity consistent           : {inferred['parity_consistent']}")
    print(f"Needs user confirmation     : {inferred['needs_user_confirmation']}")
    print(f"Note                        : {inferred['note']}")
    if result.declared_state:
        d = result.declared_state
        print(f"User-declared state         : {d['label']} -> {d['charge']} {d['multiplicity']}")
        print(f"Declared parity consistent  : {d['parity_consistent']}")
    print("")

    if result.close_contacts:
        print("Suspicious short contacts")
        print("-" * 78)
        for c in result.close_contacts:
            print(f"Atoms {c['atom_i']}-{c['atom_j']} ({c['elements']}), d={c['distance_A']} A: {c['message']}")
        print("")

    if result.atom_issues:
        print("Atom-level warnings")
        print("-" * 78)
        for issue in result.atom_issues:
            print(f"Atom {issue['atom_index']} {issue['symbol']}: {issue['issue']} - {issue['detail']}")
        print("")

    print("Messages")
    print("-" * 78)
    for msg in result.messages:
        print(f"- {msg}")
    print("")


def write_json(result: StructureCheckResult, out_path: Path) -> None:
    out_path.write_text(json.dumps(asdict(result), indent=2), encoding="utf-8")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Step 1: check structure, connectivity, fragments, valence/coordination, and charge/spin consistency before Gaussian input generation."
    )
    parser.add_argument("--input", "-i", help="Input structure file: .com/.gjf/.gau/.inp, .xyz, .pdb, .mol/.sdf/.mol2")
    parser.add_argument("--smiles", help="SMILES string. A 3D structure will be generated with RDKit or Open Babel.")
    parser.add_argument("--name", help="Molecule/system name. Used mainly with --smiles.")
    parser.add_argument("--state", help="User-declared state: neutral, cation, anion, radical, radical-cation, radical-anion, triplet, or 'charge multiplicity' like '0 1'.")
    parser.add_argument("--tol", type=float, default=DEFAULT_TOL, help=f"Distance connectivity tolerance for normal atoms. Default: {DEFAULT_TOL}")
    parser.add_argument("--metal-tol", type=float, default=DEFAULT_METAL_TOL, help=f"Distance connectivity tolerance for metals. Default: {DEFAULT_METAL_TOL}")
    parser.add_argument("--force-distance", action="store_true", help="Ignore explicit bonds from MOL/SDF/PDB/SMILES and rebuild connectivity from distances.")
    parser.add_argument("--json", action="store_true", help="Also write a JSON report.")
    parser.add_argument("--details", action="store_true", help="Print the full detailed report instead of the compact summary.")
    parser.add_argument("--verbose", action="store_true", help="Print optional backend/parser diagnostics, such as RDKit/Open Babel import errors.")
    parser.add_argument("--out-prefix", default=None, help="Output prefix for JSON report. Default: molecule name.")
    args = parser.parse_args(argv)

    try:
        structure = load_structure(args.input, args.smiles, args.name)
        result = validate_structure(
            structure,
            declared_state_text=args.state,
            tol=args.tol,
            metal_tol=args.metal_tol,
            force_distance=args.force_distance,
        )
        if args.verbose:
            if not RDKIT_AVAILABLE and RDKIT_IMPORT_ERROR:
                print("RDKit diagnostic:", file=sys.stderr)
                print(RDKIT_IMPORT_ERROR, file=sys.stderr)
            if not OPENBABEL_PYTHON_AVAILABLE and OPENBABEL_IMPORT_ERROR:
                print("Open Babel Python diagnostic:", file=sys.stderr)
                print(OPENBABEL_IMPORT_ERROR, file=sys.stderr)
        if args.details:
            print_report(result)
        else:
            print_summary_report(result)
        if args.json:
            prefix = sanitize_name(args.out_prefix or result.name)
            out = Path(f"{prefix}_step1_structure_check.json")
            write_json(result, out)
            print(f"JSON report written to: {out}")
        # Nonzero exit only for cases where proceeding is risky.
        return 0 if result.status in {"PASS", "WARNING"} else 2
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
