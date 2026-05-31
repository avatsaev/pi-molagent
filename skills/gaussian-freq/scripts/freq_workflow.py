#!/usr/bin/env python3
"""
Step 2-1 for the Gaussian-agent project:
frequency-workflow verifier and frequency-input helper.

Purpose
-------
This script does NOT replace 2_prepare_gaussian_input_v10.py.  It sits after
that general Gaussian input builder and performs a second check for frequency
jobs.  It can also create a frequency-only input from an already optimized
Gaussian input or from an old checkpoint file.

Supported workflows
-------------------
1. Validate an existing Gaussian input prepared by 2_prepare_gaussian_input_v10.py.
   It checks whether the route section really contains the expected frequency
   calculation keywords and whether coordinate/checkpoint sections are consistent.

2. Validate or request common frequency/spectroscopy variants:
   Raman, NoRaman, VCD, ROA, Anharmonic, Hindered rotor corrections,
   Projected frequencies, ReadFC, ReadIsotopes, and HPModes.

3. Build a frequency input from an already optimized Gaussian input file.
   The route is copied from the optimized input, job keywords are replaced by
   Freq or Freq=(...), and the coordinates in that input are reused.

4. Build a frequency input from a completed Gaussian optimization output/log file.
   By default, the script first tries to infer the old checkpoint from %Chk
   in the log/template and uses %OldChk if the checkpoint file is available.
   If no usable checkpoint is available, the final geometry is read from the
   last Standard orientation block, falling back to the last Input orientation
   block when needed. A template input can be used to copy method/basis/SCRF/Gen blocks.

5. Build a frequency input from an old checkpoint file.
   The default checkpoint mode uses %OldChk=<old.chk>, %Chk=<new_freq.chk>,
   Freq or Freq=(...) Geom=Check Guess=Read, and writes title plus
   charge/multiplicity, but no coordinates. Geometry is read from the checkpoint.
   The optional --geom-mode allcheck uses Geom=AllCheck and omits title and
   charge/multiplicity because Gaussian reads those from the checkpoint too.

Examples
--------
Validate an opt+freq input:
    python 2-1_freq_workflow_v7.py --input-com test3_opt.com

Validate against a natural-language request:
    python 2-1_freq_workflow_v7.py --input-com test3_opt.com --request "opt + freq"

Create a frequency-only job from optimized coordinates in a Gaussian input:
    python 2-1_freq_workflow_v7.py --optimized-input test3_opt_done.com --write

Create a frequency-only job from the final geometry in a Gaussian optimization log/output:
    python 2-1_freq_workflow_v7.py --optimized-output test3_opt.log --template-input test3_opt.com --write

Create a frequency-only job from an old checkpoint, using a template input for
method/basis/solvent/settings:
    python 2-1_freq_workflow_v7.py --oldchk test3_opt.chk --template-input test3_opt.com --write

Create a checkpoint-based frequency job without a template:
    python 2-1_freq_workflow_v7.py --oldchk test3_opt.chk --method M062X --basis "6-31G(d,p)" --write

Notes
-----
- For checkpoint frequency jobs, the default is Geom=Check: geometry is read
  from the checkpoint, while title and charge/multiplicity are written explicitly.
  Guess=Read reads the wavefunction.
- With --geom-mode allcheck, Geom=AllCheck reads geometry, title, charge, and
  multiplicity from the checkpoint; therefore no molecule specification is written.
- If the template uses Gen/GenECP, checkpoint mode switches to ChkBasis so the
  basis is read from the checkpoint instead of repeating long basis blocks.
- If the template contains SCRF=(...,Read) and an Eps=... block, the SCRF Read
  block is copied to the frequency input.
- Frequencies are meaningful only at a stationary point for the same method and
  basis used for the frequency calculation.  This script warns about frequency-
  only jobs because it cannot prove from an input file alone that the geometry
  was already optimized at the same level.
- Raman/VCD/ROA/Anharmonic options can be requested, but the user must still
  judge whether the selected method supports the requested property and whether
  the computational cost is acceptable.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple


JOB_KEYWORD_PATTERNS = [
    r"^sp$",
    r"^freq(?:=.*)?$",
    r"^opt(?:=.*|\(.*\))?$",
    r"^td(?:=.*|\(.*\))?$",
    r"^nmr(?:=.*|\(.*\))?$",
    r"^irc(?:=.*|\(.*\))?$",
]

SCRF_READ_RE = re.compile(r"scrf\s*=\s*\(([^)]*\bread\b[^)]*)\)", re.IGNORECASE)

# Atomic-number to element-symbol map used when reading Gaussian orientation
# tables from .log/.out files.  Includes all currently named elements.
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

# Frequency options handled here are route-keyword options to Freq, e.g.
# Freq=Raman or Freq=(Raman,VCD).  The list is intentionally not exhaustive;
# --freq-option allows expert users to pass additional Gaussian options.
FREQ_OPTION_ALIASES: Dict[str, str] = {
    "raman": "Raman",
    "noraman": "NoRaman",
    "no-raman": "NoRaman",
    "no_raman": "NoRaman",
    "vcd": "VCD",
    "roa": "ROA",
    "anharmonic": "Anharmonic",
    "anharm": "Anharmonic",
    "hindered": "Hindered",
    "hinderedrotor": "Hindered",
    "hindered-rotor": "Hindered",
    "projected": "Projected",
    "readfc": "ReadFC",
    "read-fc": "ReadFC",
    "readisotopes": "ReadIsotopes",
    "readiso": "ReadIsotopes",
    "read-isotopes": "ReadIsotopes",
    "hpmodes": "HPModes",
    "hp-modes": "HPModes",
    "numer": "Numer",
    "numerical": "Numer",
    "analytic": "Analytic",
}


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
class FrequencyCheckResult:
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


def split_route_tokens(route: str) -> List[str]:
    """Split a Gaussian route line while preserving parenthesized groups."""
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



def normalize_freq_option(text: str) -> str:
    key = re.sub(r"[\s_]+", "-", str(text).strip().lower())
    key = key.replace("=", "")
    key = key.strip("- ,")
    compact = key.replace("-", "")
    if key in FREQ_OPTION_ALIASES:
        return FREQ_OPTION_ALIASES[key]
    if compact in FREQ_OPTION_ALIASES:
        return FREQ_OPTION_ALIASES[compact]
    # Expert path: preserve a reasonable Gaussian-looking option.
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9]*(?:\([^)]+\))?", str(text).strip()):
        raw = str(text).strip()
        return raw[0].upper() + raw[1:]
    raise ValueError(f"Invalid frequency option '{text}'")


def unique_preserve_order(items: Iterable[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for item in items:
        key = item.lower()
        if key not in seen:
            out.append(item)
            seen.add(key)
    return out


def extract_freq_options(route: str) -> List[str]:
    """Return Freq options found in route, e.g. Raman from Freq=Raman."""
    options: List[str] = []
    for tok in split_route_tokens(route):
        low = tok.lower()
        if not low.startswith("freq"):
            continue
        if low == "freq":
            continue
        rhs = ""
        if "=" in tok:
            rhs = tok.split("=", 1)[1].strip()
        elif tok.lower().startswith("freq("):
            rhs = tok[4:].strip()
        rhs = rhs.strip()
        if rhs.startswith("(") and rhs.endswith(")"):
            rhs = rhs[1:-1]
        for part in re.split(r"[,\s]+", rhs):
            part = part.strip()
            if part:
                try:
                    options.append(normalize_freq_option(part))
                except ValueError:
                    options.append(part)
    return unique_preserve_order(options)


def freq_keyword_from_options(options: Sequence[str]) -> str:
    opts = unique_preserve_order([normalize_freq_option(o) for o in options if str(o).strip()])
    if not opts:
        return "Freq"
    if len(opts) == 1:
        return f"Freq={opts[0]}"
    return "Freq=(" + ",".join(opts) + ")"


def request_freq_options(text: Optional[str]) -> List[str]:
    if not text:
        return []
    key = text.lower().replace("_", " ").replace("-", " ")
    opts: List[str] = []
    phrases = [
        ("no raman", "NoRaman"),
        ("raman", "Raman"),
        ("vcd", "VCD"),
        ("roa", "ROA"),
        ("anharmonic", "Anharmonic"),
        ("hindered", "Hindered"),
        ("projected", "Projected"),
        ("readfc", "ReadFC"),
        ("read fc", "ReadFC"),
        ("isotope", "ReadIsotopes"),
        ("hpmodes", "HPModes"),
        ("high precision", "HPModes"),
        ("numerical", "Numer"),
    ]
    for phrase, opt in phrases:
        if phrase in key:
            opts.append(opt)
    if "no raman" in key and "Raman" in opts:
        opts = [o for o in opts if o != "Raman"]
    return unique_preserve_order(opts)


def collect_freq_options_from_args(args) -> List[str]:
    opts: List[str] = []
    if getattr(args, "raman", False):
        opts.append("Raman")
    if getattr(args, "no_raman", False):
        opts.append("NoRaman")
    if getattr(args, "vcd", False):
        opts.append("VCD")
    if getattr(args, "roa", False):
        opts.append("ROA")
    if getattr(args, "anharmonic", False):
        opts.append("Anharmonic")
    if getattr(args, "hindered", False):
        opts.append("Hindered")
    if getattr(args, "projected", False):
        opts.append("Projected")
    if getattr(args, "readfc", False):
        opts.append("ReadFC")
    if getattr(args, "read_isotopes", False):
        opts.append("ReadIsotopes")
    if getattr(args, "hpmodes", False):
        opts.append("HPModes")
    for opt in getattr(args, "freq_option", None) or []:
        opts.append(normalize_freq_option(opt))
    opts.extend(request_freq_options(getattr(args, "request", None)))
    if "Raman" in opts and "NoRaman" in opts:
        raise ValueError("Do not request both --raman and --no-raman.")
    return unique_preserve_order(opts)


def build_isotope_read_block(args) -> Optional[str]:
    if not getattr(args, "read_isotopes", False):
        return None
    temperature = getattr(args, "temperature", None)
    pressure = getattr(args, "pressure", None)
    scale = getattr(args, "scale", None)
    first = f"{temperature if temperature is not None else 298.15} {pressure if pressure is not None else 1.0}"
    if scale is not None:
        first += f" {scale}"
    lines = [first]
    for line in getattr(args, "isotope_line", None) or []:
        if str(line).strip():
            lines.append(str(line).strip())
    return "\n".join(lines)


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

    # Skip blank lines before route.
    while i < len(lines) and not lines[i].strip():
        i += 1

    if i >= len(lines) or not lines[i].lstrip().startswith("#"):
        raise ValueError(f"Could not find Gaussian route section in {path}")

    route_lines: List[str] = []
    while i < len(lines) and lines[i].strip():
        route_lines.append(lines[i].strip())
        i += 1
    route = " ".join(route_lines)

    # After route blank line. Geom=AllCheck inputs may end here or have read blocks.
    while i < len(lines) and not lines[i].strip():
        i += 1

    title_lines: List[str] = []
    charge_mult: Optional[Tuple[int, int]] = None
    coords: List[str] = []
    post_blocks: List[str] = []

    # If Geom=AllCheck is present, there is usually no title/molecule spec.
    # Treat all remaining nonblank material as post-route read blocks.
    if has_geom_allcheck(route):
        remaining = "\n".join(lines[i:]).strip()
        post_blocks = split_post_blocks(remaining) if remaining else []
        return GaussianInput(path, link0, route, title_lines, charge_mult, coords, post_blocks, lines)

    # Title section.
    while i < len(lines) and lines[i].strip():
        title_lines.append(lines[i].rstrip())
        i += 1
    while i < len(lines) and not lines[i].strip():
        i += 1

    # Charge/multiplicity.
    if i < len(lines):
        m = re.fullmatch(r"\s*([+-]?\d+)\s+([1-9]\d*)\s*", lines[i])
        if m:
            charge_mult = (int(m.group(1)), int(m.group(2)))
            i += 1

    # Coordinates until blank line.
    while i < len(lines) and lines[i].strip():
        coords.append(lines[i].rstrip())
        i += 1

    remaining = "\n".join(lines[i:]).strip()
    post_blocks = split_post_blocks(remaining) if remaining else []
    return GaussianInput(path, link0, route, title_lines, charge_mult, coords, post_blocks, lines)


def split_post_blocks(text: str) -> List[str]:
    if not text.strip():
        return []
    blocks = re.split(r"\n\s*\n", text.strip())
    return [b.strip() for b in blocks if b.strip()]


# --------------------------- Gaussian output parsing ------------------------

def atomic_symbol_from_number(atomic_number: int) -> str:
    if 0 < atomic_number < len(PERIODIC_TABLE):
        return PERIODIC_TABLE[atomic_number]
    raise ValueError(f"Atomic number {atomic_number} from Gaussian output is not recognized.")


def parse_charge_multiplicity_from_output(lines: Sequence[str]) -> Optional[Tuple[int, int]]:
    # Common Gaussian line: Charge =  0 Multiplicity = 1
    for line in lines:
        m = re.search(r"Charge\s*=\s*([+-]?\d+)\s+Multiplicity\s*=\s*(\d+)", line, re.IGNORECASE)
        if m:
            return (int(m.group(1)), int(m.group(2)))
    return None


def parse_link0_from_output(lines: Sequence[str]) -> Dict[str, str]:
    """Parse printed Link0 lines such as %chk=, %mem=, %nprocshared= from a Gaussian output."""
    link0: Dict[str, str] = {}
    # Link0 lines are normally near the top, but scanning the whole file is cheap
    # and safer for concatenated/archived outputs.
    for line in lines:
        m = re.match(r"\s*%\s*([A-Za-z][A-Za-z0-9_]*)\s*=\s*(\S+)\s*$", line)
        if m:
            link0[m.group(1).strip().lower()] = m.group(2).strip()
    return link0


def parse_route_from_output(lines: Sequence[str]) -> Optional[str]:
    """Read the printed Gaussian route from a .log/.out file when available."""
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("#"):
            continue
        route_lines = [line.strip()]
        j = i + 1
        while j < len(lines):
            stripped = lines[j].strip()
            if not stripped or re.fullmatch(r"-+", stripped):
                break
            # Stop before internal route/link lines such as 1/18=... if present.
            if re.match(r"\d+/", stripped):
                break
            route_lines.append(stripped)
            j += 1
        return normalize_route_prefix(" ".join(route_lines))
    return None


def normalize_route_prefix(route: str, prefix: str = "#P") -> str:
    """Return a Gaussian route using the requested print level prefix (#P by default)."""
    body = strip_route_hash(route)
    return f"{prefix} {body}".strip()


def output_template_from_log(gout: GaussianOutputGeometry) -> Optional[GaussianInput]:
    """Create a lightweight template from the route/link0 printed in Gaussian output."""
    if not gout.route:
        return None
    title = gout.path.stem
    return GaussianInput(
        path=gout.path,
        link0=dict(gout.link0),
        route=gout.route,
        title_lines=[title],
        charge_mult=gout.charge_mult,
        coordinates=[],
        post_blocks=[],
        raw_lines=[],
    )


def checkpoint_reference_status(chk_text: Optional[str], base_dir: Path) -> Tuple[Optional[str], Optional[Path], bool]:
    """Return (Gaussian reference string, resolved existing path, exists).

    For a relative checkpoint printed in the log, the generated .com is normally
    written next to the log, so keeping the relative name in %OldChk is the most
    portable choice for running in that same directory.
    """
    if not chk_text:
        return None, None, False
    raw = str(chk_text).strip().strip('"\'')
    if not raw:
        return None, None, False
    pth = Path(raw)
    if pth.is_absolute():
        return raw, pth if pth.exists() else pth, pth.exists()
    candidates = [base_dir / pth, Path.cwd() / pth]
    for cand in candidates:
        if cand.exists():
            return raw, cand, True
    return raw, base_dir / pth, False


def parse_orientation_blocks(lines: Sequence[str], label: str) -> List[List[str]]:
    """Return all coordinate blocks for a Gaussian orientation table.

    Rows have the form:
      Center  Atomic  Atomic  X  Y  Z
      Number  Number  Type
    The output coordinates are Angstrom.
    """
    blocks: List[List[str]] = []
    target = label.lower()
    i = 0
    while i < len(lines):
        if target in lines[i].lower():
            # Gaussian orientation table has two dashed lines before the
            # coordinate data. The data start after the second dashed line
            # following the orientation label.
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


# ----------------------------- route checks -------------------------------

def route_lower(route: str) -> str:
    return strip_route_hash(route).lower()


def has_freq(route: str) -> bool:
    return any(re.fullmatch(r"freq(?:=.*|\(.*\))?", t.lower()) for t in split_route_tokens(route))


def has_opt(route: str) -> bool:
    return any(re.fullmatch(r"opt(?:=.*|\(.*\))?", t.lower()) for t in split_route_tokens(route))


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


def detect_job(route: str) -> str:
    opt = has_opt(route)
    freq = has_freq(route)
    checkpoint_geom = has_geom_allcheck(route) or has_geom_check(route)
    if opt and freq:
        return "optfreq"
    if freq and checkpoint_geom:
        return "freq_from_checkpoint"
    if freq:
        return "freq"
    if opt:
        return "opt"
    return "other"


def interpret_frequency_request(text: Optional[str]) -> str:
    """Interpret user language such as freq, opt freq, opt+freq, etc."""
    if not text or not text.strip():
        return "freq_required"
    key = text.strip().lower()
    key = key.replace("+", " ").replace("/", " ").replace("_", " ")
    key = re.sub(r"\s+", " ", key)

    wants_freq = any(w in key for w in ["freq", "frequency", "frequencies", "vibration", "thermo"])
    wants_opt = any(w in key for w in ["opt", "optimization", "optimisation", "optimize", "optimise"])
    then_word = " then " in f" {key} " or "after" in key or "follow" in key

    if wants_opt and wants_freq and then_word:
        return "opt_then_freq"
    if wants_opt and wants_freq:
        return "optfreq"
    if wants_freq:
        return "freq"
    if wants_opt:
        return "opt_only"
    return "freq_required"


def check_frequency_input(ginp: GaussianInput, request: Optional[str] = None) -> FrequencyCheckResult:
    messages: List[str] = []
    warnings: List[str] = []
    suggestions: List[str] = []
    detected = detect_job(ginp.route)
    expected = interpret_frequency_request(request)
    requested_options = request_freq_options(request)
    actual_options = extract_freq_options(ginp.route)

    if not has_freq(ginp.route):
        messages.append("Route section does not contain Freq.")
        suggestions.append("Use --job freq or --job optfreq in 2_prepare_gaussian_input_v10.py, or use this workflow to build a frequency input from an optimized geometry/checkpoint.")
        return FrequencyCheckResult("REVIEW_REQUIRED", detected, messages, warnings, suggestions)

    if expected in {"optfreq", "opt_then_freq"} and detected == "freq":
        warnings.append("User request mentions optimization and frequency, but this input is frequency-only. This is okay only if the geometry is already optimized.")
    if expected == "freq" and detected == "optfreq":
        warnings.append("User request appears to be frequency-only, but this input will run optimization plus frequency in one job.")

    for opt in requested_options:
        if opt.lower() not in {o.lower() for o in actual_options}:
            warnings.append(f"User request mentions Freq={opt}, but the route does not contain that frequency option.")

    if actual_options:
        messages.append("Frequency options detected: " + ", ".join(actual_options) + ".")
    if any(o.lower() == "raman" for o in actual_options):
        messages.append("Raman intensities are requested. This can increase cost relative to a plain harmonic frequency job.")
    if any(o.lower() in {"vcd", "roa"} for o in actual_options):
        messages.append("VCD/ROA vibrational optical activity was requested; verify that the chosen method supports it for this system.")
    if any(o.lower() == "anharmonic" for o in actual_options):
        warnings.append("Anharmonic frequency calculations are substantially more expensive than harmonic frequencies.")
    if any(o.lower() == "readfc" for o in actual_options) and any(o.lower() == "raman" for o in actual_options):
        warnings.append("For Freq=ReadFC, do not repeat Raman unless the force constants/intensity data in the checkpoint require it.")

    if detected == "optfreq":
        messages.append("Input contains both Opt and Freq; this is a combined optimization + frequency job.")
        if not ginp.coordinates:
            warnings.append("Opt+Freq input has no coordinate block. Check whether Geom=AllCheck was intended.")

    elif detected == "freq_from_checkpoint":
        if has_geom_allcheck(ginp.route):
            messages.append("Input is a checkpoint-based frequency job using Geom=AllCheck; title, charge, multiplicity, and geometry are read from checkpoint.")
        elif has_geom_check(ginp.route):
            messages.append("Input is a checkpoint-based frequency job using Geom=Check; geometry is read from checkpoint and charge/multiplicity are written in the input.")
            if ginp.charge_mult is None:
                warnings.append("Geom=Check is present, but charge/multiplicity were not found after the title section.")
        if "oldchk" not in ginp.link0 and "chk" not in ginp.link0:
            warnings.append("Checkpoint geometry is requested, but neither %OldChk nor %Chk was found.")
        if "oldchk" in ginp.link0 and "chk" not in ginp.link0:
            warnings.append("%OldChk is present but %Chk is missing. Add a new %Chk for the frequency job.")
        if not has_guess_read(ginp.route):
            warnings.append("Checkpoint-based frequency job usually should include Guess=Read.")
        if has_gen_basis(ginp.route) and not has_chkbasis(ginp.route):
            warnings.append("Checkpoint frequency job uses Gen/GenECP in the route. Prefer ChkBasis if the basis is already stored in the checkpoint.")

    elif detected == "freq":
        messages.append("Input is a frequency-only job with explicit coordinates.")
        if not ginp.coordinates:
            warnings.append("Freq input has no coordinate block and no Geom=AllCheck.")
        else:
            warnings.append("Frequency-only job assumes the provided coordinates are already optimized at the same method/basis level. This script cannot prove that from the input file alone.")

    if has_scrf_read(ginp.route):
        if not contains_scrf_read_data(ginp.post_blocks):
            warnings.append("Route has SCRF=(...,Read), but no SCRF Read data such as Eps=... was found after the molecule/basis sections.")
        else:
            messages.append("SCRF Read data was found after the molecule/basis sections.")

    if has_gen_basis(ginp.route) and not has_geom_allcheck(ginp.route):
        if not contains_basis_block(ginp.post_blocks):
            warnings.append("Route uses Gen/GenECP, but no obvious basis block was found after coordinates.")

    status = "PASS" if not warnings else "WARNING"
    return FrequencyCheckResult(status, detected, messages, warnings, suggestions)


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


def extract_scrf_read_blocks(blocks: Sequence[str]) -> List[str]:
    return [b for b in blocks if contains_scrf_read_data([b])]


# --------------------------- route construction ---------------------------

def remove_job_tokens(tokens: Sequence[str]) -> List[str]:
    out: List[str] = []
    for tok in tokens:
        low = tok.lower()
        is_job = False
        for pat in JOB_KEYWORD_PATTERNS:
            if re.fullmatch(pat, low):
                is_job = True
                break
        if not is_job:
            out.append(tok)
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


def build_freq_route_from_template(route: str, checkpoint_mode: bool = False, freq_options: Optional[Sequence[str]] = None, stable_check: bool = False, geom_mode: str = "check") -> str:
    tokens = split_route_tokens(route)
    tokens = remove_job_tokens(tokens)

    if checkpoint_mode:
        # For Gen/GenECP templates, read basis from checkpoint instead of repeating
        # long basis/ECP blocks.
        if any("/gen" in t.lower() or "/genecp" in t.lower() for t in tokens):
            tokens = replace_basis_with_chkbasis(tokens)
        geom_kw = "Geom=AllCheck" if str(geom_mode).lower() == "allcheck" else "Geom=Check"
        tokens.extend([freq_keyword_from_options(freq_options or []), geom_kw, "Guess=Read"])
    else:
        tokens.append(freq_keyword_from_options(freq_options or []))

    if stable_check and not any(t.lower().startswith("stable") for t in tokens):
        tokens.append("Stable=Opt")

    # Remove accidental duplicates while preserving order for common keywords.
    cleaned: List[str] = []
    seen_lower: set[str] = set()
    for tok in tokens:
        key = tok.lower()
        if key in seen_lower and key in {"freq", "geom=allcheck", "guess=read"}:
            continue
        cleaned.append(tok)
        seen_lower.add(key)
    return normalize_route_prefix("# " + " ".join(cleaned))


def build_freq_route_from_args(args) -> str:
    if not args.method:
        raise ValueError("--method is required when building from --oldchk without --template-input")
    basis = args.basis or "ChkBasis"
    geom_kw = "Geom=AllCheck" if str(getattr(args, "geom_mode", "check")).lower() == "allcheck" else "Geom=Check"
    tokens = [f"{args.method}/{basis}", freq_keyword_from_options(collect_freq_options_from_args(args)), geom_kw, "Guess=Read"]
    if getattr(args, "stable_check", False):
        tokens.append("Stable=Opt")
    if args.scrf_model:
        model = args.scrf_model.strip()
        if args.eps is not None:
            tokens.append(f"SCRF=({model},Read)")
        elif args.solvent:
            tokens.append(f"SCRF=({model},Solvent={args.solvent})")
    for kw in args.extra_keyword or []:
        if kw.strip():
            tokens.append(kw.strip())
    return normalize_route_prefix("# " + " ".join(tokens))


# ---------------------------- output builders -----------------------------

def link0_value(ginp: Optional[GaussianInput], key: str, default: Optional[str] = None) -> Optional[str]:
    if ginp and key.lower() in ginp.link0:
        return ginp.link0[key.lower()]
    return default


def default_freq_chk(old_or_input: Path) -> str:
    stem = old_or_input.stem
    stem = re.sub(r"_(opt|sp|freq|optfreq)$", "", stem, flags=re.IGNORECASE)
    return f"{stem}_freq.chk"


def output_path_from_source(src: Path, suffix: str = "_freq.com") -> Path:
    stem = re.sub(r"_(opt|sp|freq|optfreq)$", "", src.stem, flags=re.IGNORECASE)
    return src.with_name(f"{stem}{suffix}")


def build_from_optimized_input(ginp: GaussianInput, args) -> str:
    if not ginp.coordinates:
        raise ValueError("Optimized input has no coordinates. Use --oldchk mode instead.")

    route = build_freq_route_from_template(
        ginp.route,
        checkpoint_mode=False,
        freq_options=collect_freq_options_from_args(args),
        stable_check=getattr(args, "stable_check", False),
    )
    chk = args.chk or default_freq_chk(ginp.path)
    mem = args.mem or link0_value(ginp, "mem", "24GB")
    nproc = args.nprocshared or link0_value(ginp, "nprocshared", str(suggest_nproc()))
    title = args.title or ((ginp.title_lines[0] + " frequency") if ginp.title_lines else f"{ginp.path.stem}_freq")
    charge_mult = args.charge_mult or ginp.charge_mult
    if charge_mult is None:
        raise ValueError("Could not determine charge/multiplicity from optimized input. Provide --charge and --multiplicity.")

    # Keep post-molecule blocks because Gen/GenECP basis blocks and SCRF Read
    # data may be required when coordinates are explicitly present.
    post_blocks = list(ginp.post_blocks)
    isotope_block = build_isotope_read_block(args)
    if isotope_block:
        post_blocks.append(isotope_block)
    return assemble_coordinate_input(
        chk=chk,
        mem=mem,
        nproc=str(nproc),
        route=route,
        title=title,
        charge_mult=charge_mult,
        coordinates=ginp.coordinates,
        post_blocks=post_blocks,
    )


def build_from_optimized_output_auto(gout: GaussianOutputGeometry, template: Optional[GaussianInput], args) -> str:
    """Build from optimized output, automatically preferring %OldChk when usable.

    Priority:
      1. If --oldchk is supplied, use it.
      2. Otherwise, unless --no-auto-oldchk is set, infer old checkpoint from
         template %Chk first, then Gaussian output %Chk. Use checkpoint mode only
         if the file exists, unless --force-oldchk-from-output is supplied.
      3. If no usable checkpoint is available, write explicit final coordinates
         from the last Standard/Input orientation block.
    """
    notes: List[str] = []
    effective_template = template or output_template_from_log(gout)

    oldchk_text: Optional[str] = None
    if getattr(args, "oldchk", None):
        oldchk_text = str(args.oldchk)
    elif not getattr(args, "no_auto_oldchk", False):
        # The completed output is the best source for the checkpoint that
        # actually belongs to the optimized/frequency job.  Use template %Chk
        # only if the output did not print one.
        oldchk_text = gout.link0.get("chk")
        if not oldchk_text:
            oldchk_text = link0_value(template, "chk") if template else None

    if oldchk_text:
        chk_ref, chk_path, exists = checkpoint_reference_status(oldchk_text, gout.path.parent)
        if exists or getattr(args, "force_oldchk_from_output", False) or getattr(args, "oldchk", None):
            if not exists:
                notes.append(f"WARNING: using %OldChk={chk_ref}, but the checkpoint file was not found at {chk_path}. Gaussian will fail unless it exists where the job runs.")
            else:
                notes.append(f"Using checkpoint mode with %OldChk={chk_ref}.")
            text = build_from_oldchk(Path(chk_ref), effective_template, args)
            args._optimized_output_notes = notes
            return text
        notes.append(f"Checkpoint name was found ({chk_ref}), but the file was not found next to the log/current directory. Falling back to final coordinates from the log.")

    text = build_from_optimized_output(gout, effective_template, args)
    notes.extend(getattr(args, "_optimized_output_notes", []))
    args._optimized_output_notes = notes
    return text


def build_from_optimized_output(gout: GaussianOutputGeometry, template: Optional[GaussianInput], args) -> str:
    """Build a frequency input using the final geometry parsed from a .log/.out file."""
    effective_template = template or output_template_from_log(gout)
    if effective_template:
        route = build_freq_route_from_template(
            effective_template.route,
            checkpoint_mode=False,
            freq_options=collect_freq_options_from_args(args),
            stable_check=getattr(args, "stable_check", False),
        )
        post_blocks = list(effective_template.post_blocks)
        mem = args.mem or link0_value(effective_template, "mem", "24GB")
        nproc = args.nprocshared or link0_value(effective_template, "nprocshared", str(suggest_nproc()))
        charge_mult = args.charge_mult or gout.charge_mult or effective_template.charge_mult
    else:
        route = build_freq_route_from_args_for_coordinates(args)
        post_blocks = []
        mem = args.mem or "24GB"
        nproc = args.nprocshared or str(suggest_nproc())
        charge_mult = args.charge_mult or gout.charge_mult

    if charge_mult is None:
        raise ValueError(
            "Could not determine charge/multiplicity from optimized output. "
            "Provide --charge and --multiplicity, or provide --template-input containing charge/multiplicity."
        )

    isotope_block = build_isotope_read_block(args)
    if isotope_block:
        post_blocks.append(isotope_block)

    chk = args.chk or default_freq_chk(gout.path)
    title = args.title or f"{gout.path.stem} frequency from final optimized geometry"
    text = assemble_coordinate_input(
        chk=chk,
        mem=mem,
        nproc=str(nproc),
        route=route,
        title=title,
        charge_mult=charge_mult,
        coordinates=gout.coordinates,
        post_blocks=post_blocks,
    )

    notes: List[str] = []
    if not gout.optimization_completed:
        notes.append("WARNING: 'Optimization completed' was not found in the output. Make sure this is really an optimized geometry.")
    if not gout.normal_termination:
        notes.append("WARNING: 'Normal termination of Gaussian' was not found in the output.")
    notes.append(f"Final geometry source: last {gout.orientation_label} block in {gout.path}")
    args._optimized_output_notes = notes
    return text


def build_freq_route_from_args_for_coordinates(args) -> str:
    """Build coordinate-based frequency route when no template input is provided."""
    if not args.method or not args.basis:
        raise ValueError("--method and --basis are required with --optimized-output when --template-input is not provided.")
    tokens = [f"{args.method}/{args.basis}", freq_keyword_from_options(collect_freq_options_from_args(args))]
    if getattr(args, "stable_check", False):
        tokens.append("Stable=Opt")
    if args.scrf_model:
        model = args.scrf_model.strip()
        if args.eps is not None:
            tokens.append(f"SCRF=({model},Read)")
        elif args.solvent:
            tokens.append(f"SCRF=({model},Solvent={args.solvent})")
    for kw in args.extra_keyword or []:
        if kw.strip():
            tokens.append(kw.strip())
    return normalize_route_prefix("# " + " ".join(tokens))


def build_from_oldchk(oldchk: Path, template: Optional[GaussianInput], args) -> str:
    route = (
        build_freq_route_from_template(
            template.route,
            checkpoint_mode=True,
            freq_options=collect_freq_options_from_args(args),
            stable_check=getattr(args, "stable_check", False),
            geom_mode=getattr(args, "geom_mode", "check"),
        )
        if template
        else build_freq_route_from_args(args)
    )
    chk = args.chk or default_freq_chk(oldchk)
    mem = args.mem or link0_value(template, "mem", "24GB")
    nproc = args.nprocshared or link0_value(template, "nprocshared", str(suggest_nproc()))

    blocks: List[str] = []
    if template and has_scrf_read(template.route):
        blocks.extend(extract_scrf_read_blocks(template.post_blocks))
    if args.eps is not None and not contains_scrf_read_data(blocks):
        blocks.append(f"Eps={format_eps(args.eps)}")
    for line in args.scrf_read_line or []:
        line = line.strip()
        if line:
            if blocks:
                blocks[-1] = blocks[-1].rstrip() + "\n" + line
            else:
                blocks.append(line)

    isotope_block = build_isotope_read_block(args)
    if isotope_block:
        blocks.append(isotope_block)

    geom_mode = str(getattr(args, "geom_mode", "check")).lower()
    title = args.title or ((template.title_lines[0] + " frequency") if template and template.title_lines else oldchk.stem + " frequency")
    charge_mult = args.charge_mult or (template.charge_mult if template else None)
    if geom_mode != "allcheck" and charge_mult is None:
        raise ValueError(
            "Checkpoint mode with Geom=Check needs charge/multiplicity. "
            "Provide --charge and --multiplicity, provide --template-input containing charge/multiplicity, "
            "or use --geom-mode allcheck to read them from the checkpoint."
        )

    return assemble_checkpoint_input(
        oldchk=str(oldchk),
        chk=chk,
        mem=mem,
        nproc=str(nproc),
        route=route,
        title=title,
        charge_mult=charge_mult,
        geom_mode=geom_mode,
        post_blocks=blocks,
    )


def ensure_gaussian_final_blank(text: str) -> str:
    """Return Gaussian input text ending with a real empty final line.

    Gaussian needs a blank line after the final coordinate/read-block section.
    In a text file this means two trailing newline characters, not just one.
    """
    return text.rstrip("\n") + "\n\n"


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
    lines: List[str] = [
        f"%chk={chk}",
        f"%mem={mem}",
        f"%nprocshared={nproc}",
        route,
        "",
        title,
        "",
        f"{charge_mult[0]} {charge_mult[1]}",
    ]
    lines.extend(coordinates)
    lines.append("")
    for block in post_blocks:
        clean = block.strip()
        if clean:
            lines.extend(clean.splitlines())
            lines.append("")
    normalize_trailing_blanks(lines)
    return ensure_gaussian_final_blank("\n".join(lines))


def assemble_checkpoint_input(
    oldchk: str,
    chk: str,
    mem: str,
    nproc: str,
    route: str,
    title: Optional[str],
    charge_mult: Optional[Tuple[int, int]],
    geom_mode: str,
    post_blocks: Sequence[str],
) -> str:
    lines: List[str] = [
        f"%OldChk={oldchk}",
        f"%chk={chk}",
        f"%mem={mem}",
        f"%nprocshared={nproc}",
        route,
        "",
    ]

    if str(geom_mode).lower() == "allcheck":
        # Geom=AllCheck reads title, charge/multiplicity, and geometry from the checkpoint.
        pass
    else:
        # Geom=Check reads geometry from the checkpoint, but title and
        # charge/multiplicity are supplied explicitly.  No coordinate lines are written.
        if charge_mult is None:
            raise ValueError("charge_mult is required for Geom=Check checkpoint input")
        lines.extend([
            title or "frequency from checkpoint",
            "",
            f"{charge_mult[0]} {charge_mult[1]}",
            "",
        ])

    for block in post_blocks:
        clean = block.strip()
        if clean:
            lines.extend(clean.splitlines())
            lines.append("")
    normalize_trailing_blanks(lines)
    return ensure_gaussian_final_blank("\n".join(lines))


def normalize_trailing_blanks(lines: List[str]) -> None:
    while len(lines) >= 2 and lines[-1] == "" and lines[-2] == "":
        lines.pop()
    if not lines or lines[-1] != "":
        lines.append("")


def format_eps(value: float) -> str:
    text = f"{float(value):.8g}"
    return text


def suggest_nproc() -> int:
    for key in ("SLURM_CPUS_PER_TASK", "SLURM_CPUS_ON_NODE", "NSLOTS"):
        val = os.environ.get(key)
        if val and val.isdigit() and int(val) > 0:
            cores = int(val)
            return max(1, min(cores, int(0.75 * cores) or 1))
    cores = os.cpu_count() or 1
    return max(1, min(cores, int(0.75 * cores) or 1))




# ------------------------ prepared-input auto workflow ------------------------

def is_gaussian_input_path(path: Path) -> bool:
    return path.suffix.lower() in {".com", ".gjf", ".gau", ".inp"}


def is_gaussian_output_path(path: Path) -> bool:
    return path.suffix.lower() in {".log", ".out"}


def related_output_candidates(input_path: Path) -> List[Path]:
    """Return likely Gaussian output files related to a prepared .com/.gjf file."""
    stems: List[str] = []
    stem = input_path.stem
    stems.append(stem)
    # If the prepared input is already a frequency input, the completed opt log
    # may have the same name without _freq.
    stripped = re.sub(r"_(freq|optfreq|sp)$", "", stem, flags=re.IGNORECASE)
    stems.append(stripped)
    # If 2-1 generated something like molecule_from_final_geom_freq.com,
    # also check molecule_from_final_geom.log and molecule.log.
    stripped2 = re.sub(r"_from_final_geom(?:_freq)?$", "", stripped, flags=re.IGNORECASE)
    stems.append(stripped2)

    unique_stems: List[str] = []
    seen: set[str] = set()
    for s in stems:
        if s and s not in seen:
            unique_stems.append(s)
            seen.add(s)

    candidates: List[Path] = []
    for s in unique_stems:
        for ext in (".log", ".out"):
            candidates.append(input_path.with_name(s + ext))
    return candidates


def find_related_output(input_path: Path) -> Optional[Path]:
    for cand in related_output_candidates(input_path):
        if cand.exists() and cand.is_file():
            return cand
    return None


def checkpoint_from_prepared_input(ginp: GaussianInput) -> Tuple[Optional[str], Optional[Path], bool]:
    chk_text = link0_value(ginp, "chk")
    return checkpoint_reference_status(chk_text, ginp.path.parent)


def requested_builds_frequency(request: Optional[str]) -> bool:
    expected = interpret_frequency_request(request)
    return expected in {"freq_required", "freq", "optfreq", "opt_then_freq"}


def build_auto_from_prepared_input(ginp: GaussianInput, args) -> Tuple[Optional[str], List[str]]:
    """Build a frequency input using the best information related to a prepared input.

    This is the main agent-facing path.  The user/agent can give only the .com
    generated by 2_prepare_gaussian_input_v10.py.  This function then:
      1. Checks for a related .log/.out and uses its final geometry, preferring
         %OldChk automatically if the checkpoint exists.
      2. If no output exists, checks whether the input's %Chk exists and can be
         reused as %OldChk.
      3. If neither exists, only validates the prepared input and refuses to
         pretend that starting coordinates are final optimized coordinates.
    """
    notes: List[str] = []
    detected = detect_job(ginp.route)
    expected = interpret_frequency_request(getattr(args, "request", None))

    related_output: Optional[Path] = None
    if not getattr(args, "no_related_output", False):
        related_output = find_related_output(ginp.path)

    if related_output is not None:
        notes.append(f"Related Gaussian output found: {related_output}")
        gout = read_final_geometry_from_gaussian_output(related_output)
        text = build_from_optimized_output_auto(gout, ginp, args)
        notes.extend(getattr(args, "_optimized_output_notes", []))
        return text, notes

    chk_ref, chk_path, chk_exists = checkpoint_from_prepared_input(ginp)
    if chk_ref and (chk_exists or getattr(args, "force_oldchk_from_input", False)):
        if chk_exists:
            notes.append(f"Checkpoint from prepared input found: {chk_ref}; using it as %OldChk.")
        else:
            notes.append(f"WARNING: using %OldChk={chk_ref}, but checkpoint file was not found at {chk_path}. Gaussian will fail unless it exists where the job runs.")
        text = build_from_oldchk(Path(chk_ref), ginp, args)
        return text, notes

    if detected in {"freq", "optfreq", "freq_from_checkpoint"}:
        notes.append("No related completed output/checkpoint was found. The prepared input itself already contains a frequency workflow; only validation was performed.")
        return None, notes

    if detected == "opt" and expected in {"freq", "opt_then_freq"}:
        notes.append("Prepared input is Opt-only and no related completed .log/.out or checkpoint was found. Run the optimization first; then this script can build the frequency input from the final geometry or checkpoint.")
        return None, notes

    if ginp.coordinates and getattr(args, "allow_initial_coordinates", False):
        notes.append("WARNING: using coordinates from the prepared input because --allow-initial-coordinates was given. These may be starting coordinates, not optimized coordinates.")
        text = build_from_optimized_input(ginp, args)
        return text, notes

    notes.append("No safe source of final optimized geometry was available. Provide a completed .log/.out, an existing checkpoint, or use --allow-initial-coordinates only for deliberate testing.")
    return None, notes


# ------------------------------ reporting --------------------------------

def print_check_report(path: Path, result: FrequencyCheckResult, ginp: GaussianInput) -> None:
    print("=" * 72)
    print("STEP 2-1 FREQUENCY WORKFLOW CHECK")
    print("=" * 72)
    print(f"Input file       : {path}")
    print(f"Detected job     : {result.detected_job}")
    print(f"Status           : {result.status}")
    print(f"Route            : {ginp.route}")
    print(f"%Chk             : {ginp.link0.get('chk')}")
    print(f"%OldChk          : {ginp.link0.get('oldchk')}")
    print(f"Coordinates      : {len(ginp.coordinates)} line(s)")
    print(f"Post blocks      : {len(ginp.post_blocks)}")
    print("")
    if result.messages:
        print("Messages")
        print("-" * 72)
        for msg in result.messages:
            print(f"- {msg}")
        print("")
    if result.warnings:
        print("Warnings")
        print("-" * 72)
        for msg in result.warnings:
            print(f"- {msg}")
        print("")
    if result.suggestions:
        print("Suggestions")
        print("-" * 72)
        for msg in result.suggestions:
            print(f"- {msg}")
        print("")


def write_output(text: str, out_path: Path, write: bool) -> None:
    text = ensure_gaussian_final_blank(text)
    if write:
        out_path.write_text(text, encoding="utf-8")
        print(f"Wrote frequency input: {out_path}")
    else:
        print("=" * 72)
        print("FREQUENCY INPUT PREVIEW (--write not used)")
        print("=" * 72)
        print(text)


# -------------------------------- main ------------------------------------

def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Step 2-1: double-check prepared Gaussian frequency inputs and build follow-up frequency inputs when a related optimized output/checkpoint exists."
    )
    p.add_argument("--input-com", "--prepared-input", help="Existing Gaussian input to validate for frequency workflow.")
    p.add_argument("--no-related-output", action="store_true", help="With --input-com, do not auto-search for a related .log/.out file.")
    p.add_argument("--force-oldchk-from-input", action="store_true", help="With --input-com, use the input %Chk as %OldChk even if the checkpoint file is not found locally. Use only if it will exist where Gaussian runs.")
    p.add_argument("--allow-initial-coordinates", action="store_true", help="With --input-com and no related output/checkpoint, allow building from the input coordinates. This is usually only for testing because they may not be optimized.")
    p.add_argument("--request", help="User request text, e.g. 'freq', 'opt freq', 'opt+freq', 'optimization then frequency'.")

    p.add_argument("--optimized-input", help="Gaussian input containing an already optimized geometry. Build a frequency-only input from its coordinates.")
    p.add_argument("--optimized-output", "--optimized-log", help="Gaussian .log/.out from a completed optimization. Read the final geometry and build a frequency-only input from it.")
    p.add_argument("--oldchk", help="Old checkpoint from a completed optimization. Build frequency input using checkpoint geometry. Also accepted with --optimized-output to override automatic checkpoint detection.")
    p.add_argument("--no-auto-oldchk", action="store_true", help="With --optimized-output, do not infer %OldChk from the log/template; always use final coordinates from the .log/.out file.")
    p.add_argument("--force-oldchk-from-output", action="store_true", help="With --optimized-output, use the inferred %OldChk even if the checkpoint file is not found locally. Use only if the checkpoint will exist where Gaussian runs.")
    p.add_argument("--geom-mode", choices=["check", "allcheck"], default="check", help="For checkpoint mode: 'check' writes title and charge/multiplicity and reads only geometry from checkpoint; 'allcheck' reads title, charge/multiplicity, and geometry from checkpoint. Default: check.")
    p.add_argument("--template-input", help="Gaussian input template used to copy method/basis/SCRF/settings for --oldchk mode.")

    p.add_argument("--method", help="Method/functional for --oldchk mode when no template is provided.")
    p.add_argument("--basis", help="Basis for --oldchk mode when no template is provided. Use ChkBasis when appropriate.")
    p.add_argument("--scrf-model", help="SCRF model for --oldchk mode without template, e.g. IEFPCM, PCM, SMD.")
    p.add_argument("--solvent", help="Solvent name for --oldchk mode without template.")
    p.add_argument("--eps", type=float, help="Add Eps=<value> read line, usually with SCRF=(PCM/IEFPCM,Read).")
    p.add_argument("--scrf-read-line", action="append", help="Extra SCRF Read line to append, e.g. EpsInf=2.0. Can be used multiple times.")
    p.add_argument("--extra-keyword", action="append", help="Extra route keyword for --oldchk mode without template. Can be used multiple times.")

    # Frequency/spectroscopy variants.
    p.add_argument("--raman", action="store_true", help="Request Raman intensities: Freq=Raman or Freq=(...,Raman).")
    p.add_argument("--no-raman", dest="no_raman", action="store_true", help="Request NoRaman to skip Raman-related work when applicable.")
    p.add_argument("--vcd", action="store_true", help="Request vibrational circular dichroism: Freq=VCD.")
    p.add_argument("--roa", action="store_true", help="Request Raman optical activity: Freq=ROA.")
    p.add_argument("--anharmonic", action="store_true", help="Request anharmonic frequencies: Freq=Anharmonic.")
    p.add_argument("--hindered", action="store_true", help="Request hindered rotor treatment: Freq=Hindered.")
    p.add_argument("--projected", action="store_true", help="Request projected frequencies, mainly for points on reaction paths.")
    p.add_argument("--readfc", action="store_true", help="Request Freq=ReadFC to reuse force constants from checkpoint.")
    p.add_argument("--read-isotopes", action="store_true", help="Request Freq=ReadIsotopes and append temperature/pressure/isotope data.")
    p.add_argument("--hpmodes", action="store_true", help="Request high-precision normal-mode output: Freq=HPModes.")
    p.add_argument("--freq-option", action="append", help="Additional raw Freq option, e.g. Numer. Can be used multiple times.")
    p.add_argument("--stable-check", action="store_true", help="Add Stable=Opt to test HF/DFT wavefunction stability with the frequency job.")
    p.add_argument("--temperature", type=float, help="Temperature for ReadIsotopes thermochemistry block. Default 298.15 K.")
    p.add_argument("--pressure", type=float, help="Pressure for ReadIsotopes thermochemistry block. Default 1 atm.")
    p.add_argument("--scale", type=float, help="Optional frequency scale factor for ReadIsotopes thermochemistry block.")
    p.add_argument("--isotope-line", action="append", help="Isotope/mass line for ReadIsotopes block. Can be used multiple times.")

    p.add_argument("--chk", help="New checkpoint file for frequency job. Default: <old/input>_freq.chk")
    p.add_argument("--mem", help="Memory for frequency job, e.g. 32GB. Default copied from template/input or 24GB.")
    p.add_argument("--nprocshared", help="Number of shared processors. Default copied from template/input or auto-detected.")
    p.add_argument("--title", help="Title for coordinate-based frequency input.")
    p.add_argument("--charge", type=int, help="Charge if building from optimized input and charge/multiplicity cannot be parsed.")
    p.add_argument("--multiplicity", type=int, help="Multiplicity if building from optimized input and charge/multiplicity cannot be parsed.")
    p.add_argument("--output", "-o", help="Output Gaussian input path.")
    p.add_argument("--write", action="store_true", help="Actually write output. Without this, print preview.")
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

        # Validate frequency options early.
        collect_freq_options_from_args(args)

        # Be forgiving: if a .com/.gjf was accidentally supplied to --optimized-output,
        # treat it as the prepared-input double-check path.
        if args.optimized_output and is_gaussian_input_path(Path(args.optimized_output)):
            if args.input_com:
                raise ValueError("Do not provide both --input-com and a Gaussian input file to --optimized-output.")
            print("NOTE: --optimized-output expects a .log/.out file. The supplied file looks like a Gaussian input, so it is being treated as --input-com.")
            args.input_com = args.optimized_output
            args.optimized_output = None

        if args.input_com:
            path = Path(args.input_com)
            ginp = read_gaussian_input(path)
            result = check_frequency_input(ginp, args.request)
            print_check_report(path, result, ginp)

            # Default behavior: double-check only.  If --write is supplied, build
            # the best follow-up frequency input automatically from a related
            # completed output or checkpoint, not from unoptimized starting
            # coordinates unless explicitly allowed.
            if args.write:
                text, notes = build_auto_from_prepared_input(ginp, args)
                for note in notes:
                    print(note)
                if text is not None:
                    out = Path(args.output) if args.output else output_path_from_source(path)
                    write_output(text, out, True)
            return 0 if result.status in {"PASS", "WARNING"} else 2

        if args.optimized_input:
            path = Path(args.optimized_input)
            ginp = read_gaussian_input(path)
            text = build_from_optimized_input(ginp, args)
            out = Path(args.output) if args.output else output_path_from_source(path)
            write_output(text, out, args.write)
            # Also run self-check on generated text via temporary parse.
            return 0

        if args.optimized_output:
            path = Path(args.optimized_output)
            template = read_gaussian_input(Path(args.template_input)) if args.template_input else None
            gout = read_final_geometry_from_gaussian_output(path)
            text = build_from_optimized_output_auto(gout, template, args)
            out = Path(args.output) if args.output else output_path_from_source(path.with_suffix(".com"))
            write_output(text, out, args.write)
            for note in getattr(args, "_optimized_output_notes", []):
                print(note)
            return 0

        if args.oldchk:
            oldchk = Path(args.oldchk)
            template = read_gaussian_input(Path(args.template_input)) if args.template_input else None
            text = build_from_oldchk(oldchk, template, args)
            out = Path(args.output) if args.output else output_path_from_source(oldchk.with_suffix(".com"))
            write_output(text, out, args.write)
            return 0

        raise ValueError("Use one of --input-com, --optimized-input, --optimized-output, or --oldchk.")

    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
