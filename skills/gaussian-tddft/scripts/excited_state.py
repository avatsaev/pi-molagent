#!/usr/bin/env python3
"""
Step 2-4: Excited-state Gaussian workflow checker/builder.

This script is designed to sit after 2_prepare_gaussian_input_v13.py, in the
same spirit as 2-1_freq_workflow_v7.py.  It does not run Gaussian.  It checks
or converts a prepared Gaussian input/log/checkpoint into TDDFT/TDA inputs for:

  - vertical singlet/triplet/both excited-state calculations
  - UV/Vis vertical spectra
  - excited-state optimizations such as S1, S2, T1, T5
  - excited-state Opt Freq jobs
  - excited-state Freq jobs from optimized excited-state geometries/checkpoints

Important workflow policy:
  - All TD/TDA routes generated here include NoSymm.
  - Excited-state Opt/OptFreq jobs include Integral(Grid=UltraFine) and SCF=XQC.
  - B3LYP is allowed but warns for charge-transfer states.
  - Default UV/Vis request -> TD=(Singlets,NStates=30) NoSymm.
  - For one root optimization, default NStates = Root + 3.
  - For multiple roots of same type, default common NStates = max(Roots) + 3.
  - For optimization from mixed 50-50 calculations, prefer explicit S/T labels.
  - For adiabatic excitation-energy workflows, the script can also prepare a
    matching ground-state optimization input at the same method/basis/solvent/IOP
    level if a suitable GS optimized reference is not already provided.

This script intentionally does not implement tuned-omega optimization.  If tuned
omega IOPs are already present in the template route, the script preserves them;
it never invents IOP(3/107=...) or IOP(3/108=...) values.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import traceback
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple


ATOMIC_SYMBOLS = [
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


@dataclass
class Atom:
    symbol: str
    x: float
    y: float
    z: float


@dataclass
class GaussianTemplate:
    path: Optional[str] = None
    link0: Dict[str, str] = field(default_factory=dict)
    route: str = ""
    title: str = "excited-state calculation"
    charge: Optional[int] = None
    multiplicity: Optional[int] = None
    atoms: List[Atom] = field(default_factory=list)
    post_molecule_blocks: List[str] = field(default_factory=list)
    source_kind: str = "unknown"  # input_com, optimized_output, oldchk, generated
    normal_termination: Optional[bool] = None
    optimization_completed: Optional[bool] = None
    frequencies: List[float] = field(default_factory=list)
    imaginary_frequencies: List[float] = field(default_factory=list)


@dataclass
class JobSpec:
    label: str
    family: str  # singlets, triplets, both/50-50
    root: Optional[int]
    nstates: int
    theory: str  # TD or TDA
    job: str     # vertical, opt, optfreq, freq
    route: str
    output_file: str
    notes: List[str] = field(default_factory=list)


def norm(text: Optional[str]) -> str:
    if text is None:
        return ""
    return re.sub(r"\s+", " ", str(text).strip().lower().replace("_", " "))


def sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name).strip())
    cleaned = cleaned.strip("._")
    return cleaned or "excited_state"


def strip_route_prefix(route: str) -> str:
    """Remove only Gaussian route print flags (#, #P, #N, #T, #P...).

    Do not strip the method name.  For example,
    "# B3LYP/6-31G(d,p) Opt" must become "B3LYP/6-31G(d,p) Opt",
    not "/6-31G(d,p) Opt".
    """
    text = route.strip()
    return re.sub(r"^\s*#\s*[PNTHpnth]*\b\s*", "", text).strip()


def ensure_route_prefix(route_body: str) -> str:
    route_body = strip_route_prefix(route_body)
    return "#P " + route_body


def atomic_symbol(z: int) -> str:
    if 0 < z < len(ATOMIC_SYMBOLS):
        return ATOMIC_SYMBOLS[z]
    return f"X{z}"


def first_existing(paths: Iterable[Path]) -> Optional[Path]:
    for p in paths:
        if p.exists():
            return p
    return None


def split_route_tokens_preserve_parentheses(route_body: str) -> List[str]:
    """Split a Gaussian route body on whitespace, but not inside parentheses.

    Gaussian route sections normally avoid spaces inside option parentheses, but
    users sometimes write routes such as SCRF=(SMD, Solvent=water).  This small
    tokenizer keeps that as one token so later keyword replacement does not
    corrupt the route.  It is intentionally not a full Gaussian parser.
    """
    tokens: List[str] = []
    cur: List[str] = []
    depth = 0
    for ch in route_body.strip():
        if ch == "(":
            depth += 1
            cur.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            cur.append(ch)
        elif ch.isspace() and depth == 0:
            if cur:
                tokens.append("".join(cur).strip())
                cur = []
        else:
            cur.append(ch)
    if cur:
        tokens.append("".join(cur).strip())
    return [t for t in tokens if t]


def normalize_method_label(method: str) -> str:
    m = str(method).strip()
    # Gaussian often reports RB3LYP/UB3LYP/ROM062X in output; route normally wants B3LYP/M062X.
    up = m.upper()
    for prefix in ("RO", "R", "U"):
        if up.startswith(prefix) and len(up) > len(prefix) + 2:
            # Avoid changing real method names like RM1 accidentally; only strip for common DFT labels.
            stripped = m[len(prefix):]
            if re.search(r"B3LYP|M062X|M06|PBE|WB97|CAM", stripped, flags=re.IGNORECASE):
                return stripped
    return m


def parse_method_basis_from_route(route: str) -> Tuple[Optional[str], Optional[str]]:
    body = strip_route_prefix(route)
    tokens = split_route_tokens_preserve_parentheses(body)

    # Standard Gaussian form: Method/Basis.
    for tok in tokens:
        if "/" in tok and not tok.upper().startswith("SCRF"):
            method, basis = tok.split("/", 1)
            return method.strip(), basis.strip()

    # Conservative fallback for hand-written routes such as "B3LYP Gen Opt".
    # Gaussian inputs should normally use B3LYP/Gen, but this lets the script
    # avoid inserting a second unrelated Method/Basis token.
    route_keywords = {"opt", "freq", "sp", "td", "tda", "nmr", "irc", "nosymm"}
    for i, tok in enumerate(tokens):
        low = tok.lower()
        if low in {"gen", "genecp", "chkbasis"} and i > 0:
            prev = tokens[i - 1].strip()
            prev_low = prev.lower()
            if (
                prev
                and "/" not in prev
                and "=" not in prev
                and "(" not in prev
                and prev_low not in route_keywords
            ):
                return prev, tok
    return None, None


def replace_method_basis_in_route(route: str, method: str, basis: str) -> str:
    body = strip_route_prefix(route)
    tokens = split_route_tokens_preserve_parentheses(body)
    replaced = False
    out: List[str] = []
    i = 0
    route_keywords = {"opt", "freq", "sp", "td", "tda", "nmr", "irc", "nosymm"}
    while i < len(tokens):
        tok = tokens[i]
        low = tok.lower()
        if not replaced and "/" in tok and not tok.upper().startswith("SCRF"):
            out.append(f"{method}/{basis}")
            replaced = True
            i += 1
            continue
        # Handle hand-written "B3LYP Gen"/"B3LYP GenECP" as one method/basis pair.
        if (
            not replaced
            and low in {"gen", "genecp", "chkbasis"}
            and out
            and "/" not in out[-1]
            and "=" not in out[-1]
            and "(" not in out[-1]
            and out[-1].lower() not in route_keywords
        ):
            out[-1] = f"{method}/{basis}"
            replaced = True
            i += 1
            continue
        out.append(tok)
        i += 1
    if not replaced:
        # If a standalone Gen/GenECP token remains, avoid making a corrupted route
        # like wB97XD/6-31G(d,p) ... Gen.  A properly prepared template should use
        # Method/Gen or Method/GenECP.
        if any(t.lower() in {"gen", "genecp"} for t in tokens):
            raise ValueError(
                "Route contains standalone Gen/GenECP but no clear Method/Basis token. "
                "Use a prepared template with Method/Gen or Method/GenECP, or pass a clean route."
            )
        out.insert(0, f"{method}/{basis}")
    return " ".join(out)

def remove_keywords_from_route_body(route_body: str, patterns: Sequence[str]) -> str:
    tokens = split_route_tokens_preserve_parentheses(route_body)
    kept: List[str] = []
    for tok in tokens:
        t = tok.strip()
        low = t.lower()
        remove = False
        for pat in patterns:
            if re.fullmatch(pat, low, flags=re.IGNORECASE):
                remove = True
                break
        if not remove:
            kept.append(t)
    return " ".join(kept)


def has_keyword(route_body: str, keyword_regex: str) -> bool:
    return re.search(keyword_regex, route_body, flags=re.IGNORECASE) is not None


def append_unique_keyword(route_body: str, keyword: str, regex: Optional[str] = None) -> str:
    rgx = regex or re.escape(keyword)
    if has_keyword(route_body, rgx):
        return route_body
    return (route_body.rstrip() + " " + keyword).strip()


def route_keyword_name(token: str) -> Optional[str]:
    """Return the top-level Gaussian route keyword name for a token.

    IOP tokens are intentionally not deduplicated because tuned omega commonly
    requires two separate IOP tokens, IOP(3/107=...) and IOP(3/108=...).
    """
    t = token.strip()
    if not t:
        return None
    low = t.lower()
    if low.startswith("iop("):
        return None
    if "/" in t and not low.startswith("scrf"):
        return "__method_basis__"
    if low == "nosymm":
        return "nosymm"
    if low == "optfreq":
        return "optfreq"
    m = re.match(r"^([a-z][a-z0-9_-]*)\s*(?:=|\(|$)", low, flags=re.IGNORECASE)
    if m:
        return m.group(1).lower()
    return None


def remove_route_keywords(route_body: str, keyword_names: Iterable[str]) -> str:
    remove = {k.lower() for k in keyword_names}
    kept: List[str] = []
    for tok in split_route_tokens_preserve_parentheses(route_body):
        name = route_keyword_name(tok)
        if name and name.lower() in remove:
            continue
        kept.append(tok)
    return " ".join(kept)


def split_keyword_options(token: str, keyword: str) -> List[str]:
    """Best-effort extraction of options from keyword=value or keyword(...)."""
    t = token.strip()
    pat = rf"^{re.escape(keyword)}\s*(?:=\s*)?\((.*)\)$"
    m = re.match(pat, t, flags=re.IGNORECASE)
    if m:
        return [x.strip() for x in m.group(1).split(",") if x.strip()]
    pat2 = rf"^{re.escape(keyword)}\s*=\s*(.+)$"
    m2 = re.match(pat2, t, flags=re.IGNORECASE)
    if m2:
        return [m2.group(1).strip()] if m2.group(1).strip() else []
    return []


def ensure_nosymm_for_td(route_body: str) -> str:
    """TD/TDA policy: force NoSymm and remove conflicting symmetry controls."""
    body = remove_route_keywords(route_body, {"nosymm", "symmetry"})
    return append_unique_keyword(body, "NoSymm", r"\bnosymm\b")


def ensure_scf_xqc(route_body: str) -> str:
    """Ensure exactly one SCF keyword is present and that it includes XQC."""
    tokens = split_route_tokens_preserve_parentheses(route_body)
    kept: List[str] = []
    options: List[str] = []
    for tok in tokens:
        if route_keyword_name(tok) == "scf":
            options.extend(split_keyword_options(tok, "scf"))
        else:
            kept.append(tok)
    # Remove other QC/XQC-like algorithm options and append XQC once.
    clean_opts: List[str] = []
    seen = set()
    for opt in options:
        key = opt.strip().lower()
        if key in {"qc", "xqc"}:
            continue
        if key not in seen:
            seen.add(key)
            clean_opts.append(opt.strip())
    clean_opts.append("XQC")
    scf_token = "SCF=XQC" if clean_opts == ["XQC"] else "SCF=(" + ",".join(clean_opts) + ")"
    kept.append(scf_token)
    return " ".join(kept)


def ensure_integral_ultrafine(route_body: str) -> str:
    """Ensure exactly one Integral/Int keyword and that it uses Grid=UltraFine."""
    tokens = split_route_tokens_preserve_parentheses(route_body)
    kept: List[str] = []
    options: List[str] = []
    for tok in tokens:
        name = route_keyword_name(tok)
        if name in {"integral", "int"}:
            # Integral and Int are synonyms.  Preserve non-grid options such as NoXCTest.
            opts = split_keyword_options(tok, name)
            if not opts and re.match(r"^(integral|int)\s*$", tok, flags=re.IGNORECASE):
                opts = []
            options.extend(opts)
        else:
            kept.append(tok)
    clean_opts: List[str] = []
    seen = set()
    for opt in options:
        low = re.sub(r"\s+", "", opt.lower())
        # Remove old grid choices; force Grid=UltraFine below.
        if low in {"ultrafine", "grid=ultrafine"} or low.startswith("grid="):
            continue
        if low not in seen:
            seen.add(low)
            clean_opts.append(opt.strip())
    clean_opts.insert(0, "Grid=UltraFine")
    token = "Integral(Grid=UltraFine)" if clean_opts == ["Grid=UltraFine"] else "Integral=(" + ",".join(clean_opts) + ")"
    kept.append(token)
    return " ".join(kept)


def dedupe_top_level_route(route_body: str) -> str:
    """Remove accidental duplicate route keywords while preserving IOP tokens.

    For duplicate normal keywords, keep the last occurrence because later route
    entries usually represent the most explicit override.  Method/basis and IOP
    tokens are preserved separately.
    """
    tokens = split_route_tokens_preserve_parentheses(route_body)
    keep_last_for = {
        "td", "tda", "opt", "optfreq", "freq", "sp", "nmr", "irc",
        "nosymm", "symmetry", "scf", "integral", "int", "geom", "guess", "scrf",
    }
    last_index: Dict[str, int] = {}
    for idx, tok in enumerate(tokens):
        name = route_keyword_name(tok)
        if name in keep_last_for:
            last_index[name] = idx
    out: List[str] = []
    for idx, tok in enumerate(tokens):
        name = route_keyword_name(tok)
        if name in keep_last_for and last_index.get(name) != idx:
            continue
        out.append(tok)
    return " ".join(out)


def extract_route_from_output(text: str) -> str:
    """Extract the user route section from Gaussian output.

    Gaussian output can contain the user route and later internal link routes.
    This function collects one # block at a time and stops if a second # block
    begins, avoiding accidental merging of two separate route blocks.
    """
    lines = text.splitlines()
    candidates: List[str] = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("#"):
            continue
        if re.match(r"^#?\s*\d+/", stripped):
            continue
        block = [stripped]
        j = i + 1
        while j < len(lines):
            nxt = lines[j].strip()
            if not nxt or re.match(r"^-{3,}$", nxt) or re.match(r"^\d+/", nxt):
                break
            if nxt.startswith("#"):
                break
            # Stop at lines that clearly no longer look like route continuation.
            if not re.search(r"[A-Za-z0-9(),=/]", nxt):
                break
            block.append(nxt)
            j += 1
        route = " ".join(block)
        if re.match(r"^#?\s*\d+/", strip_route_prefix(route)):
            continue
        if "/" in route or re.search(r"\b(td|tda|opt|freq|sp|nmr)\b", route, flags=re.IGNORECASE):
            candidates.append(route)
    return candidates[0] if candidates else ""

def parse_link0_from_text(text: str) -> Dict[str, str]:
    link0: Dict[str, str] = {}
    for key in ("chk", "oldchk", "mem", "nprocshared", "nproc"):
        m = re.search(rf"^\s*%{key}\s*=\s*(\S+)\s*$", text, flags=re.IGNORECASE | re.MULTILINE)
        if m:
            link0[key.lower()] = m.group(1).strip()
    return link0


def parse_charge_multiplicity(text: str, source_kind: str = "output") -> Tuple[Optional[int], Optional[int]]:
    """Parse charge/multiplicity from Gaussian output or input text.

    For input files, first use the Gaussian input charge/multiplicity line.  For
    output logs, prefer Gaussian's explicit "Charge = ... Multiplicity = ..."
    line and do not scan arbitrary two-integer table rows.
    """
    if source_kind == "input":
        for line in text.splitlines():
            m2 = re.match(r"^\s*([-+]?\d+)\s+(\d+)\s*$", line)
            if m2:
                return int(m2.group(1)), int(m2.group(2))
    m = re.search(r"Charge\s*=\s*([-+]?\d+)\s+Multiplicity\s*=\s*(\d+)", text, flags=re.IGNORECASE)
    if m:
        return int(m.group(1)), int(m.group(2))
    return None, None

def parse_orientation_blocks(text: str, block_name: str) -> List[List[Atom]]:
    blocks: List[List[Atom]] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if block_name.lower() in lines[i].lower():
            # Skip to first dashed line, then header, then second dashed line.
            dash_count = 0
            j = i + 1
            while j < len(lines):
                if re.match(r"\s*-{5,}\s*$", lines[j]):
                    dash_count += 1
                    if dash_count == 2:
                        j += 1
                        break
                j += 1
            atoms: List[Atom] = []
            while j < len(lines):
                if re.match(r"\s*-{5,}\s*$", lines[j]):
                    break
                parts = lines[j].split()
                if len(parts) >= 6:
                    try:
                        z = int(parts[1])
                        x, y, zc = float(parts[3]), float(parts[4]), float(parts[5])
                        atoms.append(Atom(atomic_symbol(z), x, y, zc))
                    except Exception:
                        pass
                j += 1
            if atoms:
                blocks.append(atoms)
            i = j
        i += 1
    return blocks


def read_gaussian_output(path: Path) -> GaussianTemplate:
    text = path.read_text(encoding="utf-8", errors="replace")
    link0 = parse_link0_from_text(text)
    route = extract_route_from_output(text)
    charge, mult = parse_charge_multiplicity(text)

    std_blocks = parse_orientation_blocks(text, "Standard orientation")
    inp_blocks = parse_orientation_blocks(text, "Input orientation")
    zmat_blocks = parse_orientation_blocks(text, "Z-Matrix orientation")
    atoms = std_blocks[-1] if std_blocks else (inp_blocks[-1] if inp_blocks else (zmat_blocks[-1] if zmat_blocks else []))

    freqs: List[float] = []
    for m in re.finditer(r"Frequencies\s+--\s+(.+)", text):
        for val in m.group(1).split():
            try:
                freqs.append(float(val))
            except Exception:
                pass
    imag = [f for f in freqs if f < 0.0]

    title = path.stem
    # Try to pull title immediately before Symbolic Z-matrix in output.
    mtitle = re.search(r"\n\s*-{3,}\s*\n\s*(.*?)\s*\n\s*-{3,}\s*\n\s*Symbolic Z-matrix", text, flags=re.DOTALL)
    if mtitle:
        possible = " ".join(mtitle.group(1).split())
        if possible and not possible.startswith("#"):
            title = possible

    return GaussianTemplate(
        path=str(path),
        link0=link0,
        route=route,
        title=title,
        charge=charge,
        multiplicity=mult,
        atoms=atoms,
        source_kind="optimized_output",
        normal_termination=("Normal termination of Gaussian" in text),
        optimization_completed=("Optimization completed" in text or "Stationary point found" in text),
        frequencies=freqs,
        imaginary_frequencies=imag,
    )


def parse_gaussian_input(path: Path) -> GaussianTemplate:
    text = path.read_text(encoding="utf-8", errors="replace")
    link0 = parse_link0_from_text(text)
    lines = text.splitlines()
    route_start = None
    route_lines: List[str] = []
    for i, line in enumerate(lines):
        if re.match(r"\s*#", line):
            route_start = i
            route_lines.append(line.strip())
            j = i + 1
            while j < len(lines) and lines[j].strip():
                route_lines.append(lines[j].strip())
                j += 1
            break
    route = " ".join(route_lines)
    if route_start is None:
        raise ValueError(f"Could not find route section in {path}")

    i = route_start + len(route_lines)
    while i < len(lines) and lines[i].strip():
        i += 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    title_lines: List[str] = []
    while i < len(lines) and lines[i].strip():
        title_lines.append(lines[i].rstrip())
        i += 1
    title = " ".join(t.strip() for t in title_lines if t.strip()) or path.stem
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i >= len(lines):
        raise ValueError(f"Could not find charge/multiplicity line in {path}")
    m = re.match(r"\s*([-+]?\d+)\s+(\d+)\s*$", lines[i])
    if not m:
        raise ValueError(f"Could not parse charge/multiplicity line in {path}: {lines[i]}")
    charge, mult = int(m.group(1)), int(m.group(2))
    i += 1
    atoms: List[Atom] = []
    while i < len(lines) and lines[i].strip():
        parts = lines[i].split()
        if len(parts) >= 4:
            try:
                atoms.append(Atom(parts[0], float(parts[1]), float(parts[2]), float(parts[3])))
            except Exception:
                pass
        i += 1
    # Everything after the first blank following coordinates are post-molecule sections.
    post_text = "\n".join(lines[i:]).strip()
    post_blocks = []
    if post_text:
        post_blocks = [b.strip() for b in re.split(r"\n\s*\n", post_text) if b.strip()]

    return GaussianTemplate(
        path=str(path),
        link0=link0,
        route=route,
        title=title,
        charge=charge,
        multiplicity=mult,
        atoms=atoms,
        post_molecule_blocks=post_blocks,
        source_kind="input_com",
    )


def detect_related_output(input_com: Path) -> Optional[Path]:
    stem = input_com.with_suffix("").name
    parent = input_com.parent
    candidates = [
        parent / f"{stem}.log",
        parent / f"{stem}.out",
        parent / f"{stem}_opt.log",
        parent / f"{stem}_opt.out",
        parent / f"{stem}_optfreq.log",
        parent / f"{stem}_optfreq.out",
    ]
    return first_existing(candidates)


def detect_existing_chk(template: GaussianTemplate) -> Optional[Path]:
    chk = template.link0.get("chk") or template.link0.get("oldchk")
    if not chk:
        return None
    p = Path(chk)
    if p.is_absolute() and p.exists():
        return p
    base_dir = Path(template.path).parent if template.path else Path.cwd()
    p2 = base_dir / chk
    if p2.exists():
        return p2
    p3 = Path.cwd() / chk
    if p3.exists():
        return p3
    return None


def infer_job_from_request(request: str, explicit_job: Optional[str]) -> str:
    if explicit_job:
        return norm(explicit_job)
    key = norm(request)
    if "adiabatic" in key:
        return "opt"
    if any(x in key for x in ["opt freq", "opt+freq", "optimization and frequency", "optimize and frequency", "optfreq"]):
        return "optfreq"
    if any(x in key for x in ["frequency", "freq"]):
        return "freq"
    if any(x in key for x in ["optimize", "optimization", "excited-state optimization", "excited state optimization"]):
        return "opt"
    if any(x in key for x in ["uv", "uv-vis", "uvvis", "absorption", "spectrum", "vertical", "tddft", "td-dft", "excited states"]):
        return "vertical"
    return "vertical"


def infer_theory_from_request(request: str, use_tda: bool, explicit: Optional[str]) -> str:
    if explicit:
        return "TDA" if norm(explicit).startswith("tda") else "TD"
    if use_tda or re.search(r"\btda\b", request, flags=re.IGNORECASE):
        return "TDA"
    return "TD"


def parse_state_labels(text: str) -> List[Tuple[str, int]]:
    labels: List[Tuple[str, int]] = []
    for m in re.finditer(r"\b([ST])\s*([0-9]+)\b", text, flags=re.IGNORECASE):
        family = "singlets" if m.group(1).upper() == "S" else "triplets"
        root = int(m.group(2))
        if root >= 1:
            labels.append((family, root))
    # Deduplicate preserving order.
    seen = set()
    out = []
    for fam, root in labels:
        key = (fam, root)
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def parse_int_list(text: Optional[str]) -> List[int]:
    if not text:
        return []
    out: List[int] = []
    for part in re.split(r"[,;\s]+", text.strip()):
        if not part:
            continue
        try:
            v = int(part)
        except ValueError as exc:
            raise ValueError(f"Could not parse root/state value '{part}'. Use integers such as 1,2,3.") from exc
        if v < 1:
            raise ValueError("Root/state indices must be positive integers.")
        out.append(v)
    return out


def infer_family_from_request(request: str, explicit: Optional[str]) -> str:
    if explicit:
        key = norm(explicit)
    else:
        key = norm(request)
    if "both" in key or "50-50" in key or "5050" in key or "singlet and triplet" in key:
        return "both"
    if "triplet" in key or re.search(r"\bT\s*\d+\b", request, flags=re.IGNORECASE):
        return "triplets"
    if "singlet" in key or re.search(r"\bS\s*\d+\b", request, flags=re.IGNORECASE):
        return "singlets"
    # UV/Vis default.
    return "singlets"


def make_td_option(theory: str, family: str, nstates: int, root: Optional[int]) -> str:
    keyword = "TDA" if theory.upper() == "TDA" else "TD"
    if family == "both":
        fam_key = "50-50"
    elif family == "triplets":
        fam_key = "Triplets"
    else:
        fam_key = "Singlets"
    opts = [fam_key, f"NStates={int(nstates)}"]
    if root is not None:
        opts.append(f"Root={int(root)}")
    return f"{keyword}=(" + ",".join(opts) + ")"


def remove_existing_td_tda_and_job_keywords(route_body: str) -> str:
    """Remove old TD/TDA and mutually exclusive top-level job keywords.

    Handles common Gaussian forms such as TD(...), TD=(...), Opt(...),
    Opt=(...), Freq(...), Freq=(...), and OptFreq.
    """
    return remove_route_keywords(route_body, {"td", "tda", "opt", "optfreq", "freq", "sp", "nmr", "irc"})

def apply_solvent_override(route_body: str, scrf_model: Optional[str], solvent: Optional[str], eps: Optional[float], scrf_raw: Optional[str]) -> Tuple[str, List[str], List[str]]:
    notes: List[str] = []
    read_blocks: List[str] = []
    if not (scrf_model or solvent or eps is not None or scrf_raw):
        return route_body, notes, read_blocks
    # Remove old SCRF token conservatively.
    tokens = [t for t in split_route_tokens_preserve_parentheses(route_body) if not t.lower().startswith("scrf")]
    route_body = " ".join(tokens)
    if scrf_raw:
        scrf = scrf_raw.strip()
        if not scrf.lower().startswith("scrf"):
            scrf = "SCRF=" + scrf
        route_body = append_unique_keyword(route_body, scrf, r"scrf")
        return route_body, notes + ["Using user-provided SCRF route override."], read_blocks
    model = (scrf_model or "IEFPCM").strip() or "IEFPCM"
    if eps is not None:
        route_body = append_unique_keyword(route_body, f"SCRF=({model},Read)", r"scrf")
        read_blocks.append(f"Eps={float(eps):.12g}")
        notes.append("Using SCRF Read dielectric override for excited-state input.")
    elif solvent:
        route_body = append_unique_keyword(route_body, f"SCRF=({model},Solvent={solvent})", r"scrf")
        notes.append("Using named-solvent SCRF override for excited-state input.")
    return route_body, notes, read_blocks


def method_is_b3lyp(method: str) -> bool:
    key = re.sub(r"[^a-z0-9]", "", method.lower())
    return key in {"b3lyp", "rb3lyp", "ub3lyp"}


def method_is_wb97xd(method: str) -> bool:
    key = re.sub(r"[^a-z0-9ω]", "", method.lower())
    return key in {"wb97xd", "rwb97xd", "uwb97xd", "ωb97xd"}


def choose_source_template(args) -> Tuple[GaussianTemplate, List[str]]:
    notes: List[str] = []
    if args.optimized_output:
        out_path = Path(args.optimized_output)
        if not out_path.exists():
            raise FileNotFoundError(f"Optimized output/log not found: {out_path}")
        t = read_gaussian_output(out_path)
        notes.append(f"Read final geometry/checkpoint information from optimized output: {out_path}")
        if not t.optimization_completed:
            notes.append("Warning: optimized output did not clearly contain 'Optimization completed' or 'Stationary point found'.")
        if t.imaginary_frequencies:
            notes.append(
                "Warning: frequency output contains imaginary frequencies. Route through 2-2_fix_imaginary_frequency_v4.py before production TDDFT if this should be a minimum."
            )
        if args.template_input:
            tin = parse_gaussian_input(Path(args.template_input))
            # Use route/post blocks from template, geometry/status from output.
            t.route = tin.route or t.route
            t.post_molecule_blocks = tin.post_molecule_blocks
            t.title = t.title or tin.title
            t.charge = t.charge if t.charge is not None else tin.charge
            t.multiplicity = t.multiplicity if t.multiplicity is not None else tin.multiplicity
            # Keep output chk if present, otherwise template chk.
            t.link0 = {**tin.link0, **t.link0}
            notes.append(f"Used route/post-molecule sections from template input: {args.template_input}")
        return t, notes

    if args.oldchk:
        if not args.template_input and not args.input_com:
            raise ValueError("--oldchk mode requires --template-input or --input-com so method/basis/title/charge can be copied.")
        base_input = Path(args.template_input or args.input_com)
        t = parse_gaussian_input(base_input)
        t.link0["oldchk"] = args.oldchk
        t.source_kind = "oldchk"
        t.atoms = []  # Geometry will be read by Gaussian.
        notes.append(f"Using checkpoint source via %OldChk={args.oldchk}")
        return t, notes

    if args.input_com:
        p = Path(args.input_com)
        if not p.exists():
            raise FileNotFoundError(f"Input .com not found: {p}")
        t = parse_gaussian_input(p)
        notes.append(f"Read prepared Gaussian input: {p}")
        related = detect_related_output(p)
        if related and args.use_related_output:
            tout = read_gaussian_output(related)
            # Prefer final optimized geometry if related log has one; keep route/post from input.
            if tout.atoms:
                t.atoms = tout.atoms
                t.source_kind = "related_output_geometry"
                notes.append(f"Found related Gaussian output and used its final geometry: {related}")
            if tout.link0.get("chk"):
                t.link0["oldchk"] = tout.link0["chk"]
                notes.append(f"Related output reports checkpoint {tout.link0['chk']}; will use it only if checkpoint mode is requested/available.")
            if tout.optimization_completed is False:
                notes.append("Warning: related output did not clearly show completed optimization.")
            if tout.imaginary_frequencies:
                notes.append("Warning: related frequency output has imaginary frequency/frequencies; route through 2-2 fix workflow if needed.")
        else:
            notes.append("No related optimized output was used; TDDFT will be based on the coordinates in the input .com.")
        return t, notes

    raise ValueError("Provide --input-com, --optimized-output, or --oldchk.")


def prepare_state_requests(args, request: str, job: str, theory: str) -> Tuple[List[Tuple[str, Optional[int]]], Dict[str, int], List[str]]:
    notes: List[str] = []
    explicit_family = infer_family_from_request(request, args.manifold)
    state_labels = parse_state_labels(request)
    root_list = parse_int_list(args.roots)

    state_requests: List[Tuple[str, Optional[int]]] = []
    if state_labels:
        state_requests = state_labels
    elif root_list:
        for r in root_list:
            if explicit_family == "both":
                # For rooted jobs, 50-50 root numbering is ambiguous. Generate
                # separate singlet and triplet jobs for each requested root.
                state_requests.append(("singlets", r))
                state_requests.append(("triplets", r))
            else:
                state_requests.append((explicit_family, r))
        if explicit_family == "both":
            notes.append("Roots were requested with manifold=both; generated separate Singlets and Triplets jobs for each root to avoid ambiguous 50-50 root numbering.")
    else:
        if job in {"opt", "optfreq", "freq"}:
            # Excited-state root jobs need a root; default to S1 for optimization/frequency if user did not specify.
            fam = explicit_family if explicit_family != "both" else "singlets"
            state_requests = [(fam, 1)]
            notes.append("No excited-state root was specified for root-dependent job; defaulting to S1/Root=1.")
        else:
            state_requests = [(explicit_family, None)]

    # If user asked multiple roots of same family, use common NStates=max(root)+3.
    nstates_by_family: Dict[str, int] = {}
    explicit_nstates = args.nstates
    if explicit_nstates is not None:
        if int(explicit_nstates) < 1:
            raise ValueError("--nstates must be positive.")
        for fam, root in state_requests:
            nstates_by_family[fam] = max(int(explicit_nstates), int(root or 0))
    else:
        for fam, root in state_requests:
            if root is None:
                # UV/Vis default. If not UV but vertical triplets/both, default still 30 unless user chooses otherwise.
                nstates_by_family[fam] = 30
            else:
                nstates_by_family[fam] = max(nstates_by_family.get(fam, 0), root + 3)

    # Add note for multiple state handling.
    roots_by_family: Dict[str, List[int]] = {}
    for fam, root in state_requests:
        if root is not None:
            roots_by_family.setdefault(fam, []).append(root)
    for fam, roots in roots_by_family.items():
        if len(roots) > 1 and args.nstates is None:
            notes.append(
                f"Multiple {fam} roots requested; using common NStates={nstates_by_family[fam]} for all roots in this family."
            )
        elif len(roots) == 1 and args.nstates is None:
            notes.append(f"One {fam} root requested; using default NStates=Root+3 -> {nstates_by_family[fam]}.")

    if any(fam == "both" and root is not None for fam, root in state_requests):
        notes.append(
            "Warning: root optimization/frequency with 50-50 is ambiguous. Prefer explicit S1/S2/T1/T2 labels and separate Singlets/Triplets routes."
        )

    return state_requests, nstates_by_family, notes


def build_excited_route(
    base_route: str,
    method: str,
    basis: str,
    td_option: str,
    job: str,
    args,
    source: GaussianTemplate,
) -> Tuple[str, List[str], List[str]]:
    notes: List[str] = []
    post_blocks_extra: List[str] = []
    body = replace_method_basis_in_route(base_route or f"# {method}/{basis}", method, basis)
    body = remove_existing_td_tda_and_job_keywords(body)

    # Preserve internal IOPs if present. Do not invent tuned omega IOPs.
    if args.tuned_omega:
        notes.append(
            "Tuned omega requested: this script does not tune omega; it only preserves existing tuned IOP values from the template route."
        )
    if method_is_b3lyp(method):
        notes.append(
            "Warning: B3LYP is usually not recommended for long-range charge-transfer excited states; consider wB97XD/CAM-B3LYP/LC-type functionals."
        )
    if method_is_wb97xd(method) and not args.tuned_omega:
        notes.append("wB97XD selected; using default omega unless a tuned-omega workflow was already used.")

    # TD/TDA keyword: remove any old one first, then add exactly one.
    body = remove_route_keywords(body, {"td", "tda"})
    body = append_unique_keyword(body, td_option, r"\b(td|tda)\s*(?:=|\()")

    # Job keyword: add exactly the requested job.  OptFreq is written as Opt Freq
    # for clarity and to avoid a single stale OptFreq token surviving in templates.
    body = remove_route_keywords(body, {"opt", "optfreq", "freq", "sp", "nmr", "irc"})
    if job == "vertical":
        pass
    elif job == "opt":
        body = append_unique_keyword(body, "Opt", r"\bopt\s*(?:=|\(|\b)")
    elif job == "optfreq":
        body = append_unique_keyword(body, "Opt", r"\bopt\s*(?:=|\(|\b)")
        body = append_unique_keyword(body, "Freq", r"\bfreq\s*(?:=|\(|\b)")
    elif job == "freq":
        body = append_unique_keyword(body, "Freq", r"\bfreq\s*(?:=|\(|\b)")

    # Strict TD/TDA policy: every TD/TDA job generated here uses NoSymm.
    body = ensure_nosymm_for_td(body)

    # Strict excited-state optimization policy.
    # Only TD/TDA Opt or OptFreq gets UltraFine/XQC by default.  Vertical/freq
    # jobs get them only if explicitly requested by flags.
    if job in {"opt", "optfreq"} or args.add_ultrafine:
        body = ensure_integral_ultrafine(body)
    if job in {"opt", "optfreq"} or args.add_xqc:
        body = ensure_scf_xqc(body)

    # Solvent overrides if requested.
    body, solvent_notes, read_blocks = apply_solvent_override(body, args.scrf_model, args.solvent, args.eps, args.scrf)
    notes.extend(solvent_notes)
    post_blocks_extra.extend(read_blocks)

    # Checkpoint geometry mode.
    if args.oldchk or source.source_kind == "oldchk" or (args.use_checkpoint_if_available and detect_existing_chk(source)):
        body = remove_route_keywords(body, {"geom", "guess"})
        body = append_unique_keyword(body, "Geom=Check", r"\bgeom\s*(?:=|\()")
        body = append_unique_keyword(body, "Guess=Read", r"\bguess\s*(?:=|\()")
        notes.append("Checkpoint mode: adding Geom=Check Guess=Read.")

    body = dedupe_top_level_route(body)
    return ensure_route_prefix(body), notes, post_blocks_extra


def source_is_same_level_gs_reference(args, source: GaussianTemplate) -> bool:
    """Best-effort test for whether the source output can serve as GS reference."""
    if args.gs_reference_output:
        return True
    if args.force_gs_reference_opt:
        return False
    if source.source_kind not in {"optimized_output", "related_output_geometry", "oldchk"}:
        return False
    if source.optimization_completed is False:
        return False
    # If user changes the level/solvent now, the old optimized source is not a
    # guaranteed same-level GS reference for adiabatic energy.
    if any([args.method, args.basis, args.solvent, args.scrf_model, args.eps is not None, args.scrf]):
        return False
    return True


def build_gs_reference_route(
    base_route: str,
    method: str,
    basis: str,
    args,
) -> Tuple[str, List[str], List[str]]:
    """Build a same-level ground-state Opt route for adiabatic reference.

    Important: this is a GS optimization route, so we do NOT force NoSymm and do
    NOT add Integral(Grid=UltraFine)/SCF=XQC by default.  Those defaults are for
    excited-state optimization in this workflow.
    """
    notes: List[str] = []
    post_blocks_extra: List[str] = []
    body = replace_method_basis_in_route(base_route or f"# {method}/{basis}", method, basis)
    body = remove_existing_td_tda_and_job_keywords(body)
    # This is a GS optimization route.  Do not force or preserve the TD/TDA
    # optimization stabilizers/symmetry policy from excited-state templates.
    body = remove_route_keywords(body, {"geom", "guess", "nosymm", "symmetry", "scf", "integral", "int"})
    body = append_unique_keyword(body, "Opt", r"\bopt\s*(?:=|\(|\b)")
    body, solvent_notes, read_blocks = apply_solvent_override(body, args.scrf_model, args.solvent, args.eps, args.scrf)
    notes.extend(solvent_notes)
    post_blocks_extra.extend(read_blocks)
    body = dedupe_top_level_route(body)
    return ensure_route_prefix(body), notes, post_blocks_extra


def make_job_label(family: str, root: Optional[int], theory: str, job: str, nstates: int) -> str:
    theory_part = theory.lower()
    if root is None:
        fam = "5050" if family == "both" else ("triplets" if family == "triplets" else "singlets")
        return f"{theory_part}_{fam}_n{nstates}_{job}"
    prefix = "S" if family == "singlets" else ("T" if family == "triplets" else "ST")
    return f"{theory_part}_{prefix}{root}_{job}"


def choose_chk_name(base: str, label: str) -> str:
    return f"{sanitize_name(base)}_{sanitize_name(label)}.chk"


def write_gaussian_input(
    path: Path,
    source: GaussianTemplate,
    route: str,
    title: str,
    chk: str,
    oldchk: Optional[str],
    mem: str,
    nproc: str,
    atoms: List[Atom],
    post_blocks: Sequence[str],
    checkpoint_mode: bool,
) -> None:
    lines: List[str] = []
    if oldchk:
        lines.append(f"%OldChk={oldchk}")
    lines.append(f"%chk={chk}")
    if mem:
        lines.append(f"%mem={mem}")
    if nproc:
        lines.append(f"%nprocshared={nproc}")
    lines.append(route)
    lines.append("")
    lines.append(title)
    lines.append("")
    if source.charge is None or source.multiplicity is None:
        raise ValueError("Charge/multiplicity are required to write Gaussian input.")
    lines.append(f"{source.charge} {source.multiplicity}")
    if not checkpoint_mode:
        if not atoms:
            raise ValueError("No coordinates available for explicit-coordinate Gaussian input.")
        for atom in atoms:
            lines.append(f"{atom.symbol:<3} {atom.x:>16.8f} {atom.y:>16.8f} {atom.z:>16.8f}")
    lines.append("")
    for block in post_blocks:
        clean_block = str(block).strip("\n")
        if clean_block.strip():
            # Strip only outer blank lines; preserve internal lines inside basis/ECP/SCRF blocks.
            lines.extend(clean_block.splitlines())
            lines.append("")
    # Hard rule: generated Gaussian input must end with one real empty line.
    # Normalize to exactly two trailing newline characters in the saved text.
    text = "\n".join(lines).rstrip("\n") + "\n\n"
    path.write_text(text, encoding="utf-8")


def generate_jobs(args) -> Tuple[List[JobSpec], GaussianTemplate, List[str]]:
    source, notes = choose_source_template(args)
    request = args.request or ""
    adiabatic_requested = bool(args.adiabatic or re.search(r"\badiabatic\b", request, flags=re.IGNORECASE))
    job = infer_job_from_request(request, args.job)
    if adiabatic_requested and job == "vertical":
        job = "opt"
        notes.append("Adiabatic excitation energy requested; using excited-state optimization rather than vertical TDDFT.")
    theory = infer_theory_from_request(request, args.tda, args.theory)
    state_requests, nstates_by_family, state_notes = prepare_state_requests(args, request, job, theory)
    notes.extend(state_notes)

    method0, basis0 = parse_method_basis_from_route(source.route)
    method = args.method or (normalize_method_label(method0) if method0 else "wB97XD")
    basis = args.basis or (basis0 if basis0 else "6-31G(d,p)")

    if args.method is None and not method0:
        notes.append("No method found in template; using wB97XD default for excited-state calculation.")
    if args.basis is None and not basis0:
        notes.append("No basis found in template; using 6-31G(d,p) default.")

    if source.imaginary_frequencies and not args.allow_imaginary_source:
        msg = (
            f"Source frequency output contains {len(source.imaginary_frequencies)} imaginary frequency/frequencies "
            f"(most negative {min(source.imaginary_frequencies):.4f} cm^-1). "
            "Do not prepare production TDDFT from this geometry by default. "
            "First run 2-2_fix_imaginary_frequency_v4.py on the frequency output, reoptimize/recheck, "
            "then run this script again. Use --allow-imaginary-source only if you intentionally want to proceed."
        )
        raise RuntimeError(msg)

    if source.optimization_completed is None and source.source_kind in {"input_com", "related_output_geometry"}:
        notes.append("No completed-optimization flag was confirmed from the source; for production TDDFT, use an optimized and frequency-checked geometry if available.")

    if args.input_com and not args.optimized_output and source.source_kind == "input_com":
        notes.append(
            "Input appears to be a prepared/starting .com. For production vertical TDDFT, use an optimized geometry and preferably a frequency-checked minimum."
        )

    # If user asks for TDDFT from raw structure, remind about Opt/Freq workflow.
    if not (args.optimized_output or args.oldchk) and args.warn_about_geometry:
        notes.append(
            "Recommended workflow before TDDFT: ground-state optimization -> frequency check -> fix imaginary frequencies if present -> TDDFT/TDA."
        )

    if job == "freq" and args.tuned_omega:
        notes.append(
            "For tuned-omega excited-state frequency, restart from the TD optimization and copy the exact tuned IOP values from that calculation. This script preserves existing IOPs but does not generate new ones."
        )

    base = args.output_prefix or (Path(source.path).with_suffix("").name if source.path else "excited_state")
    if base.endswith("_final_geometry"):
        base = base[: -len("_final_geometry")]

    if args.output and len(state_requests) > 1:
        notes.append(f"Warning: --output {args.output} was ignored because multiple excited-state jobs are generated.")

    all_jobs: List[JobSpec] = []

    # Adiabatic excitation-energy bookkeeping.  The electronic adiabatic energy
    # later requires E(ES optimized geometry) - E(GS optimized geometry) at the
    # same method/basis/solvent/tuned-IOP level.  This script prepares the needed
    # inputs but does not parse final energies here.
    if adiabatic_requested:
        if args.gs_reference_output:
            notes.append(
                f"Adiabatic workflow: using provided GS optimized reference output at same level: {args.gs_reference_output}"
            )
        elif source_is_same_level_gs_reference(args, source):
            notes.append(
                f"Adiabatic workflow: source optimized output is treated as the same-level GS reference: {source.path}"
            )
        else:
            gs_label = "gs_reference_opt"
            gs_out_file = f"{sanitize_name(base)}_{gs_label}.com"
            gs_chk = choose_chk_name(base, gs_label)
            gs_route, gs_notes, gs_extra_blocks = build_gs_reference_route(source.route, method, basis, args)
            gs_job_notes = list(gs_notes)
            if not source.atoms:
                msg = "Adiabatic workflow needs a GS reference, but no coordinates are available to prepare GS optimization."
                gs_job_notes.append(msg)
                if args.write:
                    raise RuntimeError(msg)
            if args.write:
                write_gaussian_input(
                    Path(gs_out_file),
                    source,
                    gs_route,
                    f"{base} {gs_label}",
                    chk=gs_chk,
                    oldchk=None,
                    mem=args.mem or source.link0.get("mem") or "32GB",
                    nproc=str(args.nprocshared or source.link0.get("nprocshared") or source.link0.get("nproc") or "8"),
                    atoms=source.atoms,
                    post_blocks=list(source.post_molecule_blocks) + gs_extra_blocks,
                    checkpoint_mode=False,
                )
                gs_job_notes.append(f"Wrote Gaussian input: {gs_out_file}")
            notes.append(
                "Adiabatic workflow: no same-level GS optimized reference was provided/confirmed, so a matching GS Opt input was prepared."
            )
            notes.append("Adiabatic energy formula later: E_ad = E_excited_state_opt - E_ground_state_opt at the same level.")
            all_jobs.append(
                JobSpec(
                    label=gs_label,
                    family="ground_state",
                    root=None,
                    nstates=0,
                    theory="GS",
                    job="opt",
                    route=gs_route,
                    output_file=gs_out_file,
                    notes=gs_job_notes,
                )
            )

    for family, root in state_requests:
        nstates = int(args.nstates) if args.nstates is not None else nstates_by_family[family]
        if root is not None and nstates < root:
            nstates = root
        td_option = make_td_option(theory, family, nstates, root)
        route, route_notes, extra_blocks = build_excited_route(source.route, method, basis, td_option, job, args, source)
        job_notes = list(route_notes)
        label = make_job_label(family, root, theory, job, nstates)
        out_file = args.output if len(state_requests) == 1 and args.output else f"{sanitize_name(base)}_{label}.com"
        chk = choose_chk_name(base, label)

        # Determine checkpoint mode and OldChk file.
        oldchk: Optional[str] = None
        checkpoint_mode = False
        if args.oldchk:
            oldchk = args.oldchk
            checkpoint_mode = True
        elif args.use_checkpoint_if_available:
            existing = detect_existing_chk(source)
            if existing:
                oldchk = str(existing)
                checkpoint_mode = True
                job_notes.append(f"Using existing checkpoint as %OldChk: {oldchk}")
        elif source.source_kind == "oldchk":
            oldchk = source.link0.get("oldchk")
            checkpoint_mode = True

        # If no explicit coordinates and not checkpoint mode, cannot write.
        if not checkpoint_mode and not source.atoms:
            msg = "No explicit coordinates available; use --oldchk or provide an optimized output/input with coordinates."
            job_notes.append(msg)
            if args.write:
                raise RuntimeError(msg)

        if args.write:
            post_blocks = list(source.post_molecule_blocks) + extra_blocks
            write_gaussian_input(
                Path(out_file),
                source,
                route,
                f"{base} {label}",
                chk=chk,
                oldchk=oldchk,
                mem=args.mem or source.link0.get("mem") or "32GB",
                nproc=str(args.nprocshared or source.link0.get("nprocshared") or source.link0.get("nproc") or "8"),
                atoms=source.atoms,
                post_blocks=post_blocks,
                checkpoint_mode=checkpoint_mode,
            )
            job_notes.append(f"Wrote Gaussian input: {out_file}")

        all_jobs.append(JobSpec(label=label, family=family, root=root, nstates=nstates, theory=theory, job=job, route=route, output_file=out_file, notes=job_notes))

    # Summary file if writing or requested.
    if args.write or args.summary_output:
        summary_path = Path(args.summary_output or f"{sanitize_name(base)}_excited_state_summary.txt")
        write_summary(summary_path, source, all_jobs, notes)
        notes.append(f"Wrote summary: {summary_path}")

    return all_jobs, source, notes


def is_important_note(note: str) -> bool:
    low = note.lower()
    important_keys = [
        "warning",
        "imaginary",
        "b3lyp",
        "charge-transfer",
        "error",
        "no coordinates",
        "checkpoint mode",
        "using existing checkpoint",
        "tuned omega requested",
        "adiabatic",
        "same-level gs",
        "ground_state",
        "wrote gaussian input",
        "--output",
    ]
    return any(k in low for k in important_keys)


def write_summary(path: Path, source: GaussianTemplate, jobs: Sequence[JobSpec], notes: Sequence[str]) -> None:
    """Write a compact user-facing summary.

    Do not include general workflow reminders.  Keep only the generated job
    information and actionable warnings/important notes.
    """
    lines: List[str] = []
    lines.append("Excited-State Gaussian Workflow Summary")
    lines.append("=" * 72)
    lines.append(f"Source file        : {source.path or 'N/A'}")
    lines.append(f"Source type        : {source.source_kind}")
    lines.append(f"Charge/multiplicity: {source.charge} {source.multiplicity}")
    lines.append(f"Atoms available    : {len(source.atoms)}")
    if source.normal_termination is not None:
        lines.append(f"Normal termination : {source.normal_termination}")
    if source.optimization_completed is not None:
        lines.append(f"Optimization done  : {source.optimization_completed}")
    if source.imaginary_frequencies:
        lines.append(f"Imaginary freqs    : {', '.join(f'{x:.4f}' for x in source.imaginary_frequencies)} cm^-1")
    lines.append("")
    lines.append("Generated/Planned Jobs")
    lines.append("-" * 72)
    for j in jobs:
        lines.append(f"Label       : {j.label}")
        lines.append(f"Output file : {j.output_file}")
        lines.append(f"Theory      : {j.theory}")
        lines.append(f"Family      : {j.family}")
        lines.append(f"Root        : {j.root if j.root is not None else 'none'}")
        lines.append(f"NStates     : {j.nstates}")
        lines.append(f"Job         : {j.job}")
        lines.append(f"Route       : {j.route}")
        important_job_notes = [n for n in j.notes if is_important_note(n)]
        if important_job_notes:
            lines.append("Important job notes:")
            for n in important_job_notes:
                lines.append(f"  - {n}")
        lines.append("")

    important_general = [n for n in notes if is_important_note(n)]
    if important_general:
        lines.append("Important Notes / Warnings")
        lines.append("-" * 72)
        for n in important_general:
            lines.append(f"- {n}")
        lines.append("")

    while lines and lines[-1] == "":
        lines.pop()
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

def print_summary(jobs: Sequence[JobSpec], source: GaussianTemplate, notes: Sequence[str]) -> None:
    print("=" * 72)
    print("EXCITED-STATE WORKFLOW")
    print("=" * 72)
    print(f"Source file : {source.path or 'N/A'}")
    print(f"Source kind : {source.source_kind}")
    print(f"Charge/mult : {source.charge} {source.multiplicity}")
    print(f"Atoms       : {len(source.atoms)}")
    print(f"Route in    : {source.route or 'N/A'}")
    print("")
    print("Jobs:")
    for j in jobs:
        print(f"- {j.label}")
        print(f"  output : {j.output_file}")
        print(f"  route  : {j.route}")
        for n in j.notes:
            if is_important_note(n):
                print(f"  note   : {n}")
    if notes:
        print("")
        print("General notes:")
        for n in notes:
            if is_important_note(n):
                print(f"- {n}")


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Prepare/check Gaussian TDDFT/TDA excited-state inputs from a prepared .com, optimized log, or checkpoint."
    )
    src = p.add_argument_group("Source")
    src.add_argument("--input-com", help="Prepared Gaussian .com/.gjf from 2_prepare_gaussian_input_v13.py.")
    src.add_argument("--optimized-output", "--optimized-log", dest="optimized_output", help="Gaussian optimized/optfreq .log/.out; final geometry is read from the last orientation block.")
    src.add_argument("--oldchk", help="Old checkpoint file to use as %%OldChk for Geom=Check Guess=Read input.")
    src.add_argument("--template-input", help="Template .com used with --optimized-output or --oldchk to copy route/basis/SCRF/post blocks.")
    src.add_argument("--use-related-output", action="store_true", default=True, help="With --input-com, look for related .log/.out and use final geometry if found. Default: on.")
    src.add_argument("--no-related-output", dest="use_related_output", action="store_false", help="Do not auto-use related .log/.out with --input-com.")
    src.add_argument("--use-checkpoint-if-available", action="store_true", help="If %%chk exists as a file, generate Geom=Check Guess=Read input using it as %%OldChk.")

    req = p.add_argument_group("Excited-state request")
    req.add_argument("--request", default="", help="Natural-language request, e.g. 'UV spectrum', 'optimize S1 S2 S3', 'triplet TDDFT'.")
    req.add_argument("--job", choices=["vertical", "opt", "optfreq", "freq"], help="Excited-state job type. Default inferred from request.")
    req.add_argument("--theory", choices=["TD", "TDA", "td", "tda"], help="Use TD or TDA. Default TD unless request contains TDA.")
    req.add_argument("--tda", action="store_true", help="Shortcut for --theory TDA.")
    req.add_argument("--manifold", choices=["singlets", "triplets", "both", "Singlets", "Triplets", "Both"], help="Excited-state manifold for vertical jobs or unlabeled roots.")
    req.add_argument("--nstates", type=int, help="Number of states. If omitted: UV vertical uses 30; root jobs use Root+3 or max(Roots)+3.")
    req.add_argument("--roots", help="Comma/space-separated root list, e.g. '1,2,3'. Prefer S1/T1 labels in --request for mixed singlet/triplet work.")
    req.add_argument("--adiabatic", action="store_true", help="Prepare workflow for adiabatic electronic excitation energy: ES optimized energy minus same-level GS optimized energy.")
    req.add_argument("--gs-reference-output", help="Existing same-level GS optimized Gaussian output/log for adiabatic excitation-energy reference.")
    req.add_argument("--force-gs-reference-opt", action="store_true", help="For adiabatic workflow, always prepare a matching GS optimization input even if the source looks like a GS optimized output.")

    route = p.add_argument_group("Route overrides")
    route.add_argument("--method", help="Override functional/method, e.g. wB97XD, CAM-B3LYP, M062X.")
    route.add_argument("--basis", help="Override basis. For complicated Gen/GenECP, use a prepared template from 2_prepare_gaussian_input_v13.py.")
    route.add_argument("--solvent", help="Override/add named solvent, e.g. water, chloroform.")
    route.add_argument("--scrf-model", default=None, help="SCRF model for --solvent/--eps, e.g. IEFPCM, PCM, SMD.")
    route.add_argument("--eps", type=float, help="Use SCRF=(model,Read) and Eps=value.")
    route.add_argument("--scrf", help="Raw SCRF route override, e.g. 'SCRF=(SMD,Solvent=water)'.")
    route.add_argument("--tuned-omega", action="store_true", help="Flag tuned-omega intent. This script warns and preserves existing IOPs but does not tune omega.")
    route.add_argument("--add-ultrafine", action="store_true", help="Add Integral(Grid=UltraFine) even for vertical/freq jobs.")
    route.add_argument("--add-xqc", action="store_true", help="Add SCF=XQC even for vertical/freq jobs.")

    out = p.add_argument_group("Output")
    out.add_argument("--write", action="store_true", help="Write Gaussian input file(s). Without this, only print planned route(s).")
    out.add_argument("--output", help="Output .com filename when exactly one job is generated.")
    out.add_argument("--output-prefix", help="Prefix for generated files. Default from source file stem.")
    out.add_argument("--summary-output", help="Summary filename. Default: <base>_excited_state_summary.txt when --write is used.")
    out.add_argument("--json-output", help="Optional JSON output with planned jobs.")
    out.add_argument("--mem", help="Override %%mem, e.g. 64GB. Default copied from source or 32GB.")
    out.add_argument("--nprocshared", type=int, help="Override %%nprocshared. Default copied from source or 8.")
    out.add_argument("--allow-imaginary-source", action="store_true", help="Allow TDDFT input generation even if source frequency output has imaginary frequencies. Default: stop and route to 2-2 fix workflow.")
    out.add_argument("--warn-about-geometry", action="store_true", default=True, help="Warn that optimized/frequency-checked geometry is recommended. Default: on.")
    out.add_argument("--no-geometry-warning", dest="warn_about_geometry", action="store_false", help="Suppress optimized/frequency-check recommendation.")
    out.add_argument("--verbose", action="store_true", help="Print full traceback for debugging if an error occurs.")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    try:
        jobs, source, notes = generate_jobs(args)
        if args.json_output:
            data = {
                "source": {
                    "path": source.path,
                    "source_kind": source.source_kind,
                    "route": source.route,
                    "charge": source.charge,
                    "multiplicity": source.multiplicity,
                    "natoms": len(source.atoms),
                    "normal_termination": source.normal_termination,
                    "optimization_completed": source.optimization_completed,
                    "imaginary_frequencies_cm-1": source.imaginary_frequencies,
                },
                "jobs": [asdict(j) for j in jobs],
                "adiabatic_requested": bool(args.adiabatic or re.search(r"\badiabatic\b", args.request or "", flags=re.IGNORECASE)),
                "adiabatic_energy_formula": "E_ad = E_excited_state_opt - E_ground_state_opt at the same method/basis/solvent/tuned-IOP level",
                "gs_reference_output": args.gs_reference_output,
                "notes": notes,
            }
            Path(args.json_output).write_text(json.dumps(data, indent=2), encoding="utf-8")
            notes = list(notes) + [f"Wrote JSON: {args.json_output}"]
        print_summary(jobs, source, notes)
        return 0
    except SystemExit:
        raise
    except Exception as exc:
        if getattr(args, "verbose", False):
            traceback.print_exc()
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
