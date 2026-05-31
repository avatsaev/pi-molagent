#!/usr/bin/env python3
"""
Step 2-3: tuned-omega workflow controller for Gaussian calculations.

This script does NOT submit Gaussian jobs. It prepares the correct Gaussian input
files around an existing omega-tuning program such as xtune_g16_python3.py.

Main workflow
-------------
Normal/tuned TDDFT workflow:

    normal GS Opt
    -> prepare omega-tuning input (*_wt.com)
    -> run xtune externally
    -> read *-tuned.gjf from xtune
    -> prepare tuned GS Opt input with exact IOP(3/107=...) and IOP(3/108=...)
    -> prepare separate tuned GS Freq input with the same IOPs
    -> if imaginary frequency: make displaced tuned GS Opt input only
       then run tuned GS Freq again
    -> call 2-4_excited_state_calculation_v3.py using the tuned template/output

Important policy
----------------
- This script never invents tuned omega IOP values.
- It only extracts existing IOP(3/107=...) and IOP(3/108=...) from xtune output
  or a tuned template input.
- After tuned GS Opt, frequency is a separate job; this script does not create
  tuned Opt Freq together.
- This script does not force NoSymm for ground-state tuned-omega jobs.
  By default it removes explicit NoSymm/Symmetry keywords for GS tuned inputs,
  so Gaussian can use its default symmetry behavior. Use --symmetry preserve,
  --symmetry nosymm, --symmetry follow/loose, or --symmetry-keyword to override.
- Imaginary-frequency fixing under tuned omega creates a displaced tuned Opt
  input, not Opt Freq.
- If xtune writes Guess=Read but no checkpoint is available, this script removes
  Guess=Read for the tuned GS Opt input.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
import traceback
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple


Z_TO_SYMBOL = {
    1: "H", 2: "He", 3: "Li", 4: "Be", 5: "B", 6: "C", 7: "N", 8: "O", 9: "F", 10: "Ne",
    11: "Na", 12: "Mg", 13: "Al", 14: "Si", 15: "P", 16: "S", 17: "Cl", 18: "Ar",
    19: "K", 20: "Ca", 21: "Sc", 22: "Ti", 23: "V", 24: "Cr", 25: "Mn", 26: "Fe", 27: "Co", 28: "Ni", 29: "Cu", 30: "Zn",
    31: "Ga", 32: "Ge", 33: "As", 34: "Se", 35: "Br", 36: "Kr", 37: "Rb", 38: "Sr", 39: "Y", 40: "Zr", 41: "Nb", 42: "Mo", 43: "Tc", 44: "Ru", 45: "Rh", 46: "Pd", 47: "Ag", 48: "Cd", 49: "In", 50: "Sn", 51: "Sb", 52: "Te", 53: "I", 54: "Xe",
    55: "Cs", 56: "Ba", 57: "La", 58: "Ce", 59: "Pr", 60: "Nd", 61: "Pm", 62: "Sm", 63: "Eu", 64: "Gd", 65: "Tb", 66: "Dy", 67: "Ho", 68: "Er", 69: "Tm", 70: "Yb", 71: "Lu",
    72: "Hf", 73: "Ta", 74: "W", 75: "Re", 76: "Os", 77: "Ir", 78: "Pt", 79: "Au", 80: "Hg", 81: "Tl", 82: "Pb", 83: "Bi", 84: "Po", 85: "At", 86: "Rn",
    87: "Fr", 88: "Ra", 89: "Ac", 90: "Th", 91: "Pa", 92: "U", 93: "Np", 94: "Pu", 95: "Am", 96: "Cm", 97: "Bk", 98: "Cf", 99: "Es", 100: "Fm", 101: "Md", 102: "No", 103: "Lr",
    104: "Rf", 105: "Db", 106: "Sg", 107: "Bh", 108: "Hs", 109: "Mt", 110: "Ds", 111: "Rg", 112: "Cn", 113: "Nh", 114: "Fl", 115: "Mc", 116: "Lv", 117: "Ts", 118: "Og",
}


@dataclass
class Atom:
    symbol: str
    x: float
    y: float
    z: float


@dataclass
class Mode:
    index: int
    frequency: float
    vectors: List[Tuple[float, float, float]]


@dataclass
class GaussianData:
    path: Optional[str] = None
    link0: Dict[str, str] = field(default_factory=dict)
    route: str = ""
    title: str = "Gaussian job"
    charge: Optional[int] = None
    multiplicity: Optional[int] = None
    atoms: List[Atom] = field(default_factory=list)
    post_blocks: List[str] = field(default_factory=list)
    normal_termination: Optional[bool] = None
    frequencies: List[float] = field(default_factory=list)
    imaginary_frequencies: List[float] = field(default_factory=list)


@dataclass
class WorkflowResult:
    stage: str
    written_files: List[str] = field(default_factory=list)
    commands: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    manifest: Dict[str, object] = field(default_factory=dict)


# ----------------------------- small utilities -----------------------------


def symbol_from_z(z: int) -> str:
    return Z_TO_SYMBOL.get(int(z), f"X{z}")


def sanitize_name(text: str) -> str:
    out = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text).strip())
    return out.strip("._") or "job"


def strip_route_prefix(route: str) -> str:
    """Remove only the Gaussian route marker (#, #P, #N, #T, #HP, etc.).

    Do not strip the method name. For example,
    "# B3LYP/6-31G(d,p) Opt" must become
    "B3LYP/6-31G(d,p) Opt", not "/6-31G(d,p) Opt".
    """
    text = route.strip()
    # Gaussian allows print/modifier letters after #, commonly P/N/T/H.
    # The optional word boundary prevents consuming a functional name like B3LYP.
    return re.sub(r"^\s*#\s*[PNTHpnth]*\b\s*", "", text).strip()


def ensure_route_prefix(route_body: str) -> str:
    return "#P " + strip_route_prefix(route_body)


def split_route_tokens(route_body: str) -> List[str]:
    """Split Gaussian route body on whitespace, preserving parentheses groups."""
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
                tokens.append("".join(cur).strip())
                cur = []
        else:
            cur.append(ch)
    if cur:
        tokens.append("".join(cur).strip())
    return [t for t in tokens if t]


def route_has(route_body: str, pattern: str) -> bool:
    return any(re.search(pattern, tok, flags=re.IGNORECASE) for tok in split_route_tokens(route_body))


def append_unique(route_body: str, keyword: str, pattern: str) -> str:
    tokens = split_route_tokens(route_body)
    if not any(re.search(pattern, tok, flags=re.IGNORECASE) for tok in tokens):
        tokens.append(keyword)
    return " ".join(tokens)


def remove_keywords(route_body: str, patterns: Sequence[str]) -> str:
    out: List[str] = []
    for tok in split_route_tokens(route_body):
        if any(re.fullmatch(p, tok, flags=re.IGNORECASE) for p in patterns):
            continue
        out.append(tok)
    return " ".join(out)


SYMMETRY_PATTERNS = [
    r"nosymm",
    r"symmetry(?:\s*=\s*[^\s]+|\s*=\s*\([^)]*\)|\([^)]*\))?",
]


def apply_symmetry_policy(route_body: str, args: argparse.Namespace) -> str:
    """Apply the user-requested GS symmetry policy.

    Default behavior is controlled by --symmetry. In v5 the CLI default is none,
    which removes explicit NoSymm/Symmetry keywords from GS tuned inputs.
    Use --symmetry preserve to keep the original/template choice.
    """
    exact = getattr(args, "symmetry_keyword", None)
    policy = getattr(args, "symmetry", "preserve")

    if exact:
        body = remove_keywords(route_body, SYMMETRY_PATTERNS)
        return append_unique(body, exact.strip(), r"\b(?:nosymm|symmetry)\b")

    if policy == "preserve":
        return route_body

    body = remove_keywords(route_body, SYMMETRY_PATTERNS)
    if policy == "none":
        return body
    if policy == "nosymm":
        return append_unique(body, "NoSymm", r"\bnosymm\b")
    if policy == "follow":
        return append_unique(body, "Symmetry=Follow", r"\bsymmetry\b")
    if policy == "loose":
        return append_unique(body, "Symmetry=Loose", r"\bsymmetry\b")
    raise ValueError(f"Unknown --symmetry value: {policy}")


def remove_guess_read_without_checkpoint(route_body: str, keep_guess: bool) -> Tuple[str, bool]:
    if keep_guess:
        return route_body, False
    removed = False
    out: List[str] = []
    for tok in split_route_tokens(route_body):
        low = tok.lower().replace(" ", "")
        if low == "guess=read" or low == "guess(read)" or low == "guess=(read)":
            removed = True
            continue
        if low.startswith("guess=(") and "read" in low:
            # Do not try to edit mixed Guess=(Read,...) safely; remove it.
            removed = True
            continue
        out.append(tok)
    return " ".join(out), removed


def replace_or_set_link0(link0: Dict[str, str], key: str, value: Optional[str]) -> Dict[str, str]:
    """Return a copy of link0 with one Link0 key updated.

    Kept as a small utility for future stages. Keys are normalized to the
    internal %lowercase form used by parse_link0_lines().
    """
    new = dict(link0)
    k = f"%{key.lower().lstrip('%')}"
    if value is None:
        new.pop(k, None)
    else:
        new[k] = value
    return new


def read_text(path: Path) -> str:
    return path.read_text(errors="replace")


def default_chk_name(path: Path, suffix: str) -> str:
    return f"{sanitize_name(path.stem)}{suffix}.chk"


def matching_chk_for_input(path: Path) -> Optional[Path]:
    """Find a checkpoint matching an input file.

    Check beside the input first, then the current working directory.
    """
    candidates = [path.with_suffix(".chk"), Path.cwd() / f"{path.stem}.chk"]
    seen = set()
    for p in candidates:
        key = str(p.resolve()) if p.exists() else str(p)
        if key in seen:
            continue
        seen.add(key)
        if p.exists():
            return p
    return None


def detect_chk_from_log_or_input(path: Path, link0: Dict[str, str]) -> Optional[Path]:
    for key in ("%chk", "%oldchk"):
        if key in link0:
            chk = Path(link0[key])
            candidates = [chk]
            if not chk.is_absolute():
                candidates.append(path.parent / chk)
            for c in candidates:
                if c.exists():
                    return c
    candidates = [path.with_suffix(".chk"), path.parent / f"{path.stem}.chk"]
    for c in candidates:
        if c.exists():
            return c
    return None


# ----------------------------- Gaussian parsers -----------------------------


def parse_link0_lines(lines: Sequence[str]) -> Dict[str, str]:
    link0: Dict[str, str] = {}
    for line in lines:
        s = line.strip()
        if not s.startswith("%"):
            continue
        m = re.match(r"^(%[A-Za-z][A-Za-z0-9_]*)\s*=\s*(.+)$", s)
        if m:
            link0[m.group(1).lower()] = m.group(2).strip()
    return link0


def parse_gaussian_input(path: Path) -> GaussianData:
    lines = read_text(path).splitlines()
    data = GaussianData(path=str(path), title=path.stem)

    i = 0
    link0_lines: List[str] = []
    while i < len(lines) and lines[i].lstrip().startswith("%"):
        link0_lines.append(lines[i])
        i += 1
    data.link0 = parse_link0_lines(link0_lines)

    route_lines: List[str] = []
    while i < len(lines) and not lines[i].lstrip().startswith("#"):
        i += 1
    if i >= len(lines):
        raise ValueError(f"No Gaussian route section found in {path}")
    while i < len(lines):
        s = lines[i].rstrip()
        if route_lines and s.lstrip().startswith("#"):
            break
        if s.strip() == "" and route_lines:
            i += 1
            break
        if s.strip():
            route_lines.append(s.strip())
        i += 1
    data.route = " ".join(route_lines)

    # Title block until blank.
    title_lines: List[str] = []
    while i < len(lines) and lines[i].strip() == "":
        i += 1
    while i < len(lines) and lines[i].strip() != "":
        title_lines.append(lines[i].rstrip())
        i += 1
    data.title = " ".join(title_lines).strip() or path.stem

    while i < len(lines) and lines[i].strip() == "":
        i += 1
    if i >= len(lines):
        return data
    m = re.match(r"^\s*([+-]?\d+)\s+(\d+)\s*$", lines[i])
    if not m:
        return data
    data.charge = int(m.group(1))
    data.multiplicity = int(m.group(2))
    i += 1

    atoms: List[Atom] = []
    coord_lines: List[str] = []
    while i < len(lines):
        if lines[i].strip() == "":
            i += 1
            break
        coord_lines.append(lines[i])
        i += 1
    for line in coord_lines:
        parts = line.split()
        if len(parts) < 4:
            continue
        try:
            x, y, z = float(parts[-3]), float(parts[-2]), float(parts[-1])
        except ValueError:
            continue
        atoms.append(Atom(parts[0], x, y, z))
    data.atoms = atoms

    post = "\n".join(lines[i:]).strip("\n")
    if post.strip():
        # Keep the post-molecule section opaque. Splitting on blank lines can
        # corrupt Gen/GenECP basis/ECP blocks or SCRF=Read blocks.
        data.post_blocks = [post]
    return data


def parse_route_from_output(text: str) -> str:
    lines = text.splitlines()
    # First try Gaussian's dashed route echo block.
    for i, line in enumerate(lines):
        if not re.match(r"\s*-{5,}\s*$", line):
            continue
        block: List[str] = []
        j = i + 1
        while j < len(lines) and not re.match(r"\s*-{5,}\s*$", lines[j]):
            s = lines[j].strip()
            if s:
                if block and s.startswith("#"):
                    break
                block.append(s)
            j += 1
        if block and block[0].startswith("#") and not re.match(r"^#?\s*\d+/", block[0]):
            return " ".join(block)
    # Fallback direct # route line.
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("#"):
            continue
        if re.match(r"^\s*#?\s*\d+/", line.strip()):
            continue
        block = [line.strip()]
        j = i + 1
        while j < len(lines):
            s = lines[j].strip()
            if not s or re.match(r"-+$", s):
                break
            if s.startswith("#"):
                break
            block.append(s)
            j += 1
        return " ".join(block)
    return ""


def parse_charge_multiplicity_from_output(text: str) -> Tuple[Optional[int], Optional[int]]:
    m = re.search(r"Charge\s*=\s*([+-]?\d+)\s+Multiplicity\s*=\s*(\d+)", text)
    if m:
        return int(m.group(1)), int(m.group(2))
    return None, None


def parse_orientation_blocks(text: str, marker: str) -> List[List[Atom]]:
    lines = text.splitlines()
    blocks: List[List[Atom]] = []
    starts = [i for i, line in enumerate(lines) if marker in line]
    for start in starts:
        dash_count = 0
        data_start = None
        for i in range(start + 1, min(start + 25, len(lines))):
            if re.match(r"\s*-{5,}\s*$", lines[i]):
                dash_count += 1
                if dash_count == 2:
                    data_start = i + 1
                    break
        if data_start is None:
            continue
        atoms: List[Atom] = []
        for line in lines[data_start:]:
            if re.match(r"\s*-{5,}\s*$", line):
                break
            parts = line.split()
            if len(parts) < 6:
                # Do not discard the whole block because of one short line.
                # The dashed terminator above is the reliable end marker.
                continue
            try:
                z = int(parts[1])
                x, y, zz = float(parts[-3]), float(parts[-2]), float(parts[-1])
            except ValueError:
                continue
            atoms.append(Atom(symbol_from_z(z), x, y, zz))
        if atoms:
            blocks.append(atoms)
    return blocks


def parse_frequencies(text: str) -> List[float]:
    freqs: List[float] = []
    for line in text.splitlines():
        m = re.match(r"^\s*Frequencies\s+--\s+(.+)$", line)
        if m:
            for item in m.group(1).split():
                try:
                    freqs.append(float(item.replace("D", "E").replace("d", "e")))
                except ValueError:
                    pass
    return freqs


def parse_gaussian_output(path: Path) -> GaussianData:
    text = read_text(path)
    data = GaussianData(path=str(path), title=path.stem)
    data.normal_termination = "Normal termination" in text
    data.link0 = parse_link0_lines(text.splitlines())
    data.route = parse_route_from_output(text)
    data.charge, data.multiplicity = parse_charge_multiplicity_from_output(text)

    for marker in ("Standard orientation:", "Input orientation:", "Z-Matrix orientation:"):
        blocks = parse_orientation_blocks(text, marker)
        if blocks:
            data.atoms = blocks[-1]
            break
    data.frequencies = parse_frequencies(text)
    data.imaginary_frequencies = [f for f in data.frequencies if f < 0]
    return data


def read_gaussian_file(path: Path) -> GaussianData:
    suffix = path.suffix.lower()
    if suffix in {".com", ".gjf", ".gau", ".inp"}:
        return parse_gaussian_input(path)
    return parse_gaussian_output(path)


# ----------------------------- mode parsing/fix -----------------------------


def parse_frequencies_and_modes(text: str, natoms: int) -> List[Mode]:
    lines = text.splitlines()
    modes: List[Mode] = []
    mode_counter = 0
    i = 0
    while i < len(lines):
        m = re.match(r"^\s*Frequencies\s+--\s+(.+)$", lines[i])
        if not m:
            i += 1
            continue
        try:
            freqs = [float(x.replace("D", "E").replace("d", "e")) for x in m.group(1).split()]
        except ValueError:
            i += 1
            continue
        ncols = len(freqs)
        header = None
        for j in range(i + 1, min(i + 30, len(lines))):
            if re.search(r"\bAtom\b", lines[j]) and re.search(r"\bAN\b", lines[j]):
                header = j
                break
        if header is None:
            i += 1
            continue
        vectors_by_mode: List[List[Tuple[float, float, float]]] = [[] for _ in range(ncols)]
        row = 0
        j = header + 1
        while j < len(lines) and row < natoms:
            parts = lines[j].split()
            if len(parts) < 2 + 3 * ncols:
                break
            try:
                int(parts[0]); int(parts[1])
                vals = [float(x.replace("D", "E").replace("d", "e")) for x in parts[2:2 + 3 * ncols]]
            except ValueError:
                break
            for col in range(ncols):
                vectors_by_mode[col].append((vals[3*col], vals[3*col+1], vals[3*col+2]))
            row += 1
            j += 1
        if row == natoms:
            for col, freq in enumerate(freqs):
                mode_counter += 1
                modes.append(Mode(mode_counter, freq, vectors_by_mode[col]))
            i = j
        else:
            i += 1
    return modes


def choose_imaginary_mode(modes: List[Mode], threshold: float, imag_index: int) -> Optional[Mode]:
    imag = [m for m in modes if m.frequency < threshold]
    imag.sort(key=lambda m: m.frequency)  # most negative first
    if not imag:
        return None
    if imag_index < 1 or imag_index > len(imag):
        raise ValueError(f"Requested imaginary mode index {imag_index}, but only {len(imag)} significant imaginary mode(s) found.")
    return imag[imag_index - 1]


def displace_atoms(atoms: Sequence[Atom], mode: Mode, direction: float, scale: float) -> List[Atom]:
    if len(atoms) != len(mode.vectors):
        raise ValueError("Number of atoms does not match number of normal-mode vectors.")
    displaced: List[Atom] = []
    for atom, vec in zip(atoms, mode.vectors):
        dx, dy, dz = vec
        displaced.append(Atom(atom.symbol, atom.x + direction * scale * dx, atom.y + direction * scale * dy, atom.z + direction * scale * dz))
    return displaced


# ----------------------------- route builders -----------------------------


JOB_PATTERNS = [
    r"sp",
    r"optfreq",
    r"opt(?:\s*=\s*\([^)]*\)|\([^)]*\))?",
    r"freq(?:\s*=\s*\([^)]*\)|\([^)]*\))?",
    r"td(?:\s*=\s*\([^)]*\)|\([^)]*\))?",
    r"tda(?:\s*=\s*\([^)]*\)|\([^)]*\))?",
    r"irc(?:\s*=\s*\([^)]*\)|\([^)]*\))?",
    r"nmr(?:\s*=\s*\([^)]*\)|\([^)]*\))?",
]


def clean_route_for_tuning(route: str) -> str:
    body = strip_route_prefix(route)
    body = remove_keywords(body, JOB_PATTERNS)
    body = append_unique(body, "SP", r"\bsp\b")
    # Do not force NoSymm here. Preserve whatever symmetry choice is in the
    # source/template route unless the user explicitly overrides it.
    return body


def clean_route_for_tuned_opt(route: str, keep_guess: bool) -> Tuple[str, bool]:
    body = strip_route_prefix(route)
    body = remove_keywords(body, JOB_PATTERNS + [r"geom(?:\s*=\s*[^\s]+|\s*=\s*\([^)]*\)|\([^)]*\))?"])
    # Preserve IOPs, SCRF, method/basis, Gen/GenECP, and Guess=Read when a checkpoint is available.
    body = append_unique(body, "Opt", r"\bopt\b")
    # Do not force NoSymm for GS tuned optimization.
    body, removed_guess = remove_guess_read_without_checkpoint(body, keep_guess=keep_guess)
    return body, removed_guess


def clean_route_for_tuned_freq(route: str, checkpoint_mode: bool) -> str:
    body = strip_route_prefix(route)
    body = remove_keywords(body, JOB_PATTERNS + [r"geom(?:\s*=\s*[^\s]+|\s*=\s*\([^)]*\)|\([^)]*\))?", r"guess(?:\s*=\s*[^\s]+|\s*=\s*\([^)]*\)|\([^)]*\))?"])
    body = append_unique(body, "Freq", r"\bfreq\b")
    # Do not force NoSymm for GS tuned frequency.
    if checkpoint_mode:
        body = append_unique(body, "Geom=Check", r"\bgeom\s*(?:=|\()")
        body = append_unique(body, "Guess=Read", r"\bguess\s*(?:=|\()")
    return body


def extract_tuned_iops(route: str) -> List[str]:
    """Extract tuned omega IOP token(s) containing both 3/107 and 3/108.

    Supports both common xtune output:
        IOP(3/107=0100600000) IOP(3/108=0100600000)
    and combined forms such as:
        IOP(3/107=0100600000,3/108=0100600000)
    """
    body = strip_route_prefix(route)
    found_tokens: List[str] = []
    found_vals: Dict[int, str] = {}

    for tok in split_route_tokens(body):
        if not re.fullmatch(r"IOP\(.+\)", tok, flags=re.IGNORECASE):
            continue
        if not re.search(r"3\s*/\s*10[78]", tok, flags=re.IGNORECASE):
            continue

        found_tokens.append(tok)
        m107 = re.search(r"3\s*/\s*107\s*=\s*([^,)]+)", tok, flags=re.IGNORECASE)
        if m107:
            found_vals[107] = m107.group(1).strip()
        m108 = re.search(r"3\s*/\s*108\s*=\s*([^,)]+)", tok, flags=re.IGNORECASE)
        if m108:
            found_vals[108] = m108.group(1).strip()

    if 107 not in found_vals or 108 not in found_vals:
        return []

    unique: List[str] = []
    seen = set()
    for item in found_tokens:
        key = re.sub(r"\s+", "", item.lower())
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique

def ensure_tuned_iops_present(route: str) -> List[str]:
    iops = extract_tuned_iops(route)
    if not iops:
        raise ValueError("No complete tuned-omega IOP pair found. Need both IOP(3/107=...) and IOP(3/108=...).")
    return iops


# ----------------------------- writing -----------------------------


def write_gaussian_input(
    output: Path,
    link0: Dict[str, str],
    route_body: str,
    title: str,
    charge: int,
    multiplicity: int,
    atoms: Sequence[Atom],
    post_blocks: Optional[Sequence[str]] = None,
    checkpoint_mode: bool = False,
) -> None:
    lines: List[str] = []
    order = ["%oldchk", "%chk", "%nprocshared", "%nproc", "%mem"]
    used = set()
    for key in order:
        if key in link0 and link0[key]:
            lines.append(f"{key}={link0[key]}")
            used.add(key)
    for key, value in link0.items():
        if key not in used and value:
            lines.append(f"{key}={value}")
    lines.append(ensure_route_prefix(route_body))
    lines.append("")
    lines.append(title.strip() or output.stem)
    lines.append("")
    lines.append(f"{charge} {multiplicity}")
    if not checkpoint_mode:
        if not atoms:
            raise ValueError("No coordinates available for explicit-coordinate Gaussian input.")
        for atom in atoms:
            lines.append(f"{atom.symbol:<3s} {atom.x:16.8f} {atom.y:16.8f} {atom.z:16.8f}")
    lines.append("")
    for block in post_blocks or []:
        cleaned = block.strip("\n")
        if cleaned.strip():
            lines.extend(cleaned.splitlines())
            lines.append("")
    # Normalize to exactly one final blank line after content.
    while len(lines) >= 2 and lines[-1] == "" and lines[-2] == "":
        lines.pop()
    if not lines or lines[-1] != "":
        lines.append("")
    text = "\n".join(lines) + "\n"
    output.write_text(text)


def write_summary(path: Path, result: WorkflowResult) -> None:
    lines: List[str] = []
    lines.append(f"Stage: {result.stage}")
    lines.append("=" * 72)
    if result.written_files:
        lines.append("Written files")
        lines.append("-" * 72)
        for f in result.written_files:
            lines.append(f"- {f}")
        lines.append("")
    if result.commands:
        lines.append("Commands / next-step commands")
        lines.append("-" * 72)
        for c in result.commands:
            lines.append(c)
        lines.append("")
    if result.warnings:
        lines.append("Warnings")
        lines.append("-" * 72)
        for w in result.warnings:
            lines.append(f"- {w}")
        lines.append("")
    if result.notes:
        lines.append("Notes")
        lines.append("-" * 72)
        for n in result.notes:
            lines.append(f"- {n}")
        lines.append("")
    if result.manifest:
        lines.append("Manifest")
        lines.append("-" * 72)
        lines.append(json.dumps(result.manifest, indent=2))
        lines.append("")
    path.write_text("\n".join(lines).rstrip() + "\n")


# ----------------------------- stage handlers -----------------------------


def get_charge_mult(data: GaussianData, args: argparse.Namespace) -> Tuple[int, int]:
    charge = args.charge if args.charge is not None else data.charge
    mult = args.multiplicity if args.multiplicity is not None else data.multiplicity
    if charge is None or mult is None:
        raise ValueError("Charge/multiplicity could not be read. Provide --charge and --multiplicity.")
    return int(charge), int(mult)


def apply_resource_overrides(link0: Dict[str, str], args: argparse.Namespace, chk_value: Optional[str] = None, oldchk_value: Optional[str] = None) -> Dict[str, str]:
    out = dict(link0)
    if args.mem:
        out["%mem"] = args.mem
    if args.nprocshared:
        out["%nprocshared"] = str(args.nprocshared)
        out.pop("%nproc", None)
    if oldchk_value is not None:
        out["%oldchk"] = oldchk_value
    if chk_value is not None:
        out["%chk"] = chk_value
    return out


def stage_prepare_tuning_input(args: argparse.Namespace) -> WorkflowResult:
    if not args.source:
        raise ValueError("--source is required for stage prepare-tuning-input.")
    source_path = Path(args.source)
    src = read_gaussian_file(source_path)
    charge, mult = get_charge_mult(src, args)
    if not src.atoms:
        raise ValueError("Could not read coordinates from source. Provide an optimized Gaussian output or input with coordinates.")

    if src.route:
        base_route = src.route
    elif args.method and args.basis:
        base_route = f"{args.method}/{args.basis}"
    else:
        raise ValueError("Could not find a route in the source. Provide --method and --basis.")

    route = clean_route_for_tuning(base_route)
    route = apply_symmetry_policy(route, args)
    # If method/basis explicitly provided, place it first but avoid changing solvent/post blocks.
    if args.method and args.basis:
        tokens = split_route_tokens(route)
        replaced = False
        for i, tok in enumerate(tokens):
            if "/" in tok and not tok.lower().startswith("scrf"):
                tokens[i] = f"{args.method}/{args.basis}"
                replaced = True
                break
        if not replaced:
            tokens.insert(0, f"{args.method}/{args.basis}")
        route = " ".join(tokens)
        route = apply_symmetry_policy(route, args)

    prefix = args.output_prefix or f"{sanitize_name(source_path.stem)}_wt"
    out_file = Path(args.output or f"{prefix}.com")
    link0 = apply_resource_overrides(src.link0, args, chk_value=f"{out_file.stem}.chk")
    title = args.title or f"Omega tuning input from {source_path.name}"
    if args.write:
        write_gaussian_input(out_file, link0, route, title, charge, mult, src.atoms, src.post_blocks)
    xtune_cmd = " ".join([
        "python",
        shlex.quote(str(args.xtune_script)),
        "-c", shlex.quote(str(args.criterion)),
        "-b", shlex.quote(str(args.omega_bound)),
        shlex.quote(str(out_file.name)),
    ])
    result = WorkflowResult(stage="prepare-tuning-input")
    if args.write:
        result.written_files.append(str(out_file))
    result.commands.append(xtune_cmd)
    result.notes.append("Run the xtune command externally. Job submission/running is intentionally not handled here.")
    result.manifest = {
        "tuning_input": str(out_file),
        "xtune_command": xtune_cmd,
        "expected_tuned_gjf": f"{out_file.with_suffix('').name}-tuned.gjf",
        "criterion": args.criterion,
        "omega_bound": args.omega_bound,
    }
    return result


def stage_prepare_tuned_opt(args: argparse.Namespace) -> WorkflowResult:
    if not args.tuned_gjf:
        raise ValueError("--tuned-gjf is required for stage prepare-tuned-opt.")
    tuned_path = Path(args.tuned_gjf)
    tuned = parse_gaussian_input(tuned_path)
    charge, mult = get_charge_mult(tuned, args)
    iops = ensure_tuned_iops_present(tuned.route)

    # Prefer coordinates from --source if explicitly supplied; otherwise use tuned gjf coordinates.
    atoms = tuned.atoms
    post_blocks = tuned.post_blocks
    if args.source:
        src = read_gaussian_file(Path(args.source))
        if src.atoms:
            atoms = src.atoms
        if src.post_blocks and not post_blocks:
            post_blocks = src.post_blocks

    if not atoms:
        raise ValueError("No coordinates available for tuned GS Opt input.")

    existing_chk = matching_chk_for_input(tuned_path)
    keep_guess = bool(args.oldchk or existing_chk)
    route, removed_guess = clean_route_for_tuned_opt(tuned.route, keep_guess=keep_guess)
    route = apply_symmetry_policy(route, args)
    if args.oldchk:
        oldchk = args.oldchk
    elif existing_chk:
        oldchk = existing_chk.name
    else:
        oldchk = None

    prefix = args.output_prefix or f"{sanitize_name(tuned_path.stem)}_tuned_opt"
    out_file = Path(args.output or f"{prefix}.com")
    link0 = apply_resource_overrides(tuned.link0, args, chk_value=f"{out_file.stem}.chk", oldchk_value=oldchk)
    if oldchk is None:
        link0.pop("%oldchk", None)
    title = args.title or f"Tuned-omega GS optimization from {tuned_path.name}"
    if args.write:
        write_gaussian_input(out_file, link0, route, title, charge, mult, atoms, post_blocks)

    result = WorkflowResult(stage="prepare-tuned-opt")
    if args.write:
        result.written_files.append(str(out_file))
    result.notes.append("Prepared tuned GS Opt input. After it finishes, prepare a separate tuned GS Freq input; do not use Opt Freq together for this tuned-omega workflow.")
    if removed_guess:
        result.warnings.append("Removed Guess=Read because no matching checkpoint/--oldchk was available.")
    result.manifest = {
        "tuned_gjf": str(tuned_path),
        "tuned_iops": iops,
        "tuned_opt_input": str(out_file),
        "expected_tuned_opt_output": f"{out_file.with_suffix('').name}.log",
        "ready_for_tuned_freq_after_opt_finishes": True,
    }
    return result


def stage_prepare_tuned_freq(args: argparse.Namespace) -> WorkflowResult:
    if not args.tuned_opt_output:
        raise ValueError("--tuned-opt-output is required for stage prepare-tuned-freq.")
    if not args.template_input:
        raise ValueError("--template-input is required so tuned IOPs/solvent/basis are preserved.")
    opt_path = Path(args.tuned_opt_output)
    template_path = Path(args.template_input)
    opt = parse_gaussian_output(opt_path)
    tmpl = parse_gaussian_input(template_path)
    charge = args.charge if args.charge is not None else (opt.charge if opt.charge is not None else tmpl.charge)
    mult = args.multiplicity if args.multiplicity is not None else (opt.multiplicity if opt.multiplicity is not None else tmpl.multiplicity)
    if charge is None or mult is None:
        raise ValueError("Charge/multiplicity could not be read. Provide --charge and --multiplicity.")
    iops = ensure_tuned_iops_present(tmpl.route)

    chk = args.oldchk or None
    if chk is None:
        existing = detect_chk_from_log_or_input(opt_path, opt.link0) or detect_chk_from_log_or_input(template_path, tmpl.link0)
        chk = existing.name if existing else None
    checkpoint_mode = bool(chk)
    atoms = [] if checkpoint_mode else opt.atoms
    if not checkpoint_mode and not atoms:
        raise ValueError("No tuned optimization checkpoint and no final geometry found; cannot prepare tuned freq input.")

    route = clean_route_for_tuned_freq(tmpl.route, checkpoint_mode=checkpoint_mode)
    route = apply_symmetry_policy(route, args)
    prefix = args.output_prefix or f"{sanitize_name(opt_path.stem)}_tuned_freq"
    out_file = Path(args.output or f"{prefix}.com")
    link0 = apply_resource_overrides(tmpl.link0, args, chk_value=f"{out_file.stem}.chk", oldchk_value=chk if checkpoint_mode else None)
    if not checkpoint_mode:
        link0.pop("%oldchk", None)
    title = args.title or f"Tuned-omega GS frequency from {opt_path.name}"
    if args.write:
        write_gaussian_input(out_file, link0, route, title, int(charge), int(mult), atoms, tmpl.post_blocks, checkpoint_mode=checkpoint_mode)

    result = WorkflowResult(stage="prepare-tuned-freq")
    if args.write:
        result.written_files.append(str(out_file))
    if checkpoint_mode:
        result.notes.append("Prepared checkpoint-based tuned GS Freq input with Geom=Check and Guess=Read.")
    else:
        result.notes.append("Prepared explicit-coordinate tuned GS Freq input because no checkpoint was found.")
    result.manifest = {
        "tuned_template_input": str(template_path),
        "tuned_opt_output": str(opt_path),
        "tuned_iops": iops,
        "tuned_freq_input": str(out_file),
        "expected_tuned_freq_output": f"{out_file.with_suffix('').name}.log",
        "checkpoint_mode": checkpoint_mode,
    }
    return result


def stage_fix_imag(args: argparse.Namespace) -> WorkflowResult:
    if not args.tuned_freq_output:
        raise ValueError("--tuned-freq-output is required for stage fix-imag.")
    if not args.template_input:
        raise ValueError("--template-input is required so tuned IOPs/solvent/basis are preserved.")
    freq_path = Path(args.tuned_freq_output)
    template_path = Path(args.template_input)
    text = read_text(freq_path)
    freq = parse_gaussian_output(freq_path)
    tmpl = parse_gaussian_input(template_path)
    charge = args.charge if args.charge is not None else (freq.charge if freq.charge is not None else tmpl.charge)
    mult = args.multiplicity if args.multiplicity is not None else (freq.multiplicity if freq.multiplicity is not None else tmpl.multiplicity)
    if charge is None or mult is None:
        raise ValueError("Charge/multiplicity could not be read. Provide --charge and --multiplicity.")
    if not freq.atoms:
        raise ValueError("Could not read final geometry from tuned frequency output.")
    iops = ensure_tuned_iops_present(tmpl.route)
    modes = parse_frequencies_and_modes(text, len(freq.atoms))
    selected = choose_imaginary_mode(modes, threshold=args.imag_threshold, imag_index=args.imag_index)
    result = WorkflowResult(stage="fix-imag")
    result.manifest = {
        "tuned_freq_output": str(freq_path),
        "tuned_template_input": str(template_path),
        "tuned_iops": iops,
        "imaginary_frequencies": [m.frequency for m in modes if m.frequency < 0],
        "significant_imaginary_threshold": args.imag_threshold,
    }
    if selected is None:
        result.notes.append("No significant imaginary frequency found; no displaced tuned Opt input was generated.")
        return result

    route, _ = clean_route_for_tuned_opt(tmpl.route, keep_guess=False)
    route = apply_symmetry_policy(route, args)
    # The displaced geometry is explicit, so do not use OldChk/Guess/Geom.
    route = remove_keywords(route, [r"geom(?:\s*=\s*[^\s]+|\s*=\s*\([^)]*\)|\([^)]*\))?", r"guess(?:\s*=\s*[^\s]+|\s*=\s*\([^)]*\)|\([^)]*\))?"])
    directions = [1.0, -1.0] if args.direction == "both" else ([1.0] if args.direction == "+1" else [-1.0])
    prefix = args.output_prefix or sanitize_name(freq_path.stem)
    for direction in directions:
        label = "plus" if direction > 0 else "minus"
        out_file = Path(f"{prefix}_imag{abs(selected.frequency):.1f}_{label}_tuned_opt.com")
        atoms = displace_atoms(freq.atoms, selected, direction=direction, scale=args.scale)
        link0 = apply_resource_overrides(tmpl.link0, args, chk_value=f"{out_file.stem}.chk", oldchk_value=None)
        link0.pop("%oldchk", None)
        title = args.title or f"Tuned omega imag-mode fix from {freq_path.name}; mode {selected.index}, {selected.frequency:.4f} cm-1, direction {label}"
        if args.write:
            write_gaussian_input(out_file, link0, route, title, int(charge), int(mult), atoms, tmpl.post_blocks)
            result.written_files.append(str(out_file))
    result.warnings.append("For tuned omega, the imaginary-frequency fix generated tuned Opt input only. After running it, prepare a separate tuned Freq input again.")
    result.manifest["selected_mode_index"] = selected.index
    result.manifest["selected_frequency_cm-1"] = selected.frequency
    result.manifest["generated_tuned_opt_inputs"] = result.written_files
    return result


def stage_tddft_command(args: argparse.Namespace) -> WorkflowResult:
    if not args.template_input:
        raise ValueError("--template-input is required so 2-4 can preserve tuned IOPs.")
    source_output = args.tuned_freq_output or args.tuned_opt_output or args.source
    if not source_output:
        raise ValueError("Provide --tuned-freq-output, --tuned-opt-output, or --source for the optimized/frequency-checked tuned geometry.")
    tmpl = parse_gaussian_input(Path(args.template_input))
    iops = ensure_tuned_iops_present(tmpl.route)
    request = args.tddft_request or "UV spectrum"
    cmd_parts = [
        "python",
        str(args.excited_script),
        "--optimized-output", str(Path(source_output).name),
        "--template-input", str(Path(args.template_input).name),
        "--request", request,
        "--tuned-omega",
        "--write",
    ]
    if args.output_prefix:
        cmd_parts.extend(["--output-prefix", str(args.output_prefix)])
    cmd = " ".join(shlex.quote(part) for part in cmd_parts)
    result = WorkflowResult(stage="tddft-command")
    result.commands.append(cmd)
    result.notes.append("2-4 does not tune omega; it preserves the tuned IOPs from --template-input.")
    result.manifest = {
        "tuned_template_input": args.template_input,
        "tuned_geometry_source": source_output,
        "tuned_iops": iops,
        "tddft_request": request,
        "command": cmd,
    }
    return result


def stage_auto(args: argparse.Namespace) -> WorkflowResult:
    if args.tuned_freq_output and args.fix_imag:
        return stage_fix_imag(args)
    if args.tuned_freq_output or (args.template_input and (args.tuned_opt_output or args.source) and args.tddft_request):
        return stage_tddft_command(args)
    if args.tuned_opt_output:
        return stage_prepare_tuned_freq(args)
    if args.tuned_gjf:
        return stage_prepare_tuned_opt(args)
    return stage_prepare_tuning_input(args)


# ----------------------------- CLI -----------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        formatter_class=argparse.RawTextHelpFormatter,
        description="Prepare tuned-omega Gaussian workflow inputs without submitting jobs.",
    )
    p.add_argument("--stage", choices=["auto", "prepare-tuning-input", "prepare-tuned-opt", "prepare-tuned-freq", "fix-imag", "tddft-command"], default="auto")
    p.add_argument("--source", help="Normal optimized Gaussian output/input used to prepare omega-tuning input, or tuned geometry source for tddft-command.")
    p.add_argument("--tuned-gjf", help="*-tuned.gjf generated by xtune; must contain IOP(3/107) and IOP(3/108).")
    p.add_argument("--tuned-opt-output", help="Tuned GS Opt Gaussian output/log used to prepare separate tuned GS Freq input.")
    p.add_argument("--tuned-freq-output", help="Tuned GS Freq Gaussian output/log used for imag check/fix or TDDFT command.")
    p.add_argument("--template-input", help="Tuned template input preserving method/basis/solvent/IOPs, usually tuned GS Opt .com.")

    p.add_argument("--method", help="Optional method override for tuning input, e.g. wB97XD.")
    p.add_argument("--basis", help="Optional basis override for tuning input, e.g. 6-31G(d,p).")
    p.add_argument(
        "--symmetry",
        choices=["preserve", "nosymm", "follow", "loose", "none"],
        default="none",
        help=(
            "Ground-state symmetry policy for tuned-omega inputs. "
            "Default none = remove explicit NoSymm/Symmetry keywords so Gaussian can use default symmetry behavior. "
            "Use preserve to keep the template/source choice, follow/loose to request Gaussian symmetry handling, "
            "or nosymm to force NoSymm."
        ),
    )
    p.add_argument(
        "--symmetry-keyword",
        help="Exact Gaussian symmetry keyword for GS tuned inputs, e.g. 'Symmetry=(PG=D6h,Follow)'. Overrides --symmetry.",
    )
    p.add_argument("--charge", type=int, help="Override charge.")
    p.add_argument("--multiplicity", type=int, help="Override multiplicity.")
    p.add_argument("--title", help="Override Gaussian title.")
    p.add_argument("--oldchk", help="Explicit old checkpoint to use when preparing checkpoint-based inputs.")
    p.add_argument("--mem", help="Override %%mem, e.g. 64GB.")
    p.add_argument("--nprocshared", type=int, help="Override %%nprocshared.")

    p.add_argument("--xtune-script", default="xtune_g16_python3.py", help="Path/name of xtune script used in printed command.")
    p.add_argument("--criterion", default="Jn2", help="xtune criterion, default Jn2.")
    p.add_argument("--omega-bound", default="0.0,0.3", help="xtune omega bound, default 0.0,0.3.")

    p.add_argument("--imag-threshold", type=float, default=-20.0, help="Significant imaginary-frequency threshold in cm^-1, default -20.")
    p.add_argument("--imag-index", type=int, default=1, help="Which significant imaginary mode to fix, ordered most negative first.")
    p.add_argument("--direction", choices=["+1", "-1", "both"], default="+1")
    p.add_argument("--scale", type=float, default=1.0, help="Scale factor for Gaussian normal-mode vector displacement; default 1.0.")
    p.add_argument("--fix-imag", action="store_true", help="In --stage auto with --tuned-freq-output, generate displaced tuned Opt input if needed.")

    p.add_argument("--excited-script", default="2-4_excited_state_calculation_v3.py", help="Path/name of Step 2-4 script used in printed TDDFT command.")
    p.add_argument("--tddft-request", help="Request string for 2-4, e.g. 'UV spectrum' or 'optimize S1'.")

    p.add_argument("--output", help="Output .com for single-output stages.")
    p.add_argument("--output-prefix", help="Prefix for generated files.")
    p.add_argument("--summary", help="Summary file name. Default: <stage>_tuned_omega_summary.txt")
    p.add_argument("--manifest-json", help="Optional JSON manifest path.")
    p.add_argument("--write", action="store_true", help="Actually write generated files. Without this, only prints what would be done.")
    p.add_argument("--verbose", action="store_true", help="Print traceback on errors.")
    return p


def print_result(result: WorkflowResult, args: argparse.Namespace) -> None:
    print(f"Stage: {result.stage}")
    if result.written_files:
        print("Written files:")
        for f in result.written_files:
            print(f"  - {f}")
    elif args.write:
        print("No files were written for this stage.")
    else:
        print("Dry run only. Add --write to write files.")
    if result.commands:
        print("Commands / next-step commands:")
        for c in result.commands:
            print(f"  {c}")
    if result.warnings:
        print("Warnings:")
        for w in result.warnings:
            print(f"  - {w}")
    if result.notes:
        print("Notes:")
        for n in result.notes:
            print(f"  - {n}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        stage = args.stage
        if stage == "auto":
            result = stage_auto(args)
        elif stage == "prepare-tuning-input":
            result = stage_prepare_tuning_input(args)
        elif stage == "prepare-tuned-opt":
            result = stage_prepare_tuned_opt(args)
        elif stage == "prepare-tuned-freq":
            result = stage_prepare_tuned_freq(args)
        elif stage == "fix-imag":
            result = stage_fix_imag(args)
        elif stage == "tddft-command":
            result = stage_tddft_command(args)
        else:
            raise ValueError(f"Unknown stage: {stage}")

        if args.write:
            summary_path = Path(args.summary or f"{sanitize_name(result.stage)}_tuned_omega_summary.txt")
            write_summary(summary_path, result)
            result.written_files.append(str(summary_path))
            if args.manifest_json:
                Path(args.manifest_json).write_text(json.dumps(result.manifest, indent=2) + "\n")
                result.written_files.append(args.manifest_json)
        elif args.manifest_json:
            result.warnings.append("--manifest-json was not written because this is a dry run. Add --write to write files.")
        print_result(result, args)
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        if args.verbose:
            traceback.print_exc()
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
