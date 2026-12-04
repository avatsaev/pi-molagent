#!/usr/bin/env python3
"""
check_structure.py -- validate one molecular structure before a Gaussian input is written.

Reads a Gaussian input, XYZ, PDB, MOL/SDF or MOL2 file through structure-convert's molio, or builds 3D
coordinates from a SMILES with RDKit; builds or reads the connectivity; counts the fragments; checks elements,
close contacts, isolated atoms and coordination/valence; reports what can be said about charge and multiplicity
and compares it with a user-declared state. Coordinate-only formats do not define the charge, the spin or the
bond orders: the state is a provisional candidate the user confirms. Standard library, RDKit for --smiles only.

Examples
--------
    check_structure.py --input molecule.xyz
    check_structure.py --input molecule.com --state neutral
    check_structure.py --smiles "c1ccccc1" --name benzene
    check_structure.py --input complex.xyz --state radical-anion --tol 1.25
    check_structure.py --input molecule.sdf --json
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import math
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
sys.path.insert(0, str(skill_dir("structure-convert") / "scripts"))
import molio  # noqa: E402
from molio import elements, fmt_mol2, fmt_pdb, fmt_qc, fmt_sdf, fmt_xyz  # noqa: E402

# Allowed valences of the elements outside TYPICAL_VALENCES: the positive entries of RDKit 2025.09's
# periodic-table valence lists (an element with only "any" or 0 there has none).
ELEMENT_VALENCES: Dict[str, Set[int]] = {
    "H": {1}, "Li": {1}, "Be": {2}, "B": {3}, "C": {4}, "N": {3}, "O": {2}, "F": {1}, "Na": {1}, "Mg": {2},
    "Al": {3}, "Si": {4}, "P": {3, 5}, "S": {2, 4, 6}, "Cl": {1}, "K": {1}, "Ca": {2}, "Ga": {3}, "Ge": {4},
    "As": {3, 5}, "Se": {2, 4, 6}, "Br": {1}, "Rb": {1}, "Sr": {2}, "In": {3}, "Sn": {2, 4}, "Sb": {3, 5},
    "Te": {2, 4, 6}, "I": {1, 3, 5}, "Xe": {2, 4, 6}, "Cs": {1}, "Ba": {2}, "Pb": {2, 4}, "Bi": {3, 5},
    "Po": {2, 4, 6}, "At": {1, 3, 5}, "Fr": {1}, "Ra": {2}
}

GAUSSIAN_EXTENSIONS = {".com", ".gjf", ".gau", ".inp"}
XYZ_EXTENSIONS = {".xyz"}
PDB_EXTENSIONS = {".pdb", ".ent"}
MOL_EXTENSIONS = {".mol", ".sdf", ".mol2"}

DEFAULT_TOL = 1.20
DEFAULT_METAL_TOL = 1.35
OVERLAP_FACTOR = 0.40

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
    z = elements.Z.get(normalize_element_token(token))
    if not z:
        raise ValueError(f"Unknown element '{token}'")
    return int(z)


def z_to_symbol(z: int) -> str:
    z = int(z)
    if 1 <= z < len(elements.SYMBOLS):
        return elements.SYMBOLS[z]
    raise ValueError(f"Invalid atomic number {z}")


def is_metal(z: int) -> bool:
    return int(z) in METAL_ATOMIC_NUMBERS


def element_valences(symbol: str) -> Optional[Set[int]]:
    """Allowed valences of an element outside TYPICAL_VALENCES (ELEMENT_VALENCES), else None."""
    vals = ELEMENT_VALENCES.get(z_to_symbol(symbol_to_z(symbol)))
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
    """molio's covalent radius (Cordero 2008, Z 1..103); a period-wise guess above."""
    normalized = normalize_element_token(symbol)
    r = elements.COVALENT.get(normalized)
    if r:
        return r
    z = symbol_to_z(normalized)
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


def rdkit():
    """RDKit's Chem and AllChem, imported for --smiles only."""
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):  # a broken RDKit/NumPy build prints long ABI tracebacks
            from rdkit import Chem, RDLogger
            from rdkit.Chem import AllChem
    except Exception as exc:
        raise ValueError(f"RDKit is not usable: {exc} {err.getvalue().strip()}".strip())
    RDLogger.DisableLog("rdApp.*")
    return Chem, AllChem


def rdkit_mol_to_structure(mol, source: str, source_format: str, name: str, add_hs_for_smiles: bool = False) -> StructureRecord:
    Chem, AllChem = rdkit()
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


BOND_ORDERS = {"1": 1.0, "2": 2.0, "3": 3.0, "ar": 1.5, "am": 1.5}  # molio's orders; any other is 1.0


def structure_from_molio(m, path: Path, source_format: str, metadata: Dict[str, object], formal: bool = False,
                         file_charge: Optional[int] = None, file_multiplicity: Optional[int] = None) -> StructureRecord:
    """A StructureRecord of a molio Structure: elements (D/T as H), positions, bonds with their orders,
    formal charges when the format carries them."""
    atoms: List[AtomRecord] = []
    for k, a in enumerate(m.atoms, 1):
        if a.el == elements.DUMMY:
            raise ValueError(f"Unknown element '{a.name or a.el}'")
        z = symbol_to_z(a.el)
        atoms.append(AtomRecord(k, z_to_symbol(z), z, a.x, a.y, a.z, int(a.formal or 0) if formal else 0))
    if not atoms:
        raise ValueError(f"No atoms found in {path}")
    bonds = [(min(i, j), max(i, j), BOND_ORDERS.get(o, 1.0)) for i, j, o in m.bonds]
    if m.notes:
        metadata = dict(metadata, reader_notes=list(m.notes))
    return StructureRecord(str(path), source_format, sanitize_name(path.stem), atoms, bonds or None,
                           file_charge, file_multiplicity, metadata)


def parse_gaussian_file(path: Path) -> StructureRecord:
    m = fmt_qc.read_gaussian_input(molio.read_text(str(path)), 1, str(path))
    if m.charge is None or m.mult is None:
        raise ValueError("Could not find a valid Gaussian charge/multiplicity line followed by coordinates")
    metadata: Dict[str, object] = {}
    if m.bonds:
        metadata["gaussian_connectivity_bonds"] = len(m.bonds)
        metadata["bond_orders_reliable"] = True
    return structure_from_molio(m, path, "gaussian", metadata, file_charge=m.charge, file_multiplicity=m.mult)


def parse_xyz_file(path: Path) -> StructureRecord:
    m = fmt_xyz.read(molio.read_text(str(path)), 1, str(path))
    return structure_from_molio(m, path, "xyz", {"comment": m.title})


def parse_pdb_file(path: Path) -> StructureRecord:
    m = fmt_pdb.read(molio.read_text(str(path)), 1, str(path))
    return structure_from_molio(m, path, "pdb", {"bond_orders_reliable": False, "pdb_bond_orders_unreliable": True})


def parse_mol2_file(path: Path) -> StructureRecord:
    m = fmt_mol2.read(molio.read_text(str(path)), 1, str(path))
    return structure_from_molio(m, path, "mol2", {"bond_orders_reliable": True, "rdkit_formal_charge_sum": 0},
                                file_charge=0)


def parse_mol_like_file(path: Path) -> StructureRecord:
    """MOL/SDF: the first record, its bond orders and formal charges (their total is the file's charge)."""
    if path.suffix.lower() == ".mol2":
        return parse_mol2_file(path)
    m = fmt_sdf.read(molio.read_text(str(path)), 1, str(path))
    q = int(sum(a.formal or 0 for a in m.atoms))
    return structure_from_molio(m, path, path.suffix.lower().lstrip(".") or "mol",
                                {"rdkit_formal_charge_sum": q, "bond_orders_reliable": True}, formal=True, file_charge=q)


def smiles_with_rdkit(smiles: str, name: Optional[str] = None) -> StructureRecord:
    Chem, _ = rdkit()
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError(f"RDKit could not parse SMILES: {smiles}")
    return rdkit_mol_to_structure(mol, smiles, "smiles", name or "smiles_structure", add_hs_for_smiles=True)


def parse_smiles(smiles: str, name: Optional[str] = None) -> StructureRecord:
    """3D coordinates from a SMILES, built by RDKit (ETKDG, then UFF)."""
    try:
        return smiles_with_rdkit(smiles, name)
    except Exception as exc:
        raise ValueError(f"Could not generate a 3D structure from SMILES with RDKit: {exc}")


def load_structure(path: Optional[str], smiles: Optional[str], name: Optional[str] = None) -> StructureRecord:
    if smiles:
        return parse_smiles(smiles, name)
    if not path:
        raise ValueError("Provide either --input or --smiles")
    p = Path(path)
    ext = p.suffix.lower()
    if ext in GAUSSIAN_EXTENSIONS:
        parsers = [parse_gaussian_file]
    elif ext in XYZ_EXTENSIONS:
        parsers = [parse_xyz_file]
    elif ext in PDB_EXTENSIONS:
        parsers = [parse_pdb_file]
    elif ext in MOL_EXTENSIONS:
        parsers = [parse_mol_like_file]
    else:  # another extension: the formats in turn
        parsers = [parse_gaussian_file, parse_xyz_file, parse_pdb_file, parse_mol2_file, parse_mol_like_file]
    errors: List[str] = []
    for parser_func in parsers:
        try:
            return parser_func(p)
        except Exception as exc:
            errors.append(f"{parser_func.__name__}: {exc}")
    raise ValueError(
        f"Could not parse input file '{p}' as any supported coordinate format "
        "(Gaussian input, XYZ, PDB, MOL/SDF, MOL2). Parser errors: " + " | ".join(errors[-5:]))


def distance(a: AtomRecord, b: AtomRecord) -> float:
    """|a - b|, summed in the order numpy's norm sums."""
    dx, dy, dz = a.x - b.x, a.y - b.y, a.z - b.z
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def build_distance_bonds(structure: StructureRecord, tol: float, metal_tol: float, include_hh: bool = False) -> List[Tuple[int, int, float]]:
    atoms = structure.atoms
    bonds: List[Tuple[int, int, float]] = []
    for i in range(len(atoms)):
        ai = atoms[i]
        ri = covalent_radius(ai.symbol)
        for j in range(i + 1, len(atoms)):
            aj = atoms[j]
            if not include_hh and ai.symbol == "H" and aj.symbol == "H":
                continue
            rj = covalent_radius(aj.symbol)
            factor = metal_tol if (is_metal(ai.atomic_num) or is_metal(aj.atomic_num)) else tol
            cutoff = factor * (ri + rj)
            d = distance(ai, aj)
            if d <= cutoff:
                bonds.append((i, j, 1.0))
    return bonds


class Graph:
    """The bond graph: atoms 0..n-1, each bond with its order; neighbours in the order bonds were added."""

    def __init__(self, n: int):
        self.adj: Dict[int, Dict[int, float]] = {i: {} for i in range(n)}

    def add_edge(self, i: int, j: int, order: float) -> None:
        self.adj[i][j] = order
        self.adj[j][i] = order

    def neighbors(self, i: int) -> Iterable[int]:
        return iter(self.adj[i])

    def degree_of(self, i: int) -> int:
        return len(self.adj[i])

    def degrees(self) -> List[Tuple[int, int]]:
        return [(i, len(nb)) for i, nb in self.adj.items()]

    def edges_of(self, i: int) -> List[Tuple[int, int, Dict[str, float]]]:
        return [(i, j, {"order": o}) for j, o in self.adj[i].items()]

    def number_of_edges(self) -> int:
        return sum(len(nb) for nb in self.adj.values()) // 2

    def connected_components(self) -> List[Set[int]]:
        seen: Set[int] = set()
        comps: List[Set[int]] = []
        for start in self.adj:
            if start in seen:
                continue
            comp, todo = {start}, [start]
            while todo:
                for nb in self.adj[todo.pop()]:
                    if nb not in comp:
                        comp.add(nb)
                        todo.append(nb)
            seen |= comp
            comps.append(comp)
        return comps


def build_graph(structure: StructureRecord, bonds: Sequence[Tuple[int, int, float]]) -> Graph:
    G = Graph(len(structure.atoms))
    for i, j, order in bonds:
        G.add_edge(int(i), int(j), float(order))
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
        "needs_user_confirmation": declared_state is None and (structure.file_charge is None or structure.file_multiplicity is None),
        "note": "Charge and multiplicity were read from file." if structure.file_charge is not None and structure.file_multiplicity is not None
                else "What the file does not carry comes from the user's --state." if declared_state is not None
                else "Geometry alone cannot uniquely determine total charge or spin; confirm before Gaussian input generation.",
    }


def check_close_contacts(structure: StructureRecord) -> List[Dict[str, object]]:
    contacts: List[Dict[str, object]] = []
    atoms = structure.atoms
    for i, ai in enumerate(atoms):
        ri = covalent_radius(ai.symbol)
        for j in range(i + 1, len(atoms)):
            aj = atoms[j]
            rj = covalent_radius(aj.symbol)
            d = distance(ai, aj)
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
    return distance(ai, aj)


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
    G: Graph,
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

def check_atom_coordination(structure: StructureRecord, G: Graph) -> List[AtomIssue]:
    issues: List[AtomIssue] = []
    has_reliable_bond_orders = bool(structure.explicit_bonds) and bool(
        structure.metadata.get("bond_orders_reliable", False)
    )
    explicit_hydrogens_present = any(a.symbol == "H" for a in structure.atoms)
    unreliable_bond_note = "PDB/CONECT or distance connectivity does not provide reliable bond orders."

    for atom in structure.atoms:
        idx0 = atom.index - 1
        degree = int(G.degree_of(idx0))
        sym = atom.symbol
        bond_order_sum = 0.0
        for _, nbr, data in G.edges_of(idx0):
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
            allowed = element_valences(sym)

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


def fragments_from_graph(structure: StructureRecord, G: Graph) -> List[Dict[str, object]]:
    comps = sorted(G.connected_components(), key=lambda c: (len(c), min(c)), reverse=True)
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
    isolated = [i + 1 for i, degree in G.degrees() if degree == 0]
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
    messages.extend(f"Reader note: {n}" for n in structure.metadata.get("reader_notes", []))  # shown, status unchanged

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
    parser = argparse.ArgumentParser(allow_abbrev=False,
        description="Step 1: check structure, connectivity, fragments, valence/coordination, and charge/spin consistency before Gaussian input generation."
    )
    parser.add_argument("--input", "-i", help="Input structure file: .com/.gjf/.gau/.inp, .xyz, .pdb, .mol/.sdf/.mol2")
    parser.add_argument("--smiles", help="SMILES string. RDKit builds the 3D structure.")
    parser.add_argument("--name", help="Molecule/system name. Used mainly with --smiles.")
    parser.add_argument("--state", help="User-declared state: neutral, cation, anion, radical, radical-cation, radical-anion, triplet, or 'charge multiplicity' like '0 1'.")
    parser.add_argument("--tol", type=float, default=DEFAULT_TOL, help=f"Distance connectivity tolerance for normal atoms. Default: {DEFAULT_TOL}")
    parser.add_argument("--metal-tol", type=float, default=DEFAULT_METAL_TOL, help=f"Distance connectivity tolerance for metals. Default: {DEFAULT_METAL_TOL}")
    parser.add_argument("--force-distance", action="store_true", help="Ignore explicit bonds of the file (Gaussian connectivity, PDB CONECT, MOL/SDF, MOL2) or of the SMILES and rebuild connectivity from distances.")
    parser.add_argument("--json", action="store_true", help="Also write a JSON report.")
    parser.add_argument("--details", action="store_true", help="Print the full detailed report instead of the compact summary.")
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
