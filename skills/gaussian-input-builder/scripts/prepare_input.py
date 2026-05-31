#!/usr/bin/env python3
"""
Step 2 for a future Codex-like Gaussian agent:
prepare a Gaussian input file after Step 1 structure/connectivity validation.

This script is intentionally designed to sit AFTER:
    1_check_structure_connectivity_checked_v1.py

Main responsibilities
---------------------
1. Reuse Step 1 to read and validate the molecular structure.
2. Stop or warn depending on Step 1 PASS/WARNING/REVIEW_REQUIRED status.
3. Confirm charge and multiplicity when Step 1 says confirmation is needed.
4. Interpret user-friendly calculation names into Gaussian route keywords.
5. Choose or ask for functional, basis set, solvent/SCRF model, and dispersion, validating functionals with Gaussian_Functional.txt when available.
6. Check basis availability using Gaussian_basisSets.txt, with conservative fallback rules.
7. Handle heavy/unsupported atoms conservatively using LANL2DZ or Gen/GenECP.
8. Support normal SCRF solvent names and SCRF=(*,Read) dielectric input.
9. Estimate mixed-solvent dielectric constants when requested, with warnings.
10. Add Gaussian symmetry-control keywords when requested; do not symmetrize coordinates.
11. Choose %chk, %mem, and %nprocshared safely unless the user overrides them.
12. Write a Gaussian .com/.gjf file with correct blank lines, including final
   empty lines after coordinates, Gen/GenECP sections, and SCRF Read sections.

Examples
--------
    python 2_prepare_gaussian_input.py --input molecule.xyz --interactive --write
    python 2_prepare_gaussian_input.py --input molecule.xyz --job opt --method B3LYP --write
    python 2_prepare_gaussian_input.py --input molecule.xyz --job optfreq --solvent chloroform --scrf-model SMD --write
    python 2_prepare_gaussian_input.py --smiles "c1ccccc1" --name benzene --job opt --write
    python 2_prepare_gaussian_input.py --input complex.mol --basis "6-31G(d,p)" --element-basis Cm=CM_basis.txt --write
    python 2_prepare_gaussian_input.py --input molecule.xyz --scrf-model IEFPCM --eps 3.0 --write
    python 2_prepare_gaussian_input.py --input molecule.xyz --scrf-model IEFPCM --mixed-solvent-volume-component "chloroform:phi=0.30" --mixed-solvent-volume-component "chlorobenzene:phi=0.70" --write
    python 2_prepare_gaussian_input.py --input pb_complex.mol --basis "6-31G(d,p)" --auto-lanl2dz-for-unsupported --write
    python 2_prepare_gaussian_input.py --input molecule.mol --method PBE0 --basis SDD --write

Notes
-----
- This script does not run Gaussian.
- It does not invent basis/ECP data. If an element-specific basis/ECP file is provided,
  it can automatically build a mixed Gen/GenECP block using a normal basis for the
  remaining atoms and the supplied basis/ECP for selected elements.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple


UNCERTAIN_WORDS = {
    "", "default", "auto", "automatic", "unknown", "do not know", "don't know",
    "dont know", "not sure", "unsure", "no idea", "you decide", "whatever",
}

GAS_PHASE_WORDS = {
    "", "gas", "gas phase", "vacuum", "none", "no solvent", "no scrf", "without solvent",
}

GENERIC_SOLVENT_WORDS = {
    "solvent", "with solvent", "use solvent", "solution", "scrf", "pcm", "iefpcm", "smd",
}

B3LYP_ALIASES = {"b3lyp", "b3-lyp"}
M062X_ALIASES = {"m062x", "m06-2x", "m06 2x"}
WB97XD_ALIASES = {"wb97xd", "omega b97xd", "omega-b97xd", "ωb97xd", "ω-b97xd"}

# Conservative offline basis-set coverage rules. These are not a replacement
# for Gaussian documentation or Basis Set Exchange. They are meant to prevent
# obviously bad default choices, especially light-atom Pople basis sets on heavy metals.
POPLE_H_TO_KR = set(range(1, 37))
STO3G_H_TO_XE = set(range(1, 55))
# Conservative LANL2DZ availability logic.
# Gaussian-style LANL2DZ is treated here as usable for light atoms through La
# and for Hf-Bi. For mixed GenECP fallback, only the ECP-covered ranges
# Na-La and Hf-Bi are used for unsupported heavy atoms. This avoids suggesting
# LANL2DZ for actinides such as Cm.
LANL2DZ_BUILTIN_Z = set(range(1, 58)) | set(range(72, 84))
LANL2DZ_ECP_Z = set(range(11, 58)) | set(range(72, 84))

# Official/primary places the future agent should use for online verification.
# The offline rules below are deliberately conservative and are not a full
# replacement for these sources.
GAUSSIAN_BASIS_SETS_URL = "https://gaussian.com/basissets/"
BASIS_SET_EXCHANGE_URL = "https://www.basissetexchange.org/"

# Skill-folder layout assumed here (set during pi-molagent integration):
#   skills/gaussian-input-builder/scripts/prepare_input.py   <- this file
#   skills/gaussian-input-builder/data/{basis_sets,functionals,solvents}.txt
#   skills/gaussian-structure-check/scripts/check_structure.py
# All defaults remain env-var overridable for users on non-skill layouts.
_THIS_DIR    = Path(__file__).resolve().parent
_SKILL_DIR   = _THIS_DIR.parent
_SKILLS_ROOT = _SKILL_DIR.parent
_DATA_DIR    = _SKILL_DIR / "data"
_STEP1_DEFAULT = str(_SKILLS_ROOT / "gaussian-structure-check" / "scripts" / "check_structure.py")

DEFAULT_STEP1_SCRIPT  = os.environ.get("GAUSSIAN_STEP1_SCRIPT",   _STEP1_DEFAULT)
DEFAULT_BASIS_DB      = os.environ.get("GAUSSIAN_BASIS_DB",       str(_DATA_DIR / "basis_sets.txt"))
DEFAULT_FUNCTIONAL_DB = os.environ.get("GAUSSIAN_FUNCTIONAL_DB",  str(_DATA_DIR / "functionals.txt"))
DEFAULT_SOLVENT_DB    = os.environ.get("GAUSSIAN_SOLVENT_DB",     str(_DATA_DIR / "solvents.txt"))

# Local periodic-table symbols for database range parsing. Step 1 remains the
# source of truth for parsed structures; this table is only for reading local
# Gaussian basis/functionality databases.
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
LOCAL_SYMBOL_TO_Z = {sym: z for z, sym in enumerate(ELEMENT_SYMBOLS) if sym}



@dataclass
class RouteDecision:
    method: str
    basis: str
    job_keywords: List[str]
    dispersion: Optional[str] = None
    scrf: Optional[str] = None
    extra_keywords: List[str] = field(default_factory=list)
    basis_mode: str = "builtin"  # builtin, gen, genecp
    post_molecule_blocks: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


@dataclass
class ResourceDecision:
    mem_gb: int
    nprocshared: int
    notes: List[str] = field(default_factory=list)


@dataclass
class GaussianInputDecision:
    title: str
    chk: str
    charge: int
    multiplicity: int
    route: RouteDecision
    resources: ResourceDecision
    output_file: Path
    notes: List[str] = field(default_factory=list)


def norm(text: Optional[str]) -> str:
    if text is None:
        return ""
    return re.sub(r"\s+", " ", str(text).strip().lower().replace("_", " "))


def sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name).strip())
    return cleaned or "structure"


def load_step1_module(script_path: str):
    path = Path(script_path)
    if not path.exists():
        # Also try beside this script.
        alt = Path(__file__).resolve().parent / script_path
        if alt.exists():
            path = alt
        else:
            raise FileNotFoundError(
                f"Could not find Step-1 script '{script_path}'. Put it in the current folder or pass --step1-script."
            )
    module_name = f"step1_connectivity_{abs(hash(str(path.resolve()))) & 0xFFFFFFFF}"
    spec = importlib.util.spec_from_file_location(module_name, str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load Step-1 script from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def state_text_for_step1(args) -> Optional[str]:
    """Choose the state string passed into Step 1.

    If explicit --charge and --multiplicity are provided, they are the most
    specific user instruction and should be used for Step-1 parity validation.
    This avoids contradictions such as --state neutral together with
    --multiplicity 2, where neutral means closed-shell 0 1 but the user really
    supplied 0 2.
    """
    if args.charge is not None and args.multiplicity is not None:
        return f"{int(args.charge)} {int(args.multiplicity)}"
    return args.state


def load_and_validate_structure(args, step1):
    structure = step1.load_structure(args.input, args.smiles, args.name)
    result = step1.validate_structure(
        structure,
        declared_state_text=state_text_for_step1(args),
        tol=args.tol,
        metal_tol=args.metal_tol,
        force_distance=args.force_distance,
    )
    return structure, result


def result_to_dict(result) -> Dict[str, object]:
    # Step 1 uses dataclasses; convert without importing its class definitions here.
    try:
        from dataclasses import asdict
        return asdict(result)
    except Exception:
        return result.__dict__


def print_step1_summary(result_dict: Dict[str, object]) -> None:
    print("=" * 72)
    print("STEP 1 VALIDATION SUMMARY")
    print("=" * 72)
    print(f"Status       : {result_dict.get('status')}")
    print(f"Name         : {result_dict.get('name')}")
    print(f"Formula      : {result_dict.get('formula')}")
    print(f"Atoms        : {result_dict.get('natoms')}")
    print(f"Bonds        : {result_dict.get('bond_count')}")
    print("Messages:")
    for msg in result_dict.get("messages", []):
        print(f"- {msg}")
    print("")


def ensure_step1_safe(result_dict: Dict[str, object], force: bool, interactive: bool) -> None:
    status = str(result_dict.get("status", "UNKNOWN"))
    if status == "REVIEW_REQUIRED" and not force:
        if interactive:
            ans = input("Step 1 returned REVIEW_REQUIRED. Continue anyway? [y/N]: ").strip().lower()
            if ans not in {"y", "yes"}:
                raise SystemExit("Stopped because Step 1 requires review.")
        else:
            raise SystemExit("Stopped: Step 1 returned REVIEW_REQUIRED. Use --force to continue anyway.")


def interpret_job(raw_job: Optional[str], interactive: bool) -> Tuple[List[str], str, List[str]]:
    notes: List[str] = []
    if raw_job is None and interactive:
        raw_job = input(
            "Calculation type (single point/energy, opt, geometry optimization, freq, opt+freq, TDDFT, NMR, TS, IRC, scan, custom) [opt]: "
        )
    key = norm(raw_job) or "opt"

    if key in {"single point", "single-point", "sp", "energy", "just energy", "single point energy"}:
        return ["SP"], "sp", notes
    if key in {"opt", "optimize", "optimization", "geometry optimization", "geom opt", "geometry optimize"}:
        return ["Opt"], "opt", notes
    if key in {"freq", "frequency", "frequencies", "vibrational frequency"}:
        return ["Freq"], "freq", notes
    if key in {"optfreq", "opt freq", "opt+freq", "optimization frequency", "opt and freq", "opt then freq"}:
        return ["Opt", "Freq"], "optfreq", notes
    if key in {"td", "tddft", "td-dft", "excited state", "excited states", "absorption"}:
        return ["TD"], "td", notes
    if key in {"nmr", "giao"}:
        notes.append("NMR job selected; adding NoSymm to avoid symmetry-related orientation/degeneracy issues in tensor analysis.")
        return ["NMR", "NoSymm"], "nmr", notes
    if key in {"ts", "transition state", "transition-state", "saddle point"}:
        return ["Opt=(TS,CalcFC,NoEigenTest)"], "ts", notes
    if key in {"irc"}:
        notes.append("IRC job selected. If no force constants are available from a checkpoint, consider adding IRC=CalcFC or IRC=RCFC manually.")
        return ["IRC"], "irc", notes
    if key in {"scan", "relaxed scan", "modredundant"}:
        notes.append("Scan jobs usually require a ModRedundant section after coordinates; provide it with --extra-section-file later if needed.")
        return ["Opt=ModRedundant"], "scan", notes
    if key in {"custom", "manual"}:
        return [], "custom", notes

    notes.append(f"Could not confidently interpret calculation type '{raw_job}'. Using Opt as a safe default.")
    return ["Opt"], "opt", notes



def resolve_local_database_path(path_text: Optional[str], default_name: str) -> Optional[Path]:
    """Resolve a local Gaussian-agent database file.

    Search order: explicit path/current working directory, directory containing
    this script, then return None if not found. This allows the final agent to
    keep Gaussian_basisSets.txt and Gaussian_Functional.txt beside the scripts.
    """
    candidate = Path(path_text or default_name)
    if candidate.exists():
        return candidate
    beside_script = Path(__file__).resolve().parent / candidate.name
    if beside_script.exists():
        return beside_script
    return None


def normalize_lookup_key(text: str) -> str:
    """Case-insensitive key for basis/method aliases.

    Remove spaces, hyphens, underscores, and slashes because Gaussian keyword
    spellings often vary as def2SVP/def2-SVP, PBE0/PBE-0, wB97XD/wB97X-D, etc.
    Keep parentheses and stars because they distinguish Pople variants.
    """
    return re.sub(r"[\s_\-/]+", "", str(text).strip().lower())


def split_alias_list(text: str) -> List[str]:
    """Split comma-separated aliases while respecting parentheses.

    Needed for aliases like 6-31G(d,p), where the comma is part of the
    Gaussian basis keyword rather than an alias separator.
    """
    aliases: List[str] = []
    current: List[str] = []
    depth = 0
    for ch in str(text):
        if ch == "(":
            depth += 1
        elif ch == ")" and depth > 0:
            depth -= 1
        if ch == "," and depth == 0:
            alias = "".join(current).strip()
            if alias:
                aliases.append(alias)
            current = []
        else:
            current.append(ch)
    alias = "".join(current).strip()
    if alias:
        aliases.append(alias)
    return aliases


def local_symbol_to_z(symbol: str) -> Optional[int]:
    if not symbol:
        return None
    s = symbol.strip()
    s = s[0].upper() + s[1:].lower()
    return LOCAL_SYMBOL_TO_Z.get(s)


def parse_element_range_expression(expr: str) -> Optional[Set[int]]:
    """Parse range strings from Gaussian_basisSets.txt.

    Supported examples:
      H-Kr
      H,Li-La,Hf-Bi
      H-Cl except Na,Mg
      all_except:Fr,Ra
    Return None for entries that the database marks as uncertain.
    """
    raw = str(expr).strip()
    low = raw.lower()
    if not raw or low in {"unknown_in_pdf_table", "see_notes", "unknown"}:
        return None

    if low.startswith("all_except:"):
        excluded_text = raw.split(":", 1)[1]
        excluded = {local_symbol_to_z(tok.strip()) for tok in excluded_text.split(",") if tok.strip()}
        excluded = {z for z in excluded if z is not None}
        return set(range(1, 119)) - excluded

    main = raw
    except_part = ""
    m = re.search(r"\s+except\s+", raw, flags=re.IGNORECASE)
    if m:
        main = raw[:m.start()].strip()
        except_part = raw[m.end():].strip()

    allowed: Set[int] = set()
    for token in re.split(r",", main):
        token = token.strip()
        if not token:
            continue
        if "-" in token:
            left, right = [part.strip() for part in token.split("-", 1)]
            z1 = local_symbol_to_z(left)
            z2 = local_symbol_to_z(right)
            if z1 is None or z2 is None:
                return None
            lo, hi = sorted((z1, z2))
            allowed.update(range(lo, hi + 1))
        else:
            z = local_symbol_to_z(token)
            if z is None:
                return None
            allowed.add(z)

    if except_part:
        for token in re.split(r",", except_part):
            z = local_symbol_to_z(token.strip())
            if z is not None:
                allowed.discard(z)

    return allowed


def parse_gaussian_basis_database(db_path: Optional[str]) -> Tuple[Dict[str, Dict[str, str]], Optional[Path]]:
    """Read Gaussian_basisSets.txt into an alias lookup table."""
    path = resolve_local_database_path(db_path, DEFAULT_BASIS_DB)
    if path is None:
        return {}, None

    records: Dict[str, Dict[str, str]] = {}
    in_table = False
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            in_table = line.lower() == "[basis_availability]"
            continue
        if not in_table or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 7:
            continue
        basis, aliases, applies_to, polarization, diffuse, ecp, notes = parts[:7]
        record = {
            "basis": basis,
            "aliases": aliases,
            "applies_to": applies_to,
            "polarization": polarization,
            "diffuse": diffuse,
            "ecp": ecp,
            "notes": notes,
            "source_file": str(path),
        }
        names = [basis] + split_alias_list(aliases)
        for name in names:
            records[normalize_lookup_key(name)] = record
    return records, path


def parse_gaussian_functional_database(db_path: Optional[str]) -> Tuple[Dict[str, Dict[str, str]], Optional[Path]]:
    """Read Gaussian_Functional.txt into an alias lookup table."""
    path = resolve_local_database_path(db_path, DEFAULT_FUNCTIONAL_DB)
    if path is None:
        return {}, None

    records: Dict[str, Dict[str, str]] = {}
    in_table = False
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            in_table = line.lower() == "[functional_keywords]"
            continue
        if not in_table or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 7:
            continue
        keyword, family, route_keyword, aliases, built_in_dispersion, dispersion_policy, notes = parts[:7]
        record = {
            "keyword": keyword,
            "family": family,
            "route_keyword": route_keyword or keyword,
            "aliases": aliases,
            "built_in_dispersion": built_in_dispersion,
            "dispersion_policy": dispersion_policy,
            "notes": notes,
            "source_file": str(path),
        }
        names = [keyword, route_keyword] + split_alias_list(aliases)
        for name in names:
            if name:
                records[normalize_lookup_key(name)] = record
    return records, path


def lookup_functional_record(method: str, functional_db: Optional[str] = None) -> Tuple[Optional[Dict[str, str]], Optional[Path]]:
    records, path = parse_gaussian_functional_database(functional_db or DEFAULT_FUNCTIONAL_DB)
    return records.get(normalize_lookup_key(method)), path


def functional_has_builtin_or_named_dispersion(method: str, functional_db: Optional[str] = None) -> bool:
    record, _ = lookup_functional_record(method, functional_db)
    if not record:
        return normalize_lookup_key(method) in {"wb97xd", "apfd", "b97d", "b97d3", "b2plypd", "b2plypd3", "mpw2plypd"}
    return record.get("built_in_dispersion", "").strip().lower() == "yes" or record.get("dispersion_policy", "").strip().lower() == "already_has_dispersion"


def choose_method(raw_method: Optional[str], interactive: bool, functional_db: Optional[str] = None) -> Tuple[str, List[str]]:
    notes: List[str] = []
    if raw_method is None and interactive:
        raw_method = input("Functional/method (Enter/unknown for B3LYP; e.g., B3LYP, M062X, wB97XD, PBE0): ")
    key = norm(raw_method)
    if key in UNCERTAIN_WORDS:
        return "B3LYP", ["Functional not specified; using B3LYP."]

    record, db_path = lookup_functional_record(str(raw_method), functional_db or DEFAULT_FUNCTIONAL_DB)
    if record:
        canonical = record.get("route_keyword") or record.get("keyword") or str(raw_method).strip()
        if db_path:
            notes.append(f"Functional '{raw_method}' recognized in {db_path.name}; using Gaussian keyword '{canonical}'.")
        return canonical, notes

    # Keep the old hard-coded aliases as an emergency fallback if the DB file is absent.
    if key in B3LYP_ALIASES:
        return "B3LYP", notes
    if key in M062X_ALIASES:
        return "M062X", notes
    if key in WB97XD_ALIASES:
        if interactive:
            omega = input("wB97XD selected. Use default omega or tuned omega? (default/tuned) [default]: ").strip().lower()
            if omega.startswith("tuned"):
                notes.append("Tuned omega requires a separate multi-calculation workflow; using default wB97XD route for now.")
        return "wB97XD", notes

    # Allow expert Gaussian method names, but warn when the local DB cannot verify them.
    method = str(raw_method).strip()
    if not method:
        return "B3LYP", ["Functional not specified; using B3LYP."]
    db_note = f" against {functional_db or DEFAULT_FUNCTIONAL_DB}" if functional_db or resolve_local_database_path(DEFAULT_FUNCTIONAL_DB, DEFAULT_FUNCTIONAL_DB) else ""
    notes.append(
        f"Using user-provided method '{method}', but it was not recognized{db_note}. "
        "Verify this keyword with Gaussian documentation before production use."
    )
    return method, notes

def normalize_basis_name(raw_basis: Optional[str]) -> str:
    if raw_basis is None:
        return ""
    return str(raw_basis).strip()


def default_basis_for_job(natoms: int, job_kind: str) -> str:
    # User-specified rule: optimization below 100 atoms -> 6-31G(d,p), above -> 6-31G(d).
    if natoms < 100:
        return "6-31G(d,p)"
    return "6-31G(d)"


def choose_basis(raw_basis: Optional[str], natoms: int, job_kind: str, interactive: bool) -> Tuple[str, List[str]]:
    notes: List[str] = []
    if raw_basis is None and interactive:
        raw_basis = input("Basis set (Enter/unknown for automatic suggestion): ")
    key = norm(raw_basis)
    if key in UNCERTAIN_WORDS:
        basis = default_basis_for_job(natoms, job_kind)
        notes.append(f"Basis not specified; using automatic default {basis} for {natoms} atoms.")
        return basis, notes
    return normalize_basis_name(raw_basis), notes


def element_symbols_and_z(structure) -> Tuple[List[str], List[int]]:
    pairs = sorted({(a.symbol, int(a.atomic_num)) for a in structure.atoms}, key=lambda x: x[1])
    return [p[0] for p in pairs], [p[1] for p in pairs]


def basis_support_check(basis: str, atomic_numbers: Iterable[int], basis_db: Optional[str] = None) -> Tuple[bool, List[int], str]:
    """Basis support check using Gaussian_basisSets.txt when available.

    Returns (ok, unsupported_z, message). The local database is built from the
    Gaussian basis-set table supplied by the user. If the basis is not found in
    the database, this falls back to conservative hard-coded rules so the script
    still protects against obviously unsafe inputs.
    """
    b = norm(basis).replace(" ", "")
    zs = sorted(set(int(z) for z in atomic_numbers))

    source_note = (
        f"Verify exact Gaussian built-in coverage at {GAUSSIAN_BASIS_SETS_URL}; "
        f"for external/custom basis sets use {BASIS_SET_EXCHANGE_URL}."
    )

    if b in {"gen", "genecp"}:
        return True, [], "Custom Gen/GenECP basis selected; availability depends on provided basis/ECP block."

    db_records, db_path = parse_gaussian_basis_database(basis_db or DEFAULT_BASIS_DB)
    record = db_records.get(normalize_lookup_key(basis)) if db_records else None
    if record:
        applies_to = record.get("applies_to", "")
        supported = parse_element_range_expression(applies_to)
        if supported is None:
            return False, zs, (
                f"Basis '{basis}' is present in {Path(record['source_file']).name}, but its applicability is '{applies_to}', "
                f"which requires explicit verification. {source_note}"
            )
        bad = [z for z in zs if z not in supported]
        ok = not bad
        msg = (
            f"Basis database check from {Path(record['source_file']).name}: '{basis}' maps to '{record.get('basis')}' "
            f"with applicability {applies_to}; ECP={record.get('ecp')}. {source_note}"
        )
        return ok, bad, msg

    # Fallback rules if the local database is missing or the basis keyword is absent.
    fallback_prefix = (
        f"Basis '{basis}' was not found in {basis_db or DEFAULT_BASIS_DB}; using conservative fallback rules. "
    )

    if b == "lanl2dz":
        bad = [z for z in zs if z not in LANL2DZ_BUILTIN_Z]
        return not bad, bad, fallback_prefix + "LANL2DZ fallback range: H, Li-La, Hf-Bi. " + source_note

    if re.match(r"^6-31", b):
        bad = [z for z in zs if z not in POPLE_H_TO_KR]
        return not bad, bad, fallback_prefix + "6-31 family fallback range: H-Kr. " + source_note

    if re.match(r"^6-311", b):
        bad = [z for z in zs if z not in POPLE_H_TO_KR]
        return not bad, bad, fallback_prefix + "6-311 family fallback range: H-Kr. " + source_note

    if b.startswith("sto-3g") or b.startswith("sto3g"):
        bad = [z for z in zs if z not in STO3G_H_TO_XE]
        return not bad, bad, fallback_prefix + "STO-3G fallback range: H-Xe. " + source_note

    if b.startswith("def2"):
        bad = [z for z in zs if z > 86]
        return not bad, bad, fallback_prefix + "def2 fallback range: through Rn. " + source_note

    if b.startswith("cc-pv") or b.startswith("aug-cc-pv"):
        supported = set(range(1, 19)) | set(range(20, 37))
        bad = [z for z in zs if z not in supported]
        return not bad, bad, fallback_prefix + "cc-pVXZ fallback range: H-Ar and Ca-Kr. " + source_note

    heavy_or_metal_like = [z for z in zs if z > 36 or z in LANL2DZ_ECP_Z]
    if heavy_or_metal_like:
        return False, heavy_or_metal_like, (
            fallback_prefix
            + "Unknown basis family for a system containing heavy/metal-like elements; do not proceed blindly. "
            + source_note
        )

    return True, [], fallback_prefix + "Unknown basis family accepted only for light-element system; verify online when possible. " + source_note

def z_to_symbol_map(step1, z_values: Iterable[int]) -> List[str]:
    return [step1.z_to_symbol(z) for z in z_values]


def lanl2dz_available_for_z_values(z_values: Iterable[int]) -> Tuple[bool, List[int]]:
    """Return whether LANL2DZ ECP fallback is available for these elements."""
    bad = [int(z) for z in sorted(set(z_values)) if int(z) not in LANL2DZ_ECP_Z]
    return not bad, bad


def build_mixed_lanl2dz_blocks(base_basis: str, supported_syms: Sequence[str], unsupported_syms: Sequence[str]) -> Tuple[str, str]:
    """Build orbital and ECP blocks for light atoms with base basis + heavy atoms with LANL2DZ."""
    basis_block_lines: List[str] = []
    if supported_syms:
        basis_block_lines.append(" ".join(supported_syms) + " 0")
        basis_block_lines.append(base_basis)
        basis_block_lines.append("****")
    basis_block_lines.append(" ".join(unsupported_syms) + " 0")
    basis_block_lines.append("LANL2DZ")
    basis_block_lines.append("****")

    ecp_block_lines = []
    ecp_block_lines.append(" ".join(unsupported_syms) + " 0")
    ecp_block_lines.append("LANL2DZ")
    return "\n".join(basis_block_lines), "\n".join(ecp_block_lines)



def strip_ansi_escape(text: str) -> str:
    """Remove terminal escape sequences that can appear in copied/pasted basis files."""
    return re.sub(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])", "", text)


def clean_gaussian_basis_text(text: str) -> str:
    """Clean a Gaussian-format basis/ECP text block without changing the data.

    This removes Basis Set Exchange metadata/comment lines beginning with !,
    strips terminal escape sequences, removes leading/trailing blank lines, and
    keeps the actual Gaussian block unchanged.
    """
    text = strip_ansi_escape(text.replace("\r\n", "\n").replace("\r", "\n"))
    out: List[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            # Keep internal blank lines only after actual data have started.
            if out:
                out.append("")
            continue
        if stripped.startswith("!"):
            continue
        out.append(line.rstrip())
    # Drop leading/trailing blank lines and collapse excessive final blanks.
    while out and not out[0].strip():
        out.pop(0)
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out)


def parse_element_file_specs(specs: Optional[Sequence[str]], label: str) -> Dict[str, Path]:
    """Parse repeated Element=path specifications.

    Example: --element-basis Cm=CM_basis.txt
    """
    parsed: Dict[str, Path] = {}
    for spec in specs or []:
        if "=" not in spec:
            raise ValueError(f"{label} must look like Element=path, e.g. Cm=CM_basis.txt. Got: {spec}")
        element, path_text = spec.split("=", 1)
        element = element.strip()
        path_text = path_text.strip()
        if not element or not path_text:
            raise ValueError(f"{label} must look like Element=path, e.g. Cm=CM_basis.txt. Got: {spec}")
        # Preserve user element spelling after normalizing only to conventional element case.
        element = element[0].upper() + element[1:].lower()
        p = Path(path_text)
        if not p.exists():
            raise FileNotFoundError(f"Basis/ECP file not found for {element}: {p}")
        parsed[element] = p
    return parsed


def ensure_basis_block_for_element(element: str, text: str) -> str:
    """Return an orbital basis block for one element.

    If the file already contains an element header such as 'Cm 0', it is kept.
    If it contains only shell lines, the header and final **** are added.
    """
    clean = clean_gaussian_basis_text(text)
    if not clean:
        raise ValueError(f"Empty basis block for {element}.")
    lines = clean.splitlines()
    header_re = re.compile(rf"^\s*{re.escape(element)}\s+0\s*$", re.IGNORECASE)
    has_header = any(header_re.match(line) for line in lines[:5])
    if not has_header:
        lines.insert(0, f"{element} 0")
    # Gaussian orbital Gen basis sections must be terminated with ****.
    if not any(line.strip() == "****" for line in lines[-3:]):
        lines.append("****")
    return "\n".join(lines).strip()


def ensure_ecp_block_for_element(element: str, text: str) -> str:
    """Return an ECP block for one element.

    Gaussian ECP sections do not use **** as a terminator; they end by a blank
    line in the final input file. If a user includes **** accidentally, remove it.
    """
    clean = clean_gaussian_basis_text(text)
    if not clean:
        raise ValueError(f"Empty ECP block for {element}.")
    lines = [line for line in clean.splitlines() if line.strip() != "****"]
    header_re = re.compile(rf"^\s*{re.escape(element)}\s+0\s*$", re.IGNORECASE)
    has_header = any(header_re.match(line) for line in lines[:5])
    if not has_header:
        lines.insert(0, f"{element} 0")
    return "\n".join(lines).strip()


def build_mixed_custom_basis_blocks(
    base_basis: str,
    structure,
    step1,
    element_basis_files: Optional[Sequence[str]],
    element_ecp_files: Optional[Sequence[str]],
    save_mixed_basis_file: Optional[str] = None,
) -> Tuple[str, str, List[str], List[str]]:
    """Build mixed Gen/GenECP blocks from element-specific basis/ECP files.

    Example target:
        C H 0
        6-31G(d,p)
        ****
        Cm 0
        <Cm basis>
        ****

    If any ECP file is supplied, the route basis becomes GenECP and a separate
    ECP post-molecule block is written after the orbital basis block.
    """
    basis_specs = parse_element_file_specs(element_basis_files, "--element-basis")
    ecp_specs = parse_element_file_specs(element_ecp_files, "--element-ecp")
    if not basis_specs and not ecp_specs:
        raise ValueError("No element-specific basis/ECP files were provided.")

    symbols, zs = element_symbols_and_z(structure)
    present = set(symbols)
    requested = set(basis_specs) | set(ecp_specs)
    missing = sorted(requested - present)
    if missing:
        raise ValueError(
            "Element-specific basis/ECP was provided for element(s) not present in the structure: "
            + ", ".join(missing)
        )

    if norm(base_basis) in {"gen", "genecp"}:
        raise ValueError(
            "When using --element-basis/--element-ecp, --basis should be the normal basis for the remaining atoms, "
            "for example --basis '6-31G(d,p)', not Gen/GenECP."
        )

    custom_basis_elements = set(basis_specs)
    custom_ecp_elements = set(ecp_specs)
    custom_elements = custom_basis_elements | custom_ecp_elements
    normal_elements = [sym for sym in symbols if sym not in custom_elements]

    basis_lines: List[str] = []
    if normal_elements:
        basis_lines.append(" ".join(normal_elements) + " 0")
        basis_lines.append(base_basis)
        basis_lines.append("****")

    for element in sorted(custom_basis_elements, key=lambda e: step1.symbol_to_z(e)):
        basis_lines.append(ensure_basis_block_for_element(element, basis_specs[element].read_text(encoding="utf-8", errors="replace")))

    # If an ECP is provided without a matching orbital basis file, use the base
    # basis for that element in the orbital block and the custom ECP below. This
    # is allowed, but the user should verify that the combination is meaningful.
    ecp_without_orbital = sorted(custom_ecp_elements - custom_basis_elements, key=lambda e: step1.symbol_to_z(e))
    for element in ecp_without_orbital:
        basis_lines.append(f"{element} 0")
        basis_lines.append(base_basis)
        basis_lines.append("****")

    basis_block = "\n".join(line for line in basis_lines if str(line).strip()).strip()
    if not basis_block:
        raise ValueError("Could not build mixed basis block.")

    ecp_block = ""
    if custom_ecp_elements:
        ecp_parts: List[str] = []
        for element in sorted(custom_ecp_elements, key=lambda e: step1.symbol_to_z(e)):
            ecp_parts.append(ensure_ecp_block_for_element(element, ecp_specs[element].read_text(encoding="utf-8", errors="replace")))
        ecp_block = "\n".join(ecp_parts).strip()

    notes = [
        "Generated mixed Gaussian basis block automatically from element-specific user-supplied basis/ECP file(s).",
        f"Base basis for remaining atoms: {base_basis}.",
    ]
    if custom_basis_elements:
        notes.append("Custom orbital basis supplied for: " + ", ".join(sorted(custom_basis_elements, key=lambda e: step1.symbol_to_z(e))) + ".")
    if custom_ecp_elements:
        notes.append("Custom ECP supplied for: " + ", ".join(sorted(custom_ecp_elements, key=lambda e: step1.symbol_to_z(e))) + ".")

    if save_mixed_basis_file:
        out = Path(save_mixed_basis_file)
        out.write_text(basis_block + "\n", encoding="utf-8")
        notes.append(f"Saved generated mixed orbital basis block to {out}.")

    if ecp_block:
        return "GenECP", "genecp", [basis_block, ecp_block], notes
    return "Gen", "gen", [basis_block], notes

def choose_basis_mode_after_check(
    basis: str,
    method: str,
    structure,
    step1,
    interactive: bool,
    force_basis: bool,
    basis_block_file: Optional[str],
    ecp_block_file: Optional[str],
    element_basis_files: Optional[Sequence[str]] = None,
    element_ecp_files: Optional[Sequence[str]] = None,
    save_mixed_basis_file: Optional[str] = None,
    auto_lanl2dz_for_unsupported: bool = False,
    basis_db: Optional[str] = None,
) -> Tuple[str, str, List[str], List[str]]:
    """Return route_basis, basis_mode, post_molecule_blocks, notes."""
    symbols, zs = element_symbols_and_z(structure)
    ok, bad_z, msg = basis_support_check(basis, zs, basis_db=basis_db)
    notes = [msg]
    post_blocks: List[str] = []

    if element_basis_files or element_ecp_files:
        route_basis, basis_mode, post_blocks, mixed_notes = build_mixed_custom_basis_blocks(
            base_basis=basis,
            structure=structure,
            step1=step1,
            element_basis_files=element_basis_files,
            element_ecp_files=element_ecp_files,
            save_mixed_basis_file=save_mixed_basis_file,
        )
        return route_basis, basis_mode, post_blocks, notes + mixed_notes

    if basis_block_file:
        basis_text = Path(basis_block_file).read_text(encoding="utf-8").strip()
        if ecp_block_file:
            ecp_text = Path(ecp_block_file).read_text(encoding="utf-8").strip()
            post_blocks = [basis_text, ecp_text]
            return "GenECP", "genecp", post_blocks, notes + ["Using user-provided basis and ECP block files."]
        post_blocks = [basis_text]
        return "Gen", "gen", post_blocks, notes + ["Using user-provided Gen basis block file."]

    if ok:
        return basis, "builtin", [], notes

    bad_symbols = z_to_symbol_map(step1, bad_z)
    warning = (
        f"Requested basis '{basis}' may be unavailable or inappropriate for: {', '.join(bad_symbols)}. "
        f"Check Gaussian built-in basis coverage at {GAUSSIAN_BASIS_SETS_URL}. "
        f"For extra/custom basis sets, visit {BASIS_SET_EXCHANGE_URL}."
    )
    notes.append(warning)

    if auto_lanl2dz_for_unsupported:
        lanl_ok, lanl_bad = lanl2dz_available_for_z_values(bad_z)
        if not lanl_ok:
            bad_lanl_symbols = z_to_symbol_map(step1, lanl_bad)
            raise SystemExit(
                warning
                + " LANL2DZ is not available/recommended by the conservative built-in rule for: "
                + ", ".join(bad_lanl_symbols)
                + ". Provide element-specific basis/ECP files with --element-basis/--element-ecp or use Basis Set Exchange."
            )
        supported = [z for z in zs if z not in bad_z]
        supported_syms = z_to_symbol_map(step1, supported)
        unsupported_syms = z_to_symbol_map(step1, bad_z)
        basis_block, ecp_block = build_mixed_lanl2dz_blocks(basis, supported_syms, unsupported_syms)
        notes.append(
            "Automatically using mixed GenECP: requested basis for supported atoms and LANL2DZ for unsupported/heavy atoms "
            "because --auto-lanl2dz-for-unsupported was used."
        )
        return "GenECP", "genecp", [basis_block, ecp_block], notes

    if not interactive and not force_basis:
        raise SystemExit(warning + " Use --force-basis to proceed, or choose LANL2DZ/GenECP options interactively.")

    if force_basis and not interactive:
        notes.append("--force-basis was used; proceeding with requested basis despite offline warning.")
        return basis, "builtin", [], notes

    print("\nBasis-set warning")
    print("-" * 72)
    print(warning)
    print("Options:")
    print("  1. Use LANL2DZ for all atoms")
    print("  2. Use mixed GenECP: current basis for supported atoms + LANL2DZ for unsupported/heavy atoms")
    print("  3. Provide basis/ECP block files from Basis Set Exchange")
    print("  4. Continue anyway with requested basis")
    print("  5. Stop")
    ans = input("Choose [2]: ").strip() or "2"

    if ans == "1":
        notes.append("User chose LANL2DZ for all atoms.")
        return "LANL2DZ", "builtin", [], notes

    if ans == "2":
        lanl_ok, lanl_bad = lanl2dz_available_for_z_values(bad_z)
        if not lanl_ok:
            bad_lanl_symbols = z_to_symbol_map(step1, lanl_bad)
            raise SystemExit(
                "LANL2DZ is not available/recommended by the conservative built-in rule for: "
                + ", ".join(bad_lanl_symbols)
                + ". Provide basis/ECP files from Basis Set Exchange instead."
            )
        supported = [z for z in zs if z not in bad_z]
        unsupported = bad_z
        supported_syms = z_to_symbol_map(step1, supported)
        unsupported_syms = z_to_symbol_map(step1, unsupported)
        if not supported_syms:
            notes.append("No supported light-atom group remained; using LANL2DZ as normal built-in basis.")
            return "LANL2DZ", "builtin", [], notes
        basis_block, ecp_block = build_mixed_lanl2dz_blocks(basis, supported_syms, unsupported_syms)
        notes.append("Using mixed GenECP: selected basis for supported atoms and LANL2DZ for unsupported/heavy atoms.")
        return "GenECP", "genecp", [basis_block, ecp_block], notes

    if ans == "3":
        bpath = input("Path to Gaussian-format basis block file: ").strip()
        epath = input("Path to ECP block file, if any (Enter for none): ").strip()
        if not bpath:
            raise SystemExit("No basis block file provided; stopping.")
        basis_text = Path(bpath).read_text(encoding="utf-8").strip()
        if epath:
            ecp_text = Path(epath).read_text(encoding="utf-8").strip()
            return "GenECP", "genecp", [basis_text, ecp_text], notes + ["Using user-provided basis/ECP text."]
        return "Gen", "gen", [basis_text], notes + ["Using user-provided Gen basis text."]

    if ans == "4":
        notes.append("User chose to continue with requested basis despite offline warning.")
        return basis, "builtin", [], notes

    raise SystemExit("Stopped by user.")



def normalize_solvent_key(text: str) -> str:
    """Normalize solvent names/aliases for local solvent database lookup."""
    return re.sub(r"[^a-z0-9]+", "", str(text).strip().lower())


def parse_solvent_properties_database(db_path: Optional[str]) -> Tuple[Dict[str, Dict[str, str]], Optional[Path]]:
    """Read solvent_properties.txt into an alias lookup table.

    Preferred compact table section:
        [solvent_properties]
        solvent_name | eps | aliases

    The third column is optional. This compact format is enough for ordinary
    dielectric lookup and volume-fraction mixed-solvent estimates. The parser
    also keeps backward compatibility with the longer format used in an older
    draft:
        canonical_name | gaussian_name | aliases | eps | mw_g_mol | density_g_ml | source | notes

    MW and density are optional and only needed for mole/amount-based mixture
    estimates.
    """
    path = resolve_local_database_path(db_path, DEFAULT_SOLVENT_DB)
    if path is None:
        return {}, None

    def _is_float(text: str) -> bool:
        try:
            float(str(text).strip())
            return True
        except Exception:
            return False

    records: Dict[str, Dict[str, str]] = {}
    in_table = False
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            in_table = line.lower() == "[solvent_properties]"
            continue
        if not in_table or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.split("|")]
        if len(parts) < 2:
            continue

        # Compact format: solvent_name | eps | aliases
        if _is_float(parts[1]):
            canonical = parts[0]
            eps = parts[1]
            aliases = parts[2] if len(parts) > 2 else ""
            gaussian_name = parts[3] if len(parts) > 3 and parts[3] else canonical
            mw = parts[4] if len(parts) > 4 else ""
            density = parts[5] if len(parts) > 5 else ""
            source = parts[6] if len(parts) > 6 else ""
            notes = parts[7] if len(parts) > 7 else ""
        # Backward-compatible long format.
        elif len(parts) >= 4 and _is_float(parts[3]):
            while len(parts) < 8:
                parts.append("")
            canonical, gaussian_name, aliases, eps, mw, density, source, notes = parts[:8]
        else:
            # Skip header rows or malformed records.
            continue

        if not canonical or not eps:
            continue
        try:
            float(eps)
        except ValueError:
            continue
        record = {
            "canonical_name": canonical,
            "gaussian_name": gaussian_name or canonical,
            "aliases": aliases,
            "eps": eps,
            "mw_g_mol": mw,
            "density_g_ml": density,
            "source": source,
            "notes": notes,
            "source_file": str(path),
        }
        names = [canonical, gaussian_name] + split_alias_list(aliases)
        for name in names:
            if name:
                records[normalize_solvent_key(name)] = record
    return records, path


def lookup_solvent_record(solvent_name: str, solvent_db: Optional[str] = None) -> Tuple[Optional[Dict[str, str]], Optional[Path]]:
    records, path = parse_solvent_properties_database(solvent_db or DEFAULT_SOLVENT_DB)
    return records.get(normalize_solvent_key(solvent_name)), path


def solvent_float_property(record: Dict[str, str], key: str) -> Optional[float]:
    value = str(record.get(key, "")).strip()
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def solvent_eps_from_database(solvent_name: str, solvent_db: Optional[str] = None) -> Tuple[float, List[str]]:
    record, path = lookup_solvent_record(solvent_name, solvent_db or DEFAULT_SOLVENT_DB)
    if not record:
        raise ValueError(
            f"Could not find solvent '{solvent_name}' in {solvent_db or DEFAULT_SOLVENT_DB}. "
            "Provide --eps, add the solvent to solvent_properties.txt, or use --mixed-solvent-experimental-eps."
        )
    eps = solvent_float_property(record, "eps")
    if eps is None or eps <= 0:
        raise ValueError(f"Solvent '{solvent_name}' has no valid positive eps value in {path or solvent_db}.")
    note = (
        f"Solvent database lookup from {Path(record['source_file']).name}: "
        f"{solvent_name} -> {record.get('gaussian_name') or record.get('canonical_name')}, "
        f"Eps={format_eps_value(eps)}."
    )
    return eps, [note]

def parse_mixed_solvent_component(spec: str, solvent_db: Optional[str] = None) -> Dict[str, float]:
    """Parse one mole/amount-based mixed-solvent component.

    Expected form:
        name:amount=1,MW=112.56,density=1.106,eps=5.62

    If MW, density, or eps are missing, this function tries to retrieve them
    from solvent_properties.txt. For volume-percent mixtures, prefer
    --mixed-solvent-volume-component because MW/density are not needed.
    """
    text = str(spec).strip()
    if not text:
        raise ValueError("Empty mixed-solvent component specification.")
    if ":" in text:
        name, rest = text.split(":", 1)
    else:
        name, rest = "component", text
    name = name.strip()
    values: Dict[str, object] = {"name": name}
    for part in re.split(r"[,;]", rest):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise ValueError(f"Mixed-solvent component field must look like key=value. Bad field: {part}")
        key, val = part.split("=", 1)
        key = key.strip().lower()
        val = val.strip()
        if key in {"amount", "n", "mol", "moles"}:
            values["amount"] = float(val)
        elif key in {"mw", "molecular_weight", "molecular-weight"}:
            values["mw"] = float(val)
        elif key in {"density", "rho"}:
            values["density"] = float(val)
        elif key in {"eps", "epsilon", "dielectric"}:
            values["eps"] = float(val)
        else:
            raise ValueError(f"Unknown mixed-solvent component key '{key}' in: {spec}")

    record = None
    if name and name != "component":
        record, _ = lookup_solvent_record(name, solvent_db or DEFAULT_SOLVENT_DB)
    if record:
        if "eps" not in values:
            eps = solvent_float_property(record, "eps")
            if eps is not None:
                values["eps"] = eps
        if "mw" not in values:
            mw = solvent_float_property(record, "mw_g_mol")
            if mw is not None:
                values["mw"] = mw
        if "density" not in values:
            rho = solvent_float_property(record, "density_g_ml")
            if rho is not None:
                values["density"] = rho

    for key in ("amount", "mw", "density", "eps"):
        if key not in values:
            raise ValueError(
                f"Mixed-solvent component '{name}' is missing {key}. Required: amount, MW, density, eps. "
                f"Provide the value explicitly, add it to {solvent_db or DEFAULT_SOLVENT_DB}, or use --mixed-solvent-volume-component for volume fractions."
            )
    if float(values["density"]) <= 0 or float(values["mw"]) <= 0 or float(values["amount"]) <= 0:
        raise ValueError("Mixed-solvent amount, MW, and density must be positive.")
    return values  # type: ignore[return-value]


def estimate_mixed_solvent_eps(component_specs: Optional[Sequence[str]], solvent_db: Optional[str] = None) -> Tuple[float, List[str]]:
    components = [parse_mixed_solvent_component(spec, solvent_db=solvent_db) for spec in (component_specs or [])]
    if not components:
        raise ValueError("No mixed-solvent components were provided.")
    volumes = []
    for c in components:
        # V_i = n_i * MW_i / density_i. With amount in relative molar units,
        # this gives relative volumes; units cancel in phi_i.
        volumes.append(float(c["amount"]) * float(c["mw"]) / float(c["density"]))
    total_v = sum(volumes)
    if total_v <= 0:
        raise ValueError("Computed mixed-solvent volume is zero or negative.")
    eps_mix = 0.0
    parts = []
    for c, v in zip(components, volumes):
        phi = v / total_v
        eps_mix += phi * float(c["eps"])
        parts.append(f"{c['name']}: phi={phi:.4f}, eps={float(c['eps']):.4f}")
    notes = [
        "Mixed-solvent dielectric was estimated using a simple volume-fraction linear mixing rule.",
        "Use an experimental mixed-solvent dielectric constant when available; this estimate can be inaccurate for nonideal mixtures.",
        "Components: " + "; ".join(parts),
        f"Estimated eps_mix={eps_mix:.6g}.",
    ]
    return eps_mix, notes




def parse_mixed_solvent_volume_component(spec: str, solvent_db: Optional[str] = None) -> Dict[str, float]:
    """Parse one volume-fraction mixed-solvent component.

    Accepted examples:
        chloroform:phi=0.30
        chloroform:fraction=0.30
        chloroform:percent=30
        chloroform=0.30
        chloroform:30%

    The dielectric constant is read from solvent_properties.txt unless eps is
    provided explicitly in the component specification.
    """
    text = str(spec).strip()
    if not text:
        raise ValueError("Empty mixed-solvent volume component specification.")

    if ":" in text:
        name, rest = text.split(":", 1)
    elif "=" in text and re.match(r"^[^=]+\s*=\s*[-+]?\d", text):
        name, rest = text.split("=", 1)
        rest = "fraction=" + rest
    else:
        raise ValueError(
            "Mixed-solvent volume component must look like solvent:phi=0.30, solvent:percent=30, or solvent=0.30. "
            f"Got: {spec}"
        )

    name = name.strip()
    if not name:
        raise ValueError(f"Missing solvent name in mixed-solvent volume component: {spec}")

    values: Dict[str, object] = {"name": name}
    if rest.strip().endswith("%") and "=" not in rest:
        values["fraction"] = float(rest.strip()[:-1]) / 100.0
    elif "=" not in rest:
        values["fraction"] = float(rest.strip())
    else:
        for part in re.split(r"[,;]", rest):
            part = part.strip()
            if not part:
                continue
            if "=" not in part:
                raise ValueError(f"Mixed-solvent volume component field must look like key=value. Bad field: {part}")
            key, val = part.split("=", 1)
            key = key.strip().lower()
            val = val.strip()
            if key in {"phi", "fraction", "frac", "volume_fraction", "volume-fraction", "vfrac", "volfrac"}:
                values["fraction"] = float(val)
            elif key in {"percent", "percentage", "volume_percent", "volume-percent", "volpercent"}:
                values["fraction"] = float(val) / 100.0
            elif key in {"eps", "epsilon", "dielectric"}:
                values["eps"] = float(val)
            else:
                raise ValueError(f"Unknown mixed-solvent volume component key '{key}' in: {spec}")

    if "fraction" not in values:
        raise ValueError(f"Mixed-solvent volume component '{name}' is missing fraction/phi/percent.")
    if float(values["fraction"]) <= 0:
        raise ValueError("Mixed-solvent volume fraction must be positive.")

    if "eps" not in values:
        eps, lookup_notes = solvent_eps_from_database(name, solvent_db=solvent_db)
        values["eps"] = eps
        values["lookup_note"] = lookup_notes[0]

    return values  # type: ignore[return-value]


def estimate_mixed_solvent_eps_from_volume_components(
    volume_component_specs: Optional[Sequence[str]],
    solvent_db: Optional[str] = None,
) -> Tuple[float, List[str]]:
    components = [parse_mixed_solvent_volume_component(spec, solvent_db=solvent_db) for spec in (volume_component_specs or [])]
    if not components:
        raise ValueError("No mixed-solvent volume components were provided.")

    total_fraction = sum(float(c["fraction"]) for c in components)
    if total_fraction <= 0:
        raise ValueError("Total mixed-solvent volume fraction is zero or negative.")

    eps_mix = 0.0
    parts = []
    lookup_notes = []
    for c in components:
        phi = float(c["fraction"]) / total_fraction
        eps_i = float(c["eps"])
        eps_mix += phi * eps_i
        parts.append(f"{c['name']}: phi={phi:.4f}, eps={eps_i:.4f}")
        if c.get("lookup_note"):
            lookup_notes.append(str(c["lookup_note"]))

    notes = [
        "Mixed-solvent dielectric was estimated using a simple volume-fraction linear mixing rule.",
        "Use an experimental mixed-solvent dielectric constant when available; this estimate can be inaccurate for nonideal mixtures.",
        "This volume-fraction mode supports any number of solvent components; fractions are normalized if their sum is not exactly 1.0.",
        "Components: " + "; ".join(parts),
        f"Estimated eps_mix={eps_mix:.6g}.",
    ]
    if abs(total_fraction - 1.0) > 1.0e-6:
        notes.append(f"Input volume fractions summed to {total_fraction:.6g}; normalized internally before estimating eps_mix.")
    notes.extend(lookup_notes)
    return eps_mix, notes

def format_eps_value(value: float) -> str:
    return f"{float(value):.12g}"


def choose_solvent(
    raw_solvent: Optional[str],
    raw_scrf_model: Optional[str],
    interactive: bool,
    eps: Optional[float] = None,
    mixed_solvent_experimental_eps: Optional[float] = None,
    mixed_solvent_components: Optional[Sequence[str]] = None,
    mixed_solvent_volume_components: Optional[Sequence[str]] = None,
    scrf_read_lines: Optional[Sequence[str]] = None,
    solvent_db: Optional[str] = None,
    eps_from_solvent_db: bool = False,
) -> Tuple[Optional[str], List[str], List[str]]:
    """Choose SCRF route keyword and optional SCRF Read block(s)."""
    notes: List[str] = []
    read_block_lines: List[str] = []

    eps_value: Optional[float] = None
    if mixed_solvent_experimental_eps is not None:
        eps_value = float(mixed_solvent_experimental_eps)
        notes.append(f"Using user-provided experimental mixed-solvent dielectric constant Eps={format_eps_value(eps_value)}.")
    elif mixed_solvent_volume_components:
        eps_value, mix_notes = estimate_mixed_solvent_eps_from_volume_components(
            mixed_solvent_volume_components,
            solvent_db=solvent_db or DEFAULT_SOLVENT_DB,
        )
        notes.extend(mix_notes)
    elif mixed_solvent_components:
        eps_value, mix_notes = estimate_mixed_solvent_eps(mixed_solvent_components, solvent_db=solvent_db or DEFAULT_SOLVENT_DB)
        notes.extend(mix_notes)
    elif eps is not None:
        eps_value = float(eps)
        notes.append(f"Using user-provided dielectric constant Eps={format_eps_value(eps_value)}.")
    elif eps_from_solvent_db and norm(raw_solvent) not in GAS_PHASE_WORDS and norm(raw_solvent) not in GENERIC_SOLVENT_WORDS:
        eps_value, eps_notes = solvent_eps_from_database(str(raw_solvent), solvent_db=solvent_db or DEFAULT_SOLVENT_DB)
        notes.extend(eps_notes)

    if eps_value is not None:
        if eps_value <= 0:
            raise ValueError("Dielectric constant Eps must be positive.")
        read_block_lines.append(f"Eps={format_eps_value(eps_value)}")

    for line in list(scrf_read_lines or []):
        line = str(line).strip()
        if line:
            read_block_lines.append(line)

    if raw_solvent is None and interactive and not read_block_lines:
        raw_solvent = input("Solvent (Enter/gas for gas phase; otherwise give actual solvent name): ")

    model = str(raw_scrf_model or "IEFPCM").strip() or "IEFPCM"
    model_upper = model.upper()
    valid_known_models = {"IEFPCM", "PCM", "CPCM", "SMD"}
    model_used = model_upper if model_upper in valid_known_models else model
    if model_upper not in valid_known_models:
        notes.append(f"Using user-provided SCRF model '{model}'. Verify Gaussian support if uncertain.")

    # Read-style solvent/dielectric input.
    if read_block_lines:
        if model_upper == "SMD":
            solvent_key = norm(raw_solvent)
            if solvent_key in GAS_PHASE_WORDS or solvent_key in GENERIC_SOLVENT_WORDS:
                scrf = "SCRF=(SMD,Solvent=Generic,Read)"
            else:
                solvent = str(raw_solvent).strip()
                scrf = f"SCRF=(SMD,Solvent={solvent},Read)"
            notes.append(
                "Warning: Eps alone is not a complete definition of a custom SMD solvent. "
                "For rigorous custom SMD, provide all required SMD solvent descriptors with --scrf-read-line, "
                "or use PCM/IEFPCM with Eps for a dielectric-only continuum model."
            )
        else:
            scrf = f"SCRF=({model_used},Read)"
        return scrf, notes, ["\n".join(read_block_lines)]

    # Normal named-solvent behavior.
    key = norm(raw_solvent)
    if key in GAS_PHASE_WORDS:
        return None, ["Gas phase selected; no SCRF keyword will be written."], []

    if key in GENERIC_SOLVENT_WORDS:
        if interactive:
            raw_solvent = input("Which solvent? Example: water, chloroform, acetonitrile. Enter for gas phase: ")
            key = norm(raw_solvent)
            if key in GAS_PHASE_WORDS:
                return None, ["Gas phase selected; no SCRF keyword will be written."], []
        else:
            return None, ["Generic solvent request without solvent name; using gas phase to avoid invalid Solvent=solvent."], []

    solvent = str(raw_solvent).strip()
    if not solvent:
        return None, ["Gas phase selected; no SCRF keyword will be written."], []

    if raw_scrf_model is None and interactive:
        raw_scrf_model = input("SCRF model (IEFPCM, PCM, CPCM, or SMD) [IEFPCM]: ")
        model = str(raw_scrf_model or "IEFPCM").strip() or "IEFPCM"
        model_upper = model.upper()
        model_used = model_upper if model_upper in valid_known_models else model
    return f"SCRF=({model_used},Solvent={solvent})", notes, []

def choose_dispersion(method: str, raw_dispersion: Optional[str], interactive: bool, functional_db: Optional[str] = None) -> Tuple[Optional[str], List[str]]:
    notes: List[str] = []
    key = norm(raw_dispersion)
    method_key = norm(method).replace("-", "")

    if key in {"none", "no", "no dispersion", "off"}:
        return None, ["Dispersion correction disabled by user."]

    if raw_dispersion:
        val = str(raw_dispersion).strip()
        if functional_has_builtin_or_named_dispersion(method, functional_db):
            notes.append(f"{method} is marked as having built-in/named dispersion in the functional database; adding another EmpiricalDispersion keyword only because the user explicitly requested it.")
        if val.lower().startswith("empiricaldispersion"):
            return val, notes
        return f"EmpiricalDispersion={val}", notes

    if method.upper() == "B3LYP":
        return "EmpiricalDispersion=GD3BJ", ["B3LYP selected; adding EmpiricalDispersion=GD3BJ by default."]

    if functional_has_builtin_or_named_dispersion(method, functional_db):
        return None, [f"{method} is marked as having built-in/named dispersion; no extra EmpiricalDispersion keyword added by default."]

    return None, notes


def maybe_add_td_states(job_keywords: List[str], job_kind: str, td_states: Optional[int], interactive: bool) -> List[str]:
    if job_kind != "td":
        return job_keywords

    nstates = td_states
    if nstates is None and interactive:
        raw = input("Number of TD excited states [10]: ").strip()
        if raw:
            try:
                nstates = int(raw)
            except ValueError as exc:
                raise ValueError("Number of TD excited states must be an integer, e.g. 10.") from exc
        else:
            nstates = 10

    if nstates is None:
        nstates = 10
    try:
        nstates = int(nstates)
    except Exception as exc:
        raise ValueError("Number of TD excited states must be an integer, e.g. 10.") from exc
    if nstates <= 0:
        raise ValueError("Number of TD excited states must be positive.")

    return [f"TD(NStates={nstates})" if kw == "TD" else kw for kw in job_keywords]



def validate_point_group_text(point_group: Optional[str]) -> Optional[str]:
    """Validate a user-supplied Gaussian point-group label.

    This deliberately does not restrict to D groups. Gaussian point groups can
    include C1, Cs, Ci, C2v, D3, D6h, Td, Oh, Ih, etc. The script only checks
    that the label is a simple point-group token and leaves chemistry/symmetry
    correctness to Gaussian/user review.
    """
    if point_group is None:
        return None
    pg = str(point_group).strip()
    if not pg:
        return None
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", pg):
        raise ValueError(
            f"Invalid point group '{point_group}'. Use a simple Gaussian point-group label such as C1, Cs, C2v, D3, D6h, Td, Oh, or Ih."
        )
    return pg


def normalize_symmetry_axis(axis: Optional[str]) -> Optional[str]:
    if axis is None:
        return None
    ax = str(axis).strip().upper()
    if not ax:
        return None
    if ax not in {"X", "Y", "Z"}:
        raise ValueError("--symmetry-axis must be X, Y, or Z.")
    return ax


def choose_symmetry_keywords(
    raw_symmetry: Optional[str],
    point_group: Optional[str],
    symmetry_axis: Optional[str],
) -> Tuple[List[str], List[str]]:
    """Return Gaussian symmetry route keyword(s) and notes.

    Important design rule: this function only adds Gaussian route keywords. It
    does not modify/symmetrize coordinates. If the user has a C1 geometry and
    wants exact higher symmetry, they must supply a symmetrized geometry from a
    builder/GaussView or a future dedicated symmetrization workflow.
    """
    notes: List[str] = []
    key = norm(raw_symmetry)
    pg = validate_point_group_text(point_group)
    axis = normalize_symmetry_axis(symmetry_axis)

    if key in {"", "default", "auto", "automatic", "gaussian default"} and not pg and not axis:
        return [], notes

    if key in {"none", "no", "off", "nosymm", "no symm", "no symmetry", "c1"}:
        if pg or axis:
            notes.append("NoSymm was requested; ignoring --point-group/--symmetry-axis because symmetry is disabled.")
        return ["NoSymm"], notes

    # Interpret common user wording.
    if key in {"highest", "higher", "high", "loose", "approximate", "approx", "approximate highest"}:
        options = ["Loose"]
    elif key in {"follow", "symmetry follow"}:
        options = ["Follow"]
    elif key in {"auto", "automatic", "default", "gaussian default", "use", "on", "yes", "true", "symmetry"}:
        options = []
    elif key:
        raise ValueError(
            "Unsupported --symmetry value. Use auto/default, follow, loose/highest, nosymm, or none. "
            "Use --point-group for a specific point group such as C2v, D3, D6h, Td, Oh, or Ih."
        )
    else:
        options = []

    if pg:
        options.insert(0, f"PG={pg}")
        if "Follow" not in options:
            options.append("Follow")
    if axis:
        # Put Axis after PG when both are present.
        insert_at = 1 if options and options[0].startswith("PG=") else 0
        options.insert(insert_at, f"Axis={axis}")

    if not options:
        # User explicitly asked for automatic/default symmetry. Gaussian already
        # performs normal symmetry recognition, so no keyword is needed.
        return [], ["Gaussian default symmetry detection requested; no explicit Symmetry keyword was added."]

    if len(options) == 1:
        keyword = f"Symmetry={options[0]}"
    else:
        keyword = "Symmetry=(" + ",".join(options) + ")"

    notes.append(
        "Symmetry keyword added only to control Gaussian's symmetry handling. "
        "It does not convert a distorted C1 geometry into a true high-symmetry structure. "
        "For exact higher symmetry, provide a symmetrized coordinate file."
    )
    return [keyword], notes

def build_route_line(route: RouteDecision) -> str:
    # Custom route mode: do not prepend a fake CUSTOM/CUSTOM method/basis.
    if route.method.upper() == "CUSTOM" and route.basis.upper() == "CUSTOM":
        chunks = list(route.job_keywords)
    else:
        chunks = [f"{route.method}/{route.basis}"]
        chunks.extend(route.job_keywords)

    if route.dispersion:
        chunks.append(route.dispersion)
    if route.scrf:
        chunks.append(route.scrf)
    chunks.extend(route.extra_keywords)
    return "# " + " ".join(str(c).strip() for c in chunks if str(c).strip())


def parse_memory_to_mb(value: str) -> Optional[int]:
    """Parse common scheduler memory strings into MB.

    SLURM usually reports memory in MB, but some environments use suffixes such
    as K, M, G, or T.
    """
    if not value:
        return None
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)([KkMmGgTt]?)\s*", str(value))
    if not m:
        return None
    number = float(m.group(1))
    unit = m.group(2).upper()
    if unit == "K":
        return max(1, int(number / 1024))
    if unit in {"", "M"}:
        return max(1, int(number))
    if unit == "G":
        return max(1, int(number * 1024))
    if unit == "T":
        return max(1, int(number * 1024 * 1024))
    return None


def detect_total_memory_gb() -> Optional[int]:
    # Scheduler memory variables first.
    for key in ("SLURM_MEM_PER_NODE", "SLURM_MEM_PER_CPU", "PBS_MEM", "LSB_DJOB_MEMLIMIT"):
        val = os.environ.get(key)
        mb = parse_memory_to_mb(val or "")
        if mb is None:
            continue
        if key == "SLURM_MEM_PER_CPU":
            node_cpus_raw = os.environ.get("SLURM_CPUS_ON_NODE")
            if node_cpus_raw and node_cpus_raw.isdigit():
                cpus = max(1, int(node_cpus_raw))
            else:
                cpus = detect_allocated_cores() or 1
            mb *= cpus
        return max(1, mb // 1024)

    # Local/visible machine memory. This is a fallback for input preparation, not
    # a guarantee of the resources available in a future batch job.
    try:
        import psutil  # type: ignore
        return int(psutil.virtual_memory().total // (1024 ** 3))
    except Exception:
        pass

    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    return max(1, kb // (1024 * 1024))
    except Exception:
        return None
    return None


def detect_allocated_cores() -> Optional[int]:
    for key in ("SLURM_CPUS_PER_TASK", "SLURM_NTASKS", "SLURM_CPUS_ON_NODE", "PBS_NP", "NSLOTS"):
        val = os.environ.get(key)
        if val and val.isdigit():
            return max(1, int(val))

    # SLURM_JOB_CPUS_PER_NODE may look like "64(x2)"; use the leading integer.
    val = os.environ.get("SLURM_JOB_CPUS_PER_NODE")
    if val:
        m = re.match(r"\s*(\d+)", val)
        if m:
            return max(1, int(m.group(1)))

    # Fallback: visible CPU count on the current machine. This is not necessarily
    # the future Gaussian job allocation, so keep the note hidden unless --verbose.
    return os.cpu_count()


def suggest_nproc(override: Optional[int]) -> Tuple[int, List[str]]:
    if override is not None:
        nproc = int(override)
        if nproc < 1:
            raise ValueError("%nprocshared must be at least 1.")
        return nproc, ["Using user-provided %nprocshared."]

    cores = detect_allocated_cores() or 1
    if cores <= 4:
        nproc = max(1, cores - 1)
    elif cores <= 64:
        nproc = max(1, int(0.75 * cores))
    else:
        nproc = 64
    return nproc, [f"Detected {cores} available/allocated CPU cores; using {nproc}."]


def suggest_mem_gb(natoms: int, job_kind: str, override: Optional[int]) -> Tuple[int, List[str]]:
    if override:
        return int(override), ["Using user-provided %mem."]
    total = detect_total_memory_gb()
    if job_kind in {"freq", "optfreq", "td"}:
        base = 32 if natoms < 80 else 96 if natoms < 200 else 160
    elif job_kind in {"opt", "ts", "scan"}:
        base = 24 if natoms < 80 else 64 if natoms < 200 else 128
    elif job_kind == "sp":
        base = 8 if natoms < 80 else 32 if natoms < 200 else 64
    else:
        base = 16 if natoms < 80 else 48 if natoms < 200 else 96
    if total is None:
        return base, [f"Could not detect total RAM; using heuristic %mem={base}GB."]
    safe_cap = max(4, int(total * 0.70))
    mem = max(4, min(base, safe_cap))
    return mem, [f"Detected about {total}GB RAM; using %mem={mem}GB with safety reserve."]


def choose_resources(natoms: int, job_kind: str, mem_gb: Optional[int], nprocshared: Optional[int]) -> ResourceDecision:
    nproc, nproc_notes = suggest_nproc(nprocshared)
    mem, mem_notes = suggest_mem_gb(natoms, job_kind, mem_gb)
    return ResourceDecision(mem_gb=mem, nprocshared=nproc, notes=nproc_notes + mem_notes)


def unique_file_name(folder: Path, stem: str, suffix: str) -> str:
    candidate = folder / f"{stem}{suffix}"
    if not candidate.exists():
        return candidate.name
    i = 1
    while True:
        candidate = folder / f"{stem}_{i:02d}{suffix}"
        if not candidate.exists():
            return candidate.name
        i += 1


def validate_charge_multiplicity(step1, structure, charge: int, multiplicity: int) -> None:
    charge = int(charge)
    multiplicity = int(multiplicity)
    if multiplicity < 1:
        raise ValueError("Multiplicity must be at least 1.")
    if abs(charge) > max(8, len(structure.atoms) * 8):
        raise ValueError(
            f"Charge {charge} is unreasonably large for a structure with {len(structure.atoms)} atoms."
        )
    nelec = step1.electron_count(structure.atoms, charge)
    if not step1.spin_parity_ok(nelec, multiplicity):
        raise ValueError(
            f"Charge/multiplicity {charge} {multiplicity} is not electron-count consistent "
            f"for this structure ({nelec} electrons)."
        )


def choose_charge_mult(
    result_dict: Dict[str, object],
    interactive: bool,
    charge: Optional[int],
    multiplicity: Optional[int],
    step1,
    structure,
) -> Tuple[int, int, List[str]]:
    notes: List[str] = []
    inferred = result_dict.get("inferred_state", {}) or {}
    default_q = int(inferred.get("charge", 0))
    default_m = int(inferred.get("multiplicity", 1))

    # Allow partial overrides, but fill the missing value from Step 1.
    if charge is not None or multiplicity is not None:
        q = int(charge) if charge is not None else default_q
        m = int(multiplicity) if multiplicity is not None else default_m
        validate_charge_multiplicity(step1, structure, q, m)
        return q, m, ["Using user-provided charge/multiplicity override, validated by electron-count parity."]

    needs = bool(inferred.get("needs_user_confirmation", True))
    if interactive and needs:
        print("\nCharge/multiplicity confirmation")
        print("-" * 72)
        print(f"Step 1 provisional value: {default_q} {default_m}")
        print(str(inferred.get("note", "")))
        raw = input(f"Confirm or override as 'charge multiplicity' [{default_q} {default_m}]: ").strip()
        if raw:
            m = re.fullmatch(r"\s*([+-]?\d+)\s+([1-9]\d*)\s*", raw)
            if not m:
                raise ValueError("Charge/multiplicity must look like '0 1', '-1 2', or '1 2'.")
            q_val = int(m.group(1))
            mult_val = int(m.group(2))
            validate_charge_multiplicity(step1, structure, q_val, mult_val)
            return q_val, mult_val, ["Charge/multiplicity confirmed/overridden interactively and parity-validated."]

    validate_charge_multiplicity(step1, structure, default_q, default_m)
    return default_q, default_m, ["Using Step-1 inferred/provisional charge/multiplicity, parity-validated."]


def coordinate_lines(structure) -> List[str]:
    lines = []
    for atom in structure.atoms:
        lines.append(f"{atom.symbol:<3} {atom.x:>16.8f} {atom.y:>16.8f} {atom.z:>16.8f}")
    return lines


def ensure_gaussian_final_blank(text: str) -> str:
    """Return Gaussian input text ending with a real empty final line.

    Gaussian needs a blank line after the final coordinate/read-block section.
    In a text file this means two trailing newline characters, not just one.
    """
    return text.rstrip("\n") + "\n\n"


def build_gaussian_text(decision: GaussianInputDecision, structure) -> str:
    lines: List[str] = []
    lines.append(f"%chk={decision.chk}")
    lines.append(f"%mem={decision.resources.mem_gb}GB")
    lines.append(f"%nprocshared={decision.resources.nprocshared}")
    lines.append(build_route_line(decision.route))
    lines.append("")
    lines.append(decision.title)
    lines.append("")
    lines.append(f"{decision.charge} {decision.multiplicity}")
    lines.extend(coordinate_lines(structure))
    lines.append("")

    for block in decision.route.post_molecule_blocks:
        clean = str(block).strip()
        if clean:
            lines.extend(clean.splitlines())
            lines.append("")  # one blank line after each Gen/GenECP/SCRF Read block

    # Keep Gaussian input tidy: remove duplicate trailing blank logical lines, then
    # ensure the actual file ends with a real empty line (two trailing newlines).
    while len(lines) >= 2 and lines[-1] == "" and lines[-2] == "":
        lines.pop()
    return ensure_gaussian_final_blank("\n".join(lines))


def build_decision(args, structure, result_dict, step1) -> GaussianInputDecision:
    natoms = int(result_dict.get("natoms", len(structure.atoms)))
    job_keywords, job_kind, job_notes = interpret_job(args.job, args.interactive)

    if job_kind == "custom":
        if args.route:
            route_line = args.route.strip()
            if route_line.startswith("#"):
                route_line = route_line[1:].strip()
            # Minimal custom support: keep method/basis fields parse-safe.
            route = RouteDecision(
                method="CUSTOM",
                basis="CUSTOM",
                job_keywords=[route_line],
                notes=["Custom route mode: no automatic basis availability or route validation performed."],
            )
        else:
            raise SystemExit("Custom job requires --route with the Gaussian route text.")
    else:
        method, method_notes = choose_method(args.method, args.interactive, args.functional_db)
        basis, basis_notes = choose_basis(args.basis, natoms, job_kind, args.interactive)
        route_basis, basis_mode, post_blocks, basis_check_notes = choose_basis_mode_after_check(
            basis=basis,
            method=method,
            structure=structure,
            step1=step1,
            interactive=args.interactive,
            force_basis=args.force_basis,
            basis_block_file=args.basis_block_file,
            ecp_block_file=args.ecp_block_file,
            element_basis_files=args.element_basis,
            element_ecp_files=args.element_ecp,
            save_mixed_basis_file=args.save_mixed_basis_file,
            auto_lanl2dz_for_unsupported=args.auto_lanl2dz_for_unsupported,
            basis_db=args.basis_db,
        )
        job_keywords = maybe_add_td_states(job_keywords, job_kind, args.td_states, args.interactive)
        scrf, solvent_notes, solvent_blocks = choose_solvent(
            args.solvent,
            args.scrf_model,
            args.interactive,
            eps=args.eps,
            mixed_solvent_experimental_eps=args.mixed_solvent_experimental_eps,
            mixed_solvent_components=args.mixed_solvent_component,
            mixed_solvent_volume_components=args.mixed_solvent_volume_component,
            scrf_read_lines=args.scrf_read_line,
            solvent_db=args.solvent_db,
            eps_from_solvent_db=args.eps_from_solvent_db,
        )
        dispersion, dispersion_notes = choose_dispersion(method, args.dispersion, args.interactive, args.functional_db)
        extra = list(args.extra_route or [])
        symmetry_keywords, symmetry_notes = choose_symmetry_keywords(args.symmetry, args.point_group, args.symmetry_axis)
        extra.extend(symmetry_keywords)
        route = RouteDecision(
            method=method,
            basis=route_basis,
            job_keywords=job_keywords,
            dispersion=dispersion,
            scrf=scrf,
            extra_keywords=extra,
            basis_mode=basis_mode,
            post_molecule_blocks=post_blocks + solvent_blocks,
            notes=job_notes + method_notes + basis_notes + basis_check_notes + solvent_notes + dispersion_notes + symmetry_notes,
        )

    resources = choose_resources(natoms, job_kind, args.mem_gb, args.nprocshared)
    charge, mult, cm_notes = choose_charge_mult(result_dict, args.interactive, args.charge, args.multiplicity, step1, structure)

    base_name = sanitize_name(args.name or result_dict.get("name") or "structure")
    job_label = job_kind if job_kind != "custom" else "custom"
    title = sanitize_name(args.title or f"{base_name}_{job_label}")

    out_dir = Path(args.out_dir or ".").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    chk = args.chk or unique_file_name(out_dir, title, ".chk")
    out_name = args.output or unique_file_name(out_dir, title, ".com")
    output_file = out_dir / out_name

    notes = cm_notes + resources.notes + route.notes
    return GaussianInputDecision(
        title=title,
        chk=chk,
        charge=charge,
        multiplicity=mult,
        route=route,
        resources=resources,
        output_file=output_file,
        notes=notes,
    )


def note_is_user_relevant(note: str) -> bool:
    """Return True for notes that should be printed in normal mode.

    Routine success details such as database matches, CPU/RAM heuristics, and
    validated charge/multiplicity are useful for debugging, but they clutter the
    normal user-facing output. These remain available with --verbose and in the
    JSON summary.
    """
    text = str(note).strip()
    low = text.lower()

    # Explicitly hide common success/info messages in normal mode.
    info_prefixes = (
        "using user-provided charge/multiplicity",
        "using step-1 inferred",
        "detected about",
        "detected ",
        "could not detect total ram",
        "functional '",
        "basis database check",
        "using user-provided dielectric constant",
        "basis not specified",
    )
    if low.startswith(info_prefixes):
        return False

    # Show warnings or action-needed messages.
    important_terms = (
        "warning",
        "unavailable",
        "unsupported",
        "not available",
        "not appropriate",
        "not a complete",
        "requires",
        "failed",
        "could not",
        "review",
        "force",
        "provide",
        "custom route mode",
        "mixed-solvent dielectric",
        "symmetry keyword",
        "symmetrized coordinate",
    )
    return any(term in low for term in important_terms)


def print_decision(decision: GaussianInputDecision, structure, result_dict: Dict[str, object], verbose: bool = False) -> None:
    symbols, _ = element_symbols_and_z(structure)
    print("=" * 72)
    print("STEP 2: GAUSSIAN INPUT PREPARATION")
    print("=" * 72)
    print(f"Molecule              : {result_dict.get('name')}")
    print(f"Atoms                 : {result_dict.get('natoms')}")
    print(f"Elements              : {', '.join(symbols)}")
    print(f"Charge/Multiplicity   : {decision.charge} {decision.multiplicity}")
    print(f"%chk                  : {decision.chk}")
    print(f"%mem                  : {decision.resources.mem_gb}GB")
    print(f"%nprocshared          : {decision.resources.nprocshared}")
    print(f"Title                 : {decision.title}")
    print(f"Route                 : {build_route_line(decision.route)}")
    print(f"Output                : {decision.output_file}")

    notes_to_show = decision.notes if verbose else [n for n in decision.notes if note_is_user_relevant(n)]
    if notes_to_show:
        print("Notes:" if verbose else "Warnings / user-action notes:")
        for note in notes_to_show:
            print(f"- {note}")
    elif verbose:
        print("Notes: none")
    print("")


def write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def parse_args(argv: Optional[Sequence[str]] = None):
    parser = argparse.ArgumentParser(description="Step 2: prepare Gaussian input after Step 1 structure/connectivity validation.")
    parser.add_argument("--input", "-i", help="Input structure file: .com/.gjf/.gau/.inp, .xyz, .pdb, .mol/.sdf/.mol2")
    parser.add_argument("--smiles", help="SMILES string. Step 1 will generate 3D coordinates.")
    parser.add_argument("--name", help="Molecule/system name.")
    parser.add_argument("--state", help="User-declared state for Step 1: neutral, cation, radical-anion, '0 1', etc.")
    parser.add_argument("--step1-script", default=DEFAULT_STEP1_SCRIPT, help=f"Path to Step-1 script. Default: {DEFAULT_STEP1_SCRIPT}")
    parser.add_argument("--tol", type=float, default=1.20, help="Distance connectivity tolerance passed to Step 1.")
    parser.add_argument("--metal-tol", type=float, default=1.35, help="Metal connectivity tolerance passed to Step 1.")
    parser.add_argument("--force-distance", action="store_true", help="Ask Step 1 to rebuild connectivity from distances.")
    parser.add_argument("--force", action="store_true", help="Continue even if Step 1 returns REVIEW_REQUIRED.")

    parser.add_argument("--interactive", action="store_true", help="Ask missing information interactively.")
    parser.add_argument("--job", help="Calculation type: sp, energy, opt, freq, optfreq, tddft, nmr, ts, irc, scan, custom.")
    parser.add_argument("--route", help="Custom route text for --job custom. Do not include Link0 lines.")
    parser.add_argument("--method", help="DFT functional/method, e.g. B3LYP, M062X, wB97XD.")
    parser.add_argument("--basis", help="Basis set, e.g. 6-31G(d,p), def2SVP, LANL2DZ, Gen, GenECP.")
    parser.add_argument("--basis-db", default=DEFAULT_BASIS_DB, help="Local basis availability database file. Default: Gaussian_basisSets.txt or $GAUSSIAN_BASIS_DB.")
    parser.add_argument("--functional-db", default=DEFAULT_FUNCTIONAL_DB, help="Local DFT functional keyword database file. Default: Gaussian_Functional.txt or $GAUSSIAN_FUNCTIONAL_DB.")
    parser.add_argument("--solvent-db", default=DEFAULT_SOLVENT_DB, help="Local solvent-property database file. Default: solvent_properties.txt or $GAUSSIAN_SOLVENT_DB.")
    parser.add_argument("--force-basis", action="store_true", help="Proceed even if offline basis availability check warns.")
    parser.add_argument("--auto-lanl2dz-for-unsupported", action="store_true", help="Automatically build mixed GenECP using the requested basis for supported atoms and LANL2DZ for unsupported/heavy atoms when LANL2DZ is available by the conservative rule.")
    parser.add_argument("--basis-block-file", help="File containing complete Gaussian-format Gen/GenECP basis block.")
    parser.add_argument("--ecp-block-file", help="File containing complete Gaussian-format ECP block for GenECP.")
    parser.add_argument("--element-basis", action="append", help="Element-specific orbital basis file as Element=path, e.g. Cm=CM_basis.txt. Can be repeated. Builds a mixed Gen/GenECP block automatically.")
    parser.add_argument("--element-ecp", action="append", help="Element-specific ECP file as Element=path, e.g. Cm=Cm_ecp.txt. Can be repeated. Requires/creates GenECP.")
    parser.add_argument("--save-mixed-basis-file", help="Optional path to save the automatically generated mixed orbital basis block for inspection.")
    parser.add_argument("--solvent", help="Solvent name. Use gas/none for gas phase.")
    parser.add_argument("--scrf-model", help="SCRF model, e.g. IEFPCM, PCM, CPCM, or SMD. Default: IEFPCM when solvent/Eps is given.")
    parser.add_argument("--eps", type=float, help="User-defined dielectric constant for SCRF Read input, e.g. --eps 3.0 writes Eps=3.0 after the molecule/basis section.")
    parser.add_argument("--eps-from-solvent-db", action="store_true", help="Look up the dielectric constant for --solvent in solvent_properties.txt and write SCRF=(model,Read) with Eps=<value> instead of named Solvent=<name>.")
    parser.add_argument("--mixed-solvent-experimental-eps", type=float, help="Experimental dielectric constant for a mixed solvent. Preferred over estimation.")
    parser.add_argument("--mixed-solvent-component", action="append", help="Component for approximate mole/amount-based mixed-solvent dielectric estimation: name:amount=1,MW=112.56,density=1.106,eps=5.62. Missing MW/density/eps can be read from solvent_properties.txt when available. Can be repeated.")
    parser.add_argument("--mixed-solvent-volume-component", action="append", help="Volume-fraction mixed-solvent component, e.g. chloroform:phi=0.30 or chlorobenzene:percent=70. Eps is read from solvent_properties.txt unless eps= is supplied. Can be repeated for any number of solvents.")
    parser.add_argument("--scrf-read-line", action="append", help="Additional line for SCRF Read section, e.g. EpsInf=2.0. Can be repeated.")
    parser.add_argument("--dispersion", help="Dispersion option, e.g. GD3BJ, GD3, or none. B3LYP defaults to GD3BJ.")
    parser.add_argument("--td-states", type=int, help="Number of TD excited states. Default: 10 for TD jobs.")
    parser.add_argument("--extra-route", action="append", help="Additional Gaussian route keyword. Can be repeated.")
    parser.add_argument("--symmetry", help="Gaussian symmetry handling: auto/default, follow, loose/highest, nosymm/none. Adds only route keywords; it does not symmetrize coordinates.")
    parser.add_argument("--point-group", help="Requested Gaussian point group, e.g. C1, Cs, C2v, D3, D6h, Td, Oh, Ih. Not limited to D groups.")
    parser.add_argument("--symmetry-axis", help="Optional principal axis for Gaussian symmetry handling: X, Y, or Z.")

    parser.add_argument("--charge", type=int, help="Override charge.")
    parser.add_argument("--multiplicity", type=int, help="Override multiplicity.")
    parser.add_argument("--mem-gb", type=int, help="Override %%mem in GB.")
    parser.add_argument("--nprocshared", type=int, help="Override %%nprocshared.")
    parser.add_argument("--chk", help="Override checkpoint filename.")
    parser.add_argument("--title", help="Override Gaussian title line.")
    parser.add_argument("--out-dir", default=".", help="Output directory. Default: current directory.")
    parser.add_argument("--output", help="Output Gaussian input filename. Default: unique name from title.")
    parser.add_argument("--write", action="store_true", help="Write the Gaussian input file.")
    parser.add_argument("--json", action="store_true", help="Also write a JSON decision summary.")
    parser.add_argument("--verbose", action="store_true", help="Print detailed informational notes, including database matches and resource-detection heuristics.")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    if not args.input and not args.smiles:
        print("ERROR: provide --input or --smiles", file=sys.stderr)
        return 1

    try:
        step1 = load_step1_module(args.step1_script)
        structure, result = load_and_validate_structure(args, step1)
        result_dict = result_to_dict(result)
        print_step1_summary(result_dict)
        ensure_step1_safe(result_dict, args.force, args.interactive)

        decision = build_decision(args, structure, result_dict, step1)
        gaussian_text = build_gaussian_text(decision, structure)
        print_decision(decision, structure, result_dict, verbose=args.verbose)

        print("Gaussian input preview")
        print("-" * 72)
        print(gaussian_text)

        if args.write:
            write_text(decision.output_file, gaussian_text)
            print(f"Gaussian input written to: {decision.output_file}")
            if args.json:
                json_path = decision.output_file.with_suffix(".step2_decision.json")
                json_payload = {
                    "output_file": str(decision.output_file),
                    "title": decision.title,
                    "chk": decision.chk,
                    "charge": decision.charge,
                    "multiplicity": decision.multiplicity,
                    "route": build_route_line(decision.route),
                    "mem_gb": decision.resources.mem_gb,
                    "nprocshared": decision.resources.nprocshared,
                    "notes": decision.notes,
                }
                write_text(json_path, json.dumps(json_payload, indent=2))
                print(f"Step-2 JSON summary written to: {json_path}")
        else:
            print("Not written. Add --write to save the Gaussian input file.")

        return 0
    except SystemExit as exc:
        if isinstance(exc.code, int):
            return exc.code
        print(str(exc.code or exc), file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
