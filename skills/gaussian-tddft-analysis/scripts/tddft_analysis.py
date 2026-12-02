#!/usr/bin/env python3
"""tddft_analysis.py -- reads finished Gaussian TDDFT/TDA logs and writes their excited-state tables, UV/Vis spectra
and plots (single mode), tables and overlays of several logs (--compare LABEL=log), and the energies of optimized
excited states with adiabatic excitation energies against a ground-state reference (--excited-opt LABEL=log,
--gs-reference log).

The job type, TD/TDA keyword and manifold come from the last TD/TDA route of the log; the states, their orbital
transitions and the transition-property tables from its last TD step ('Excitation energies and oscillator
strengths:'); an excited-state total energy from 'Total Energy, E(TD-HF/TD-DFT)' or 'E(CIS/TDA)'. Orbital
percentages are coeff^2 * factor * 100 (factor 2: paired alpha and beta excitations of a closed shell). UV/Vis
spectra are broadened from the singlet states only. The SCF energies and the optimization status are read by
gaussian-parse-output. It never runs Gaussian."""

from __future__ import annotations

import argparse
import itertools
import json
import math
import re
import sys
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

_SKILLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_SKILLS / "structure-convert" / "scripts"))
sys.path.insert(0, str(_SKILLS / "gaussian-input-builder" / "scripts"))
sys.path.insert(0, str(_SKILLS / "gaussian-parse-output" / "scripts"))
import parse_output  # noqa: E402  (gaussian-parse-output: SCF energies, optimization status, reading a log)

EV_NM = 1239.8419843320026  # eV*nm
HARTREE_TO_EV = parse_output.HARTREE_TO_EV
HARTREE_TO_KCALMOL = 627.5094740631
FLOAT_RE = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[DEde][-+]?\d+)?"
TD_STEP = "Excitation energies and oscillator strengths:"
OPT_NOT_DONE = ("The optimization did not complete (no 'Optimization completed' line): the states are those of its "
                "last step, not of an optimized geometry.")
GS_OPT_NOT_DONE = ("The ground-state optimization did not complete (no 'Optimization completed' line): its last SCF "
                   "energy is not that of an optimized geometry.")
ALLOW_OVERWRITE = False


def same_path(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except Exception:
        return str(a) == str(b)


def ensure_can_write(path: Path) -> None:
    if path.exists() and not ALLOW_OVERWRITE:
        raise FileExistsError(f"Refusing to overwrite existing file {path}. Use --force to overwrite.")


def write_text_file(path: Path, text: str) -> None:
    ensure_can_write(path)
    path.write_text(text, encoding="utf-8")


@dataclass
class TransitionContribution:
    occ: int
    virt: int
    coeff: float
    percent: float
    occ_label: str
    virt_label: str
    arrow: str = "->"


@dataclass
class ExcitedState:
    gaussian_state: int
    family: str  # Singlet, Triplet, Unknown
    family_index: int
    label: str  # S1, T1, U1
    symmetry: str
    energy_eV: float
    wavelength_nm: float
    oscillator_strength: float
    s2: Optional[float] = None
    total_td_energy_hartree: Optional[float] = None
    transitions: List[TransitionContribution] = field(default_factory=list)


@dataclass
class TDDFTAnalysis:
    file: str
    route: Optional[str]
    job_type: str
    td_keyword: Optional[str]
    route_manifold: str
    alpha_electrons: Optional[int]
    beta_electrons: Optional[int]
    homo_index: Optional[int]
    lumo_index: Optional[int]
    states: List[ExcitedState]
    transition_electric: Dict[int, Dict[str, float]] = field(default_factory=dict)
    transition_magnetic: Dict[int, Dict[str, float]] = field(default_factory=dict)
    rotatory_velocity: Dict[int, Dict[str, float]] = field(default_factory=dict)
    rotatory_length: Dict[int, Dict[str, float]] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    written_files: List[str] = field(default_factory=list)


def safe_label(label: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.+-]+", "_", label.strip())
    return cleaned.strip("_") or "label"


def sanitize_stem(path: Path) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", path.with_suffix("").name) or "gaussian"


def strip_route_prefix(route: str) -> str:
    return re.sub(r"^\s*#\s*[PNTHpnth]*\b\s*", "", route.strip()).strip()


def join_route_echo(raw_lines: Sequence[str]) -> str:
    """The route of an echo block: Gaussian prints it after a one-column margin in lines of 70 characters cut
    anywhere, so a 70-character line goes on in the next line without a space; other line ends are a space. An
    archive line that starts with the route ends at the archive separator, a backslash."""
    text, prev = "", None
    for raw in raw_lines:
        body = raw[1:] if raw.startswith(" ") else raw
        if prev is None:
            text = body
        elif len(prev) == 70:
            text += body
        else:
            text = text.rstrip() + " " + body.strip()
        prev = body
    return text.split("\\", 1)[0].strip()


def extract_route(text: str) -> Optional[str]:
    """The route of the log, written '# <body>': in a log of several jobs (a GS Opt, then a TD job) the last route
    with a TD/TDA option, else the last route."""
    lines = text.splitlines()
    candidates: List[str] = []
    td_candidates: List[str] = []
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("#"):
            continue
        block = [line]
        depth = line.count("(") - line.count(")")
        j = i + 1
        while j < len(lines):
            nxt = lines[j]
            if not nxt.strip():
                break
            if nxt.lstrip().startswith("#"):
                break
            if re.match(r"\s*\d+/", nxt):
                break
            if depth <= 0 and re.match(r"\s*-{5,}\s*$", nxt):
                break
            block.append(nxt)
            depth += nxt.count("(") - nxt.count(")")
            j += 1
        route = join_route_echo(block)
        body = strip_route_prefix(route)
        if re.match(r"^\d+/", body):
            continue
        normalized = "# " + body
        if "/" in body or re.search(r"\b(td|tda|opt|freq|sp)\b", body, flags=re.IGNORECASE):
            candidates.append(normalized)
        if re.search(r"\b(td|tda)\s*(=|\()", body, flags=re.IGNORECASE):
            td_candidates.append(normalized)
    if td_candidates:
        return td_candidates[-1]
    return candidates[-1] if candidates else None

def detect_job_type(route: Optional[str]) -> Tuple[str, Optional[str], str]:
    if not route:
        return "unknown", None, "unknown"
    body = strip_route_prefix(route).lower()
    td_keyword = "TDA" if re.search(r"\btda\s*(=|\()", body) else ("TD" if re.search(r"\btd\s*(=|\()", body) else None)
    has_opt = bool(re.search(r"\bopt\b|\boptfreq\b", body))
    has_freq = bool(re.search(r"\bfreq\b|\boptfreq\b", body))
    if td_keyword:
        if has_opt and has_freq:
            job = "td_optfreq"
        elif has_opt:
            job = "td_opt"
        elif has_freq:
            job = "td_freq"
        else:
            job = "vertical_tddft"
    else:
        job = "not_tddft"

    manifold = "unknown"
    if re.search(r"singlets", body):
        manifold = "singlets"
    if re.search(r"triplets", body):
        manifold = "triplets" if manifold == "unknown" else "mixed"
    if re.search(r"50\s*-\s*50", body):
        manifold = "both/50-50"
    return job, td_keyword, manifold


def parse_electron_counts(text: str) -> Tuple[Optional[int], Optional[int]]:
    matches = re.findall(r"(\d+)\s+alpha\s+electrons\s+(\d+)\s+beta\s+electrons", text, flags=re.IGNORECASE)
    if matches:
        a, b = matches[-1]
        return int(a), int(b)
    return None, None


def orbital_label(index: int, homo: Optional[int], lumo: Optional[int], occupied: bool) -> str:
    if homo is None or lumo is None:
        return str(index)
    if occupied:
        delta = homo - index
        if delta == 0:
            return "H"
        if delta > 0:
            return f"H-{delta}"
        return f"H+{abs(delta)}"
    delta = index - lumo
    if delta == 0:
        return "L"
    if delta > 0:
        return f"L+{delta}"
    return f"L-{abs(delta)}"


def state_family_and_symmetry(raw_label: str) -> Tuple[str, str]:
    raw = raw_label.strip()
    if re.search(r"\bsinglet\b", raw, flags=re.IGNORECASE):
        family = "Singlet"
    elif re.search(r"\btriplet\b", raw, flags=re.IGNORECASE):
        family = "Triplet"
    else:
        family = "Unknown"
    return family, raw


def parse_float(text: str) -> float:
    return float(text.replace("D", "E").replace("d", "E"))


def td_step_starts(lines: Sequence[str]) -> List[int]:
    """The line numbers of the 'Excitation energies and oscillator strengths:' headers, one per TD step."""
    return [i for i, line in enumerate(lines) if TD_STEP in line]


def parse_excited_states(
    text: str,
    homo_index: Optional[int],
    lumo_index: Optional[int],
    transition_factor: float,
) -> List[ExcitedState]:
    """The states of the last TD step (from its header on); a log without the header: every Excited State block,
    the last one of each state number."""
    lines = text.splitlines()
    starts = td_step_starts(lines)
    if starts:
        lines = lines[starts[-1]:]
    all_states: List[ExcitedState] = []
    family_counts = {"Singlet": 0, "Triplet": 0, "Unknown": 0}
    flt = FLOAT_RE
    state_re = re.compile(
        rf"Excited\s+State\s+(\d+)\s*:\s*(.*?)\s+"
        rf"({flt})\s+eV\s+"
        rf"({flt})\s+nm\s+"
        rf"f\s*=\s*({flt})"
        rf"(?:\s+<S\*\*2>\s*=\s*({flt}))?",
        flags=re.IGNORECASE,
    )
    trans_re = re.compile(rf"^\s*(\d+)\s*(->|<-)\s*(\d+)\s+({flt})")
    total_energy_re = re.compile(rf"Total\s+Energy,\s+E\((?:TD|CIS)[-A-Z/]*\)\s*=\s*({flt})", flags=re.IGNORECASE)

    i = 0
    while i < len(lines):
        m = state_re.search(lines[i])
        if not m:
            i += 1
            continue
        gaussian_state = int(m.group(1))
        family, symmetry = state_family_and_symmetry(m.group(2))
        family_counts[family] += 1
        family_index = family_counts[family]
        prefix = "S" if family == "Singlet" else ("T" if family == "Triplet" else "U")
        st = ExcitedState(
            gaussian_state=gaussian_state,
            family=family,
            family_index=family_index,
            label=f"{prefix}{family_index}",
            symmetry=symmetry,
            energy_eV=parse_float(m.group(3)),
            wavelength_nm=parse_float(m.group(4)),
            oscillator_strength=parse_float(m.group(5)),
            s2=parse_float(m.group(6)) if m.group(6) is not None else None,
        )
        i += 1
        while i < len(lines):
            if state_re.search(lines[i]):
                break
            mt = trans_re.match(lines[i])
            if mt:
                occ = int(mt.group(1))
                arrow = mt.group(2)
                virt = int(mt.group(3))
                coeff = parse_float(mt.group(4))
                percent = coeff * coeff * transition_factor * 100.0
                st.transitions.append(
                    TransitionContribution(
                        occ=occ,
                        virt=virt,
                        coeff=coeff,
                        percent=percent,
                        occ_label=orbital_label(occ, homo_index, lumo_index, occupied=True),
                        virt_label=orbital_label(virt, homo_index, lumo_index, occupied=False),
                        arrow=arrow,
                    )
                )
            me = total_energy_re.search(lines[i])
            if me:
                st.total_td_energy_hartree = parse_float(me.group(1))
            i += 1
        all_states.append(st)

    # Repeated blocks (only in a log without the TD-step header): the last block of each state number.
    latest_by_number: Dict[int, ExcitedState] = {}
    for st in all_states:
        latest_by_number[st.gaussian_state] = st
    if len(latest_by_number) < len(all_states):
        # Reassign family indices and labels in final-state order.
        final_states = [latest_by_number[k] for k in sorted(latest_by_number)]
        counts = {"Singlet": 0, "Triplet": 0, "Unknown": 0}
        for st in final_states:
            counts[st.family] += 1
            st.family_index = counts[st.family]
            prefix = "S" if st.family == "Singlet" else ("T" if st.family == "Triplet" else "U")
            st.label = f"{prefix}{st.family_index}"
        return final_states
    return all_states


def format_orbital_involved(state: ExcitedState, min_percent: float, include_all: bool) -> str:
    contributions = sorted(state.transitions, key=lambda c: abs(c.percent), reverse=True)
    shown = [c for c in contributions if include_all or abs(c.percent) >= min_percent]
    if not shown and contributions:
        shown = contributions[:1]
    if not shown:
        return ""
    parts = []
    for c in shown:
        label = f"{c.occ_label}->{c.virt_label}" if c.arrow == "->" else f"{c.occ_label}<-{c.virt_label}"
        parts.append(f"{label}: {c.percent:.1f}%")
    return "(" + "; ".join(parts) + ")"


def dominant_orbital_plain(state: ExcitedState, min_percent: float, include_all: bool) -> str:
    return format_orbital_involved(state, min_percent, include_all).replace(" ", "")


def parse_numeric_table(lines: Sequence[str], start_idx: int, kind: str) -> Dict[int, Dict[str, float]]:
    data: Dict[int, Dict[str, float]] = {}
    header_idx = None
    for j in range(start_idx + 1, min(len(lines), start_idx + 8)):
        if re.search(r"\bstate\b", lines[j], flags=re.IGNORECASE):
            header_idx = j
            break
    if header_idx is None:
        return data
    j = header_idx + 1
    while j < len(lines):
        raw = lines[j].strip()
        if not raw or re.search(r"^[A-Za-z]", raw):
            break
        parts = raw.split()
        if not parts or not re.fullmatch(r"\d+", parts[0]):
            break
        try:
            state = int(parts[0])
            vals = [parse_float(x) for x in parts[1:]]
        except Exception:
            break
        if kind == "electric" and len(vals) >= 5:
            data[state] = {"X": vals[0], "Y": vals[1], "Z": vals[2], "DipS": vals[3], "Osc": vals[4]}
        elif kind == "magnetic" and len(vals) >= 3:
            data[state] = {"X": vals[0], "Y": vals[1], "Z": vals[2]}
        elif kind == "rot_velocity" and len(vals) >= 5:
            data[state] = {"XX": vals[0], "YY": vals[1], "ZZ": vals[2], "R_velocity": vals[3], "E_M_angle": vals[4]}
        elif kind == "rot_length" and len(vals) >= 4:
            data[state] = {"XX": vals[0], "YY": vals[1], "ZZ": vals[2], "R_length": vals[3]}
        j += 1
    return data


def parse_transition_property_blocks(text: str) -> Tuple[Dict[int, Dict[str, float]], Dict[int, Dict[str, float]], Dict[int, Dict[str, float]], Dict[int, Dict[str, float]]]:
    """The transition dipole and rotatory-strength tables of the last TD step: Gaussian prints them before that
    step's header, after the header of the step before."""
    lines = text.splitlines()
    starts = td_step_starts(lines)
    if len(starts) > 1:
        lines = lines[starts[-2] + 1:]
    electric: Dict[int, Dict[str, float]] = {}
    magnetic: Dict[int, Dict[str, float]] = {}
    rot_v: Dict[int, Dict[str, float]] = {}
    rot_l: Dict[int, Dict[str, float]] = {}
    for i, line in enumerate(lines):
        low = line.lower()
        if "ground to excited state transition electric dipole moments" in low:
            electric.update(parse_numeric_table(lines, i, "electric"))
        elif "ground to excited state transition magnetic dipole moments" in low:
            magnetic.update(parse_numeric_table(lines, i, "magnetic"))
        elif "rotatory strengths" in low:
            look = "\n".join(lines[i : min(len(lines), i + 8)]).lower()
            if "r(velocity)" in look:
                rot_v.update(parse_numeric_table(lines, i, "rot_velocity"))
            elif "r(length)" in look:
                rot_l.update(parse_numeric_table(lines, i, "rot_length"))
    return electric, magnetic, rot_v, rot_l


def gs_reference_energy(text: str) -> Tuple[Optional[float], List[str]]:
    """The last SCF Done energy of a ground-state reference log (gaussian-parse-output), and its warning: an Opt
    route without 'Optimization completed'."""
    scf = parse_output.parse_scf_energies(text)
    route = extract_route(text)
    has_opt = bool(route and re.search(r"\bopt\b|\boptfreq\b", strip_route_prefix(route).lower()))
    unfinished = has_opt and not parse_output.parse_optimization(text)["optimization_completed"]
    return (scf[-1]["energy_hartree"] if scf else None), ([GS_OPT_NOT_DONE] if unfinished else [])


def parse_td_root_from_route(route: Optional[str]) -> Tuple[Optional[str], Optional[int]]:
    """Infer requested family and Root=N from a TD/TDA route."""
    if not route:
        return None, None
    body = strip_route_prefix(route)
    m = re.search(r"\b(?:td|tda)\s*(?:=\s*)?\(([^)]*)\)", body, flags=re.IGNORECASE)
    opts = m.group(1) if m else body
    family: Optional[str] = None
    if re.search(r"singlets", opts, flags=re.IGNORECASE):
        family = "Singlet"
    elif re.search(r"triplets", opts, flags=re.IGNORECASE):
        family = "Triplet"
    elif re.search(r"50\s*-\s*50", opts, flags=re.IGNORECASE):
        family = "Mixed"
    root: Optional[int] = None
    mr = re.search(r"\broot\s*=\s*(\d+)", opts, flags=re.IGNORECASE)
    if mr:
        root = int(mr.group(1))
    return family, root


def choose_optimized_state(analysis: TDDFTAnalysis, explicit_label: Optional[str] = None) -> Optional[ExcitedState]:
    """Choose the optimized excited state from a TD/TDA Opt output."""
    if explicit_label:
        for st in analysis.states:
            if st.label.lower() == explicit_label.lower():
                return st
    fam, root = parse_td_root_from_route(analysis.route)
    if root is not None:
        if fam in {"Singlet", "Triplet"}:
            prefix = "S" if fam == "Singlet" else "T"
            want = f"{prefix}{root}".lower()
            for st in analysis.states:
                if st.label.lower() == want:
                    return st
        # For mixed 50-50 or ambiguous route, Root=N usually corresponds to Gaussian state number N.
        for st in analysis.states:
            if st.gaussian_state == root:
                return st
    with_td_energy = [st for st in analysis.states if st.total_td_energy_hartree is not None]
    if len(with_td_energy) == 1:
        return with_td_energy[0]
    if with_td_energy:
        return with_td_energy[-1]
    if len(analysis.states) == 1:
        return analysis.states[0]
    return None


def parse_excited_opt_items(items: Optional[Sequence[str]]) -> Dict[str, Path]:
    out: Dict[str, Path] = {}
    for item in items or []:
        if "=" not in item:
            raise ValueError(f"--excited-opt must be LABEL=logfile, for example S1=s1_opt.log. Got: {item}")
        label, filename = item.split("=", 1)
        label = label.strip()
        path = Path(filename.strip())
        if not label:
            raise ValueError(f"Empty label in --excited-opt item: {item}")
        if label in out:
            raise ValueError(f"Duplicate excited-opt label: {label}")
        if not path.exists():
            raise FileNotFoundError(f"file not found: {path}")
        out[label] = path
    return out


def analyze_tddft_output(path: Path, transition_factor: float, min_percent: float, include_all: bool) -> TDDFTAnalysis:
    text = parse_output.read_text(path)
    route = extract_route(text)
    job_type, td_keyword, manifold = detect_job_type(route)
    alpha, beta = parse_electron_counts(text)
    homo = alpha if alpha is not None else None
    lumo = homo + 1 if homo is not None else None
    states = parse_excited_states(text, homo, lumo, transition_factor)
    electric, magnetic, rot_v, rot_l = parse_transition_property_blocks(text)
    warnings: List[str] = []
    if job_type == "not_tddft" or td_keyword is None:
        warnings.append("No TD/TDA keyword was detected in the route section; parsed excited-state blocks if present.")
    if not states:
        warnings.append("No 'Excited State' blocks were found.")
    if alpha is None or beta is None:
        warnings.append("Could not find alpha/beta electron count; orbital labels use raw orbital numbers.")
    elif alpha != beta:
        warnings.append("Open-shell output detected (alpha electrons != beta electrons); HOMO/LUMO labels use alpha-electron indexing and should be checked manually.")
    if any(st.family == "Triplet" for st in states) and not any(st.family == "Singlet" for st in states):
        warnings.append("Triplet-only output detected; ordinary UV/Vis spectrum will not be generated unless singlet states are present.")
    if job_type in ("td_opt", "td_optfreq") and not parse_output.parse_optimization(text)["optimization_completed"]:
        warnings.append(OPT_NOT_DONE)
    return TDDFTAnalysis(
        file=str(path),
        route=route,
        job_type=job_type,
        td_keyword=td_keyword,
        route_manifold=manifold,
        alpha_electrons=alpha,
        beta_electrons=beta,
        homo_index=homo,
        lumo_index=lumo,
        states=states,
        transition_electric=electric,
        transition_magnetic=magnetic,
        rotatory_velocity=rot_v,
        rotatory_length=rot_l,
        warnings=warnings,
    )


def normalize_values(values: Sequence[float]) -> List[float]:
    if not values:
        return []
    vmax = max(abs(v) for v in values)
    if vmax <= 0.0:
        return [0.0 for _ in values]
    return [float(v) / vmax for v in values]


def gaussian_profile(x: float, center: float, hwhm: float) -> float:
    sigma = hwhm / math.sqrt(2.0 * math.log(2.0))
    return math.exp(-((x - center) ** 2) / (2.0 * sigma * sigma))


def lorentzian_profile(x: float, center: float, hwhm: float) -> float:
    return (hwhm * hwhm) / ((x - center) ** 2 + hwhm * hwhm)


def build_uvvis_spectrum(
    singlet_states: Sequence[ExcitedState],
    e_min: Optional[float],
    e_max: Optional[float],
    step: float,
    hwhm: float,
    line_shape: str,
) -> List[Tuple[float, float, float]]:
    states = [s for s in singlet_states if s.oscillator_strength > 0.0 and s.energy_eV > 0.0]
    if not states:
        return []
    min_e = min(s.energy_eV for s in states)
    max_e = max(s.energy_eV for s in states)
    if e_min is None:
        e_min = max(0.01, min_e - 1.5)
    if e_max is None:
        e_max = max_e + 1.5
    if e_max <= e_min:
        raise ValueError("Energy grid maximum must be larger than minimum.")
    if step <= 0:
        raise ValueError("Energy grid step must be positive.")
    if hwhm <= 0:
        raise ValueError("Peak half-width --hwhm-ev must be positive.")
    n = int(math.floor((e_max - e_min) / step)) + 1
    profile = gaussian_profile if line_shape.lower() == "gaussian" else lorentzian_profile
    spectrum = []
    for i in range(n):
        e = e_min + i * step
        intensity = sum(s.oscillator_strength * profile(e, s.energy_eV, hwhm) for s in states)
        nm = EV_NM / e if e > 0 else float("inf")
        spectrum.append((e, nm, intensity))
    return spectrum


def plot_xy(x: Sequence[float], y: Sequence[float], xlabel: str, ylabel: str, title: str, output: Path, labels: Optional[Sequence[str]] = None) -> None:
    import matplotlib.pyplot as plt  # type: ignore
    fig = plt.figure(figsize=(8, 5))
    if labels is None:
        plt.plot(list(x), list(y))
    else:
        # x and y are flattened as list-of-lists when labels are supplied.
        for xi, yi, lab in zip(x, y, labels):  # type: ignore[arg-type]
            plt.plot(list(xi), list(yi), label=lab)
        plt.legend()
    plt.xlabel(xlabel)
    plt.ylabel(ylabel)
    plt.title(title)
    plt.tight_layout()
    ensure_can_write(output)
    fig.savefig(output, dpi=200)
    plt.close(fig)


def write_state_summary(path: Path, analysis: TDDFTAnalysis, min_percent: float, include_all: bool) -> None:
    lines: List[str] = []
    lines.append("TDDFT/TDA Excited-State Summary")
    lines.append("=" * 72)
    lines.append(f"Input file      : {analysis.file}")
    lines.append(f"Job type        : {analysis.job_type}")
    lines.append(f"TD keyword      : {analysis.td_keyword or 'not detected'}")
    lines.append(f"Route manifold  : {analysis.route_manifold}")
    if analysis.route:
        lines.append(f"Route           : {analysis.route}")
    if analysis.alpha_electrons is not None and analysis.beta_electrons is not None:
        lines.append(f"Electrons       : {analysis.alpha_electrons} alpha, {analysis.beta_electrons} beta")
        lines.append(f"Orbital mapping : HOMO={analysis.homo_index}, LUMO={analysis.lumo_index}")
    if analysis.warnings:
        lines.append("")
        lines.append("Warnings")
        lines.append("-" * 72)
        for w in analysis.warnings:
            lines.append(f"- {w}")
    lines.append("")

    for family in ("Singlet", "Triplet", "Unknown"):
        family_states = [s for s in analysis.states if s.family == family]
        if not family_states:
            continue
        lines.append(f"TDDFT {family.lower()} states from {Path(analysis.file).name}")
        lines.append("-" * 72)
        lines.append("# state gaussian_state energy_eV wavelength_nm oscillator_strength Orbital_involved")
        for st in family_states:
            orb = format_orbital_involved(st, min_percent=min_percent, include_all=include_all)
            lines.append(f"{st.label:<4} {st.gaussian_state:<5d} {st.energy_eV:12.6f} {st.wavelength_nm:12.6f} {st.oscillator_strength:12.6f} {orb}")
        lines.append("")

    saved = [f for f in analysis.written_files if f != str(path)]
    if saved:
        lines.append("Saved files")
        lines.append("-" * 72)
        for f in saved:
            lines.append(f"- {f}")
    write_text_file(path, "\n".join(lines).rstrip() + "\n")


def write_states_dat(path: Path, analysis: TDDFTAnalysis, min_percent: float, include_all: bool) -> None:
    lines = ["# state gaussian_state energy_eV wavelength_nm oscillator_strength orbital_involved"]
    for st in analysis.states:
        orb = dominant_orbital_plain(st, min_percent, include_all)
        lines.append(f"{st.label} {st.gaussian_state} {st.energy_eV:.8f} {st.wavelength_nm:.8f} {st.oscillator_strength:.8f} {orb}")
    write_text_file(path, "\n".join(lines) + "\n")


def write_extra_summary(path: Path, analysis: TDDFTAnalysis) -> bool:
    if not (analysis.transition_electric or analysis.transition_magnetic or analysis.rotatory_velocity or analysis.rotatory_length):
        return False
    state_by_gaussian = {s.gaussian_state: s for s in analysis.states}
    lines: List[str] = []
    lines.append("TDDFT/TDA Transition-Property Extra Summary")
    lines.append("=" * 72)
    lines.append(f"Input file: {analysis.file}")
    lines.append("")
    lines.append("# state label energy_eV wavelength_nm f DipS Osc_table R_velocity R_length E_M_angle_velocity_deg cos_E_M_angle")
    all_indices = sorted(set(analysis.transition_electric) | set(analysis.transition_magnetic) | set(analysis.rotatory_velocity) | set(analysis.rotatory_length))
    for idx in all_indices:
        st = state_by_gaussian.get(idx)
        label = st.label if st else f"state{idx}"
        energy = f"{st.energy_eV:.6f}" if st else "NA"
        wave = f"{st.wavelength_nm:.6f}" if st else "NA"
        fosc = f"{st.oscillator_strength:.6f}" if st else "NA"
        e = analysis.transition_electric.get(idx, {})
        rv = analysis.rotatory_velocity.get(idx, {})
        rl = analysis.rotatory_length.get(idx, {})
        angle = rv.get("E_M_angle")
        if isinstance(angle, (int, float)):
            cos_angle = math.cos(math.radians(float(angle)))
            angle_text = f"{float(angle):.6f}"
            cos_text = f"{cos_angle:.8f}"
        else:
            angle_text = "NA"
            cos_text = "NA"
        lines.append(
            f"{idx:<5d} {label:<5} {energy:>12} {wave:>12} {fosc:>12} "
            f"{e.get('DipS', 'NA')!s:>12} {e.get('Osc', 'NA')!s:>12} "
            f"{rv.get('R_velocity', 'NA')!s:>12} {rl.get('R_length', 'NA')!s:>12} "
            f"{angle_text:>20} {cos_text:>16}"
        )
    lines.append("")
    lines.append("Notes:")
    lines.append("- E_M_angle_velocity_deg is read from Gaussian's velocity-gauge rotatory-strength table.")
    lines.append("- cos_E_M_angle is calculated as cos(E_M_angle_velocity_deg).")
    write_text_file(path, "\n".join(lines).rstrip() + "\n")
    return True


def write_uvvis_files(
    stem: str,
    analysis: TDDFTAnalysis,
    line_shape: str,
    hwhm_ev: float,
    e_min: Optional[float],
    e_max: Optional[float],
    step_ev: float,
    make_plot: bool,
    plot_domain: str,
    plot_scale: str,
) -> List[str]:
    written: List[str] = []
    singlets = [s for s in analysis.states if s.family == "Singlet"]
    if not singlets:
        analysis.warnings.append("UV/Vis spectrum was requested, but no singlet states were found. No spectrum written.")
        return written

    sticks = Path(f"{stem}_uvvis_sticks.dat")
    lines = ["# state gaussian_state energy_eV wavelength_nm oscillator_strength"]
    for s in singlets:
        lines.append(f"{s.label} {s.gaussian_state} {s.energy_eV:.8f} {s.wavelength_nm:.8f} {s.oscillator_strength:.8f}")
    write_text_file(sticks, "\n".join(lines) + "\n")
    written.append(str(sticks))

    spectrum = build_uvvis_spectrum(singlets, e_min, e_max, step_ev, hwhm_ev, line_shape)
    if not spectrum:
        analysis.warnings.append("No positive-oscillator-strength singlet states were available for UV/Vis broadening.")
        return written
    raw_intensities = [x[2] for x in spectrum]
    norm_intensities = normalize_values(raw_intensities)

    spec_path = Path(f"{stem}_uvvis_spectrum.dat")
    spec_lines = [f"# line_shape={line_shape} hwhm_eV={hwhm_ev}", "# energy_eV wavelength_nm broadened_intensity normalized_intensity"]
    for (e, nm, inten), norm_inten in zip(spectrum, norm_intensities):
        spec_lines.append(f"{e:.8f} {nm:.8f} {inten:.12e} {norm_inten:.12e}")
    write_text_file(spec_path, "\n".join(spec_lines) + "\n")
    written.append(str(spec_path))

    wavelength_data = sorted(zip(spectrum, norm_intensities), key=lambda item: item[0][1])
    wave_path = Path(f"{stem}_uvvis_spectrum_wavelength.dat")
    wave_lines = [f"# line_shape={line_shape} hwhm_eV={hwhm_ev}", "# wavelength_nm energy_eV broadened_intensity normalized_intensity"]
    for (e, nm, inten), norm_inten in wavelength_data:
        wave_lines.append(f"{nm:.8f} {e:.8f} {inten:.12e} {norm_inten:.12e}")
    write_text_file(wave_path, "\n".join(wave_lines) + "\n")
    written.append(str(wave_path))

    if make_plot:
        try:
            domains = ["energy", "wavelength"] if plot_domain == "both" else [plot_domain]
            scales = ["normalized", "raw"] if plot_scale == "both" else [plot_scale]
            energy_x = [x[0] for x in spectrum]
            wavelength_x = [item[0][1] for item in wavelength_data]
            raw_y = raw_intensities
            norm_y = norm_intensities
            raw_wave_y = [item[0][2] for item in wavelength_data]
            norm_wave_y = [item[1] for item in wavelength_data]
            for domain in domains:
                for scale in scales:
                    if domain == "energy":
                        x = energy_x
                        y = norm_y if scale == "normalized" else raw_y
                        xlabel = "Energy (eV)"
                        suffix = "normalized" if scale == "normalized" else "raw"
                        ylabel = "Normalized absorbance (arb.)" if scale == "normalized" else "Broadened oscillator strength"
                        png = Path(f"{stem}_uvvis_spectrum_energy_{suffix}.png")
                    else:
                        x = wavelength_x
                        y = norm_wave_y if scale == "normalized" else raw_wave_y
                        xlabel = "Wavelength (nm)"
                        suffix = "normalized" if scale == "normalized" else "raw"
                        ylabel = "Normalized absorbance (arb.)" if scale == "normalized" else "Broadened oscillator strength"
                        png = Path(f"{stem}_uvvis_spectrum_wavelength_{suffix}.png")
                    plot_xy(x, y, xlabel, ylabel, "TDDFT UV-Vis spectrum", png)
                    written.append(str(png))
        except Exception as exc:
            analysis.warnings.append(f"Plot was requested but could not be written: {exc}")
    return written


def parse_compare_items(items: Optional[Sequence[str]]) -> Dict[str, Path]:
    out: Dict[str, Path] = {}
    for item in items or []:
        if "=" not in item:
            raise ValueError(f"--compare must be LABEL=logfile. Got: {item}")
        label, path = item.split("=", 1)
        label = label.strip()
        if not label:
            raise ValueError(f"Empty comparison label in: {item}")
        p = Path(path.strip())
        if not p.exists():
            raise FileNotFoundError(f"file not found: {p}")
        if label in out:
            raise ValueError(f"Duplicate comparison label: {label}")
        out[label] = p
    return out


def parse_pairs(items: Optional[Sequence[str]], labels: Sequence[str]) -> List[Tuple[str, str]]:
    if not items:
        return list(itertools.combinations(labels, 2))
    pairs: List[Tuple[str, str]] = []
    known = set(labels)
    for item in items:
        sep = ":" if ":" in item else ("," if "," in item else None)
        if sep is None:
            raise ValueError(f"--pairs must look like LABEL1:LABEL2. Got: {item}")
        a, b = [x.strip() for x in item.split(sep, 1)]
        if a not in known or b not in known:
            raise ValueError(f"Unknown pair labels in {item}. Known labels: {', '.join(labels)}")
        pairs.append((a, b))
    return pairs


def states_by_label(analysis: TDDFTAnalysis, family_filter: Optional[str] = None) -> Dict[str, ExcitedState]:
    out: Dict[str, ExcitedState] = {}
    for st in analysis.states:
        if family_filter and st.family != family_filter:
            continue
        out[st.label] = st
    return out


def all_state_labels(analyses: Dict[str, TDDFTAnalysis], family_filter: Optional[str] = None) -> List[str]:
    labels = set()
    for a in analyses.values():
        labels.update(states_by_label(a, family_filter).keys())
    def sort_key(x: str) -> Tuple[str, int]:
        m = re.match(r"([STU])(\d+)", x)
        if m:
            order = {"S": 0, "T": 1, "U": 2}.get(m.group(1), 9)
            return (f"{order}", int(m.group(2)))
        return ("9", 9999)
    return sorted(labels, key=sort_key)


def write_comparison_tables(prefix: str, analyses: Dict[str, TDDFTAnalysis], pairs: List[Tuple[str, str]], min_percent: float, include_all: bool, bright_threshold: float) -> List[str]:
    written: List[str] = []
    labels = list(analyses.keys())

    # All-states long table.
    p = Path(f"{prefix}_comparison_all_states.dat")
    lines = ["# label state gaussian_state energy_eV wavelength_nm oscillator_strength dominant_orbital"]
    for label, analysis in analyses.items():
        for st in analysis.states:
            orb = dominant_orbital_plain(st, min_percent, include_all)
            lines.append(f"{label} {st.label} {st.gaussian_state} {st.energy_eV:.8f} {st.wavelength_nm:.8f} {st.oscillator_strength:.8f} {orb}")
    write_text_file(p, "\n".join(lines) + "\n")
    written.append(str(p))

    # Aligned wide table.
    p = Path(f"{prefix}_comparison_aligned_states.dat")
    hdr = ["state"]
    for label in labels:
        safe = safe_label(label)
        hdr.extend([f"{safe}_E_eV", f"{safe}_lambda_nm", f"{safe}_f"])
    lines = ["# " + " ".join(hdr)]
    for state_label in all_state_labels(analyses):
        row = [state_label]
        for label in labels:
            st = states_by_label(analyses[label]).get(state_label)
            if st:
                row.extend([f"{st.energy_eV:.8f}", f"{st.wavelength_nm:.8f}", f"{st.oscillator_strength:.8f}"])
            else:
                row.extend(["NA", "NA", "NA"])
        lines.append(" ".join(row))
    write_text_file(p, "\n".join(lines) + "\n")
    written.append(str(p))

    # Pairwise state differences.
    p = Path(f"{prefix}_comparison_pairwise_states.dat")
    lines = ["# pair state deltaE_eV delta_lambda_nm delta_f shift"]
    for a, b in pairs:
        da = states_by_label(analyses[a])
        db = states_by_label(analyses[b])
        for state_label in sorted(set(da) & set(db), key=lambda x: (x[0], int(re.sub(r'\D+', '', x) or 0))):
            sa = da[state_label]
            sb = db[state_label]
            de = sb.energy_eV - sa.energy_eV
            dl = sb.wavelength_nm - sa.wavelength_nm
            df = sb.oscillator_strength - sa.oscillator_strength
            shift = "blue-shift" if dl < 0 else ("red-shift" if dl > 0 else "no-shift")
            lines.append(f"{a}-vs-{b} {state_label} {de:.8f} {dl:.8f} {df:.8f} {shift}")
    write_text_file(p, "\n".join(lines) + "\n")
    written.append(str(p))

    # Peak/first-bright summary.
    p = Path(f"{prefix}_comparison_uvvis_peak_summary.dat")
    lines = ["# label first_bright_state first_bright_E_eV first_bright_nm first_bright_f strongest_state strongest_E_eV strongest_nm strongest_f"]
    for label, analysis in analyses.items():
        singlets = [s for s in analysis.states if s.family == "Singlet"]
        bright = [s for s in singlets if s.oscillator_strength >= bright_threshold]
        first = bright[0] if bright else None
        strongest = max(singlets, key=lambda s: s.oscillator_strength) if singlets else None
        def vals(st: Optional[ExcitedState]) -> List[str]:
            return [st.label, f"{st.energy_eV:.8f}", f"{st.wavelength_nm:.8f}", f"{st.oscillator_strength:.8f}"] if st else ["NA", "NA", "NA", "NA"]
        lines.append(" ".join([label] + vals(first) + vals(strongest)))
    write_text_file(p, "\n".join(lines) + "\n")
    written.append(str(p))

    # Orbital character table.
    p = Path(f"{prefix}_comparison_orbital_character.dat")
    lines = ["# state label dominant_orbital"]
    for state_label in all_state_labels(analyses):
        for label in labels:
            st = states_by_label(analyses[label]).get(state_label)
            if st:
                lines.append(f"{state_label} {label} {dominant_orbital_plain(st, min_percent, include_all)}")
    lines.append("# Warning: state labels are compared by state order. If dominant orbital character changes strongly, state reordering may have occurred.")
    write_text_file(p, "\n".join(lines) + "\n")
    written.append(str(p))
    return written


def common_energy_bounds(analyses: Dict[str, TDDFTAnalysis], e_min: Optional[float], e_max: Optional[float]) -> Tuple[Optional[float], Optional[float]]:
    states = [s for a in analyses.values() for s in a.states if s.family == "Singlet" and s.oscillator_strength > 0.0 and s.energy_eV > 0.0]
    if not states:
        return e_min, e_max
    if e_min is None:
        e_min = max(0.01, min(s.energy_eV for s in states) - 1.5)
    if e_max is None:
        e_max = max(s.energy_eV for s in states) + 1.5
    return e_min, e_max


def spectrum_for_analysis(analysis: TDDFTAnalysis, e_min: Optional[float], e_max: Optional[float], step_ev: float, hwhm_ev: float, line_shape: str) -> List[Tuple[float, float, float]]:
    singlets = [s for s in analysis.states if s.family == "Singlet"]
    return build_uvvis_spectrum(singlets, e_min, e_max, step_ev, hwhm_ev, line_shape)


def write_comparison_spectra_and_plots(
    prefix: str,
    analyses: Dict[str, TDDFTAnalysis],
    pairs: List[Tuple[str, str]],
    compare_mode: str,
    line_shape: str,
    hwhm_ev: float,
    e_min: Optional[float],
    e_max: Optional[float],
    step_ev: float,
    make_plot: bool,
    plot_domain: str,
    plot_scale: str,
) -> List[str]:
    written: List[str] = []
    e_min, e_max = common_energy_bounds(analyses, e_min, e_max)
    spectra: Dict[str, List[Tuple[float, float, float]]] = {}
    for label, analysis in analyses.items():
        spec = spectrum_for_analysis(analysis, e_min, e_max, step_ev, hwhm_ev, line_shape)
        if spec:
            spectra[label] = spec
    if not spectra:
        return written

    labels = list(spectra.keys())
    energy_grid = [x[0] for x in next(iter(spectra.values()))]
    wavelength_grid = [x[1] for x in next(iter(spectra.values()))]

    # Combined data table.
    p = Path(f"{prefix}_comparison_uvvis_spectra.dat")
    header = ["energy_eV", "wavelength_nm"]
    for lab in labels:
        s = safe_label(lab)
        header.extend([f"{s}_raw", f"{s}_normalized"])
    lines = [f"# line_shape={line_shape} hwhm_eV={hwhm_ev}", "# " + " ".join(header)]
    norms = {lab: normalize_values([x[2] for x in spec]) for lab, spec in spectra.items()}
    for i, (e, nm) in enumerate(zip(energy_grid, wavelength_grid)):
        row = [f"{e:.8f}", f"{nm:.8f}"]
        for lab in labels:
            row.append(f"{spectra[lab][i][2]:.12e}")
            row.append(f"{norms[lab][i]:.12e}")
        lines.append(" ".join(row))
    write_text_file(p, "\n".join(lines) + "\n")
    written.append(str(p))

    # Wavelength-sorted combined data.
    p = Path(f"{prefix}_comparison_uvvis_spectra_wavelength.dat")
    order = sorted(range(len(wavelength_grid)), key=lambda i: wavelength_grid[i])
    lines = [f"# line_shape={line_shape} hwhm_eV={hwhm_ev}", "# wavelength_nm energy_eV " + " ".join(header[2:])]
    for i in order:
        row = [f"{wavelength_grid[i]:.8f}", f"{energy_grid[i]:.8f}"]
        for lab in labels:
            row.append(f"{spectra[lab][i][2]:.12e}")
            row.append(f"{norms[lab][i]:.12e}")
        lines.append(" ".join(row))
    write_text_file(p, "\n".join(lines) + "\n")
    written.append(str(p))

    if not make_plot:
        return written

    domains = ["energy", "wavelength"] if plot_domain == "both" else [plot_domain]
    scales = ["normalized", "raw"] if plot_scale == "both" else [plot_scale]

    def get_xy(label: str, domain: str, scale: str) -> Tuple[List[float], List[float]]:
        spec = spectra[label]
        yraw = [x[2] for x in spec]
        y = normalize_values(yraw) if scale == "normalized" else yraw
        if domain == "energy":
            return [x[0] for x in spec], y
        z = sorted(zip([x[1] for x in spec], y), key=lambda item: item[0])
        return [a for a, _ in z], [b for _, b in z]

    do_all = compare_mode in {"all", "both"}
    do_pairwise = compare_mode in {"pairwise", "both"}

    if do_all:
        for domain in domains:
            for scale in scales:
                xs: List[List[float]] = []
                ys: List[List[float]] = []
                for lab in labels:
                    x, y = get_xy(lab, domain, scale)
                    xs.append(x)
                    ys.append(y)
                xlabel = "Energy (eV)" if domain == "energy" else "Wavelength (nm)"
                ylabel = "Normalized absorbance (arb.)" if scale == "normalized" else "Broadened oscillator strength"
                png = Path(f"{prefix}_comparison_uvvis_{domain}_all_{scale}.png")
                plot_xy(xs, ys, xlabel, ylabel, "TDDFT UV-Vis comparison", png, labels=labels)
                written.append(str(png))

    if do_pairwise:
        for a, b in pairs:
            if a not in spectra or b not in spectra:
                continue
            for domain in domains:
                for scale in scales:
                    xa, ya = get_xy(a, domain, scale)
                    xb, yb = get_xy(b, domain, scale)
                    xlabel = "Energy (eV)" if domain == "energy" else "Wavelength (nm)"
                    ylabel = "Normalized absorbance (arb.)" if scale == "normalized" else "Broadened oscillator strength"
                    png = Path(f"{prefix}_comparison_{safe_label(a)}_vs_{safe_label(b)}_{domain}_{scale}.png")
                    plot_xy([xa, xb], [ya, yb], xlabel, ylabel, f"{a} vs {b}", png, labels=[a, b])
                    written.append(str(png))
    return written


def write_state_energy_comparison_plot(prefix: str, analyses: Dict[str, TDDFTAnalysis], max_states: int = 10, debug: bool = False) -> Optional[str]:
    try:
        import matplotlib.pyplot as plt  # type: ignore
        labels = list(analyses.keys())
        state_labels = [s for s in all_state_labels(analyses, family_filter="Singlet") if re.match(r"S\d+", s)][:max_states]
        if not state_labels:
            return None
        fig = plt.figure(figsize=(8, 5))
        x = list(range(len(labels)))
        for state_label in state_labels:
            y = []
            for label in labels:
                st = states_by_label(analyses[label]).get(state_label)
                y.append(st.energy_eV if st else float("nan"))
            plt.plot(x, y, marker="o", label=state_label)
        plt.xticks(x, labels, rotation=30, ha="right")
        plt.ylabel("Excitation energy (eV)")
        plt.xlabel("Comparison label")
        plt.title("Singlet-state energy comparison")
        plt.legend()
        plt.tight_layout()
        png = Path(f"{prefix}_comparison_state_energies.png")
        ensure_can_write(png)
        fig.savefig(png, dpi=200)
        plt.close(fig)
        return str(png)
    except Exception:
        if debug:
            raise
        return None

def run_single(args: argparse.Namespace) -> int:
    path = Path(args.logfile)
    if not path.exists():
        print(f"ERROR: file not found: {path}", file=sys.stderr)
        return 2
    analysis = analyze_tddft_output(path, args.transition_factor, args.min_contribution_percent, args.include_all_transitions)
    stem = args.output_prefix or sanitize_stem(path)
    state_dat = Path(f"{stem}_tddft_states.dat")
    write_states_dat(state_dat, analysis, args.min_contribution_percent, args.include_all_transitions)
    analysis.written_files.append(str(state_dat))

    if args.write_extra_summary:
        extra = Path(f"{stem}_tddft_extra_summary.txt")
        if write_extra_summary(extra, analysis):
            analysis.written_files.append(str(extra))
        else:
            analysis.warnings.append("Extra summary was requested, but no transition property tables were found.")

    if args.uvvis or args.plot:
        written = write_uvvis_files(
            stem,
            analysis,
            line_shape=args.line_shape,
            hwhm_ev=args.hwhm_ev,
            e_min=args.e_min,
            e_max=args.e_max,
            step_ev=args.step_ev,
            make_plot=args.plot,
            plot_domain=args.plot_domain,
            plot_scale=args.plot_scale,
        )
        analysis.written_files.extend(written)

    summary = Path(f"{stem}_tddft_summary.txt")
    if str(summary) not in analysis.written_files:
        analysis.written_files.insert(0, str(summary))

    if args.json_output:
        jout = Path(args.json_output)
        if same_path(jout, summary):
            raise ValueError(f"--json-output cannot be the same as the summary file: {summary}")
        if str(jout) not in analysis.written_files:
            analysis.written_files.append(str(jout))
        write_text_file(jout, json.dumps(asdict(analysis), indent=2) + "\n")

    write_state_summary(summary, analysis, args.min_contribution_percent, args.include_all_transitions)

    print(f"Wrote summary: {summary}")
    for f in analysis.written_files:
        if f != str(summary):
            print(f"Wrote: {f}")
    if analysis.warnings:
        print("Warnings:")
        for w in analysis.warnings:
            print(f"- {w}")
    return 0


def run_compare(args: argparse.Namespace) -> int:
    compare_items = parse_compare_items(args.compare)
    if len(compare_items) < 2:
        raise ValueError("Comparison mode needs at least two --compare LABEL=logfile entries.")
    analyses: Dict[str, TDDFTAnalysis] = {}
    for label, path in compare_items.items():
        analyses[label] = analyze_tddft_output(path, args.transition_factor, args.min_contribution_percent, args.include_all_transitions)
    labels = list(analyses.keys())
    pairs = parse_pairs(args.pairs, labels)
    prefix = args.output_prefix or "tddft_comparison"

    written: List[str] = []
    written.extend(write_comparison_tables(prefix, analyses, pairs, args.min_contribution_percent, args.include_all_transitions, args.bright_threshold))
    if args.uvvis or args.plot:
        written.extend(
            write_comparison_spectra_and_plots(
                prefix,
                analyses,
                pairs,
                compare_mode=args.compare_mode,
                line_shape=args.line_shape,
                hwhm_ev=args.hwhm_ev,
                e_min=args.e_min,
                e_max=args.e_max,
                step_ev=args.step_ev,
                make_plot=args.plot,
                plot_domain=args.plot_domain,
                plot_scale=args.plot_scale,
            )
        )
    if args.plot:
        state_plot = write_state_energy_comparison_plot(prefix, analyses, max_states=args.max_states_plot, debug=args.debug)
        if state_plot:
            written.append(state_plot)

    summary = Path(f"{prefix}_comparison_summary.txt")
    lines: List[str] = []
    lines.append("TDDFT/TDA Comparison Summary")
    lines.append("=" * 72)
    lines.append("Compared files")
    lines.append("-" * 72)
    for label, path in compare_items.items():
        a = analyses[label]
        lines.append(f"- {label}: {path} ({len(a.states)} states; {a.route_manifold}; {a.job_type})")
        for w in a.warnings:
            lines.append(f"  warning: {w}")
    lines.append("")
    lines.append("Pairwise convention")
    lines.append("-" * 72)
    lines.append("deltaE_eV = E(label2) - E(label1)")
    lines.append("delta_lambda_nm = lambda(label2) - lambda(label1)")
    lines.append("delta_f = f(label2) - f(label1)")
    lines.append("State labels are compared by order. If orbital character changes strongly, state reordering may have occurred.")
    lines.append("")
    lines.append("Written files")
    lines.append("-" * 72)
    for f in written:
        lines.append(f"- {f}")
    write_text_file(summary, "\n".join(lines).rstrip() + "\n")
    written.insert(0, str(summary))

    if args.json_output:
        jout = Path(args.json_output)
        if same_path(jout, summary):
            raise ValueError(f"--json-output cannot be the same as the summary file: {summary}")
        if str(jout) not in written:
            written.append(str(jout))
        data = {"analyses": {label: asdict(a) for label, a in analyses.items()}, "pairs": pairs, "written_files": written}
        write_text_file(jout, json.dumps(data, indent=2) + "\n")

    print(f"Wrote comparison summary: {summary}")
    for f in written:
        if f != str(summary):
            print(f"Wrote: {f}")
    return 0


def write_excited_opt_summaries(
    prefix: str,
    opt_analyses: Dict[str, TDDFTAnalysis],
    gs_reference: Optional[Path],
    gs_energy: Optional[float],
    min_percent: float,
    include_all: bool,
) -> List[str]:
    written: List[str] = []
    records: List[Tuple[str, Path, TDDFTAnalysis, Optional[ExcitedState]]] = []
    for label, analysis in opt_analyses.items():
        st = choose_optimized_state(analysis, explicit_label=label if re.match(r"^[ST]\d+$", label, flags=re.IGNORECASE) else None)
        records.append((label, Path(analysis.file), analysis, st))

    p = Path(f"{prefix}_excited_opt_energy_summary.dat")
    lines = [
        "# label file optimized_state gaussian_state E_ES_opt_Ha vertical_E_eV wavelength_nm oscillator_strength orbital_involved route_job warning"
    ]
    for label, file_path, analysis, st in records:
        warning = ""
        if st is None:
            lines.append(f"{label} {file_path} NA NA NA NA NA NA NA {analysis.job_type} no_optimized_state_identified")
            continue
        if st.total_td_energy_hartree is None:
            warning = "missing_TD_total_energy"
        elif OPT_NOT_DONE in analysis.warnings:
            warning = "optimization_not_completed"
        orb = dominant_orbital_plain(st, min_percent, include_all) or "NA"
        e_td = f"{st.total_td_energy_hartree:.10f}" if st.total_td_energy_hartree is not None else "NA"
        lines.append(
            f"{label} {file_path} {st.label} {st.gaussian_state} {e_td} "
            f"{st.energy_eV:.8f} {st.wavelength_nm:.8f} {st.oscillator_strength:.8f} {orb} {analysis.job_type} {warning or 'OK'}"
        )
    write_text_file(p, "\n".join(lines) + "\n")
    written.append(str(p))

    if gs_reference:
        p = Path(f"{prefix}_adiabatic_energy_summary.dat")
        lines = ["# label optimized_state E_ES_opt_Ha E_GS_opt_Ha E_ad_Ha E_ad_eV E_ad_kcalmol source_file gs_reference"]
        for label, file_path, analysis, st in records:
            if st is None or st.total_td_energy_hartree is None or gs_energy is None:
                lines.append(f"{label} NA NA {gs_energy if gs_energy is not None else 'NA'} NA NA NA {file_path} {gs_reference}")
                continue
            de_ha = st.total_td_energy_hartree - gs_energy
            lines.append(
                f"{label} {st.label} {st.total_td_energy_hartree:.10f} {gs_energy:.10f} "
                f"{de_ha:.10f} {de_ha * HARTREE_TO_EV:.8f} {de_ha * HARTREE_TO_KCALMOL:.8f} {file_path} {gs_reference}"
            )
        write_text_file(p, "\n".join(lines) + "\n")
        written.append(str(p))

    valid = [(label, file_path, analysis, st) for label, file_path, analysis, st in records if st is not None and st.total_td_energy_hartree is not None]
    if len(valid) >= 2:
        p = Path(f"{prefix}_excited_state_energy_differences.dat")
        lines = ["# pair label2_minus_label1 E1_Ha E2_Ha deltaE_Ha deltaE_eV deltaE_kcalmol file1 file2"]
        for (lab1, f1, _a1, st1), (lab2, f2, _a2, st2) in itertools.combinations(valid, 2):
            assert st1 is not None and st2 is not None and st1.total_td_energy_hartree is not None and st2.total_td_energy_hartree is not None
            de = st2.total_td_energy_hartree - st1.total_td_energy_hartree
            lines.append(
                f"{lab2}-{lab1} {st1.total_td_energy_hartree:.10f} {st2.total_td_energy_hartree:.10f} "
                f"{de:.10f} {de * HARTREE_TO_EV:.8f} {de * HARTREE_TO_KCALMOL:.8f} {f1} {f2}"
            )
        write_text_file(p, "\n".join(lines) + "\n")
        written.append(str(p))
    return written


def run_excited_opt(args: argparse.Namespace) -> int:
    if args.adiabatic and not args.gs_reference:
        raise ValueError("--adiabatic requires --gs-reference.")
    items = parse_excited_opt_items(args.excited_opt)
    # A positional TD-Opt logfile is the one optimized-state file.
    if args.logfile and not items:
        path = Path(args.logfile)
        if not path.exists():
            raise FileNotFoundError(f"file not found: {path}")
        label = args.opt_label or "optimized_state"
        items[label] = path
    if not items:
        raise ValueError("Provide --excited-opt LABEL=logfile, or a positional TD-Opt logfile with --adiabatic/--gs-reference.")
    analyses = {label: analyze_tddft_output(path, args.transition_factor, args.min_contribution_percent, args.include_all_transitions) for label, path in items.items()}
    prefix = args.output_prefix or "excited_opt"
    gs = Path(args.gs_reference) if args.gs_reference else None
    if gs and not gs.exists():
        raise FileNotFoundError(f"file not found: {gs}")
    gs_energy, gs_warnings = gs_reference_energy(parse_output.read_text(gs)) if gs else (None, [])
    written = write_excited_opt_summaries(prefix, analyses, gs, gs_energy, args.min_contribution_percent, args.include_all_transitions)
    summary = Path(f"{prefix}_excited_opt_summary.txt")
    lines = ["TDDFT/TDA Optimized Excited-State Energy Summary", "=" * 72]
    if gs:
        lines.append(f"GS reference: {gs}")
        lines.append(f"GS last SCF energy (Ha): {gs_energy if gs_energy is not None else 'not found'}")
        lines.extend(f"  warning: {w}" for w in gs_warnings)
    lines.append("")
    lines.append("Optimized excited-state outputs")
    lines.append("-" * 72)
    for label, analysis in analyses.items():
        st = choose_optimized_state(analysis, explicit_label=label if re.match(r"^[ST]\d+$", label, flags=re.IGNORECASE) else None)
        if st is None:
            lines.append(f"- {label}: no optimized state identified from {analysis.file}")
        else:
            td_str = f"{st.total_td_energy_hartree:.10f}" if st.total_td_energy_hartree is not None else "NA"
            lines.append(f"- {label}: optimized_state={st.label}, gaussian_state={st.gaussian_state}, TD_total_Ha={td_str}, vertical_E_eV={st.energy_eV:.6f}, f={st.oscillator_strength:.6f}")
        for w in analysis.warnings:
            lines.append(f"  warning: {w}")
    lines.append("")
    lines.append("Written files")
    lines.append("-" * 72)
    for f in written:
        lines.append(f"- {f}")
    write_text_file(summary, "\n".join(lines).rstrip() + "\n")
    written.insert(0, str(summary))
    if args.json_output:
        jout = Path(args.json_output)
        if same_path(jout, summary):
            raise ValueError(f"--json-output cannot be the same as the summary file: {summary}")
        if str(jout) not in written:
            written.append(str(jout))
        data = {"analyses": {label: asdict(a) for label, a in analyses.items()}, "gs_reference": str(gs) if gs else None, "written_files": written}
        write_text_file(jout, json.dumps(data, indent=2) + "\n")
    print(f"Wrote excited-opt summary: {summary}")
    for f in written:
        if f != str(summary):
            print(f"Wrote: {f}")
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Analyze Gaussian TDDFT/TDA output and compare multiple TDDFT/TDA outputs.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("logfile", nargs="?", help="Gaussian TDDFT/TDA .log/.out file for single-file analysis")
    p.add_argument("--compare", action="append", help="Comparison input as LABEL=logfile. Repeat at least twice for comparison mode.")
    p.add_argument("--compare-mode", choices=["all", "pairwise", "both"], default="both", help="comparison plot/table mode")
    p.add_argument("--pairs", action="append", help="Specific comparison pair LABEL1:LABEL2. Repeatable. Default is all pairs.")
    p.add_argument("--output-prefix", default=None, help="output prefix for generated files")

    p.add_argument("--transition-factor", type=float, default=2.0, help="factor in coeff^2*factor*100 for orbital contributions")
    p.add_argument("--min-contribution-percent", type=float, default=3.0, help="minimum contribution percentage shown in orbital summary")
    p.add_argument("--include-all-transitions", action="store_true", help="show all parsed orbital transitions regardless of percentage")
    p.add_argument("--bright-threshold", type=float, default=0.01, help="oscillator-strength threshold for first bright state in comparison summary")

    p.add_argument("--uvvis", action="store_true", help="write UV/Vis stick and broadened spectrum files from singlet states")
    p.add_argument("--plot", action="store_true", help="also write PNG plot(s); implies --uvvis")
    p.add_argument("--plot-domain", choices=["energy", "wavelength", "both"], default="both", help="plot domain for UV/Vis spectra")
    p.add_argument("--plot-scale", choices=["normalized", "raw", "both"], default="normalized", help="plot normalized spectra, raw spectra, or both")
    p.add_argument("--line-shape", choices=["gaussian", "lorentzian"], default="gaussian", help="broadening line shape")
    p.add_argument("--hwhm-ev", type=float, default=0.333, help="peak half-width at half-height in eV")
    p.add_argument("--e-min", type=float, default=None, help="minimum energy for broadened spectrum in eV")
    p.add_argument("--e-max", type=float, default=None, help="maximum energy for broadened spectrum in eV")
    p.add_argument("--step-ev", type=float, default=0.005, help="energy step for broadened spectrum in eV")
    p.add_argument("--max-states-plot", type=int, default=10, help="maximum singlet states to include in comparison state-energy plot")

    p.add_argument("--write-extra-summary", action="store_true", help="write transition dipole/rotatory strength summary if available")

    p.add_argument("--excited-opt", action="append", help="Optimized excited-state output as LABEL=logfile, e.g. S1=s1_opt.log. Repeatable.")
    p.add_argument("--gs-reference", help="Ground-state optimized Gaussian output/log at the same level; used for adiabatic energies.")
    p.add_argument("--adiabatic", action="store_true", help="Compute adiabatic excitation energies from TD/TDA optimized-state outputs and --gs-reference.")
    p.add_argument("--opt-label", help="Label for positional TD/TDA Opt logfile when using --gs-reference/--adiabatic, e.g. S1.")

    p.add_argument("--json-output", default=None, help="optional JSON output path")
    p.add_argument("--force", action="store_true", help="overwrite existing output files")
    p.add_argument("--debug", action="store_true", help="print traceback on errors")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    global ALLOW_OVERWRITE
    ALLOW_OVERWRITE = bool(getattr(args, "force", False))
    try:
        if args.compare and (args.excited_opt or args.adiabatic or args.gs_reference):
            parser.error("--compare cannot be combined with --excited-opt/--adiabatic/--gs-reference.")
        if args.compare and args.logfile:
            parser.error("--compare cannot be combined with a positional logfile.")
        if args.excited_opt and args.logfile:
            parser.error("--excited-opt cannot be combined with a positional logfile; use --opt-label with positional logfile or --excited-opt LABEL=file.")
        if args.compare:
            return run_compare(args)
        if args.excited_opt or args.adiabatic or args.gs_reference:
            return run_excited_opt(args)
        if not args.logfile:
            parser.error("Provide a logfile for single-file analysis, use repeated --compare LABEL=logfile entries, or use --excited-opt LABEL=logfile.")
        return run_single(args)
    except Exception as exc:
        if getattr(args, "debug", False):
            import traceback
            traceback.print_exc()
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
