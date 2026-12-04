#!/usr/bin/env python3
"""scan_analysis.py -- the profile of finished Gaussian scans: gaussian-scan's manifest and logs, or one scan log.
Energy table, convergence report and summary (minimum, maximum, barrier); optionally plots, xyz geometries,
thermochemistry and counterpoise tables, a comparison of scans, an interaction-energy curve. A point that cannot be
read keeps its row, its missing values NA. It never runs Gaussian.

The SCF energies, termination, optimization flags, frequencies, thermochemistry and the counterpoise corrected energy
and BSSE of a log are read by gaussian-parse-output, every geometry by molio (as given: Input, else Z-Matrix, else
Standard orientation); the scan's own parts here: the points of a one-log scan, its scan line, frequency blocks per
point, the full system's SCF energies of a counterpoise job with their lines (not its fragments'), each point's
counterpoise values and raw interaction energy. A counterpoise scan's profile (relative energies, minimum, maximum,
barrier) is its corrected energy; E_Ha stays the full system's SCF energy."""

from __future__ import annotations

import argparse
import bisect
import json
import math
import re
import sys
import traceback
from dataclasses import dataclass, asdict, field
from itertools import combinations
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

HARTREE_TO_EV = 27.211386245988
HARTREE_TO_KCAL = 627.5094740631
HARTREE_TO_KJ = 2625.499638
EV_NM = 1239.8419843320026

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
from molio import elements, fmt_qc, fmt_xyz  # noqa: E402
from molio.model import Atom as MolioAtom, Structure  # noqa: E402
import parse_output  # noqa: E402  (gaussian-parse-output: the values of a log)


@dataclass
class Atom:
    symbol: str
    x: float
    y: float
    z: float
    index: int = 0


@dataclass
class PointResult:
    scan_index: int
    coordinate_value: Optional[float]
    requested_coordinate: Optional[float]
    actual_coordinate: Optional[float]
    input_file: str
    output_file: str
    output_found: bool
    normal_termination: bool
    scf_energy_hartree: Optional[float]
    relative_hartree: Optional[float] = None
    relative_eV: Optional[float] = None
    relative_kcalmol: Optional[float] = None
    relative_kJmol: Optional[float] = None
    zpe_corrected_hartree: Optional[float] = None
    enthalpy_hartree: Optional[float] = None
    gibbs_hartree: Optional[float] = None
    cp_raw_hartree: Optional[float] = None
    cp_corrected_hartree: Optional[float] = None
    bsse_hartree: Optional[float] = None
    n_imaginary: Optional[int] = None
    lowest_frequency_cm1: Optional[float] = None
    converged_opt: Optional[bool] = None
    counterpoise: bool = False  # the log is a counterpoise job: it prints 'Counterpoise: doing ...' lines
    final_geometry: List[Atom] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


@dataclass
class ScanDataset:
    label: str
    source: str
    scan_mode: str
    manifest: Dict[str, object]
    points: List[PointResult]
    notes: List[str] = field(default_factory=list)
    energy_attr: str = "scf_energy_hartree"  # the profile's energy; a counterpoise scan: cp_corrected_hartree


def sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name).strip())
    return cleaned.strip("_") or "scan"


def fmt(value: Optional[float], digits: int = 8) -> str:
    if value is None or (isinstance(value, float) and (math.isnan(value) or math.isinf(value))):
        return "NA"
    return f"{value:.{digits}f}"


def ensure_can_write(path: Path, force: bool) -> None:
    if path.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite existing file {path}. Use --force to overwrite.")


ORIENTATIONS = ("Input orientation:", "Z-Matrix orientation:", "Standard orientation:")


def geometry_frame(text: str, frame: int) -> List[Atom]:
    """Geometry `frame` (1-based, -1 the last) of a Gaussian output as molio reads it: the Input orientation
    blocks, else the Z-Matrix, else the Standard orientation blocks. [] when the output has none."""
    try:
        s = fmt_qc.read_gaussian_output(text, frame)
    except ValueError:
        return []
    return [Atom(a.el, a.x, a.y, a.z, k) for k, a in enumerate(s.atoms, 1)]


def final_geometry_from_text(text: str) -> List[Atom]:
    return geometry_frame(text, -1)


def parse_completed_scan_point_geometries(text: str) -> List[List[Atom]]:
    """The latest geometry before each optimized scan point.

    Gaussian relaxed scans are written as one long output containing many optimization subjobs; the
    geometry of a scan point is the latest orientation block (of the kind molio reads) before its
    "Optimization completed" marker (the wording after it varies)."""
    lines = text.split("\n")
    starts: Dict[str, List[int]] = {k: [] for k in ORIENTATIONS}
    marks: List[int] = []
    for i, line in enumerate(lines):
        t = line.strip()
        if t in starts:
            starts[t].append(i)
        elif "Optimization completed" in line:
            marks.append(i)
    kind = next((k for k in ORIENTATIONS if starts[k]), None)
    if kind is None:
        return []
    frames: Dict[int, List[Atom]] = {}
    geometries: List[List[Atom]] = []
    for m in marks:
        n = bisect.bisect_left(starts[kind], m)
        if n:
            if n not in frames:
                frames[n] = geometry_frame(text, n)
            geometries.append(frames[n])
    return geometries


_SCAN_LINE = re.compile(r"^\s*([BADL])\s+((?:\d+\s+){2,4})S\s+(\d+)\s+([-+]?\d*\.?\d+(?:[DEde][-+]?\d+)?)", re.M)


def scan_coordinate_values(text: str, n_points: int) -> Optional[List[float]]:
    """The requested coordinate of each point of a relaxed ModRedundant scan: the start value Gaussian prints
    for the first scanned coordinate (Initial Parameters, "Scan") plus i times the step of its S line. None
    when the log has no such S line or no start value."""
    sec = text.find("ModRedundant input section has been read")
    if sec < 0:
        return None
    m = _SCAN_LINE.search(text, sec)
    if not m:
        return None
    kind, atoms, step = m.group(1), [int(x) for x in m.group(2).split()], float(m.group(4).replace("D", "E"))
    name = {"B": "R", "A": "A", "D": "D", "L": "L"}[kind]
    start = re.search(r"!\s*\S+\s+%s\(%s\)\s+([-+]?\d+\.\d+)\s+Scan\s" % (name, ",".join(map(str, atoms))), text)
    if not start:
        return None
    return [float(start.group(1)) + i * step for i in range(n_points)]


def parse_scf_energies(text: str) -> List[float]:
    """Every SCF energy of a log, in order (gaussian-parse-output)."""
    return [d["energy_hartree"] for d in parse_output.parse_scf_energies(text)]


def system_scf_energies(lines: Sequence[str]) -> List[Tuple[int, float]]:
    """(line index, energy) of every SCF energy of the whole system, in order. A counterpoise job prints one SCF
    energy after 'Counterpoise: doing full-system calculation.', then one per fragment calculation ('Counterpoise:
    doing calculation for fragment ...'): the fragments' are left out, up to the 'Counterpoise corrected energy' line
    or the next job step. A log without counterpoise: every SCF energy. (gaussian-parse-output's system_scf_energies
    gives no line, and leaves out every SCF energy after a fragment calculation up to the next full-system one, also
    those of a later job without counterpoise.)"""
    out: List[Tuple[int, float]] = []
    fragment = False
    for i, ln in enumerate(lines):
        if "Counterpoise: doing" in ln:
            fragment = "doing full-system calculation" not in ln  # a fragment's line names 'the basis set of the full-system'
        elif "Counterpoise corrected energy" in ln or "Proceeding to internal job step" in ln or "Entering Gaussian System" in ln:
            fragment = False
        elif "SCF Done" in ln and not fragment:
            out.extend((i, e) for e in parse_scf_energies(ln))
    return out


def stationary_point_lines(lines: Sequence[str]) -> List[Tuple[int, float]]:
    """(line index, energy) of the last system SCF energy before each optimization marker ('Optimization completed',
    'Stationary point found') of a one-log scan, an energy used by two markers counted once."""
    energies = system_scf_energies(lines)
    if not energies:
        return []
    starts = [i for i, _ in energies]
    out: List[Tuple[int, float]] = []
    last_line_used: Optional[int] = None
    for si in (i for i, ln in enumerate(lines) if re.search(r"Stationary point found|Optimization completed", ln, re.I)):
        k = bisect.bisect_left(starts, si)
        if k:
            line_no, e = energies[k - 1]
            if last_line_used == line_no:
                continue
            out.append((line_no, e))
            last_line_used = line_no
    return out


def parse_stationary_point_energies(text: str) -> List[float]:
    """The energies of stationary_point_lines."""
    return [e for _, e in stationary_point_lines(text.splitlines())]


NO_COUNTERPOISE: Dict[str, Optional[float]] = {"cp_corrected_hartree": None, "bsse_hartree": None, "raw_hartree": None}
_FRAGMENT_STEP = re.compile(r"Counterpoise: doing calculation for fragment\s+(\d+) using the basis set of the (fragment|full-system)")


def raw_interaction(lines: Sequence[str], energy: float, corrected: Optional[float]) -> Optional[float]:
    """The raw (uncorrected) interaction energy of a counterpoise step from its printed SCF energies: energy, the full
    system's, minus the fragments' in their own basis (the last SCF energy after each 'Counterpoise: doing calculation
    for fragment N using the basis set of the fragment.' line). None unless every fragment has its energies in both
    bases and Gaussian's corrected energy is built from these SCF energies (energy + the sum of own minus full-basis
    fragment energies, within 1e-6 Ha): a post-SCF job (MP2, CCSD, ...) prints its counterpoise energies at that
    level, from energies that are no SCF energies."""
    found: Dict[str, Dict[int, Optional[float]]] = {"fragment": {}, "full-system": {}}
    current: Optional[Tuple[str, int]] = None
    for ln in lines:
        m = _FRAGMENT_STEP.search(ln)
        if m:
            current = (m.group(2), int(m.group(1)))
            found[current[0]].setdefault(current[1], None)
        elif "SCF Done" in ln and current:
            energies = parse_scf_energies(ln)
            if energies:
                found[current[0]][current[1]] = energies[-1]
    own, full_basis = found["fragment"], found["full-system"]
    if corrected is None or not own or set(own) != set(full_basis) or None in own.values() or None in full_basis.values():
        return None
    if abs(energy + sum(own[k] - full_basis[k] for k in own) - corrected) > 1e-6:
        return None
    return energy - sum(own.values())


def last_counterpoise(lines: Sequence[str], energy_at: Sequence[Tuple[int, float]]) -> Dict[str, Optional[float]]:
    """The counterpoise values of a point's log: the last corrected energy and BSSE it prints (gaussian-parse-output's
    parse_counterpoise, the last pair), and the raw interaction energy of their step (raw_interaction, from the last
    system SCF energy of energy_at before them)."""
    pairs = parse_output.parse_counterpoise("\n".join(lines))
    if not pairs:
        return NO_COUNTERPOISE
    corrected = pairs[-1]["corrected_energy_hartree"]
    end = max(i for i, ln in enumerate(lines) if "Counterpoise corrected energy" in ln)
    before = [(i, e) for i, e in energy_at if i < end]
    raw = raw_interaction(lines[before[-1][0]:end + 1], before[-1][1], corrected) if before else None
    return {"cp_corrected_hartree": corrected, "bsse_hartree": pairs[-1]["bsse_hartree"], "raw_hartree": raw}


def counterpoise_values(lines: Sequence[str], energy_at: Sequence[Tuple[int, float]]) -> List[Dict[str, Optional[float]]]:
    """The counterpoise values of each system SCF energy (line index, energy) of energy_at, from the lines after it up
    to the next system SCF energy (a counterpoise job prints them after its fragment calculations): the corrected
    energy and the BSSE (gaussian-parse-output's parse_counterpoise, the last pair) and the raw interaction energy
    (raw_interaction); None where the log prints none."""
    starts = [i for i, _ in system_scf_energies(lines)]
    out = []
    for line_no, energy in energy_at:
        k = bisect.bisect_right(starts, line_no)
        window = lines[line_no:starts[k] if k < len(starts) else len(lines)]
        pairs = parse_output.parse_counterpoise("\n".join(window))
        corrected = pairs[-1]["corrected_energy_hartree"] if pairs else None
        out.append({"cp_corrected_hartree": corrected, "bsse_hartree": pairs[-1]["bsse_hartree"] if pairs else None,
                    "raw_hartree": raw_interaction(window, energy, corrected)})
    return out


def parse_thermochemistry(text: str) -> Dict[str, Optional[float]]:
    """The last thermochemistry totals of a log (gaussian-parse-output); None when absent."""
    t = parse_output.parse_thermochemistry(text)
    return {"zpe_total": t.get("sum_electronic_zero_point_hartree"),
            "enthalpy_total": t.get("sum_electronic_thermal_enthalpy_hartree"),
            "gibbs_total": t.get("sum_electronic_thermal_free_energy_hartree")}


def parse_frequencies(text: str) -> Tuple[int, Optional[float]]:
    """The number of imaginary frequencies and the lowest one of every 'Frequencies --' line (gaussian-parse-output)."""
    freqs = parse_output.parse_frequencies(text)["frequencies_cm-1"]
    if not freqs:
        return 0, None
    return sum(1 for f in freqs if f < 0.0), min(freqs)


def ended_normally(text: str) -> bool:
    """The log's last job step ended with Normal termination (gaussian-parse-output's parse_termination)."""
    return parse_output.parse_termination(text) == "normal_termination"


def optimization_converged(text: str) -> Optional[bool]:
    """True: an optimization completed (gaussian-parse-output's parse_optimization); False: it stopped, the job ended
    in error or the SCF failed; None: no optimization in the log."""
    opt = parse_output.parse_optimization(text)
    if opt["optimization_completed"] or opt["stationary_point_found"]:
        return True
    if re.search(r"Optimization stopped|Error termination|Convergence failure", text, flags=re.I):
        return False
    return None


def parse_frequency_blocks(text: str) -> List[Tuple[int, Optional[float]]]:
    """Best-effort frequency block parser.

    A single Gaussian frequency calculation prints many "Frequencies --" lines.
    For Opt Freq scan logs, multiple frequency calculations may appear. We group
    frequency lines into a block ending at the following thermochemistry section
    such as "Zero-point correction". If no thermochemistry marker exists, all
    frequencies are returned as one block.

    Limitation: Gaussian restart/failed Opt+Freq logs can contain multiple
    frequency calculations without a clean thermochemistry boundary. In that
    case, blocks may be merged. The caller therefore treats frequency-to-point
    mapping as best-effort and warns when the number of frequency blocks does not
    match the number of scan energies.
    """
    blocks: List[List[float]] = []
    current: List[float] = []
    saw_freq = False
    for line in text.splitlines():
        m = re.search(r"Frequencies --\s+(.+)$", line)
        if m:
            saw_freq = True
            for tok in m.group(1).split():
                try:
                    current.append(float(tok))
                except Exception:
                    pass
            continue
        if saw_freq and re.search(r"Zero-point correction|Thermal correction to Energy|Sum of electronic and", line, re.I):
            if current:
                blocks.append(current)
            current = []
            saw_freq = False
    if current:
        blocks.append(current)
    out: List[Tuple[int, Optional[float]]] = []
    for freqs in blocks:
        if freqs:
            out.append((sum(1 for f in freqs if f < 0.0), min(freqs)))
    return out

def parse_gaussian_point(path: Path, scan_index: int, coordinate_value: Optional[float], input_file: str) -> PointResult:
    if not path.exists():
        return PointResult(scan_index, coordinate_value, coordinate_value, None, input_file, str(path), False, False, None, warnings=["Output file not found."])
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    energy_at = system_scf_energies(lines)
    scfs = [e for _, e in energy_at]
    thermo = parse_thermochemistry(text)
    n_imag, lowest_freq = parse_frequencies(text)
    cp = last_counterpoise(lines, energy_at) if "Counterpoise" in text else NO_COUNTERPOISE
    geom = final_geometry_from_text(text)
    warnings: List[str] = []
    if not scfs:
        warnings.append("No SCF energy found.")
    if not geom:
        warnings.append("No final geometry found.")
    normal = ended_normally(text)
    opt_conv = optimization_converged(text)
    return PointResult(
        scan_index=scan_index,
        coordinate_value=coordinate_value,
        requested_coordinate=coordinate_value,
        actual_coordinate=None,
        input_file=input_file,
        output_file=str(path),
        output_found=True,
        normal_termination=normal,
        scf_energy_hartree=scfs[-1] if scfs else None,
        zpe_corrected_hartree=thermo["zpe_total"],
        enthalpy_hartree=thermo["enthalpy_total"],
        gibbs_hartree=thermo["gibbs_total"],
        cp_raw_hartree=cp["raw_hartree"],
        cp_corrected_hartree=cp["cp_corrected_hartree"],
        bsse_hartree=cp["bsse_hartree"],
        n_imaginary=n_imag,
        lowest_frequency_cm1=lowest_freq,
        converged_opt=opt_conv,
        counterpoise="Counterpoise: doing" in text,
        final_geometry=geom,
        warnings=warnings,
    )


def parse_single_gaussian_scan_log(log_path: Path, manifest: Dict[str, object], coord_values: List[Optional[float]]) -> List[PointResult]:
    """Best-effort parser for one Gaussian scan log.

    Prefer stationary-point energies for relaxed scans.  If those are absent,
    fall back to all SCF energies and warn that they may include intermediate
    optimization steps.  Frequency data are assigned per point only when the
    number of parsed frequency calculations matches the number of parsed scan
    energies.  Otherwise only the final point receives the final/global frequency
    data and earlier points are marked NA with a warning.
    """
    if not log_path.exists():
        return [parse_gaussian_point(log_path, 0, coord_values[0] if coord_values else None, str(log_path.with_suffix(".com")))]
    text = log_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    stationary_at = stationary_point_lines(lines)
    stationary = [e for _, e in stationary_at]
    energy_at = stationary_at or system_scf_energies(lines)
    energies = [e for _, e in energy_at]
    cps = counterpoise_values(lines, energy_at) if "Counterpoise" in text else [NO_COUNTERPOISE] * len(energies)
    normal = ended_normally(text)
    geom = final_geometry_from_text(text)
    point_geometries = parse_completed_scan_point_geometries(text)
    freq_blocks = parse_frequency_blocks(text)
    global_n_imag, global_lowest = parse_frequencies(text)
    points: List[PointResult] = []
    if not energies:
        return [parse_gaussian_point(log_path, 0, coord_values[0] if coord_values else None, str(log_path.with_suffix(".com")))]

    if not stationary:
        common_warn = "Using all SCF energies as fallback; for relaxed scans this may include intermediate optimization steps."
    else:
        common_warn = ""

    freq_mode = "none"
    if freq_blocks and len(freq_blocks) == len(energies):
        freq_mode = "per-point"
    elif freq_blocks or global_lowest is not None:
        freq_mode = "final-only"

    scanned = scan_coordinate_values(text, len(energies))
    for idx, e in enumerate(energies):
        if scanned and (idx >= len(coord_values) or coord_values[idx] is None):
            cv = scanned[idx]
        else:
            cv = coord_values[idx] if idx < len(coord_values) else float(idx)
        warn: List[str] = []
        if common_warn:
            warn.append(common_warn)
        n_imag: Optional[int] = None
        lowest: Optional[float] = None
        if freq_mode == "per-point":
            n_imag, lowest = freq_blocks[idx]
        elif freq_mode == "final-only":
            if idx == len(energies) - 1:
                n_imag, lowest = global_n_imag, global_lowest
                warn.append("Frequency data could not be mapped cleanly to every scan point; final/global frequency data are assigned only to this final point.")
            else:
                warn.append("Frequency data could not be mapped cleanly to this scan point; n_imaginary is NA, not zero.")
        if idx < len(point_geometries):
            point_geom = point_geometries[idx]
        elif idx == len(energies) - 1:
            point_geom = geom
            warn.append("Per-point geometry was not found for this scan point; using final log geometry as fallback.")
        else:
            point_geom = []
            warn.append("Per-point geometry was not found for this scan point; geometry extraction is unavailable for this point.")
        points.append(PointResult(
            scan_index=idx,
            coordinate_value=cv,
            requested_coordinate=cv,
            actual_coordinate=None,
            input_file=str(log_path.with_suffix(".com")),
            output_file=str(log_path),
            output_found=True,
            normal_termination=normal,
            scf_energy_hartree=e,
            cp_raw_hartree=cps[idx]["raw_hartree"],
            cp_corrected_hartree=cps[idx]["cp_corrected_hartree"],
            bsse_hartree=cps[idx]["bsse_hartree"],
            n_imaginary=n_imag,
            lowest_frequency_cm1=lowest,
            converged_opt=True if stationary else None,
            counterpoise="Counterpoise: doing" in text,
            final_geometry=point_geom,
            warnings=warn,
        ))
    return points

def find_output_path(manifest_path: Optional[Path], expected: str, input_file: str) -> Path:
    candidates: List[Path] = []
    exp = Path(expected)
    inp = Path(input_file)
    if exp.is_absolute():
        candidates.append(exp)
    else:
        if manifest_path:
            candidates.append(manifest_path.parent / exp)
        candidates.append(exp)
    if inp.suffix:
        candidates.append(inp.with_suffix(".log"))
        candidates.append(inp.with_suffix(".out"))
    for c in candidates:
        if c.exists():
            return c
    return candidates[0] if candidates else exp


def load_manifest_or_log(path: Path) -> Dict[str, object]:
    if path.suffix.lower() == ".json":
        return json.loads(path.read_text(encoding="utf-8"))
    return {"workflow": "direct_log", "scan_mode": "unknown", "input_source": str(path), "jobs": [{"scan_index": 0, "coordinate_value": None, "input_file": str(path.with_suffix('.com')), "expected_output_file": str(path), "route": ""}], "fragments": [], "scan_lines": [], "notes": []}


def coordinates_from_manifest(manifest: Dict[str, object]) -> List[Optional[float]]:
    jobs = manifest.get("jobs", []) or []
    vals = []
    for job in jobs:
        if isinstance(job, dict):
            vals.append(job.get("coordinate_value"))
    return vals


def duplicate_scan_indices(points: Sequence[PointResult]) -> List[int]:
    seen = set()
    dup = []
    for p in points:
        if p.scan_index in seen and p.scan_index not in dup:
            dup.append(p.scan_index)
        seen.add(p.scan_index)
    return sorted(dup)


def analyze_scan(path: Path, label: Optional[str] = None, reference: str = "minimum", reference_point: Optional[int] = None) -> ScanDataset:
    manifest = load_manifest_or_log(path)
    jobs = manifest.get("jobs", []) or []
    scan_mode = str(manifest.get("scan_mode", "unknown"))
    source = str(path)
    dataset_label = label or sanitize_name(path.stem.replace("_scan_manifest", ""))
    notes = [str(x) for x in manifest.get("notes", []) or []]
    points: List[PointResult] = []
    if path.suffix.lower() in {".log", ".out"}:
        points = parse_single_gaussian_scan_log(path, manifest, [])
    elif len(jobs) == 1 and path.suffix.lower() == ".json" and scan_mode in {"relaxed", "rigid-gaussian", "gic-relaxed", "auto-gic-relaxed"}:
        job = jobs[0]
        if isinstance(job, dict):
            out = find_output_path(path, str(job.get("expected_output_file", "")), str(job.get("input_file", "")))
            coord_values = coordinates_from_manifest(manifest)
            points = parse_single_gaussian_scan_log(out, manifest, coord_values)
    else:
        for idx, job in enumerate(jobs):
            if not isinstance(job, dict):
                continue
            scan_index = int(job.get("scan_index", idx))
            coordinate_value = job.get("coordinate_value")
            try:
                cv = float(coordinate_value) if coordinate_value is not None else None
            except Exception:
                cv = None
            out = find_output_path(path if path.suffix.lower() == ".json" else None, str(job.get("expected_output_file", "")), str(job.get("input_file", "")))
            points.append(parse_gaussian_point(out, scan_index, cv, str(job.get("input_file", ""))))
    if not points and path.suffix.lower() in {".log", ".out"}:
        points = [parse_gaussian_point(path, 0, None, str(path.with_suffix(".com")))]
    dups = duplicate_scan_indices(points)
    if dups:
        notes.append("Duplicate scan_index value(s) found: " + ", ".join(str(x) for x in dups) + ". Alignment tables use scan_index, so duplicate indices should be fixed in the manifest/output set.")
    attr = profile_energy(points)
    if attr == "cp_corrected_hartree":
        for p in points:
            if p.scf_energy_hartree is not None and p.cp_corrected_hartree is None:
                p.warnings.append("No counterpoise corrected energy found; this point has no relative energy (a counterpoise "
                                  "scan's profile uses the corrected energy).")
    rel_note = compute_relative_energies(points, energy_attr=attr, reference=reference, reference_point=reference_point)
    if rel_note:
        notes.append(rel_note)
    return ScanDataset(dataset_label, source, scan_mode, manifest, sorted(points, key=lambda p: p.scan_index), notes, attr)


def profile_energy(points: Sequence[PointResult]) -> str:
    """The energy of a scan's profile (relative energies, minimum, maximum, barrier): a counterpoise scan (a point's log
    is a counterpoise job) uses each point's counterpoise-corrected energy, the surface Gaussian optimizes a
    counterpoise job on; any other scan its SCF energy (E_Ha)."""
    return "cp_corrected_hartree" if any(p.counterpoise for p in points) else "scf_energy_hartree"


def profile_comment(datasets: Sequence[ScanDataset]) -> List[str]:
    """The table comment naming the counterpoise scans among datasets, whose relative energies are from the
    counterpoise-corrected energy; none without one."""
    labels = [ds.label for ds in datasets if ds.energy_attr == "cp_corrected_hartree"]
    if not labels:
        return []
    return [f"relE of {', '.join(labels)}: from the counterpoise-corrected energy (counterpoise scans), not from the full "
            f"system's SCF energy E_Ha"]


def compute_relative_energies(
    points: List[PointResult],
    energy_attr: str = "scf_energy_hartree",
    reference: str = "minimum",
    reference_point: Optional[int] = None,
) -> Optional[str]:
    if reference == "none":
        return None

    valid_pairs = [(p.scan_index, getattr(p, energy_attr)) for p in points if getattr(p, energy_attr) is not None]
    if not valid_pairs:
        return "No valid energies found; relative energies could not be computed."

    note: Optional[str] = None
    if reference == "first":
        e0 = valid_pairs[0][1]
    elif reference == "point":
        if reference_point is None:
            e0 = min(e for _, e in valid_pairs)
            note = "Reference mode 'point' was requested but no reference point was provided; fell back to minimum."
        else:
            matches = [e for idx, e in valid_pairs if idx == reference_point]
            if not matches:
                e0 = min(e for _, e in valid_pairs)
                note = f"Reference point {reference_point} has no valid energy; fell back to minimum."
            else:
                e0 = matches[0]
    else:
        e0 = min(e for _, e in valid_pairs)

    for p in points:
        e = getattr(p, energy_attr)
        if e is None:
            continue
        dh = e - e0
        p.relative_hartree = dh
        p.relative_eV = dh * HARTREE_TO_EV
        p.relative_kcalmol = dh * HARTREE_TO_KCAL
        p.relative_kJmol = dh * HARTREE_TO_KJ
    return note

def distance(a: Atom, b: Atom) -> float:
    return math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2)


def angle(a: Atom, b: Atom, c: Atom) -> float:
    v1 = (a.x - b.x, a.y - b.y, a.z - b.z)
    v2 = (c.x - b.x, c.y - b.y, c.z - b.z)
    dot = sum(v1[i] * v2[i] for i in range(3))
    n1 = math.sqrt(sum(x * x for x in v1))
    n2 = math.sqrt(sum(x * x for x in v2))
    if n1 == 0 or n2 == 0:
        return float("nan")
    cosv = max(-1.0, min(1.0, dot / (n1 * n2)))
    return math.degrees(math.acos(cosv))


def cross(u, v):
    return (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])


def dot(u, v):
    return sum(u[i] * v[i] for i in range(3))


def norm(u):
    return math.sqrt(dot(u, u))


def dihedral(a: Atom, b: Atom, c: Atom, d: Atom) -> float:
    p0 = (a.x, a.y, a.z); p1 = (b.x, b.y, b.z); p2 = (c.x, c.y, c.z); p3 = (d.x, d.y, d.z)
    b0 = tuple(p0[i] - p1[i] for i in range(3))
    b1 = tuple(p2[i] - p1[i] for i in range(3))
    b2 = tuple(p3[i] - p2[i] for i in range(3))
    b1n = norm(b1)
    if b1n == 0:
        return float("nan")
    b1u = tuple(x / b1n for x in b1)
    v = tuple(b0[i] - dot(b0, b1u) * b1u[i] for i in range(3))
    w = tuple(b2[i] - dot(b2, b1u) * b1u[i] for i in range(3))
    x = dot(v, w)
    y = dot(cross(b1u, v), w)
    return math.degrees(math.atan2(y, x))


def parse_atom_indices(text: str) -> List[int]:
    return [int(x) for x in re.split(r"[,\s]+", text.strip()) if x]


def parse_coord_request(text: str) -> Optional[Tuple[str, List[int]]]:
    if not text:
        return None
    if ":" in text:
        parts = text.split(":")
        ctype = parts[0].upper()
        atoms = parse_atom_indices(parts[1])
        return ctype, atoms
    parts = text.split()
    if len(parts) >= 2:
        return parts[0].upper(), [int(x) for x in parts[1:]]
    return None


def compute_actual_coordinate(geom: List[Atom], coord: Optional[Tuple[str, List[int]]]) -> Optional[float]:
    if not geom or coord is None:
        return None
    ctype, inds = coord
    try:
        atoms = [geom[i - 1] for i in inds]
    except Exception:
        return None
    if ctype == "B" and len(atoms) == 2:
        return distance(atoms[0], atoms[1])
    if ctype == "A" and len(atoms) == 3:
        return angle(atoms[0], atoms[1], atoms[2])
    if ctype == "D" and len(atoms) == 4:
        return dihedral(atoms[0], atoms[1], atoms[2], atoms[3])
    return None


def center(atoms: Sequence[Atom], mode: str = "centroid") -> Tuple[float, float, float]:
    if not atoms:
        return (float("nan"), float("nan"), float("nan"))
    if mode == "com":
        weights = [elements.MASS.get(a.symbol) or 12.0 for a in atoms]
    else:
        weights = [1.0 for _ in atoms]
    total = sum(weights)
    return (sum(a.x*w for a, w in zip(atoms, weights))/total, sum(a.y*w for a, w in zip(atoms, weights))/total, sum(a.z*w for a, w in zip(atoms, weights))/total)


def parse_ranges(text: str) -> List[int]:
    out = []
    for part in str(text).split(','):
        part = part.strip()
        if not part:
            continue
        if '-' in part:
            a, b = [int(x) for x in part.split('-', 1)]
            if b < a:
                a, b = b, a
            out.extend(range(a, b+1))
        else:
            out.append(int(part))
    return out


def compute_fragment_center_distance(geom: List[Atom], fixed_range: str, moving_range: str, mode: str) -> Optional[float]:
    try:
        fixed = [geom[i-1] for i in parse_ranges(fixed_range)]
        moving = [geom[i-1] for i in parse_ranges(moving_range)]
        c1 = center(fixed, "com" if mode == "com" else "centroid")
        c2 = center(moving, "com" if mode == "com" else "centroid")
        return math.sqrt(sum((c2[i]-c1[i])**2 for i in range(3)))
    except Exception:
        return None


def min_interfragment_distance(geom: List[Atom], fixed_range: str, moving_range: str) -> Optional[float]:
    try:
        fixed = [geom[i-1] for i in parse_ranges(fixed_range)]
        moving = [geom[i-1] for i in parse_ranges(moving_range)]
        return min(distance(a, b) for a in fixed for b in moving)
    except Exception:
        return None


def update_actual_coordinates(dataset: ScanDataset, coord_text: Optional[str], fixed_range: Optional[str], moving_range: Optional[str], center_mode: str) -> None:
    coord = parse_coord_request(coord_text) if coord_text else None
    # Try infer first ModRedundant coordinate from manifest if not supplied.
    if coord is None:
        for line in dataset.manifest.get("scan_lines", []) or []:
            m = re.match(r"^\s*([BADL])\s+([0-9\s]+)\s+S\b", str(line), flags=re.I)
            if m:
                coord = (m.group(1).upper(), [int(x) for x in m.group(2).split()])
                break
    for p in dataset.points:
        if coord is not None:
            val = compute_actual_coordinate(p.final_geometry, coord)
            if val is None and p.final_geometry:
                p.warnings.append(f"Could not compute requested coordinate for point {p.scan_index}; check atom indices and coordinate type.")
            p.actual_coordinate = val
        elif fixed_range and moving_range:
            val = compute_fragment_center_distance(p.final_geometry, fixed_range, moving_range, center_mode)
            if val is None and p.final_geometry:
                p.warnings.append(f"Could not compute fragment center distance for point {p.scan_index}; check fragment atom ranges.")
            p.actual_coordinate = val

def write_table(path: Path, header: Sequence[str], rows: Sequence[Sequence[object]], force: bool,
                comments: Sequence[str] = ()) -> None:
    ensure_can_write(path, force)
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write("# " + " ".join(header) + "\n")
        for line in comments:
            f.write("# " + line + "\n")
        for row in rows:
            f.write(" ".join(str(x) for x in row) + "\n")


def dataset_energy_rows(dataset: ScanDataset) -> List[List[object]]:
    rows = []
    for p in dataset.points:
        rows.append([
            p.scan_index,
            fmt(p.coordinate_value),
            fmt(p.actual_coordinate),
            fmt(p.scf_energy_hartree, 12),
            fmt(p.relative_eV, 8),
            fmt(p.relative_kcalmol, 8),
            fmt(p.relative_kJmol, 8),
            int(p.output_found),
            int(p.normal_termination),
            "NA" if p.converged_opt is None else int(bool(p.converged_opt)),
            "NA" if p.n_imaginary is None else p.n_imaginary,
            fmt(p.lowest_frequency_cm1, 4),
            p.output_file,
        ])
    return rows


def local_extrema(points: List[PointResult]) -> Tuple[List[PointResult], List[PointResult]]:
    valid = [p for p in points if p.relative_kcalmol is not None]
    mins: List[PointResult] = []
    maxs: List[PointResult] = []
    if len(valid) < 2:
        return mins, maxs
    for i, p in enumerate(valid):
        cur = p.relative_kcalmol
        if cur is None:
            continue
        left = valid[i-1].relative_kcalmol if i > 0 else None
        right = valid[i+1].relative_kcalmol if i < len(valid)-1 else None
        is_min = (left is None or cur <= left) and (right is None or cur <= right)
        is_max = (left is None or cur >= left) and (right is None or cur >= right)
        if is_min:
            mins.append(p)
        if is_max:
            maxs.append(p)
    return mins, maxs

def recommendation_lines(dataset: ScanDataset) -> List[str]:
    lines = []
    points = dataset.points
    attr = dataset.energy_attr
    valid = [p for p in points if getattr(p, attr) is not None]
    if not valid:
        return ["No usable energies were found. Check whether the Gaussian jobs finished and output paths match the manifest."]
    minp = min(valid, key=lambda p: getattr(p, attr))
    maxp = max(valid, key=lambda p: getattr(p, attr))
    lines.append(f"Best/minimum point: index {minp.scan_index}, coordinate={fmt(minp.coordinate_value)}, relative energy={fmt(minp.relative_kcalmol, 4)} kcal/mol.")
    if maxp.relative_kcalmol is not None:
        lines.append(f"Highest-energy point: index {maxp.scan_index}, coordinate={fmt(maxp.coordinate_value)}, relative energy={maxp.relative_kcalmol:.4f} kcal/mol.")
        lines.append(f"Approximate scan energy range/barrier: {maxp.relative_kcalmol:.4f} kcal/mol.")
    failed = [p for p in points if not p.output_found or not p.normal_termination or getattr(p, attr) is None]
    if failed:
        lines.append(f"{len(failed)} point(s) failed or are incomplete. Rerun those points before trusting the PES.")
        lines.append("If failures are SCF-related, try SCF=XQC, smaller step size, or restart from the nearest converged point.")
    imag = [p for p in points if (p.n_imaginary or 0) > 0]
    if imag:
        lines.append(f"{len(imag)} point(s) contain imaginary frequencies. Do not use those points for thermochemical minima unless they are intended transition-state-like points.")
    if len(valid) >= 3:
        mins, maxs = local_extrema(valid)
        if mins:
            lines.append("Local minimum candidate(s): " + ", ".join(f"{p.scan_index}" for p in mins) + ".")
        if maxs:
            lines.append("Local maximum/barrier candidate(s): " + ", ".join(f"{p.scan_index}" for p in maxs) + ".")
        if mins or maxs:
            lines.append("Endpoint scan points may be reported as local extrema; inspect the PES shape before assigning barriers/minima.")
    if minp.final_geometry:
        if (minp.n_imaginary or 0) > 0:
            lines.append(f"The lowest-energy point {minp.scan_index} has imaginary frequencies; inspect it before treating it as a stable minimum.")
        else:
            lines.append(f"Use the final geometry from point {minp.scan_index} for follow-up optimization/frequency if this is the intended minimum.")
    return lines


def write_summary(path: Path, dataset: ScanDataset, force: bool) -> None:
    ensure_can_write(path, force)
    lines = []
    lines.append("SCAN ANALYSIS SUMMARY")
    lines.append("=" * 72)
    lines.append(f"Label     : {dataset.label}")
    lines.append(f"Source    : {dataset.source}")
    lines.append(f"Scan mode : {dataset.scan_mode}")
    lines.append(f"N points  : {len(dataset.points)}")
    if dataset.energy_attr == "cp_corrected_hartree":
        lines.append("Energy    : the counterpoise-corrected energy (relative energies, minimum, maximum, barrier); E_Ha is "
                     "the full system's SCF energy (uncorrected)")
    lines.append("")
    lines.append("Recommendations")
    lines.append("-" * 72)
    for rec in recommendation_lines(dataset):
        lines.append(f"- {rec}")
    lines.append("")
    lines.append("Coordinate-note")
    lines.append("-" * 72)
    lines.append("For plots/tables, actual_coordinate is used when available; otherwise requested coordinate_value is used as fallback.")
    lines.append("If both are reported separately, coordinate is the fallback value and actual_coordinate is only the geometry-derived value.")
    lines.append("")
    lines.append("Notes")
    lines.append("-" * 72)
    for note in dataset.notes or ["None"]:
        lines.append(f"- {note}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_convergence_report(path: Path, dataset: ScanDataset, force: bool) -> None:
    rows = []
    for p in dataset.points:
        warn = "; ".join(p.warnings) if p.warnings else ""
        rows.append([p.scan_index, int(p.output_found), int(p.normal_termination), "NA" if p.converged_opt is None else int(p.converged_opt), int(getattr(p, dataset.energy_attr) is not None), "NA" if p.n_imaginary is None else p.n_imaginary, fmt(p.lowest_frequency_cm1, 4), warn, p.output_file])
    write_table(path, ["scan_index", "output_found", "normal_termination", "opt_converged", "energy_found", "n_imaginary", "lowest_frequency_cm1", "warnings", "output_file"], rows, force)


def write_thermo_table(path: Path, dataset: ScanDataset, force: bool) -> bool:
    rows = []
    any_thermo = False
    for p in dataset.points:
        if p.zpe_corrected_hartree is not None or p.enthalpy_hartree is not None or p.gibbs_hartree is not None:
            any_thermo = True
        rows.append([p.scan_index, fmt(p.coordinate_value), fmt(p.zpe_corrected_hartree, 12), fmt(p.enthalpy_hartree, 12), fmt(p.gibbs_hartree, 12)])
    if any_thermo:
        write_table(path, ["scan_index", "coordinate", "E_ZPE_Ha", "H_Ha", "G_Ha"], rows, force)
        return True
    return False


def write_counterpoise_table(path: Path, dataset: ScanDataset, force: bool) -> bool:
    rows = []
    any_cp = False
    for p in dataset.points:
        if p.cp_corrected_hartree is not None or p.bsse_hartree is not None or p.cp_raw_hartree is not None:
            any_cp = True
        rows.append([p.scan_index, fmt(p.coordinate_value), fmt(p.cp_raw_hartree, 12), fmt(p.cp_corrected_hartree, 12), fmt(p.bsse_hartree, 12)])
    if any_cp:
        write_table(path, ["scan_index", "coordinate", "raw_interaction_Ha", "cp_corrected_Ha", "bsse_Ha"], rows, force)
        return True
    return False

def xyz_text(atoms: Sequence[Atom], title: str) -> str:
    """One xyz frame, written by molio."""
    st = Structure()
    st.title = title
    st.atoms = [MolioAtom(a.symbol, a.x, a.y, a.z) for a in atoms]
    return fmt_xyz.write(st)[0]


def extract_geometries(dataset: ScanDataset, prefix: str, mode: str, force: bool, selected: Optional[List[int]] = None) -> List[str]:
    written = []
    valid = [p for p in dataset.points if p.final_geometry]
    if not valid:
        return written
    targets: List[Tuple[str, PointResult]] = []
    energetic = [p for p in valid if getattr(p, dataset.energy_attr) is not None]
    if mode in {"min", "all"} and energetic:
        targets.append(("minimum", min(energetic, key=lambda p: getattr(p, dataset.energy_attr))))
    if mode in {"max", "all"} and energetic:
        targets.append(("maximum", max(energetic, key=lambda p: getattr(p, dataset.energy_attr))))
    if selected:
        byidx = {p.scan_index: p for p in valid}
        for idx in selected:
            if idx in byidx:
                targets.append((f"point_{idx:04d}", byidx[idx]))
    if mode == "all_points":
        targets = [(f"point_{p.scan_index:04d}", p) for p in valid]
    for name, p in targets:
        out = Path(f"{prefix}_{name}.xyz")
        ensure_can_write(out, force)
        out.write_text(xyz_text(p.final_geometry, f"{dataset.label} {name} scan_index={p.scan_index}"), encoding="utf-8")
        written.append(str(out))
    return written


def plot_single(dataset: ScanDataset, prefix: str, force: bool) -> List[str]:
    try:
        import matplotlib.pyplot as plt  # type: ignore
    except Exception:
        return []
    pairs_kcal = [
        (p.actual_coordinate if p.actual_coordinate is not None else p.coordinate_value, p.relative_kcalmol)
        for p in dataset.points
        if p.relative_kcalmol is not None and (p.actual_coordinate is not None or p.coordinate_value is not None)
    ]
    pairs_ev = [
        (p.actual_coordinate if p.actual_coordinate is not None else p.coordinate_value, p.relative_eV)
        for p in dataset.points
        if p.relative_eV is not None and (p.actual_coordinate is not None or p.coordinate_value is not None)
    ]
    written = []
    what = "Relative counterpoise-corrected energy" if dataset.energy_attr == "cp_corrected_hartree" else "Relative energy"
    for suffix, pairs, ylabel in [("kcalmol", pairs_kcal, f"{what} (kcal/mol)"), ("eV", pairs_ev, f"{what} (eV)")]:
        if not pairs:
            continue
        xs = [x for x, _ in pairs]
        ys = [y for _, y in pairs]
        out = Path(f"{prefix}_pes_{suffix}.png")
        ensure_can_write(out, force)
        fig = plt.figure(figsize=(7, 5))
        plt.plot(xs, ys, marker="o")
        plt.xlabel("Scan coordinate")
        plt.ylabel(ylabel)
        plt.title(f"PES scan: {dataset.label}")
        plt.tight_layout()
        fig.savefig(out, dpi=200)
        plt.close(fig)
        written.append(str(out))
    return written

def parse_label_path_items(items: Optional[Sequence[str]], what: str) -> Dict[str, Path]:
    out: Dict[str, Path] = {}
    for item in items or []:
        if "=" not in item:
            raise ValueError(f"{what} item must look like label=path. Got: {item}")
        label, path = item.split("=", 1)
        label = label.strip()
        if label in out:
            raise ValueError(f"Duplicate {what} label: {label}")
        out[label] = Path(path.strip())
    return out


def compare_datasets(datasets: Dict[str, ScanDataset], prefix: str, force: bool, plot: bool) -> List[str]:
    written: List[str] = []
    labels = list(datasets)
    by_label_idx = {label: {p.scan_index: p for p in ds.points} for label, ds in datasets.items()}
    all_indices = sorted(set().union(*(set(d.keys()) for d in by_label_idx.values()))) if by_label_idx else []
    comment = profile_comment(list(datasets.values()))

    # All points long table
    rows = []
    for label, ds in datasets.items():
        for p in ds.points:
            rows.append([label, p.scan_index, fmt(p.coordinate_value), fmt(p.actual_coordinate), fmt(p.relative_kcalmol), fmt(p.relative_eV), fmt(p.scf_energy_hartree, 12), p.output_file])
    out = Path(f"{prefix}_comparison_all_points.dat")
    write_table(out, ["label", "scan_index", "coordinate", "actual_coordinate", "relE_kcalmol", "relE_eV", "E_Ha", "output_file"], rows, force, comment)
    written.append(str(out))

    # Aligned table by scan_index
    header = ["scan_index", "coordinate"]
    for label in labels:
        header.extend([f"{label}_relE_kcalmol", f"{label}_relE_eV"])
    rows = []
    for idx in all_indices:
        coord = None
        for label in labels:
            p = by_label_idx[label].get(idx)
            if p and (p.actual_coordinate is not None or p.coordinate_value is not None):
                coord = p.actual_coordinate if p.actual_coordinate is not None else p.coordinate_value
                break
        row = [idx, fmt(coord)]
        for label in labels:
            p = by_label_idx[label].get(idx)
            if p:
                row.extend([fmt(p.relative_kcalmol), fmt(p.relative_eV)])
            else:
                row.extend(["NA", "NA"])
        rows.append(row)
    out = Path(f"{prefix}_comparison_aligned_pes.dat")
    write_table(out, header, rows, force, comment)
    written.append(str(out))

    # Pairwise deltas aligned by scan_index
    rows = []
    for a, b in combinations(labels, 2):
        common = sorted(set(by_label_idx[a]) & set(by_label_idx[b]))
        for idx in common:
            pa, pb = by_label_idx[a][idx], by_label_idx[b][idx]
            ea, eb = pa.relative_kcalmol, pb.relative_kcalmol
            eva, evb = pa.relative_eV, pb.relative_eV
            coord = pb.actual_coordinate if pb.actual_coordinate is not None else pb.coordinate_value
            rows.append([f"{a}-vs-{b}", idx, fmt(coord), fmt(None if ea is None or eb is None else eb - ea), fmt(None if eva is None or evb is None else evb - eva)])
    out = Path(f"{prefix}_comparison_pairwise_delta_energy.dat")
    write_table(out, ["pair", "scan_index", "coordinate", "delta_relE_kcalmol", "delta_relE_eV"], rows, force, comment)
    written.append(str(out))

    # Min/barrier summary
    rows = []
    for label, ds in datasets.items():
        valid = [p for p in ds.points if getattr(p, ds.energy_attr) is not None]
        if not valid:
            rows.append([label, "NA", "NA", "NA", "NA"])
            continue
        minp = min(valid, key=lambda p: getattr(p, ds.energy_attr))
        max_rel = max((p.relative_kcalmol for p in valid if p.relative_kcalmol is not None), default=None)
        rows.append([label, minp.scan_index, fmt(minp.actual_coordinate if minp.actual_coordinate is not None else minp.coordinate_value), fmt(minp.actual_coordinate), fmt(max_rel)])
    out = Path(f"{prefix}_comparison_minimum_barrier_summary.dat")
    write_table(out, ["label", "min_scan_index", "min_coordinate", "min_actual_coordinate", "energy_range_kcalmol"], rows, force, comment)
    written.append(str(out))

    note_path = Path(f"{prefix}_comparison_notes.txt")
    ensure_can_write(note_path, force)
    note_path.write_text(
        "Comparison notes\n"
        "================\n"
        "- Tables are aligned by scan_index. If scan_index values are not equivalent across datasets, inspect the original manifests.\n"
        "- coordinate columns use actual_coordinate when available, otherwise the requested coordinate_value.\n"
        "- min_actual_coordinate is the geometry-derived value only; it can be NA even when min_coordinate has a fallback requested value.\n"
        "- Endpoint scan points may be reported as local extrema in monotonic scans.\n"
        + "".join(f"- {line}.\n" for line in comment),
        encoding="utf-8",
    )
    written.append(str(note_path))
    if plot:
        written.extend(plot_compare(datasets, prefix, force))
    return written

def plot_compare(datasets: Dict[str, ScanDataset], prefix: str, force: bool) -> List[str]:
    try:
        import matplotlib.pyplot as plt  # type: ignore
    except Exception:
        return []
    written = []
    out = Path(f"{prefix}_comparison_pes_overlay_kcalmol.png")
    ensure_can_write(out, force)
    fig = plt.figure(figsize=(8, 5))
    for label, ds in datasets.items():
        pairs = [
            (p.actual_coordinate if p.actual_coordinate is not None else p.coordinate_value, p.relative_kcalmol)
            for p in ds.points
            if p.relative_kcalmol is not None and (p.actual_coordinate is not None or p.coordinate_value is not None)
        ]
        if pairs:
            name = f"{label} (counterpoise-corrected)" if ds.energy_attr == "cp_corrected_hartree" else label
            plt.plot([x for x, _ in pairs], [y for _, y in pairs], marker="o", label=name)
    plt.xlabel("Scan coordinate")
    plt.ylabel("Relative energy (kcal/mol)")
    plt.title("PES comparison")
    plt.legend()
    plt.tight_layout()
    fig.savefig(out, dpi=200)
    plt.close(fig)
    written.append(str(out))
    return written

def interaction_energy_curve(complex_ds: ScanDataset, frag_datasets: Dict[str, ScanDataset], prefix: str, force: bool, plot: bool) -> List[str]:
    written: List[str] = []
    complex_by_idx = {p.scan_index: p for p in complex_ds.points}
    frag_by_idx = {label: {p.scan_index: p for p in ds.points} for label, ds in frag_datasets.items()}
    vals_by_idx: Dict[int, Optional[float]] = {}
    for idx in sorted(complex_by_idx):
        cp = complex_by_idx[idx]
        if cp.scf_energy_hartree is None:
            vals_by_idx[idx] = None
            continue
        frag_sum = 0.0
        ok = True
        for label, fdict in frag_by_idx.items():
            fp = fdict.get(idx)
            if fp is None or fp.scf_energy_hartree is None:
                ok = False
                break
            frag_sum += fp.scf_energy_hartree
        vals_by_idx[idx] = cp.scf_energy_hartree - frag_sum if ok else None

    ref = min([v for v in vals_by_idx.values() if v is not None], default=None)
    rows = []
    for idx in sorted(vals_by_idx):
        eint = vals_by_idx[idx]
        cp = complex_by_idx[idx]
        rel = None if eint is None or ref is None else (eint - ref) * HARTREE_TO_KCAL
        coord = cp.actual_coordinate if cp.actual_coordinate is not None else cp.coordinate_value
        rows.append([idx, fmt(coord), fmt(eint, 12), fmt(None if eint is None else eint * HARTREE_TO_KCAL), fmt(rel)])
    out = Path(f"{prefix}_interaction_energy_curve.dat")
    write_table(out, ["scan_index", "coordinate", "E_interaction_Ha", "E_interaction_kcalmol", "relative_interaction_kcalmol"], rows, force)
    written.append(str(out))
    if plot:
        try:
            import matplotlib.pyplot as plt  # type: ignore
            pairs = []
            for row in rows:
                if row[4] != "NA" and row[1] != "NA":
                    pairs.append((float(row[1]), float(row[4])))
            if pairs:
                outp = Path(f"{prefix}_interaction_energy_curve.png")
                ensure_can_write(outp, force)
                fig = plt.figure(figsize=(7, 5))
                plt.plot([x for x, _ in pairs], [y for _, y in pairs], marker="o")
                plt.xlabel("Scan coordinate")
                plt.ylabel("Relative interaction energy (kcal/mol)")
                plt.title("Interaction-energy scan")
                plt.tight_layout()
                fig.savefig(outp, dpi=200)
                plt.close(fig)
                written.append(str(outp))
        except Exception:
            pass
    return written

def selected_indices(text: Optional[str]) -> Optional[List[int]]:
    if not text:
        return None
    return [int(x) for x in re.split(r"[,\s]+", text.strip()) if x]


def run_single(args: argparse.Namespace) -> List[str]:
    src = Path(args.manifest or args.log)
    ds = analyze_scan(src, args.label, args.reference, args.reference_point)
    update_actual_coordinates(ds, args.coord, args.fragment_fixed, args.fragment_moving, args.center_mode)
    prefix = sanitize_name(args.output_prefix or ds.label)
    written = []
    energy_path = Path(f"{prefix}_scan_energy_table.dat")
    comment = [f"relE_eV relE_kcalmol relE_kJmol: from the counterpoise-corrected energy (cp_corrected_Ha of "
               f"{prefix}_counterpoise_scan_summary.dat); E_Ha: the full system's SCF energy (uncorrected)"] if ds.energy_attr == "cp_corrected_hartree" else []
    write_table(energy_path, ["scan_index", "coordinate", "actual_coordinate", "E_Ha", "relE_eV", "relE_kcalmol", "relE_kJmol", "output_found", "normal_termination", "opt_converged", "n_imag", "lowest_freq_cm1", "output_file"], dataset_energy_rows(ds), args.force, comment)
    written.append(str(energy_path))
    conv = Path(f"{prefix}_scan_convergence_report.txt")
    write_convergence_report(conv, ds, args.force)
    written.append(str(conv))
    thermo = Path(f"{prefix}_thermochemistry_scan.dat")
    if write_thermo_table(thermo, ds, args.force):
        written.append(str(thermo))
    else:
        ds.notes.append("No thermochemistry table was written because no ZPE/enthalpy/Gibbs thermochemistry data were found.")
    cp = Path(f"{prefix}_counterpoise_scan_summary.dat")
    if write_counterpoise_table(cp, ds, args.force):
        written.append(str(cp))
    summary = Path(f"{prefix}_scan_summary.txt")
    write_summary(summary, ds, args.force)
    written.append(str(summary))
    if args.plot:
        written.extend(plot_single(ds, prefix, args.force))
    if args.extract_geometry != "none":
        written.extend(extract_geometries(ds, prefix, args.extract_geometry, args.force, selected_indices(args.points)))
    return written


def run_compare(args: argparse.Namespace) -> List[str]:
    items = parse_label_path_items(args.compare, "compare")
    datasets = {label: analyze_scan(path, label, args.reference, args.reference_point) for label, path in items.items()}
    for ds in datasets.values():
        update_actual_coordinates(ds, args.coord, args.fragment_fixed, args.fragment_moving, args.center_mode)
    prefix = sanitize_name(args.output_prefix or "scan_compare")
    return compare_datasets(datasets, prefix, args.force, args.plot)


def run_interaction(args: argparse.Namespace) -> List[str]:
    if not args.manifest:
        raise ValueError("--interaction-energy requires --manifest for the complex scan.")
    frag_items = parse_label_path_items(args.fragment_manifest, "fragment-manifest")
    if not frag_items:
        raise ValueError("--interaction-energy requires at least one --fragment-manifest label=manifest.json")
    complex_ds = analyze_scan(Path(args.manifest), args.label or "complex", args.reference, args.reference_point)
    update_actual_coordinates(complex_ds, args.coord, args.fragment_fixed, args.fragment_moving, args.center_mode)
    # Interaction energies use absolute SCF energies. Fragment relative-energy references
    # are irrelevant and can be misleading, so skip fragment relative energies.
    frag_ds = {label: analyze_scan(path, label, reference="none") for label, path in frag_items.items()}
    prefix = sanitize_name(args.output_prefix or "interaction_scan")
    return interaction_energy_curve(complex_ds, frag_ds, prefix, args.force, args.plot)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(allow_abbrev=False, description="Analyze finished Gaussian scans: gaussian-scan's manifest and its logs, or one scan log.")
    source = p.add_argument_group("Input")
    source.add_argument("--manifest", help="The scan manifest JSON written by gaussian-scan (scan_workflow.py).")
    source.add_argument("--log", help="Direct Gaussian log/out file for a single scan/log.")
    source.add_argument("--compare", action="append", help="Comparison item label=manifest_or_log. Repeatable.")
    source.add_argument("--fragment-manifest", action="append", help="For interaction-energy mode: fragment label=manifest.json. Repeatable.")
    source.add_argument("--label", help="Dataset label for single analysis.")
    analysis = p.add_argument_group("Analysis options")
    analysis.add_argument("--coord", help="Actual coordinate to compute from final geometries, e.g. B:1,2 or D:1,2,3,4.")
    analysis.add_argument("--fragment-fixed", help="Fixed fragment atom range for center/min-distance diagnostics, e.g. 1-12 or A:1-12.")
    analysis.add_argument("--fragment-moving", help="Moving fragment atom range for center/min-distance diagnostics, e.g. 13-24 or B:13-24.")
    analysis.add_argument("--center-mode", choices=["centroid", "com"], default="centroid")
    analysis.add_argument("--interaction-energy", action="store_true", help="Compute interaction-energy curve from complex manifest and fragment manifests.")
    analysis.add_argument("--reference", choices=["minimum", "first", "point", "none"], default="minimum", help="Reference used for relative energies. Use none to keep only absolute energies.")
    analysis.add_argument("--reference-point", type=int, help="Scan index used as the zero-energy reference when --reference point is used.")
    output = p.add_argument_group("Output")
    output.add_argument("--output-prefix")
    output.add_argument("--plot", action="store_true")
    output.add_argument("--extract-geometry", choices=["none", "min", "max", "all", "all_points"], default="none")
    output.add_argument("--points", help="Comma/space-separated scan point indices to extract as XYZ.")
    output.add_argument("--force", action="store_true", help="Overwrite existing output files.")
    output.add_argument("--debug", action="store_true")
    return p


def strip_fragment_label(text: Optional[str]) -> Optional[str]:
    if not text:
        return text
    if ":" in text and re.match(r"^[A-Za-z][A-Za-z0-9_.-]*:", text):
        return text.split(":", 1)[1]
    return text


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.fragment_fixed = strip_fragment_label(args.fragment_fixed)
    args.fragment_moving = strip_fragment_label(args.fragment_moving)
    try:
        if args.interaction_energy:
            written = run_interaction(args)
        elif args.compare:
            if args.manifest or args.log:
                raise ValueError("--compare cannot be combined with --manifest or --log.")
            written = run_compare(args)
        else:
            if bool(args.manifest) == bool(args.log):
                raise ValueError("Provide exactly one of --manifest or --log for single analysis, or use --compare.")
            written = run_single(args)
        for w in written:
            print(f"Wrote: {w}")
        return 0
    except Exception as exc:
        if args.debug:
            traceback.print_exc()
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
