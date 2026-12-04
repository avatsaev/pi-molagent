#!/usr/bin/env python3
"""IR stick data, a broadened IR spectrum and, on request, an IR/Raman activity table and a PNG plot from one
Gaussian frequency log (.log/.out).

The log is read with gaussian-parse-output's read_text, its route with parse_route_cards. Each frequency block
gives per mode its 'Frequencies --', 'Red. masses --', 'Frc consts --', 'IR Inten --' and 'Raman Activ --' values; a
field that Gaussian printed as asterisks (the value does not fit its F12.4 field) stays in its column as an overflow
of its own mode. Frequencies are scaled by --scale-factor, or with --use-scaling-factor by the factor of the route's
method/basis in the scaling database (--scaling-db, else $GAUSSIAN_SCALING_DB, else data/vibrational_scaling.txt).
Written into the working folder: <prefix>_ir_sticks.dat, <prefix>_ir_spectrum.dat, <prefix>_ir_summary.txt, and on
request <prefix>_ir_raman_activity.txt and <prefix>_ir_spectrum.png. A user mistake: one 'ERROR: <message>' line,
exit 1.
"""

from __future__ import annotations

import argparse
import math
import os
import re
import sys
from dataclasses import dataclass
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
sys.path.insert(0, str(skill_dir("gaussian-parse-output") / "scripts"))
from parse_output import parse_route_cards, read_text  # noqa: E402  (gaussian-parse-output)

DEFAULT_SCALING_DB = os.environ.get(
    "GAUSSIAN_SCALING_DB",
    str(Path(__file__).resolve().parent.parent / "data" / "vibrational_scaling.txt"),
)
# Gaussian SCF labels prepend R/U/RO (RB3LYP, UB3LYP, RHF); the lookup uses the method without it.
SCF_METHODS = {"b3lyp", "b3pw91", "blyp", "b1b95", "pbe1pbe", "pbepbe", "m062x", "wb97xd", "mp2", "hf"}
OVERFLOW_TEXT = "************"  # Gaussian's F12.4 field of a value that does not fit (9999999.9999 at most)


class UserError(Exception):
    """A mistake in the user's input or log: printed as one ERROR line."""


@dataclass
class VibrationalMode:
    mode: int
    frequency_cm1: float
    scaled_frequency_cm1: float
    ir_intensity_km_mol: float
    reduced_mass_amu: Optional[float] = None
    force_constant_mdyne_a: Optional[float] = None
    raman_activity_a4_amu: Optional[float] = None


@dataclass
class IRResult:
    input_file: str
    route: Optional[str]
    method: Optional[str]
    basis: Optional[str]
    scale_factor: float
    scale_source: str
    line_shape: str
    hwhm_cm1: float
    x_min: float
    x_max: float
    step: float
    include_imaginary: bool
    n_modes_total: int
    n_modes_used_for_spectrum: int
    n_imaginary_modes: int
    raman_activity_available: bool
    ir_activity_threshold: float
    raman_activity_threshold: float
    output_files: Dict[str, str]
    n_raman_overflow: int = 0


def normalize_key(text: str) -> str:
    text = str(text or "").strip().lower()
    text = text.replace("ω", "w")
    text = re.sub(r"[\s_\-/]+", "", text)
    for prefix in ("ro", "r", "u"):
        if text.startswith(prefix) and len(text) > len(prefix) + 1:
            stripped = text[len(prefix):]
            if stripped in SCF_METHODS or any(stripped.startswith(k) for k in SCF_METHODS):
                text = stripped
                break
    return text


def split_aliases_respecting_parentheses(text: str) -> List[str]:
    aliases: List[str] = []
    current: List[str] = []
    depth = 0
    for ch in str(text or ""):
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


def extract_route(text: str) -> Optional[str]:
    """The route of the log's last job: the card that starts at the last line beginning with '#', read by
    gaussian-parse-output's parse_route_cards (a route Gaussian wrapped at 70 columns joined as it cut it, an archive
    line ended at its first backslash, spaces normalised); a log without such a line: the last dashed block that
    looks like a route."""
    lines = text.splitlines()
    last = next((i for i in range(len(lines) - 1, -1, -1) if lines[i].lstrip().startswith("#")), None)
    if last is not None:
        return parse_route_cards(lines[last:])[0]
    blocks = re.findall(r"-{5,}\s*\n(.*?)\n\s*-{5,}", text, flags=re.DOTALL)
    route_like = []
    for block in blocks:
        clean = " ".join(block.split())
        if "#" in clean or re.search(r"\b(Opt|Freq|SP|TD|NMR)\b", clean, re.I):
            route_like.append(clean)
    return route_like[-1] if route_like else None


def parse_method_basis(route: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """The first 'method/basis' word of the route (not SCRF=...)."""
    if not route:
        return None, None
    clean = route.replace("#P", "#").replace("#p", "#").strip()
    for token in clean.split():
        if "/" in token and not token.upper().startswith("SCRF"):
            method, basis = token.split("/", 1)
            method = method.lstrip("#").strip()
            basis = basis.strip().rstrip(",")
            if method and basis:
                return method, basis
    return None, None


def parse_float_line(line: str, label_pattern: str) -> Optional[List[float]]:
    """The numbers after '--' of a line with the label; an all-asterisk field is math.inf (an overflow), so every
    later value keeps its column."""
    if not re.search(label_pattern, line, flags=re.I):
        return None
    if "--" not in line:
        return None
    right = line.split("--", 1)[1]
    vals = []
    for tok in right.split():
        if set(tok) == {"*"}:
            vals.append(math.inf)
            continue
        try:
            vals.append(float(tok.replace("D", "E")))
        except ValueError:
            pass
    return vals


def extract_ir_modes(text: str, scale_factor: float = 1.0) -> List[VibrationalMode]:
    """Every mode of the log's frequency blocks (Frequencies, Red. masses, Frc consts, IR Inten, Raman Activ, three
    modes per block); a block is kept when it has its IR Inten line."""
    lines = text.splitlines()
    modes: List[VibrationalMode] = []
    pending_freqs: Optional[List[float]] = None
    pending_ir: Optional[List[float]] = None
    pending_red_masses: Optional[List[float]] = None
    pending_force_consts: Optional[List[float]] = None
    pending_raman: Optional[List[float]] = None
    mode_index = 1

    def flush_block() -> None:
        nonlocal mode_index, pending_freqs, pending_ir, pending_red_masses, pending_force_consts, pending_raman
        if pending_freqs is None or pending_ir is None:
            pending_freqs = None
            pending_ir = None
            pending_red_masses = None
            pending_force_consts = None
            pending_raman = None
            return
        n = min(len(pending_freqs), len(pending_ir))
        for i in range(n):
            freq = pending_freqs[i]
            modes.append(
                VibrationalMode(
                    mode=mode_index,
                    frequency_cm1=freq,
                    scaled_frequency_cm1=freq * scale_factor,
                    ir_intensity_km_mol=pending_ir[i],
                    reduced_mass_amu=(pending_red_masses[i] if pending_red_masses and i < len(pending_red_masses) else None),
                    force_constant_mdyne_a=(pending_force_consts[i] if pending_force_consts and i < len(pending_force_consts) else None),
                    raman_activity_a4_amu=(pending_raman[i] if pending_raman and i < len(pending_raman) else None),
                )
            )
            mode_index += 1
        pending_freqs = None
        pending_ir = None
        pending_red_masses = None
        pending_force_consts = None
        pending_raman = None

    for line in lines:
        freqs = parse_float_line(line, r"Frequencies\s+--")
        if freqs is not None:
            flush_block()
            pending_freqs = freqs
            pending_ir = None
            pending_red_masses = None
            pending_force_consts = None
            pending_raman = None
            continue

        if pending_freqs is None:
            continue

        red = parse_float_line(line, r"Red\.\s*masses\s+--")
        if red is not None:
            pending_red_masses = red
            continue

        frc = parse_float_line(line, r"Frc\s+consts\s+--")
        if frc is not None:
            pending_force_consts = frc
            continue

        inten = parse_float_line(line, r"IR\s+Inten\s+--")
        if inten is not None:
            pending_ir = inten
            continue

        raman = parse_float_line(line, r"Raman\s+Activ\s+--")
        if raman is not None:
            pending_raman = raman
            continue

    flush_block()
    return modes


def resolve_db_path(path_text: Optional[str]) -> Optional[Path]:
    """--scaling-db as given; without it $GAUSSIAN_SCALING_DB or the bundled file. None when it does not exist."""
    if path_text:
        candidates = [Path(path_text)]
    else:
        candidates = [Path(DEFAULT_SCALING_DB), Path(__file__).resolve().parent / DEFAULT_SCALING_DB]
    for p in candidates:
        if p.exists():
            return p
    return None


def load_scaling_db(path_text: Optional[str]) -> Tuple[Dict[Tuple[str, str], Tuple[float, str]], Optional[Path]]:
    path = resolve_db_path(path_text)
    if not path:
        return {}, None
    table: Dict[Tuple[str, str], Tuple[float, str]] = {}
    in_section = False
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_section = line.lower() == "[vibrational_scaling_factors]"
            continue
        if not in_section or "|" not in line:
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 3:
            continue
        method, basis, sf = parts[:3]
        aliases = parts[3] if len(parts) > 3 else ""
        source = parts[4] if len(parts) > 4 else path.name
        try:
            scale = float(sf)
        except ValueError:
            continue
        keys = [(method, basis)]
        for alias in split_aliases_respecting_parentheses(aliases):
            alias = alias.strip()
            if not alias:
                continue
            if "/" in alias:
                am, ab = alias.split("/", 1)
                keys.append((am.strip(), ab.strip()))
            else:
                keys.append((method, alias))
        for m, b in keys:
            table[(normalize_key(m), normalize_key(b))] = (scale, source or path.name)
    return table, path


def lookup_scale_factor(method: Optional[str], basis: Optional[str], db_path: Optional[str]) -> Tuple[Optional[float], str]:
    if not method or not basis:
        return None, "method/basis not detected from route"
    table, path = load_scaling_db(db_path)
    if path is None:
        return None, f"scaling database not found ({db_path or DEFAULT_SCALING_DB})"
    if not table:
        return None, f"scaling database has no entries ({path})"
    key = (normalize_key(method), normalize_key(basis))
    if key in table:
        scale, source = table[key]
        return scale, f"{path.name}: {source}"
    return None, f"no exact scaling-factor match for {method}/{basis} in {path.name}"


def gaussian_profile(x: float, center: float, intensity: float, hwhm: float, intensity_mode: str) -> float:
    sigma = hwhm / math.sqrt(2.0 * math.log(2.0))
    exponent = -((x - center) ** 2) / (2.0 * sigma ** 2)
    if intensity_mode == "area":
        return intensity * math.exp(exponent) / (sigma * math.sqrt(2.0 * math.pi))
    return intensity * math.exp(exponent)


def lorentzian_profile(x: float, center: float, intensity: float, hwhm: float, intensity_mode: str) -> float:
    denom = 1.0 + ((x - center) / hwhm) ** 2
    if intensity_mode == "area":
        return intensity * (hwhm / math.pi) / ((x - center) ** 2 + hwhm ** 2)
    return intensity / denom


def build_spectrum(
    modes: Sequence[VibrationalMode],
    x_min: float,
    x_max: float,
    step: float,
    hwhm: float,
    line_shape: str,
    include_imaginary: bool,
    intensity_mode: str,
) -> List[Tuple[float, float]]:
    """The grid x_min + j*step, j = 0 .. round((x_max - x_min)/step), each point the sum of every used mode's profile."""
    for name, value in (("x-min", x_min), ("x-max", x_max), ("step", step), ("HWHM", hwhm)):
        if not math.isfinite(value):
            raise UserError(f"{name} must be a finite number")
    if step <= 0:
        raise UserError("step must be positive")
    if x_max <= x_min:
        raise UserError("x-max must be larger than x-min")
    if hwhm <= 0:
        raise UserError("HWHM must be positive")

    used = [m for m in modes if include_imaginary or m.scaled_frequency_cm1 > 0]
    npoints = int(round((x_max - x_min) / step)) + 1
    out: List[Tuple[float, float]] = []
    profile = gaussian_profile if line_shape.lower() == "gaussian" else lorentzian_profile
    for j in range(npoints):
        x = x_min + j * step
        y = 0.0
        for m in used:
            y += profile(x, m.scaled_frequency_cm1, m.ir_intensity_km_mol, hwhm, intensity_mode)
        out.append((x, y))
    return out


def value_text(value: Optional[float]) -> str:
    """'' for a value the log does not print, the asterisks for an overflow, else 8 decimals."""
    if value is None:
        return ""
    return OVERFLOW_TEXT if math.isinf(value) else f"{value:.8f}"


def write_sticks(path: Path, modes: Sequence[VibrationalMode], result: IRResult) -> None:
    with path.open("w", encoding="utf-8") as f:
        f.write(f"# source_log = {result.input_file}\n")
        f.write(f"# route = {result.route or 'not_found'}\n")
        f.write(f"# method = {result.method or 'not_found'}\n")
        f.write(f"# basis = {result.basis or 'not_found'}\n")
        f.write(f"# scale_factor = {result.scale_factor}\n")
        f.write(f"# scale_source = {result.scale_source}\n")
        f.write("# columns: mode frequency_cm-1 scaled_frequency_cm-1 IR_intensity_km_mol reduced_mass_amu force_constant_mDyne_per_A raman_activity_A4_per_amu\n")
        for m in modes:
            f.write(
                f"{m.mode:6d} {m.frequency_cm1:16.8f} {m.scaled_frequency_cm1:20.8f} {m.ir_intensity_km_mol:20.8f} "
                f"{value_text(m.reduced_mass_amu):>16} "
                f"{value_text(m.force_constant_mdyne_a):>20} "
                f"{value_text(m.raman_activity_a4_amu):>20}\n"
            )


def write_spectrum(path: Path, spectrum: Sequence[Tuple[float, float]], result: IRResult) -> None:
    with path.open("w", encoding="utf-8") as f:
        f.write(f"# source_log = {result.input_file}\n")
        f.write(f"# line_shape = {result.line_shape}\n")
        f.write(f"# hwhm_cm-1 = {result.hwhm_cm1}\n")
        f.write(f"# scale_factor = {result.scale_factor}\n")
        f.write(f"# scale_source = {result.scale_source}\n")
        f.write("# columns: wavenumber_cm-1 broadened_IR_intensity\n")
        for x, y in spectrum:
            f.write(f"{x:16.8f} {y:20.10f}\n")


def classify_mode_activity(
    mode: VibrationalMode,
    ir_threshold: float,
    raman_threshold: float,
    raman_available: bool,
) -> Tuple[bool, Optional[bool], str]:
    """IR/Raman active by thresholds (strictly greater); an overflowed Raman activity is above every threshold."""
    ir_active = mode.ir_intensity_km_mol > ir_threshold
    if raman_available:
        raman_value = mode.raman_activity_a4_amu if mode.raman_activity_a4_amu is not None else 0.0
        raman_active = raman_value > raman_threshold
        if ir_active and raman_active:
            label = "IR + Raman active"
        elif ir_active:
            label = "IR active only"
        elif raman_active:
            label = "Raman active only"
        else:
            label = "inactive by thresholds"
        return ir_active, raman_active, label

    if ir_active:
        return ir_active, None, "IR active; Raman not available"
    return ir_active, None, "IR inactive by threshold; Raman not available"


def write_activity_table(
    path: Path,
    modes: Sequence[VibrationalMode],
    result: IRResult,
) -> None:
    with path.open("w", encoding="utf-8") as f:
        f.write("Gaussian vibrational activity table\n")
        f.write("# " + "=" * 70 + "\n")
        f.write(f"# source_log = {result.input_file}\n")
        f.write(f"# route = {result.route or 'not_found'}\n")
        f.write(f"# method = {result.method or 'not_found'}\n")
        f.write(f"# basis = {result.basis or 'not_found'}\n")
        f.write(f"# scale_factor = {result.scale_factor}\n")
        f.write(f"# scale_source = {result.scale_source}\n")
        f.write(f"# IR active threshold = IR_intensity_km_mol > {result.ir_activity_threshold}\n")
        f.write(f"# Raman active threshold = Raman_activity_A4_per_amu > {result.raman_activity_threshold}\n")
        if result.raman_activity_available:
            f.write("# Raman activity was found in the Gaussian output.\n")
        else:
            f.write("# Raman activity was NOT found in the Gaussian output.\n")
            f.write("# To classify Raman-active modes, run/prepare the frequency calculation with Freq=Raman.\n")
        f.write("# IR active means the vibration changes the dipole moment.\n")
        f.write("# Raman active means the vibration changes the polarizability.\n")
        f.write("# " + "-" * 70 + "\n")
        f.write(
            "# columns: mode frequency_cm-1 scaled_frequency_cm-1 "
            "IR_intensity_km_mol Raman_activity_A4_per_amu "
            "IR_active Raman_active activity_label\n"
        )
        for m in modes:
            ir_active, raman_active, label = classify_mode_activity(
                m,
                ir_threshold=result.ir_activity_threshold,
                raman_threshold=result.raman_activity_threshold,
                raman_available=result.raman_activity_available,
            )
            raman_text = "NA" if m.raman_activity_a4_amu is None else value_text(m.raman_activity_a4_amu)
            raman_active_text = "NA" if raman_active is None else ("yes" if raman_active else "no")
            f.write(
                f"{m.mode:6d} {m.frequency_cm1:16.8f} {m.scaled_frequency_cm1:20.8f} "
                f"{m.ir_intensity_km_mol:20.8f} {raman_text:>24} "
                f"{'yes' if ir_active else 'no':>9} {raman_active_text:>12} {label}\n"
            )


def write_summary(path: Path, result: IRResult, modes: Sequence[VibrationalMode]) -> None:
    max_int = max((m.ir_intensity_km_mol for m in modes), default=0.0)
    with path.open("w", encoding="utf-8") as f:
        f.write("Gaussian IR spectrum summary\n")
        f.write("=" * 72 + "\n")
        f.write(f"Input file                 : {result.input_file}\n")
        f.write(f"Route                      : {result.route or 'not found'}\n")
        f.write(f"Method                     : {result.method or 'not found'}\n")
        f.write(f"Basis                      : {result.basis or 'not found'}\n")
        f.write(f"Scale factor               : {result.scale_factor}\n")
        f.write(f"Scale source               : {result.scale_source}\n")
        f.write(f"Line shape                 : {result.line_shape}\n")
        f.write(f"Peak HWHM                  : {result.hwhm_cm1:.6g} cm^-1\n")
        f.write(f"Spectrum range             : {result.x_min:.6g} to {result.x_max:.6g} cm^-1\n")
        f.write(f"Spectrum step              : {result.step:.6g} cm^-1\n")
        f.write(f"Total modes parsed         : {result.n_modes_total}\n")
        f.write(f"Modes used for spectrum    : {result.n_modes_used_for_spectrum}\n")
        f.write(f"Imaginary modes            : {result.n_imaginary_modes}\n")
        f.write(f"Maximum stick intensity    : {max_int:.8g} km/mol\n")
        f.write(f"Raman activity available   : {'yes' if result.raman_activity_available else 'no'}\n")
        f.write(f"IR activity threshold      : {result.ir_activity_threshold:.8g} km/mol\n")
        f.write(f"Raman activity threshold   : {result.raman_activity_threshold:.8g} A^4/amu\n")
        f.write("\nSaved files\n")
        f.write("-" * 72 + "\n")
        for label, fname in result.output_files.items():
            f.write(f"- {label}: {fname}\n")
        f.write("\nNotes\n")
        f.write("-" * 72 + "\n")
        f.write("- Frequencies are harmonic Gaussian frequencies unless the input job was anharmonic.\n")
        f.write("- IR intensities are read from Gaussian 'IR Inten --' lines in km/mol.\n")
        f.write("- Raman activities are read from Gaussian 'Raman Activ --' lines when present.\n")
        if not result.raman_activity_available:
            f.write("- Raman activities were not found. For Raman-active mode classification, prepare/run the frequency job with Freq=Raman.\n")
        if result.n_raman_overflow:
            f.write(f"- {result.n_raman_overflow} Raman activities are printed by Gaussian as {OVERFLOW_TEXT} (above 9999999.9999 A^4/amu): "
                    f"written as {OVERFLOW_TEXT}, counted as Raman active.\n")
        f.write("- The broadened spectrum is a plotting reconstruction from discrete stick data.\n")
        if result.scale_factor == 1.0:
            f.write("- No vibrational scaling factor was applied.\n")
        else:
            f.write("- Scaled frequencies = scale_factor * Gaussian frequency.\n")
        if result.n_imaginary_modes:
            f.write("- Imaginary/negative frequencies are excluded from the plotted spectrum unless --include-imaginary is used.\n")


def maybe_plot(path: Path, spectrum: Sequence[Tuple[float, float]]) -> Optional[str]:
    """The PNG of the spectrum; None (no file) when matplotlib does not import."""
    try:
        import matplotlib.pyplot as plt  # type: ignore
    except Exception:
        return None
    xs = [p[0] for p in spectrum]
    ys = [p[1] for p in spectrum]
    plt.figure(figsize=(8, 5))
    plt.plot(xs, ys)
    plt.xlabel("Wavenumber (cm$^{-1}$)")
    plt.ylabel("IR intensity (arb. units)")
    plt.tight_layout()
    plt.savefig(path, dpi=200)
    plt.close()
    return str(path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(allow_abbrev=False, description="Generate IR stick and broadened spectrum data from Gaussian frequency output.")
    parser.add_argument("logfile", help="Gaussian .log/.out file containing a frequency calculation")
    parser.add_argument("--output-prefix", default=None, help="Output prefix. Default: input basename without extension")
    parser.add_argument("--scaling-db", default=None,
                        help="Vibrational scaling-factor database. Default: $GAUSSIAN_SCALING_DB, else data/vibrational_scaling.txt of this skill")
    parser.add_argument("--use-scaling-factor", action="store_true", help="Look up the scale factor of the route's method/basis in the scaling database")
    parser.add_argument("--scale-factor", type=float, default=None, help="Explicit frequency scale factor, overrides database lookup")
    parser.add_argument("--line-shape", choices=["gaussian", "lorentzian"], default="gaussian", help="Broadening line shape")
    parser.add_argument("--hwhm", type=float, default=4.0, help="Half width at half height in cm^-1; default 4.0")
    parser.add_argument("--fwhm", type=float, default=None, help="Full width at half maximum in cm^-1; overrides --hwhm by using hwhm=fwhm/2")
    parser.add_argument("--x-min", type=float, default=0.0, help="Minimum wavenumber for spectrum grid")
    parser.add_argument("--x-max", type=float, default=4000.0, help="Maximum wavenumber for spectrum grid")
    parser.add_argument("--step", type=float, default=1.0, help="Grid spacing in cm^-1")
    parser.add_argument("--include-imaginary", action="store_true", help="Include negative/imaginary frequencies in broadened spectrum")
    parser.add_argument("--intensity-mode", choices=["height", "area"], default="height", help="Treat IR intensities as peak heights or areas")
    parser.add_argument("--write-activity-table", action="store_true", help="Also write <base>_ir_raman_activity.txt with mode-by-mode IR/Raman activity classification")
    parser.add_argument("--ir-threshold", type=float, default=1.0, help="IR active threshold in km/mol; active if IR intensity is greater than this value")
    parser.add_argument("--raman-threshold", type=float, default=1.0, help="Raman active threshold in A^4/amu; active if Raman activity is greater than this value")
    parser.add_argument("--plot", action="store_true", help="Also write a PNG plot if matplotlib is available")
    return parser


def run(args: argparse.Namespace) -> int:
    log_path = Path(args.logfile)
    if not log_path.exists():
        raise UserError(f"Input file not found: {log_path}")
    for name, value in (("scale factor", args.scale_factor), ("IR threshold", args.ir_threshold), ("Raman threshold", args.raman_threshold)):
        if value is not None and not math.isfinite(value):
            raise UserError(f"{name} must be a finite number")
    text = read_text(log_path)
    route = extract_route(text)
    method, basis = parse_method_basis(route)

    if args.scale_factor is not None:
        scale = float(args.scale_factor)
        scale_source = "user-provided --scale-factor"
    elif args.use_scaling_factor:
        found, source = lookup_scale_factor(method, basis, args.scaling_db)
        if found is None:
            scale = 1.0
            scale_source = source + "; no scaling applied"
        else:
            scale = float(found)
            scale_source = source
    else:
        scale = 1.0
        scale_source = "no scaling requested"

    modes = extract_ir_modes(text, scale_factor=scale)
    if not modes:
        raise UserError("No frequency/IR intensity blocks were found. Make sure this is a Gaussian Freq output with IR intensities.")
    unreadable = [str(m.mode) for m in modes if math.isinf(m.frequency_cm1) or math.isinf(m.ir_intensity_km_mol)]
    if unreadable:
        raise UserError(f"Gaussian printed {OVERFLOW_TEXT} for the frequency or IR intensity of mode {', '.join(unreadable)}: "
                        "the value does not fit its field, so no IR spectrum can be built from this log.")

    hwhm = args.fwhm / 2.0 if args.fwhm is not None else args.hwhm
    used_modes = [m for m in modes if args.include_imaginary or m.scaled_frequency_cm1 > 0]
    spectrum = build_spectrum(
        modes=modes,
        x_min=args.x_min,
        x_max=args.x_max,
        step=args.step,
        hwhm=hwhm,
        line_shape=args.line_shape,
        include_imaginary=args.include_imaginary,
        intensity_mode=args.intensity_mode,
    )

    prefix = args.output_prefix or log_path.with_suffix("").name
    sticks_path = Path(f"{prefix}_ir_sticks.dat")
    spectrum_path = Path(f"{prefix}_ir_spectrum.dat")
    summary_path = Path(f"{prefix}_ir_summary.txt")

    output_files: Dict[str, str] = {
        "IR stick data": str(sticks_path),
        "broadened IR spectrum data": str(spectrum_path),
        "IR summary": str(summary_path),
    }
    activity_path = Path(f"{prefix}_ir_raman_activity.txt")
    if args.write_activity_table:
        output_files["IR/Raman activity table"] = str(activity_path)

    if args.plot:
        png_path = Path(f"{prefix}_ir_spectrum.png")
        plotted = maybe_plot(png_path, spectrum)
        if plotted:
            output_files["IR plot"] = plotted

    result = IRResult(
        input_file=str(log_path),
        route=route,
        method=method,
        basis=basis,
        scale_factor=scale,
        scale_source=scale_source,
        line_shape=args.line_shape,
        hwhm_cm1=hwhm,
        x_min=args.x_min,
        x_max=args.x_max,
        step=args.step,
        include_imaginary=args.include_imaginary,
        n_modes_total=len(modes),
        n_modes_used_for_spectrum=len(used_modes),
        n_imaginary_modes=sum(1 for m in modes if m.frequency_cm1 < 0),
        raman_activity_available=any(m.raman_activity_a4_amu is not None for m in modes),
        ir_activity_threshold=float(args.ir_threshold),
        raman_activity_threshold=float(args.raman_threshold),
        output_files=output_files,
        n_raman_overflow=sum(1 for m in modes if m.raman_activity_a4_amu is not None and math.isinf(m.raman_activity_a4_amu)),
    )

    write_sticks(sticks_path, modes, result)
    write_spectrum(spectrum_path, spectrum, result)
    if args.write_activity_table:
        write_activity_table(activity_path, modes, result)
    write_summary(summary_path, result, modes)

    print("Gaussian IR spectrum files written")
    print("=" * 72)
    print(f"Input        : {log_path}")
    print(f"Method/basis : {method or 'not found'}/{basis or 'not found'}")
    print(f"Scale factor : {scale} ({scale_source})")
    print(f"Modes parsed : {len(modes)}")
    print(f"Imaginary    : {result.n_imaginary_modes}")
    if result.n_raman_overflow:
        print(f"Overflow     : {result.n_raman_overflow} Raman activities printed as {OVERFLOW_TEXT} by Gaussian (above 9999999.9999 A^4/amu)")
    print("Saved files:")
    for label, fname in output_files.items():
        print(f"- {label}: {fname}")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except (UserError, OSError, OverflowError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:
        raise SystemExit(1)
