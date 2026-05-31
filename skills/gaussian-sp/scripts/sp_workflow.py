#!/usr/bin/env python3
"""
Step 2-0 for the Gaussian-agent project:
single-point workflow verifier and single-point input helper.

Purpose
-------
This script does NOT replace 2_prepare_gaussian_input_v10.py.  It sits after
that general Gaussian input builder and performs a second check for single-point
(SP) jobs.  It can also create a proper SP input using the final optimized
geometry from a related Gaussian optimization / opt+freq output, or by reading
geometry from an old checkpoint file.

Main workflows
--------------
1. Double-check an existing Gaussian input prepared by 2_prepare_gaussian_input_v10.py.
   It checks whether the route is a single-point job and whether the molecule
   specification/checkpoint setup is consistent.

2. With --input-com and --write, automatically look for related optimization
   outputs/checkpoints.  If a related .log/.out exists, prefer the final
   optimized geometry from that output.  If a usable checkpoint exists, build a
   checkpoint-based SP job with %OldChk, Geom=Check, and Guess=Read.  If no
   checkpoint exists, write explicit final coordinates from the last Standard
   orientation block in the output.

3. Directly build a SP input from an optimization or opt+freq .log/.out file:
       --optimized-output molecule_opt.log --write

4. Directly build a SP input from an old checkpoint:
       --oldchk molecule_opt.chk --template-input molecule_opt.com --write

5. Directly build a SP input from a Gaussian input that already contains the
   optimized coordinates:
       --optimized-input molecule_opt_done.com --write

Important behavior
------------------
- Gaussian SP jobs do not strictly need an explicit SP keyword, but this script
  writes SP explicitly in generated inputs for clarity.
- Generated route sections use #P by default.
- Generated Gaussian input files always end with a real final blank line.
- If a template or previous route used Gen/GenECP and checkpoint mode is used,
  the script switches to ChkBasis unless the user explicitly overrides method/basis.
- The SP job may intentionally change the level of theory, solvent model, or
  population/charge analysis relative to the optimization job.
- For CM5 or Hirshfeld charge requests, the generated route uses Pop=Hirshfeld.
- If no related optimized output/checkpoint exists, --input-com only performs a
  double-check and does not pretend that starting coordinates are optimized.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

# Route job keywords that should not survive when converting a previous route
# into a single-point route.
JOB_KEYWORD_PATTERNS = [
    r"^sp$",
    r"^freq(?:=.*|\(.*\))?$",
    r"^opt(?:=.*|\(.*\))?$",
    r"^td(?:=.*|\(.*\))?$",
    r"^nmr(?:=.*|\(.*\))?$",
    r"^irc(?:=.*|\(.*\))?$",
    r"^force$",
]

SCRF_READ_RE = re.compile(r"scrf\s*=\s*\(([^)]*\bread\b[^)]*)\)", re.IGNORECASE)

PERIODIC_TABLE = [
    "",
    "H", "He",
    "Li", "Be", "B", "C", "N", "O", "F", "Ne",
    "Na", "Mg", "Al", "Si", "P", "S", "Cl", "Ar",
    "K", "Ca", "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn",
    "Ga", "Ge", "As", "Se", "Br", "Kr",
    "Rb", "Sr", "Y", "Zr", "Nb", "Mo", "Tc", "Ru", "Rh", "Pd", "Ag", "Cd",
    "In", "Sn", "Sb", "Te", "I", "Xe",
    "Cs", "Ba", "La", "Ce", "Pr", "Nd", "Pm", "Sm", "Eu", "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb", "Lu",
    "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au", "Hg",
    "Tl", "Pb", "Bi", "Po", "At", "Rn",
    "Fr", "Ra", "Ac", "Th", "Pa", "U", "Np", "Pu", "Am", "Cm", "Bk", "Cf", "Es", "Fm", "Md", "No", "Lr",
    "Rf", "Db", "Sg", "Bh", "Hs", "Mt", "Ds", "Rg", "Cn",
    "Nh", "Fl", "Mc", "Lv", "Ts", "Og",
]


@dataclass
class GaussianInput:
    path: Path
    link0: Dict[str, str]
    route: str
    title_lines: List[str]
    charge_mult: Optional[Tuple[int, int]]
    coordinates: List[str]
    post_blocks: List[str]
    raw_lines: List[str]


@dataclass
class GaussianOutputGeometry:
    path: Path
    coordinates: List[str]
    charge_mult: Optional[Tuple[int, int]]
    orientation_label: str
    optimization_completed: bool
    normal_termination: bool
    route: Optional[str] = None
    link0: Dict[str, str] = field(default_factory=dict)


@dataclass
class SPCheckResult:
    status: str
    detected_job: str
    messages: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    suggestions: List[str] = field(default_factory=list)


# ----------------------------- basic parsing -----------------------------

def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", str(text).strip())


def strip_route_hash(route: str) -> str:
    route = route.strip()
    return re.sub(r"^#\s*[PNpnTt]*\s*", "", route).strip()


def normalize_route_prefix(route: str, prefix: str = "#P") -> str:
    body = strip_route_hash(route)
    return f"{prefix} {body}".strip()


def split_route_tokens(route: str) -> List[str]:
    """Split a Gaussian route while preserving parenthesized groups."""
    body = strip_route_hash(route)
    tokens: List[str] = []
    buf: List[str] = []
    depth = 0
    for ch in body:
        if ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch.isspace() and depth == 0:
            if buf:
                tokens.append("".join(buf))
                buf = []
        else:
            buf.append(ch)
    if buf:
        tokens.append("".join(buf))
    return tokens


def is_gaussian_input_path(path: Path) -> bool:
    return path.suffix.lower() in {".com", ".gjf", ".gau", ".inp"}


def is_gaussian_output_path(path: Path) -> bool:
    return path.suffix.lower() in {".log", ".out"}


def split_post_blocks(text: str) -> List[str]:
    if not text.strip():
        return []
    return [b.strip() for b in re.split(r"\n\s*\n", text.strip()) if b.strip()]


def read_gaussian_input(path: Path) -> GaussianInput:
    lines = path.read_text(errors="replace").splitlines()
    i = 0
    link0: Dict[str, str] = {}

    while i < len(lines) and lines[i].strip().startswith("%"):
        line = lines[i].strip()
        if "=" in line:
            k, v = line[1:].split("=", 1)
            link0[k.strip().lower()] = v.strip()
        else:
            link0[line[1:].strip().lower()] = ""
        i += 1

    while i < len(lines) and not lines[i].strip():
        i += 1
    if i >= len(lines) or not lines[i].lstrip().startswith("#"):
        raise ValueError(f"Could not find Gaussian route section in {path}")

    route_lines: List[str] = []
    while i < len(lines) and lines[i].strip():
        route_lines.append(lines[i].strip())
        i += 1
    route = " ".join(route_lines)

    while i < len(lines) and not lines[i].strip():
        i += 1

    title_lines: List[str] = []
    charge_mult: Optional[Tuple[int, int]] = None
    coords: List[str] = []
    post_blocks: List[str] = []

    if has_geom_allcheck(route):
        remaining = "\n".join(lines[i:]).strip()
        post_blocks = split_post_blocks(remaining) if remaining else []
        return GaussianInput(path, link0, route, title_lines, charge_mult, coords, post_blocks, lines)

    while i < len(lines) and lines[i].strip():
        title_lines.append(lines[i].rstrip())
        i += 1
    while i < len(lines) and not lines[i].strip():
        i += 1

    if i < len(lines):
        m = re.fullmatch(r"\s*([+-]?\d+)\s+([1-9]\d*)\s*", lines[i])
        if m:
            charge_mult = (int(m.group(1)), int(m.group(2)))
            i += 1

    while i < len(lines) and lines[i].strip():
        coords.append(lines[i].rstrip())
        i += 1

    remaining = "\n".join(lines[i:]).strip()
    post_blocks = split_post_blocks(remaining) if remaining else []
    return GaussianInput(path, link0, route, title_lines, charge_mult, coords, post_blocks, lines)


# --------------------------- Gaussian output parsing ------------------------

def atomic_symbol_from_number(atomic_number: int) -> str:
    if 0 < atomic_number < len(PERIODIC_TABLE):
        return PERIODIC_TABLE[atomic_number]
    raise ValueError(f"Atomic number {atomic_number} from Gaussian output is not recognized.")


def parse_charge_multiplicity_from_output(lines: Sequence[str]) -> Optional[Tuple[int, int]]:
    for line in lines:
        m = re.search(r"Charge\s*=\s*([+-]?\d+)\s+Multiplicity\s*=\s*(\d+)", line, re.IGNORECASE)
        if m:
            return (int(m.group(1)), int(m.group(2)))
    return None


def parse_link0_from_output(lines: Sequence[str]) -> Dict[str, str]:
    link0: Dict[str, str] = {}
    for line in lines:
        m = re.match(r"\s*%\s*([A-Za-z][A-Za-z0-9_]*)\s*=\s*(\S+)\s*$", line)
        if m:
            link0[m.group(1).strip().lower()] = m.group(2).strip()
    return link0


def parse_route_from_output(lines: Sequence[str]) -> Optional[str]:
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("#"):
            continue
        route_lines = [line.strip()]
        j = i + 1
        while j < len(lines):
            stripped = lines[j].strip()
            if not stripped or re.fullmatch(r"-+", stripped):
                break
            if re.match(r"\d+/", stripped):
                break
            route_lines.append(stripped)
            j += 1
        return normalize_route_prefix(" ".join(route_lines))
    return None


def parse_orientation_blocks(lines: Sequence[str], label: str) -> List[List[str]]:
    blocks: List[List[str]] = []
    i = 0
    while i < len(lines):
        if label in lines[i]:
            j = i + 1
            dash_count = 0
            while j < len(lines):
                if re.match(r"\s*-{10,}\s*$", lines[j]):
                    dash_count += 1
                    if dash_count == 2:
                        j += 1
                        break
                j += 1
            coords: List[str] = []
            while j < len(lines) and not re.match(r"\s*-{10,}\s*$", lines[j]):
                parts = lines[j].split()
                if len(parts) >= 6:
                    try:
                        atomic_number = int(parts[1])
                        x = float(parts[3])
                        y = float(parts[4])
                        z = float(parts[5])
                        sym = atomic_symbol_from_number(atomic_number)
                        coords.append(f"{sym:<2s} {x:>16.8f} {y:>16.8f} {z:>16.8f}")
                    except Exception:
                        pass
                j += 1
            if coords:
                blocks.append(coords)
            i = j
        else:
            i += 1
    return blocks


def read_final_geometry_from_gaussian_output(path: Path) -> GaussianOutputGeometry:
    lines = path.read_text(errors="replace").splitlines()
    charge_mult = parse_charge_multiplicity_from_output(lines)
    output_route = parse_route_from_output(lines)
    output_link0 = parse_link0_from_output(lines)
    optimization_completed = any("Optimization completed" in line for line in lines)
    normal_termination = any("Normal termination of Gaussian" in line for line in lines)

    std_blocks = parse_orientation_blocks(lines, "Standard orientation:")
    if std_blocks:
        return GaussianOutputGeometry(
            path=path,
            coordinates=std_blocks[-1],
            charge_mult=charge_mult,
            orientation_label="Standard orientation",
            optimization_completed=optimization_completed,
            normal_termination=normal_termination,
            route=output_route,
            link0=output_link0,
        )

    inp_blocks = parse_orientation_blocks(lines, "Input orientation:")
    if inp_blocks:
        return GaussianOutputGeometry(
            path=path,
            coordinates=inp_blocks[-1],
            charge_mult=charge_mult,
            orientation_label="Input orientation",
            optimization_completed=optimization_completed,
            normal_termination=normal_termination,
            route=output_route,
            link0=output_link0,
        )

    raise ValueError(
        f"Could not find a Standard orientation or Input orientation coordinate table in {path}. "
        "Use --oldchk mode or provide an optimized Gaussian input with coordinates."
    )


def output_template_from_log(gout: GaussianOutputGeometry) -> Optional[GaussianInput]:
    if not gout.route:
        return None
    return GaussianInput(
        path=gout.path,
        link0=dict(gout.link0),
        route=gout.route,
        title_lines=[gout.path.stem],
        charge_mult=gout.charge_mult,
        coordinates=[],
        post_blocks=[],
        raw_lines=[],
    )


# ----------------------------- route checks -------------------------------

def route_lower(route: str) -> str:
    return strip_route_hash(route).lower()


def has_opt(route: str) -> bool:
    return any(re.fullmatch(r"opt(?:=.*|\(.*\))?", t.lower()) for t in split_route_tokens(route))


def has_freq(route: str) -> bool:
    return any(re.fullmatch(r"freq(?:=.*|\(.*\))?", t.lower()) for t in split_route_tokens(route))


def has_explicit_sp(route: str) -> bool:
    return any(t.lower() == "sp" for t in split_route_tokens(route))


def has_td(route: str) -> bool:
    return any(re.fullmatch(r"td(?:=.*|\(.*\))?", t.lower()) for t in split_route_tokens(route))


def has_nmr(route: str) -> bool:
    return any(re.fullmatch(r"nmr(?:=.*|\(.*\))?", t.lower()) for t in split_route_tokens(route))


def has_irc(route: str) -> bool:
    return any(re.fullmatch(r"irc(?:=.*|\(.*\))?", t.lower()) for t in split_route_tokens(route))


def has_force(route: str) -> bool:
    return any(t.lower() == "force" for t in split_route_tokens(route))


def has_geom_allcheck(route: str) -> bool:
    return "geom=allcheck" in route_lower(route).replace(" ", "")


def has_geom_check(route: str) -> bool:
    compact = route_lower(route).replace(" ", "")
    return "geom=check" in compact and "geom=allcheck" not in compact


def has_guess_read(route: str) -> bool:
    r = route_lower(route).replace(" ", "")
    return "guess=read" in r or "guess=(read" in r


def has_chkbasis(route: str) -> bool:
    return "/chkbasis" in route_lower(route)


def has_gen_basis(route: str) -> bool:
    r = route_lower(route)
    return "/gen" in r or "/genecp" in r


def has_scrf_read(route: str) -> bool:
    return SCRF_READ_RE.search(route) is not None


def contains_scrf_read_data(blocks: Sequence[str]) -> bool:
    for block in blocks:
        if re.search(r"\bEps\s*=", block, re.IGNORECASE):
            return True
        if re.search(r"\bEpsInf\s*=", block, re.IGNORECASE):
            return True
        if re.search(r"\bSolvent\w*\s*=", block, re.IGNORECASE):
            return True
    return False


def contains_basis_block(blocks: Sequence[str]) -> bool:
    for block in blocks:
        if "****" in block:
            return True
        if re.search(r"^\s*[A-Z][a-z]?\s+0\s*$", block, re.MULTILINE):
            return True
    return False


def detect_job(route: str) -> str:
    opt = has_opt(route)
    freq = has_freq(route)
    td = has_td(route)
    nmr = has_nmr(route)
    irc = has_irc(route)
    force = has_force(route)
    checkpoint_geom = has_geom_allcheck(route) or has_geom_check(route)
    if opt and freq:
        return "optfreq"
    if opt:
        return "opt"
    if freq:
        return "freq"
    if td:
        return "td"
    if nmr:
        return "nmr"
    if irc:
        return "irc"
    if force:
        return "force"
    if checkpoint_geom:
        return "sp_from_checkpoint"
    # In Gaussian, route with method/basis and no explicit job keyword is a SP.
    return "sp"


def interpret_sp_request(text: Optional[str]) -> str:
    if not text or not text.strip():
        return "sp_required"
    key = text.strip().lower()
    key = key.replace("_", " ").replace("-", " ").replace("+", " ")
    key = re.sub(r"\s+", " ", key)
    if any(w in key for w in ["single point", "singlepoint", "sp", "energy", "single-point"]):
        return "sp"
    if any(w in key for w in ["opt", "optimization", "optimisation", "optimize", "optimise"]):
        return "not_sp_opt"
    if any(w in key for w in ["freq", "frequency", "vibration"]):
        return "not_sp_freq"
    return "sp_required"


def check_sp_input(ginp: GaussianInput, request: Optional[str] = None) -> SPCheckResult:
    messages: List[str] = []
    warnings: List[str] = []
    suggestions: List[str] = []
    detected = detect_job(ginp.route)
    expected = interpret_sp_request(request)

    if expected.startswith("not_sp"):
        warnings.append("The user request does not look like a single-point request. Confirm whether this SP workflow is the correct checker.")

    if detected not in {"sp", "sp_from_checkpoint"}:
        messages.append(f"Route appears to be '{detected}', not a single-point job.")
        suggestions.append("For a single-point calculation, remove Opt/Freq/TD/NMR/IRC/Force job keywords or use this workflow to convert from an optimized geometry/checkpoint.")
        return SPCheckResult("REVIEW_REQUIRED", detected, messages, warnings, suggestions)

    if detected == "sp":
        if has_explicit_sp(ginp.route):
            messages.append("Route contains explicit SP keyword.")
        else:
            messages.append("Route has no Opt/Freq/TD/NMR/IRC/Force keyword; Gaussian will treat it as a single-point job.")
        if not ginp.coordinates:
            warnings.append("SP input has no coordinate block and no Geom=Check/AllCheck. Check whether checkpoint geometry was intended.")
        else:
            messages.append(f"Coordinate block found with {len(ginp.coordinates)} atoms/lines.")

    if detected == "sp_from_checkpoint":
        if has_geom_allcheck(ginp.route):
            messages.append("Checkpoint-based SP job uses Geom=AllCheck; title, charge/multiplicity, and geometry are read from checkpoint.")
        elif has_geom_check(ginp.route):
            messages.append("Checkpoint-based SP job uses Geom=Check; geometry is read from checkpoint and charge/multiplicity should be written explicitly.")
            if ginp.charge_mult is None:
                warnings.append("Geom=Check is present, but charge/multiplicity were not found after the title section.")
        if "oldchk" not in ginp.link0 and "chk" not in ginp.link0:
            warnings.append("Checkpoint geometry is requested, but neither %OldChk nor %Chk was found.")
        if "oldchk" in ginp.link0 and "chk" not in ginp.link0:
            warnings.append("%OldChk is present but %Chk is missing. Add a new %Chk for the SP job.")
        if not has_guess_read(ginp.route):
            warnings.append("Checkpoint-based SP jobs commonly include Guess=Read when continuing at the same level.")

    if has_scrf_read(ginp.route):
        if not contains_scrf_read_data(ginp.post_blocks):
            warnings.append("Route has SCRF=(...,Read), but no SCRF Read data such as Eps=... was found after the molecule/basis sections.")
        else:
            messages.append("SCRF Read data found after the molecule/basis sections.")

    if has_gen_basis(ginp.route) and not has_geom_allcheck(ginp.route) and not has_geom_check(ginp.route):
        if not contains_basis_block(ginp.post_blocks):
            warnings.append("Route uses Gen/GenECP, but no obvious basis block was found after coordinates.")

    status = "PASS" if not warnings else "WARNING"
    return SPCheckResult(status, detected, messages, warnings, suggestions)


# --------------------------- route construction ---------------------------

def remove_job_tokens(tokens: Sequence[str]) -> List[str]:
    out: List[str] = []
    for tok in tokens:
        low = tok.lower()
        is_job = any(re.fullmatch(pat, low) for pat in JOB_KEYWORD_PATTERNS)
        if not is_job:
            out.append(tok)
    return out


def replace_method_basis(tokens: Sequence[str], method: Optional[str], basis: Optional[str]) -> List[str]:
    if not method and not basis:
        return list(tokens)
    out: List[str] = []
    replaced = False
    for tok in tokens:
        if not replaced and "/" in tok and not tok.startswith("/"):
            old_method, old_basis = tok.split("/", 1)
            out.append(f"{method or old_method}/{basis or old_basis}")
            replaced = True
        else:
            out.append(tok)
    if not replaced:
        if not method:
            raise ValueError("--basis was given but no method/basis token was found in the template route. Provide --method too.")
        out.insert(0, f"{method}/{basis or 'ChkBasis'}")
    return out


def replace_basis_with_chkbasis(tokens: Sequence[str]) -> List[str]:
    out: List[str] = []
    replaced = False
    for tok in tokens:
        if not replaced and "/" in tok and not tok.startswith("/"):
            method, _basis = tok.split("/", 1)
            out.append(f"{method}/ChkBasis")
            replaced = True
        else:
            out.append(tok)
    return out



def is_scrf_token(tok: str) -> bool:
    return tok.strip().lower().startswith("scrf")


def is_population_token(tok: str) -> bool:
    low = tok.strip().lower()
    return low == "pop" or low.startswith("pop=") or low.startswith("population=")


def population_keyword_from_args(args) -> Optional[str]:
    """Return the Gaussian population-analysis keyword requested by CLI/user text."""
    if getattr(args, "pop_keyword", None):
        kw = str(args.pop_keyword).strip()
        if not kw:
            return None
        if kw.lower().startswith(("pop", "population")):
            return kw
        return f"Pop={kw}"

    population = getattr(args, "population", None)
    if population:
        pop = str(population).strip().lower().replace("_", "-")
        if pop in {"none", "no", "off"}:
            return None
        if pop in {"cm5", "hirshfeld", "hirshfeld-cm5", "cm5-hirshfeld"}:
            # Gaussian prints Hirshfeld analysis and CM5 charges through Pop=Hirshfeld.
            return "Pop=Hirshfeld"
        if pop in {"mulliken", "full"}:
            return "Pop=Full"
        if pop in {"mk", "merz-kollman", "merz-kollman", "esp"}:
            return "Pop=MK"
        raise ValueError(f"Unknown --population value: {population}")

    if not getattr(args, "no_auto_pop_from_request", False):
        req = str(getattr(args, "request", "") or "").lower()
        req_clean = re.sub(r"[\s_\-]+", " ", req)
        if re.search(r"\b(cm5|hirshfeld)\b", req_clean):
            return "Pop=Hirshfeld"
        if re.search(r"\b(charge analysis|charge calculation|partial charges?|atomic charges?|population analysis)\b", req_clean):
            # Use a useful default for charge-analysis requests when the user did not
            # specify a charge scheme. The agent skill can still ask/override later.
            return "Pop=Hirshfeld"
    return None


def scrf_token_from_args(args) -> Optional[str]:
    """Return SCRF keyword requested through CLI, or None if no SCRF override/addition."""
    if getattr(args, "remove_scrf", False):
        return None
    model = getattr(args, "scrf_model", None)
    solvent = getattr(args, "solvent", None)
    eps = getattr(args, "eps", None)
    if not model and not solvent and eps is None:
        return None
    model = str(model or "IEFPCM").strip()
    if eps is not None:
        return f"SCRF=({model},Read)"
    if solvent:
        return f"SCRF=({model},Solvent={str(solvent).strip()})"
    return f"SCRF=({model})"


def apply_scrf_and_population_options(tokens: Sequence[str], args) -> List[str]:
    """Apply user-requested solvent and charge/population options to route tokens."""
    out = list(tokens)

    scrf_requested = (
        getattr(args, "remove_scrf", False)
        or getattr(args, "scrf_model", None)
        or getattr(args, "solvent", None)
        or getattr(args, "eps", None) is not None
    )
    if scrf_requested:
        out = [t for t in out if not is_scrf_token(t)]
        scrf_kw = scrf_token_from_args(args)
        if scrf_kw:
            out.append(scrf_kw)

    pop_kw = population_keyword_from_args(args)
    if pop_kw:
        out = [t for t in out if not is_population_token(t)]
        out.append(pop_kw)

    return out


def build_sp_route_from_template(
    route: str,
    checkpoint_mode: bool = False,
    method: Optional[str] = None,
    basis: Optional[str] = None,
    add_guess_read: bool = True,
    geom_mode: str = "check",
    include_sp_keyword: bool = True,
    extra_keywords: Optional[Sequence[str]] = None,
    args=None,
) -> str:
    tokens = split_route_tokens(route)
    tokens = remove_job_tokens(tokens)

    # Apply user method/basis override before ChkBasis logic.
    user_overrode_level = bool(method or basis)
    tokens = replace_method_basis(tokens, method, basis)

    if checkpoint_mode:
        # If original template used Gen/GenECP and user did not override the level,
        # read basis from the checkpoint instead of trying to repeat long blocks.
        if not user_overrode_level and any("/gen" in t.lower() or "/genecp" in t.lower() for t in tokens):
            tokens = replace_basis_with_chkbasis(tokens)
        geom_kw = "Geom=AllCheck" if str(geom_mode).lower() == "allcheck" else "Geom=Check"
        if include_sp_keyword and not any(t.lower() == "sp" for t in tokens):
            tokens.append("SP")
        tokens.append(geom_kw)
        if add_guess_read:
            tokens.append("Guess=Read")
    else:
        if include_sp_keyword and not any(t.lower() == "sp" for t in tokens):
            tokens.append("SP")

    for kw in extra_keywords or []:
        if str(kw).strip():
            tokens.append(str(kw).strip())

    if args is not None:
        tokens = apply_scrf_and_population_options(tokens, args)

    cleaned: List[str] = []
    seen_lower: set[str] = set()
    for tok in tokens:
        key = tok.lower()
        # Remove duplicate common keywords only.
        if key in seen_lower and key in {"sp", "geom=check", "geom=allcheck", "guess=read"}:
            continue
        cleaned.append(tok)
        seen_lower.add(key)
    return normalize_route_prefix("# " + " ".join(cleaned))


def build_sp_route_from_args(args, checkpoint_mode: bool = False) -> str:
    if not args.method:
        raise ValueError("--method is required when no template route is available.")
    basis = args.basis or ("ChkBasis" if checkpoint_mode else "6-31G(d,p)")
    tokens = [f"{args.method}/{basis}", "SP"]
    if checkpoint_mode:
        geom_kw = "Geom=AllCheck" if str(args.geom_mode).lower() == "allcheck" else "Geom=Check"
        tokens.append(geom_kw)
        if not args.no_guess_read:
            tokens.append("Guess=Read")
    for kw in args.extra_keyword or []:
        if kw.strip():
            tokens.append(kw.strip())
    tokens = apply_scrf_and_population_options(tokens, args)
    return normalize_route_prefix("# " + " ".join(tokens))


# ---------------------------- output builders -----------------------------

def suggest_nproc() -> int:
    for key in ("SLURM_CPUS_PER_TASK", "SLURM_CPUS_ON_NODE", "NSLOTS"):
        val = os.environ.get(key)
        if val and val.isdigit():
            return max(1, int(val))
    cpu = os.cpu_count() or 4
    return max(1, min(cpu, 64))


def link0_value(ginp: Optional[GaussianInput], key: str, default: Optional[str] = None) -> Optional[str]:
    if ginp and key.lower() in ginp.link0:
        return ginp.link0[key.lower()]
    return default


def default_sp_chk(old_or_input: Path) -> str:
    stem = old_or_input.stem
    stem = re.sub(r"_(opt|freq|optfreq|opt_freq|sp|singlepoint|single_point)$", "", stem, flags=re.IGNORECASE)
    return f"{stem}_sp.chk"


def output_path_from_source(src: Path, suffix: str = "_sp.com") -> Path:
    stem = re.sub(r"_(opt|freq|optfreq|opt_freq|sp|singlepoint|single_point)$", "", src.stem, flags=re.IGNORECASE)
    return src.with_name(f"{stem}{suffix}")


def extract_scrf_read_blocks(blocks: Sequence[str]) -> List[str]:
    return [b for b in blocks if contains_scrf_read_data([b])]


def build_extra_read_blocks(args) -> List[str]:
    blocks: List[str] = []
    lines: List[str] = []
    if args.eps is not None:
        lines.append(f"Eps={args.eps:g}")
    for line in args.scrf_read_line or []:
        if str(line).strip():
            lines.append(str(line).strip())
    if lines:
        blocks.append("\n".join(lines))
    return blocks


def assemble_coordinate_input(
    chk: str,
    mem: str,
    nproc: str,
    route: str,
    title: str,
    charge_mult: Tuple[int, int],
    coordinates: Sequence[str],
    post_blocks: Sequence[str],
) -> str:
    lines: List[str] = []
    if chk:
        lines.append(f"%chk={chk}")
    if mem:
        lines.append(f"%mem={mem}")
    if nproc:
        lines.append(f"%nprocshared={nproc}")
    lines.append(normalize_route_prefix(route))
    lines.append("")
    lines.append(title or "single point")
    lines.append("")
    lines.append(f"{charge_mult[0]} {charge_mult[1]}")
    lines.extend(coordinates)
    lines.append("")
    for block in post_blocks:
        if block and block.strip():
            lines.extend(block.strip().splitlines())
            lines.append("")
    text = "\n".join(lines).rstrip("\n") + "\n\n"
    return text


def assemble_checkpoint_input(
    oldchk: str,
    chk: str,
    mem: str,
    nproc: str,
    route: str,
    title: str,
    charge_mult: Optional[Tuple[int, int]],
    post_blocks: Sequence[str],
    geom_mode: str,
) -> str:
    lines: List[str] = []
    if oldchk:
        lines.append(f"%OldChk={oldchk}")
    if chk:
        lines.append(f"%chk={chk}")
    if mem:
        lines.append(f"%mem={mem}")
    if nproc:
        lines.append(f"%nprocshared={nproc}")
    lines.append(normalize_route_prefix(route))
    lines.append("")
    if str(geom_mode).lower() != "allcheck":
        lines.append(title or "single point from checkpoint")
        lines.append("")
        if charge_mult is None:
            raise ValueError("Geom=Check checkpoint input needs charge/multiplicity. Provide --charge and --multiplicity or a template/log containing them.")
        lines.append(f"{charge_mult[0]} {charge_mult[1]}")
        lines.append("")
    for block in post_blocks:
        if block and block.strip():
            lines.extend(block.strip().splitlines())
            lines.append("")
    text = "\n".join(lines).rstrip("\n") + "\n\n"
    return text


def build_from_optimized_input(ginp: GaussianInput, args) -> str:
    if not ginp.coordinates:
        raise ValueError("Optimized input has no coordinates. Use --oldchk mode instead.")

    route = build_sp_route_from_template(
        ginp.route,
        checkpoint_mode=False,
        method=args.method,
        basis=args.basis,
        include_sp_keyword=not args.no_explicit_sp,
        extra_keywords=args.extra_keyword,
        args=args,
    )
    chk = args.chk or default_sp_chk(ginp.path)
    mem = args.mem or link0_value(ginp, "mem", "24GB")
    nproc = args.nprocshared or link0_value(ginp, "nprocshared", str(suggest_nproc()))
    title = args.title or ((ginp.title_lines[0] + " single point") if ginp.title_lines else f"{ginp.path.stem}_sp")
    charge_mult = args.charge_mult or ginp.charge_mult
    if charge_mult is None:
        raise ValueError("Could not determine charge/multiplicity from optimized input. Provide --charge and --multiplicity.")

    post_blocks = list(ginp.post_blocks)
    if has_scrf_read(route):
        post_blocks.extend(build_extra_read_blocks(args))
    return assemble_coordinate_input(chk, str(mem), str(nproc), route, title, charge_mult, ginp.coordinates, post_blocks)


def checkpoint_reference_status(chk_text: str, base_dir: Path) -> Tuple[str, Path, bool]:
    chk_ref = str(chk_text).strip()
    chk_path = Path(chk_ref)
    if not chk_path.is_absolute():
        # Prefer relative to output/log directory; also check current directory.
        candidate = base_dir / chk_path
        exists = candidate.exists() or chk_path.exists()
        if candidate.exists():
            return chk_ref, candidate, True
        if chk_path.exists():
            return chk_ref, chk_path, True
        return chk_ref, candidate, exists
    return chk_ref, chk_path, chk_path.exists()


def build_from_oldchk(oldchk: Path, template: Optional[GaussianInput], args) -> str:
    route_source = template.route if template else None
    if route_source:
        route = build_sp_route_from_template(
            route_source,
            checkpoint_mode=True,
            method=args.method,
            basis=args.basis,
            add_guess_read=not args.no_guess_read,
            geom_mode=args.geom_mode,
            include_sp_keyword=not args.no_explicit_sp,
            extra_keywords=args.extra_keyword,
            args=args,
        )
        mem = args.mem or link0_value(template, "mem", "24GB")
        nproc = args.nprocshared or link0_value(template, "nprocshared", str(suggest_nproc()))
        charge_mult = args.charge_mult or template.charge_mult
        title = args.title or ((template.title_lines[0] + " single point") if template.title_lines else f"{oldchk.stem}_sp")
        post_blocks = extract_scrf_read_blocks(template.post_blocks) if has_scrf_read(route) else []
    else:
        route = build_sp_route_from_args(args, checkpoint_mode=True)
        mem = args.mem or "24GB"
        nproc = args.nprocshared or str(suggest_nproc())
        charge_mult = args.charge_mult
        title = args.title or f"{oldchk.stem} single point"
        post_blocks = []

    if has_scrf_read(route):
        post_blocks.extend(build_extra_read_blocks(args))

    new_chk = args.chk or default_sp_chk(oldchk)
    return assemble_checkpoint_input(
        oldchk=str(oldchk),
        chk=new_chk,
        mem=str(mem),
        nproc=str(nproc),
        route=route,
        title=title,
        charge_mult=charge_mult,
        post_blocks=post_blocks,
        geom_mode=args.geom_mode,
    )


def build_from_optimized_output(gout: GaussianOutputGeometry, template: Optional[GaussianInput], args) -> str:
    effective_template = template or output_template_from_log(gout)
    if effective_template:
        route = build_sp_route_from_template(
            effective_template.route,
            checkpoint_mode=False,
            method=args.method,
            basis=args.basis,
            include_sp_keyword=not args.no_explicit_sp,
            extra_keywords=args.extra_keyword,
            args=args,
        )
        post_blocks = list(effective_template.post_blocks)
        mem = args.mem or link0_value(effective_template, "mem", "24GB")
        nproc = args.nprocshared or link0_value(effective_template, "nprocshared", str(suggest_nproc()))
        charge_mult = args.charge_mult or gout.charge_mult or effective_template.charge_mult
    else:
        route = build_sp_route_from_args(args, checkpoint_mode=False)
        post_blocks = []
        mem = args.mem or "24GB"
        nproc = args.nprocshared or str(suggest_nproc())
        charge_mult = args.charge_mult or gout.charge_mult

    if charge_mult is None:
        raise ValueError("Could not determine charge/multiplicity from optimized output. Provide --charge and --multiplicity, or provide --template-input.")

    if has_scrf_read(route):
        post_blocks.extend(build_extra_read_blocks(args))

    chk = args.chk or default_sp_chk(gout.path)
    title = args.title or f"{gout.path.stem} single point from final optimized geometry"
    return assemble_coordinate_input(
        chk=chk,
        mem=str(mem),
        nproc=str(nproc),
        route=route,
        title=title,
        charge_mult=charge_mult,
        coordinates=gout.coordinates,
        post_blocks=post_blocks,
    )


def build_from_optimized_output_auto(gout: GaussianOutputGeometry, template: Optional[GaussianInput], args) -> str:
    """Build a SP input from output, preferring %OldChk when usable."""
    notes: List[str] = []
    effective_template = template or output_template_from_log(gout)

    oldchk_text: Optional[str] = None
    if args.oldchk:
        oldchk_text = str(args.oldchk)
    elif not args.no_auto_oldchk:
        oldchk_text = gout.link0.get("chk") or (link0_value(template, "chk") if template else None)

    if oldchk_text:
        chk_ref, chk_path, exists = checkpoint_reference_status(oldchk_text, gout.path.parent)
        if exists or args.force_oldchk_from_output or args.oldchk:
            if not exists:
                notes.append(f"WARNING: using %OldChk={chk_ref}, but the checkpoint file was not found at {chk_path}. Gaussian will fail unless it exists where the job runs.")
            else:
                notes.append(f"Using checkpoint mode with %OldChk={chk_ref}.")
            text = build_from_oldchk(Path(chk_ref), effective_template, args)
            args._optimized_output_notes = notes
            return text
        notes.append(f"Checkpoint name was found ({chk_ref}), but the file was not found next to the log/current directory. Falling back to final coordinates from the log.")

    text = build_from_optimized_output(gout, effective_template, args)
    args._optimized_output_notes = notes
    return text


# ------------------------ prepared-input auto mode -------------------------

def related_stems(stem: str) -> List[str]:
    stems = [stem]
    base = re.sub(r"_(sp|singlepoint|single_point)$", "", stem, flags=re.IGNORECASE)
    stems.extend([
        base + "_opt",
        base + "_optfreq",
        base + "_opt_freq",
        base + "_freq",
        base + "_optimization",
    ])
    # If the prepared input itself is opt-like, also try the base name.
    base2 = re.sub(r"_(opt|freq|optfreq|opt_freq)$", "", stem, flags=re.IGNORECASE)
    stems.append(base2)
    out: List[str] = []
    seen: set[str] = set()
    for s in stems:
        if s and s not in seen:
            out.append(s)
            seen.add(s)
    return out


def find_related_output(input_path: Path) -> Optional[Path]:
    parent = input_path.parent
    candidates: List[Path] = []
    for stem in related_stems(input_path.stem):
        for ext in (".log", ".out"):
            candidates.append(parent / f"{stem}{ext}")
    # Prefer files that exist and contain an optimization completion line.
    existing = [p for p in candidates if p.exists()]
    if not existing:
        return None
    for p in existing:
        try:
            txt = p.read_text(errors="replace")
            if "Optimization completed" in txt:
                return p
        except Exception:
            pass
    return existing[0]


def build_auto_from_prepared_input(ginp: GaussianInput, args) -> Tuple[Optional[str], List[str]]:
    notes: List[str] = []

    related_output: Optional[Path] = None
    if not args.no_related_output:
        related_output = find_related_output(ginp.path)

    if related_output:
        notes.append(f"Related Gaussian output found: {related_output}")
        gout = read_final_geometry_from_gaussian_output(related_output)
        if not gout.optimization_completed:
            notes.append("WARNING: related output does not contain 'Optimization completed'. Be careful using its final geometry for SP.")
        if not gout.normal_termination:
            notes.append("WARNING: related output does not contain normal Gaussian termination.")
        text = build_from_optimized_output_auto(gout, ginp, args)
        notes.extend(getattr(args, "_optimized_output_notes", []))
        return text, notes

    # If no output exists, optionally use prepared-input %chk as oldchk.
    if args.force_oldchk_from_input and "chk" in ginp.link0:
        oldchk = ginp.link0["chk"]
        notes.append(f"No related .log/.out found. Using prepared input %Chk as %OldChk because --force-oldchk-from-input was set: {oldchk}")
        text = build_from_oldchk(Path(oldchk), ginp, args)
        return text, notes

    if args.allow_input_coordinates:
        notes.append("No related optimized output/checkpoint was found. Using coordinates from the prepared input because --allow-input-coordinates was set.")
        text = build_from_optimized_input(ginp, args)
        return text, notes

    notes.append("No related optimized .log/.out file was found. Double-check completed only; no new SP input was generated.")
    notes.append("Use --optimized-output <opt.log>, --oldchk <opt.chk>, or --allow-input-coordinates if you really want to build from the current .com coordinates.")
    return None, notes


# ----------------------------- reporting/writing --------------------------

def print_check_report(path: Path, result: SPCheckResult, ginp: GaussianInput) -> None:
    print("Single-point workflow check")
    print("===========================")
    print(f"Input: {path}")
    print(f"Detected job: {result.detected_job}")
    print(f"Status: {result.status}")
    print(f"Route: {normalize_route_prefix(ginp.route)}")
    if ginp.charge_mult:
        print(f"Charge/multiplicity: {ginp.charge_mult[0]} {ginp.charge_mult[1]}")
    if ginp.coordinates:
        print(f"Coordinate lines: {len(ginp.coordinates)}")
    if result.messages:
        print("\nMessages:")
        for msg in result.messages:
            print(f"- {msg}")
    if result.warnings:
        print("\nWarnings:")
        for w in result.warnings:
            print(f"- {w}")
    if result.suggestions:
        print("\nSuggestions:")
        for s in result.suggestions:
            print(f"- {s}")


def write_output(text: str, out: Path, write: bool) -> None:
    if write:
        out.write_text(text)
        # Ensure final blank line is really present.
        data = out.read_bytes()
        if not data.endswith(b"\n\n"):
            out.write_bytes(data.rstrip(b"\n") + b"\n\n")
        print(f"Wrote Gaussian input: {out}")
    else:
        print(text, end="")


# ----------------------------- CLI ----------------------------------------

def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Step 2-0: double-check prepared Gaussian single-point inputs and build SP inputs from optimized outputs/checkpoints."
    )
    p.add_argument("--input-com", "--prepared-input", help="Existing Gaussian input generated by 2_prepare_gaussian_input_v10.py to validate for SP workflow.")
    p.add_argument("--request", help="User request text, e.g. 'single point', 'SP energy', 'do single-point from optimized geometry'.")
    p.add_argument("--no-related-output", action="store_true", help="With --input-com, do not auto-search for a related .log/.out file.")
    p.add_argument("--force-oldchk-from-input", action="store_true", help="With --input-com, use the input %Chk as %OldChk even if no related output is found. Use only if it will exist where Gaussian runs.")
    p.add_argument("--allow-input-coordinates", action="store_true", help="With --input-com and no related output/checkpoint, allow building from the input coordinates. Usually only for testing because they may not be optimized.")

    p.add_argument("--optimized-input", help="Gaussian input containing already optimized coordinates. Build SP input from its coordinates.")
    p.add_argument("--optimized-output", "--optimized-log", help="Gaussian .log/.out from a completed Opt or Opt Freq job. Read final geometry and build SP input.")
    p.add_argument("--oldchk", help="Old checkpoint from a completed optimization/optfreq job. Build SP input using checkpoint geometry.")
    p.add_argument("--template-input", help="Gaussian input template used to copy method/basis/SCRF/settings for --oldchk or --optimized-output mode.")
    p.add_argument("--no-auto-oldchk", action="store_true", help="With --optimized-output, do not infer %OldChk from the log/template; always use final coordinates from the log/output.")
    p.add_argument("--force-oldchk-from-output", action="store_true", help="With --optimized-output, use inferred %OldChk even if the checkpoint file is not found locally. Use only if the checkpoint will exist where Gaussian runs.")
    p.add_argument("--geom-mode", choices=["check", "allcheck"], default="check", help="For checkpoint mode: 'check' writes title and charge/multiplicity; 'allcheck' reads title/charge/multiplicity/geometry from checkpoint. Default: check.")

    p.add_argument("--method", help="Override or provide method/functional for the SP job, e.g. M062X, wb97xd, PBE1PBE.")
    p.add_argument("--basis", help="Override or provide basis for the SP job, e.g. def2SVP, 6-31G(d,p), Gen, GenECP, ChkBasis.")
    p.add_argument("--scrf-model", help="Add or override SCRF model for SP job, e.g. IEFPCM, PCM, SMD. If omitted with --solvent/--eps, default is IEFPCM.")
    p.add_argument("--solvent", help="Add or override solvent for SP job, e.g. water, chlorobenzene.")
    p.add_argument("--eps", type=float, help="Add Eps=<value> read line, usually with SCRF=(PCM/IEFPCM,Read).")
    p.add_argument("--scrf-read-line", action="append", help="Extra SCRF Read line to append. Can be used multiple times.")
    p.add_argument("--remove-scrf", action="store_true", help="Remove any SCRF keyword copied from the template/log route.")
    p.add_argument("--population", "--charge-analysis", help="Population/charge analysis to add to the SP route. Examples: hirshfeld, cm5, mulliken, mk, none. CM5 and Hirshfeld map to Pop=Hirshfeld.")
    p.add_argument("--pop-keyword", help="Exact Gaussian population keyword to add, e.g. Pop=Hirshfeld or Hirshfeld. Overrides --population.")
    p.add_argument("--no-auto-pop-from-request", action="store_true", help="Do not infer Pop=Hirshfeld from request text such as 'CM5 charges' or 'Hirshfeld charges'.")
    p.add_argument("--extra-keyword", action="append", help="Extra route keyword to append. Can be used multiple times.")
    p.add_argument("--no-explicit-sp", action="store_true", help="Do not add explicit SP keyword to generated route. Gaussian still treats no-job-keyword route as SP.")
    p.add_argument("--no-guess-read", action="store_true", help="For checkpoint mode, do not add Guess=Read. Useful if method/basis changed and reading old orbitals is not desired.")

    p.add_argument("--chk", help="New checkpoint file for SP job. Default: <old/input>_sp.chk")
    p.add_argument("--mem", help="Memory for SP job, e.g. 32GB. Default copied from template/input or 24GB.")
    p.add_argument("--nprocshared", help="Number of shared processors. Default copied from template/input or auto-detected.")
    p.add_argument("--title", help="Title for generated SP input.")
    p.add_argument("--charge", type=int, help="Charge if it cannot be parsed.")
    p.add_argument("--multiplicity", type=int, help="Multiplicity if it cannot be parsed.")
    p.add_argument("--output", "-o", help="Output Gaussian input path.")
    p.add_argument("--write", action="store_true", help="Actually write output. Without this, print preview or only report check results.")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    try:
        if args.charge is not None or args.multiplicity is not None:
            if args.charge is None or args.multiplicity is None:
                raise ValueError("Provide both --charge and --multiplicity, or neither.")
            args.charge_mult = (int(args.charge), int(args.multiplicity))
        else:
            args.charge_mult = None

        # Be forgiving: if a .com/.gjf was accidentally supplied to --optimized-output,
        # treat it as --input-com, because this workflow's main role is double-checking.
        if args.optimized_output and is_gaussian_input_path(Path(args.optimized_output)):
            if args.input_com:
                raise ValueError("Do not provide both --input-com and a Gaussian input file to --optimized-output.")
            print("NOTE: --optimized-output expects a .log/.out file. The supplied file looks like a Gaussian input, so it is being treated as --input-com.")
            args.input_com = args.optimized_output
            args.optimized_output = None

        if args.input_com:
            path = Path(args.input_com)
            ginp = read_gaussian_input(path)
            result = check_sp_input(ginp, args.request)
            print_check_report(path, result, ginp)
            if args.write:
                text, notes = build_auto_from_prepared_input(ginp, args)
                for note in notes:
                    print(note)
                if text is not None:
                    out = Path(args.output) if args.output else output_path_from_source(path)
                    write_output(text, out, True)
            return 0 if result.status in {"PASS", "WARNING"} else 2

        if args.optimized_input:
            ginp = read_gaussian_input(Path(args.optimized_input))
            text = build_from_optimized_input(ginp, args)
            out = Path(args.output) if args.output else output_path_from_source(ginp.path)
            write_output(text, out, args.write)
            return 0

        if args.optimized_output:
            gout = read_final_geometry_from_gaussian_output(Path(args.optimized_output))
            template = read_gaussian_input(Path(args.template_input)) if args.template_input else None
            text = build_from_optimized_output_auto(gout, template, args)
            out = Path(args.output) if args.output else output_path_from_source(Path(args.optimized_output).with_suffix(".com"))
            write_output(text, out, args.write)
            for note in getattr(args, "_optimized_output_notes", []):
                print(note)
            if not gout.optimization_completed:
                print("WARNING: output does not contain 'Optimization completed'. Make sure this is a valid optimized geometry source.")
            if not gout.normal_termination:
                print("WARNING: output does not contain normal Gaussian termination.")
            return 0

        if args.oldchk:
            template = read_gaussian_input(Path(args.template_input)) if args.template_input else None
            text = build_from_oldchk(Path(args.oldchk), template, args)
            out = Path(args.output) if args.output else output_path_from_source(Path(args.oldchk).with_suffix(".com"))
            write_output(text, out, args.write)
            return 0

        raise ValueError("Use one of --input-com, --optimized-input, --optimized-output, or --oldchk.")

    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
