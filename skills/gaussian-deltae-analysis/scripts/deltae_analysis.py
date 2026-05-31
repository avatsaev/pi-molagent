#!/usr/bin/env python3
"""
Step 4-3 v2: Analyze Gaussian complex/fragment DeltaE workflows.

Reads the JSON manifest written by 2-5_deltaE_workflow_v6.py and computes:

    DeltaE = E(complex) - sum_i factor_i * E(fragment_i)

It also supports counterpoise/BSSE outputs when the manifest was produced with
--mode counterpoise / --bsse.

This script does not run Gaussian.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import traceback
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

HARTREE_TO_EV = 27.211386245988
HARTREE_TO_KCAL = 627.5094740631
HARTREE_TO_KJ = 2625.4996394799
_DEBUG_REQUESTED = False


@dataclass
class GaussianEnergyData:
    source: str
    normal_termination: bool = False
    route: Optional[str] = None
    method_basis_token: Optional[str] = None
    scf_energy_hartree: Optional[float] = None
    correlated_energy_hartree: Optional[float] = None
    best_electronic_energy_hartree: Optional[float] = None
    best_energy_label: str = "NA"
    zero_point_correction_hartree: Optional[float] = None
    thermal_correction_energy_hartree: Optional[float] = None
    thermal_correction_enthalpy_hartree: Optional[float] = None
    thermal_correction_gibbs_hartree: Optional[float] = None
    sum_electronic_zpe_hartree: Optional[float] = None
    sum_electronic_thermal_energy_hartree: Optional[float] = None
    sum_electronic_enthalpy_hartree: Optional[float] = None
    sum_electronic_gibbs_hartree: Optional[float] = None
    n_imaginary: Optional[int] = None
    lowest_frequency_cm1: Optional[float] = None
    frequencies_found: bool = False
    warnings: List[str] = field(default_factory=list)


@dataclass
class ComponentResult:
    role: str
    label: str
    factor: int
    expected_input: str
    output_file: Optional[str]
    job: str
    route_from_manifest: str
    energy_data: Optional[GaussianEnergyData] = None
    status: str = "missing"


@dataclass
class DeltaEResult:
    quantity: str
    complex_value_hartree: Optional[float]
    fragment_sum_hartree: Optional[float]
    delta_hartree: Optional[float]
    delta_ev: Optional[float]
    delta_kcalmol: Optional[float]
    delta_kjmol: Optional[float]


@dataclass
class CounterpoiseData:
    source: str
    normal_termination: bool
    counterpoise_corrected_energy_hartree: Optional[float] = None
    bsse_hartree: Optional[float] = None
    raw_interaction_hartree: Optional[float] = None
    cp_corrected_interaction_hartree: Optional[float] = None
    raw_interaction_kcalmol: Optional[float] = None
    cp_corrected_interaction_kcalmol: Optional[float] = None
    bsse_kcalmol: Optional[float] = None
    parsed_lines: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def fmt(value: Optional[float], digits: int = 10) -> str:
    if value is None or (isinstance(value, float) and (math.isnan(value) or math.isinf(value))):
        return "NA"
    return f"{value:.{digits}f}"


def fmt_small(value: Optional[float], digits: int = 6) -> str:
    return fmt(value, digits)


def sanitize_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name).strip()).strip("_") or "deltaE"


def ensure_can_write(path: Path, force: bool) -> None:
    if path.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite existing file {path}. Use --force to overwrite.")


def write_text(path: Path, text: str, force: bool) -> None:
    ensure_can_write(path, force)
    path.write_text(text, encoding="utf-8")


def write_table(path: Path, header: Sequence[str], rows: Sequence[Sequence[object]], force: bool) -> None:
    """Write a robust tab-delimited .dat table.

    TSV avoids corrupting columns when file paths contain spaces.  The first
    header field is prefixed by # so the file remains easy to inspect or plot.
    """
    safe_header = [str(x).replace("\t", " ") for x in header]
    lines = ["#" + "\t" + "\t".join(safe_header)]
    for row in rows:
        lines.append("\t".join(str(x).replace("\t", " ") for x in row))
    write_text(path, "\n".join(lines) + "\n", force)


def parse_float(text: str) -> float:
    return float(text.replace("D", "E").replace("d", "E"))


def strip_route_prefix(route: str) -> str:
    return re.sub(r"^\s*#\s*[PNTHpnth]*\b\s*", "", str(route).strip()).strip()


def split_route_tokens(route_body: str) -> List[str]:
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
                tokens.append("".join(cur))
                cur = []
        else:
            cur.append(ch)
    if cur:
        tokens.append("".join(cur))
    return tokens


def extract_route(text: str) -> Optional[str]:
    lines = text.splitlines()
    routes: List[str] = []
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("#"):
            continue
        block = [line.strip()]
        for j in range(i + 1, min(len(lines), i + 20)):
            nxt = lines[j].rstrip()
            if not nxt.strip() or nxt.lstrip().startswith("#") or re.match(r"\s*\d+/", nxt):
                break
            block.append(nxt.strip())
        body = strip_route_prefix(" ".join(block))
        if body and not re.match(r"^\d+/", body):
            routes.append("#P " + body)
    return routes[-1] if routes else None


def method_basis_from_route(route: Optional[str]) -> Optional[str]:
    if not route:
        return None
    for tok in split_route_tokens(route):
        low = tok.lower()
        if "/" in tok and not low.startswith("iop(") and not low.startswith("scrf"):
            return tok
    for tok in split_route_tokens(route):
        if tok.lower() in {"gen", "genecp", "chkbasis", "extrabasis"}:
            return tok
    return None


def parse_scf_energies(text: str) -> List[float]:
    vals = []
    for m in re.finditer(r"SCF Done:\s+E\([^)]+\)\s*=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)", text):
        vals.append(parse_float(m.group(1)))
    return vals


def parse_correlated_energies(text: str) -> List[Tuple[str, float]]:
    out: List[Tuple[str, float]] = []
    patterns = [
        ("MP2", r"E2\s*=\s*[-+]?\d+\.\d+(?:[DEde][-+]?\d+)?\s+EUMP2\s*=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)"),
        ("MP2", r"EUMP2\s*=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)"),
        ("MP3", r"EUMP3\s*=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)"),
        ("CCSD", r"DE\(Corr\)\s*=\s*[-+]?\d+\.\d+(?:[DEde][-+]?\d+)?\s+E\(Corr\)\s*=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)"),
        ("CCSD(T)", r"CCSD\(T\)\s*=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)"),
    ]
    for label, pat in patterns:
        for m in re.finditer(pat, text, flags=re.IGNORECASE):
            try:
                out.append((label, parse_float(m.group(1))))
            except Exception:
                pass
    return out


def parse_thermochemistry(text: str, data: GaussianEnergyData) -> None:
    patterns = [
        ("zero_point_correction_hartree", r"Zero-point correction=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)"),
        ("thermal_correction_energy_hartree", r"Thermal correction to Energy=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)"),
        ("thermal_correction_enthalpy_hartree", r"Thermal correction to Enthalpy=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)"),
        ("thermal_correction_gibbs_hartree", r"Thermal correction to Gibbs Free Energy=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)"),
        ("sum_electronic_zpe_hartree", r"Sum of electronic and zero-point Energies=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)"),
        ("sum_electronic_thermal_energy_hartree", r"Sum of electronic and thermal Energies=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)"),
        ("sum_electronic_enthalpy_hartree", r"Sum of electronic and thermal Enthalpies=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)"),
        ("sum_electronic_gibbs_hartree", r"Sum of electronic and thermal Free Energies=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)"),
    ]
    for attr, pat in patterns:
        matches = re.findall(pat, text, flags=re.IGNORECASE)
        if matches:
            setattr(data, attr, parse_float(matches[-1]))


def parse_frequencies(text: str, data: GaussianEnergyData) -> None:
    freqs: List[float] = []
    for line in text.splitlines():
        if "Frequencies --" not in line:
            continue
        vals = re.findall(r"[-+]?\d+(?:\.\d+)?(?:[DEde][-+]?\d+)?", line.split("Frequencies --", 1)[1])
        for v in vals:
            try:
                freqs.append(parse_float(v))
            except Exception:
                pass
    if freqs:
        data.frequencies_found = True
        data.lowest_frequency_cm1 = min(freqs)
        data.n_imaginary = sum(1 for x in freqs if x < 0.0)


def parse_gaussian_output(path: Path, prefer_correlated: bool = False) -> GaussianEnergyData:
    text = path.read_text(encoding="utf-8", errors="replace")
    data = GaussianEnergyData(source=str(path))
    data.normal_termination = bool(re.search(r"Normal termination of Gaussian", text, flags=re.IGNORECASE))
    data.route = extract_route(text)
    data.method_basis_token = method_basis_from_route(data.route)

    scfs = parse_scf_energies(text)
    if scfs:
        data.scf_energy_hartree = scfs[-1]
    corr = parse_correlated_energies(text)
    if corr:
        label, val = corr[-1]
        data.correlated_energy_hartree = val
        if prefer_correlated:
            data.best_electronic_energy_hartree = val
            data.best_energy_label = label
    if data.best_electronic_energy_hartree is None and data.scf_energy_hartree is not None:
        data.best_electronic_energy_hartree = data.scf_energy_hartree
        data.best_energy_label = "SCF"

    parse_thermochemistry(text, data)
    parse_frequencies(text, data)

    if data.best_electronic_energy_hartree is None:
        data.warnings.append("No electronic energy was found.")
    if not data.normal_termination:
        data.warnings.append("Gaussian normal termination was not found.")
    if data.n_imaginary and data.n_imaginary > 0:
        data.warnings.append(f"Imaginary frequencies found: {data.n_imaginary}; lowest = {fmt_small(data.lowest_frequency_cm1, 3)} cm^-1.")
    return data


def parse_counterpoise_output(path: Path) -> CounterpoiseData:
    text = path.read_text(encoding="utf-8", errors="replace")
    cp = CounterpoiseData(source=str(path), normal_termination=bool(re.search(r"Normal termination of Gaussian", text, flags=re.IGNORECASE)))

    for line in text.splitlines():
        low = line.lower()
        if "counterpoise" in low or "bsse" in low or "complexation" in low:
            if any(word in low for word in ["energy", "corrected", "bsse", "complexation", "interaction"]):
                cp.parsed_lines.append(line.strip())

        m = re.search(r"Counterpoise corrected energy\s*=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)", line, flags=re.IGNORECASE)
        if m:
            cp.counterpoise_corrected_energy_hartree = parse_float(m.group(1))

        m = re.search(r"BSSE energy\s*=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)", line, flags=re.IGNORECASE)
        if m:
            cp.bsse_hartree = parse_float(m.group(1))

        m = re.search(r"complexation energy(?: corrected for BSSE)?\s*=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)\s*kcal", line, flags=re.IGNORECASE)
        if m:
            val = parse_float(m.group(1))
            if "corrected" in low or "bsse" in low:
                cp.cp_corrected_interaction_kcalmol = val
                cp.cp_corrected_interaction_hartree = val / HARTREE_TO_KCAL
            else:
                cp.raw_interaction_kcalmol = val
                cp.raw_interaction_hartree = val / HARTREE_TO_KCAL

        m = re.search(r"(?:raw\s+)?interaction energy\s*=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)\s*kcal", line, flags=re.IGNORECASE)
        if m and "counterpoise" not in low:
            cp.raw_interaction_kcalmol = parse_float(m.group(1))
            cp.raw_interaction_hartree = cp.raw_interaction_kcalmol / HARTREE_TO_KCAL

        m = re.search(r"(?:counterpoise|bsse)[-\s]*corrected interaction energy\s*=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)\s*kcal", line, flags=re.IGNORECASE)
        if m:
            cp.cp_corrected_interaction_kcalmol = parse_float(m.group(1))
            cp.cp_corrected_interaction_hartree = cp.cp_corrected_interaction_kcalmol / HARTREE_TO_KCAL

    if cp.bsse_hartree is not None:
        cp.bsse_kcalmol = cp.bsse_hartree * HARTREE_TO_KCAL

    if not cp.normal_termination:
        cp.warnings.append("Gaussian normal termination was not found.")
    if not cp.parsed_lines:
        cp.warnings.append("No recognizable counterpoise/BSSE summary lines were found.")
    if cp.cp_corrected_interaction_hartree is None and cp.counterpoise_corrected_energy_hartree is None:
        cp.warnings.append("No CP-corrected interaction energy was directly parsed; inspect the Gaussian output.")
    return cp


def load_manifest(path: Path) -> Dict[str, object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Manifest is not a JSON object: {path}")
    if "jobs" not in data or not isinstance(data["jobs"], list):
        raise ValueError("Manifest does not contain a jobs list.")
    return data


def parse_output_overrides(items: Optional[Sequence[str]]) -> Dict[str, Path]:
    out: Dict[str, Path] = {}
    for item in items or []:
        if "=" not in item:
            raise ValueError(f"Output override must look like key=path. Got: {item}")
        key, value = item.split("=", 1)
        key = key.strip()
        if not key:
            raise ValueError(f"Empty output override key in {item}")
        if key in out:
            raise ValueError(f"Duplicate output override key: {key}")
        out[key] = Path(value.strip())
    return out


def candidate_output_paths(input_file: str, manifest_dir: Path, output_dir: Optional[Path]) -> List[Path]:
    p = Path(input_file)
    stems: List[str] = []
    if p.suffix:
        stems.append(p.with_suffix("").name)
    stems.append(p.name)
    dirs: List[Path] = []
    if output_dir:
        dirs.append(output_dir)
    if p.parent != Path("."):
        dirs.append((manifest_dir / p.parent).resolve())
    dirs.append(manifest_dir.resolve())
    dirs.append(Path.cwd().resolve())

    candidates: List[Path] = []
    for d in dirs:
        for stem in dict.fromkeys(stems):
            for ext in [".log", ".out"]:
                candidates.append(d / f"{stem}{ext}")
    seen = set()
    uniq = []
    for c in candidates:
        key = str(c)
        if key not in seen:
            seen.add(key)
            uniq.append(c)
    return uniq


def find_output_for_job(job: Dict[str, object], manifest_dir: Path, output_dir: Optional[Path], overrides: Dict[str, Path]) -> Optional[Path]:
    role = str(job.get("role", ""))
    label = str(job.get("label", ""))
    keys = [f"{role}:{label}", f"{role}_{label}", role, label]
    for key in keys:
        if key in overrides:
            return overrides[key]
    input_file = str(job.get("file", ""))
    for c in candidate_output_paths(input_file, manifest_dir, output_dir):
        if c.exists():
            return c
    return None


def get_component_value(data: GaussianEnergyData, quantity: str) -> Optional[float]:
    q = quantity.lower()
    if q in {"electronic", "e", "scf"}:
        return data.best_electronic_energy_hartree
    if q in {"zpe", "zero-point", "zero_point"}:
        return data.sum_electronic_zpe_hartree
    if q in {"thermal", "thermal_energy"}:
        return data.sum_electronic_thermal_energy_hartree
    if q in {"enthalpy", "h"}:
        return data.sum_electronic_enthalpy_hartree
    if q in {"gibbs", "g", "free_energy"}:
        return data.sum_electronic_gibbs_hartree
    raise ValueError(f"Unknown quantity: {quantity}")


def make_delta_result(quantity: str, complex_value: Optional[float], fragment_sum: Optional[float]) -> DeltaEResult:
    delta = complex_value - fragment_sum if complex_value is not None and fragment_sum is not None else None
    return DeltaEResult(
        quantity=quantity,
        complex_value_hartree=complex_value,
        fragment_sum_hartree=fragment_sum,
        delta_hartree=delta,
        delta_ev=delta * HARTREE_TO_EV if delta is not None else None,
        delta_kcalmol=delta * HARTREE_TO_KCAL if delta is not None else None,
        delta_kjmol=delta * HARTREE_TO_KJ if delta is not None else None,
    )


def component_sort_key(comp: ComponentResult) -> Tuple[int, str]:
    order = {"complex": 0, "counterpoise_complex": 0, "fragment": 1, "fragment_duplicate": 2}
    return (order.get(comp.role, 9), comp.label)


def analyze_components(manifest: Dict[str, object], manifest_path: Path, output_dir: Optional[Path], overrides: Dict[str, Path], prefer_correlated: bool) -> Tuple[List[ComponentResult], List[str]]:
    components: List[ComponentResult] = []
    notes: List[str] = []
    manifest_dir = manifest_path.parent.resolve()

    for job in manifest.get("jobs", []):
        if not isinstance(job, dict):
            continue
        role = str(job.get("role", ""))
        label = str(job.get("label", ""))
        factor = int(job.get("factor", 1) or 1)
        comp = ComponentResult(
            role=role,
            label=label,
            factor=factor,
            expected_input=str(job.get("file", "")),
            output_file=None,
            job=str(job.get("job", "")),
            route_from_manifest=str(job.get("route", "")),
        )
        output = find_output_for_job(job, manifest_dir, output_dir, overrides)
        comp.output_file = str(output) if output else None
        if role == "counterpoise_complex":
            comp.status = "counterpoise" if output else "missing_output"
            if output is None:
                notes.append("Missing counterpoise output file.")
            components.append(comp)
            continue
        if output is None:
            comp.status = "missing_output"
            notes.append(f"Missing output for {role} {label}; expected from input {comp.expected_input}.")
            components.append(comp)
            continue
        try:
            edata = parse_gaussian_output(output, prefer_correlated=prefer_correlated)
            comp.energy_data = edata
            comp.status = "ok" if edata.best_electronic_energy_hartree is not None else "no_energy"
            for w in edata.warnings:
                notes.append(f"{role} {label}: {w}")
        except Exception as exc:
            comp.status = "parse_error"
            notes.append(f"Could not parse output for {role} {label}: {exc}")
        components.append(comp)

    components.sort(key=component_sort_key)
    return components, notes


def compute_all_delta_results(components: Sequence[ComponentResult], requested: Sequence[str]) -> Tuple[List[DeltaEResult], List[str]]:
    notes: List[str] = []
    complex_components = [c for c in components if c.role == "complex"]
    fragment_components = [c for c in components if c.role == "fragment"]

    if not complex_components:
        notes.append("No complex component found in manifest; cannot compute normal DeltaE.")
        return [], notes
    if not fragment_components:
        notes.append("No fragment components found in manifest; cannot compute normal DeltaE.")
        return [], notes

    complex_comp = complex_components[0]
    if complex_comp.energy_data is None:
        notes.append("Complex output was not parsed; cannot compute DeltaE.")
        return [], notes

    results: List[DeltaEResult] = []
    for q in requested:
        cval = get_component_value(complex_comp.energy_data, q)
        frag_sum: Optional[float] = 0.0
        missing: List[str] = []
        for frag in fragment_components:
            if frag.energy_data is None:
                missing.append(frag.label)
                continue
            val = get_component_value(frag.energy_data, q)
            if val is None:
                missing.append(frag.label)
                continue
            frag_sum += frag.factor * val
        if missing:
            frag_sum = None
            notes.append(f"Could not compute {q}: missing value for fragment(s) {', '.join(missing)}.")
        if cval is None:
            notes.append(f"Could not compute {q}: missing complex value.")
        results.append(make_delta_result(q, cval, frag_sum))
    return results, notes


def quantities_from_args(args: argparse.Namespace, manifest: Dict[str, object]) -> List[str]:
    if args.quantities:
        return args.quantities
    thermo = args.thermo if args.thermo is not None else str(manifest.get("thermo", "none")).lower()
    if thermo == "all":
        return ["electronic", "zpe", "enthalpy", "gibbs"]
    if thermo == "zpe":
        return ["electronic", "zpe"]
    if thermo == "enthalpy":
        return ["electronic", "enthalpy"]
    if thermo == "gibbs":
        return ["electronic", "gibbs"]
    return ["electronic"]


def check_consistency(components: Sequence[ComponentResult]) -> List[str]:
    notes: List[str] = []
    mb: Dict[str, List[str]] = {}
    for comp in components:
        if comp.energy_data is None:
            continue
        key = f"{comp.role}:{comp.label}"
        token = comp.energy_data.method_basis_token or "UNPARSED"
        mb.setdefault(token, []).append(key)
    if len(mb) > 1:
        notes.append("Method/basis tokens differ or could not be parsed among outputs: " + "; ".join(f"{k} -> {','.join(v)}" for k, v in mb.items()))
    if any(comp.factor > 1 for comp in components if comp.role == "fragment"):
        notes.append("One or more representative fragment energies use factor > 1 for identical-fragment deduplication. The reported DeltaE includes those factors.")
    duplicates = [comp.label for comp in components if comp.role == "fragment_duplicate"]
    if duplicates:
        notes.append("fragment_duplicate entries are not added separately to the DeltaE sum; they are skipped by design and should be represented by the factor on the corresponding representative fragment. Duplicates listed: " + ", ".join(duplicates))
    return notes


def write_components_table(path: Path, components: Sequence[ComponentResult], force: bool) -> None:
    header = ["role", "label", "factor", "status", "output_file", "job", "energy_label", "electronic_Ha", "zpe_sum_Ha", "enthalpy_Ha", "gibbs_Ha", "normal_termination", "n_imaginary", "lowest_freq_cm-1"]
    rows = []
    for c in components:
        d = c.energy_data
        rows.append([
            c.role, c.label, c.factor, c.status, c.output_file or "NA", c.job.replace(" ", "_"),
            d.best_energy_label if d else "NA",
            fmt(d.best_electronic_energy_hartree) if d else "NA",
            fmt(d.sum_electronic_zpe_hartree) if d else "NA",
            fmt(d.sum_electronic_enthalpy_hartree) if d else "NA",
            fmt(d.sum_electronic_gibbs_hartree) if d else "NA",
            d.normal_termination if d else "NA",
            d.n_imaginary if d and d.n_imaginary is not None else "NA",
            fmt_small(d.lowest_frequency_cm1, 3) if d else "NA",
        ])
    write_table(path, header, rows, force)


def write_delta_table(path: Path, results: Sequence[DeltaEResult], force: bool) -> None:
    header = ["quantity", "complex_Ha", "fragment_sum_Ha", "delta_Ha", "delta_eV", "delta_kcalmol", "delta_kJmol"]
    rows = []
    for r in results:
        rows.append([r.quantity, fmt(r.complex_value_hartree), fmt(r.fragment_sum_hartree), fmt(r.delta_hartree), fmt_small(r.delta_ev, 8), fmt_small(r.delta_kcalmol, 6), fmt_small(r.delta_kjmol, 6)])
    write_table(path, header, rows, force)


def write_counterpoise_table(path: Path, cp: CounterpoiseData, force: bool) -> None:
    header = ["source", "normal_termination", "cp_corrected_total_Ha", "bsse_Ha", "bsse_kcalmol", "raw_interaction_Ha", "raw_interaction_kcalmol", "cp_corrected_interaction_Ha", "cp_corrected_interaction_kcalmol"]
    rows = [[cp.source, cp.normal_termination, fmt(cp.counterpoise_corrected_energy_hartree), fmt(cp.bsse_hartree), fmt_small(cp.bsse_kcalmol, 6), fmt(cp.raw_interaction_hartree), fmt_small(cp.raw_interaction_kcalmol, 6), fmt(cp.cp_corrected_interaction_hartree), fmt_small(cp.cp_corrected_interaction_kcalmol, 6)]]
    write_table(path, header, rows, force)


def recommendation_lines(manifest: Dict[str, object], components: Sequence[ComponentResult], results: Sequence[DeltaEResult], cp_data: Optional[CounterpoiseData]) -> List[str]:
    lines: List[str] = []
    mode = str(manifest.get("mode", "unknown"))
    lines.append(f"Workflow mode: {mode}.")
    if results:
        primary = results[0]
        if primary.delta_kcalmol is not None:
            sign = "stabilizing/favorable" if primary.delta_kcalmol < 0 else "destabilizing/unfavorable"
            lines.append(f"Primary {primary.quantity} DeltaE = {primary.delta_kcalmol:.6f} kcal/mol ({sign} with this sign convention).")
            lines.append("Sign convention: DeltaE = E(complex) - sum(E_fragments); negative means the complex is lower in energy than separated fragments.")
        else:
            lines.append("Primary DeltaE could not be computed because one or more energies were missing.")
    elif str(manifest.get("mode", "")).lower() == "counterpoise" or bool(manifest.get("counterpoise", False)):
        lines.append("Counterpoise mode active: the normal component DeltaE table is intentionally skipped; use the CP/BSSE summary for the counterpoise-corrected interaction energy.")
    else:
        lines.append("Primary DeltaE could not be computed because one or more energies were missing.")
    if cp_data:
        if cp_data.cp_corrected_interaction_kcalmol is not None:
            lines.append(f"Counterpoise-corrected interaction energy parsed: {cp_data.cp_corrected_interaction_kcalmol:.6f} kcal/mol.")
        else:
            lines.append("Counterpoise output was parsed, but a CP-corrected interaction energy was not confidently identified; inspect the CP output.")
    missing = [c for c in components if c.status in {"missing_output", "parse_error", "no_energy"}]
    if missing:
        lines.append("Some components are missing or incomplete; rerun/inspect those Gaussian jobs before using the final DeltaE.")
    imag = []
    for c in components:
        d = c.energy_data
        if d and d.n_imaginary and d.n_imaginary > 0:
            imag.append(f"{c.role}:{c.label} ({d.n_imaginary}, lowest {fmt_small(d.lowest_frequency_cm1,3)} cm^-1)")
    if imag:
        lines.append("Imaginary frequencies were found: " + "; ".join(imag) + ". Do not use these as confirmed minima for thermochemistry unless intended.")
        lines.append("If these should be minima, route the affected output(s) through the imaginary-frequency-fixing workflow, currently 2-2_fix_imaginary_frequency_v4.py, and rerun frequency checks.")
    if str(manifest.get("thermo", "none")).lower() != "none":
        lines.append("Thermochemistry was requested; ensure all stationary species in the thermochemical cycle have valid frequency outputs.")
    return lines


def write_summary(path: Path, manifest: Dict[str, object], components: Sequence[ComponentResult], results: Sequence[DeltaEResult], cp_data: Optional[CounterpoiseData], notes: Sequence[str], force: bool) -> None:
    lines: List[str] = []
    lines.append("=" * 80)
    lines.append("DELTA-E ANALYSIS SUMMARY")
    lines.append("=" * 80)
    lines.append(f"Definition : {manifest.get('definition', 'DeltaE = E(complex) - sum(E_fragments)')}")
    lines.append(f"Mode       : {manifest.get('mode', 'unknown')}")
    lines.append(f"Thermo     : {manifest.get('thermo', 'none')}")
    lines.append(f"Counterpoise manifest flag: {manifest.get('counterpoise', False)}")
    lines.append("")

    if results:
        lines.append("Delta results")
        lines.append("-" * 80)
        lines.append("quantity        delta_Ha          delta_eV          delta_kcal/mol      delta_kJ/mol")
        for r in results:
            lines.append(f"{r.quantity:<14} {fmt(r.delta_hartree):>16} {fmt_small(r.delta_ev,8):>16} {fmt_small(r.delta_kcalmol,6):>18} {fmt_small(r.delta_kjmol,6):>16}")
        lines.append("")

    if cp_data:
        lines.append("Counterpoise / BSSE")
        lines.append("-" * 80)
        lines.append(f"Output file                         : {cp_data.source}")
        lines.append(f"Normal termination                  : {cp_data.normal_termination}")
        lines.append(f"CP-corrected total energy (Ha)      : {fmt(cp_data.counterpoise_corrected_energy_hartree)}")
        lines.append(f"BSSE (Ha)                           : {fmt(cp_data.bsse_hartree)}")
        lines.append(f"BSSE (kcal/mol)                     : {fmt_small(cp_data.bsse_kcalmol,6)}")
        lines.append(f"Raw interaction energy (kcal/mol)   : {fmt_small(cp_data.raw_interaction_kcalmol,6)}")
        lines.append(f"CP-corrected interaction (kcal/mol) : {fmt_small(cp_data.cp_corrected_interaction_kcalmol,6)}")
        if cp_data.parsed_lines:
            lines.append("Parsed CP-related lines:")
            for line in cp_data.parsed_lines[:20]:
                lines.append(f"  {line}")
        lines.append("")

    lines.append("Components")
    lines.append("-" * 80)
    for c in components:
        d = c.energy_data
        lines.append(f"{c.role}:{c.label} factor={c.factor} status={c.status}")
        lines.append(f"  input : {c.expected_input}")
        lines.append(f"  output: {c.output_file or 'NA'}")
        if d:
            lines.append(f"  electronic energy ({d.best_energy_label}) Ha: {fmt(d.best_electronic_energy_hartree)}")
            lines.append(f"  G/H/ZPE sums Ha: G={fmt(d.sum_electronic_gibbs_hartree)} H={fmt(d.sum_electronic_enthalpy_hartree)} ZPE={fmt(d.sum_electronic_zpe_hartree)}")
            lines.append(f"  normal termination: {d.normal_termination}; n_imaginary={d.n_imaginary if d.n_imaginary is not None else 'NA'}; lowest_freq={fmt_small(d.lowest_frequency_cm1,3)}")
        lines.append("")

    recs = recommendation_lines(manifest, components, results, cp_data)
    if recs:
        lines.append("Recommendations")
        lines.append("-" * 80)
        for rec in recs:
            lines.append(f"- {rec}")
        lines.append("")

    if notes or (cp_data and cp_data.warnings):
        lines.append("Notes / warnings")
        lines.append("-" * 80)
        for note in notes:
            lines.append(f"- {note}")
        if cp_data:
            for w in cp_data.warnings:
                lines.append(f"- counterpoise: {w}")
        lines.append("")

    write_text(path, "\n".join(lines).rstrip() + "\n", force)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Analyze Gaussian complex/fragment DeltaE outputs from 2-5_deltaE_workflow_v6.py manifest. Version v2.", formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument("--manifest", required=True, help="DeltaE workflow manifest JSON from 2-5_deltaE_workflow_v6.py")
    p.add_argument("--output-dir", help="Directory containing Gaussian .log/.out files; default searches manifest directory and current directory")
    p.add_argument("--output", action="append", help="Override output file mapping, e.g. complex=complex.log, A=fragA.log, fragment:A=fragA.log")
    p.add_argument("--output-prefix", help="Prefix for analysis outputs")
    p.add_argument("--thermo", choices=["none", "zpe", "enthalpy", "gibbs", "all"], default=None, help="Thermochemistry quantity set to compute; defaults to manifest setting")
    p.add_argument("--quantity", dest="quantities", action="append", choices=["electronic", "zpe", "thermal", "enthalpy", "gibbs"], help="Specific quantity to compute; repeatable")
    p.add_argument("--prefer-correlated", action="store_true", help="Use correlated MP2/CC energies when parsed instead of SCF energy")
    p.add_argument("--json-output", help="Optional JSON output path")
    p.add_argument("--force", action="store_true", help="Overwrite existing analysis outputs")
    p.add_argument("--debug", action="store_true", help="Print traceback on errors")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    global _DEBUG_REQUESTED
    args = build_parser().parse_args(argv)
    _DEBUG_REQUESTED = bool(args.debug)
    manifest_path = Path(args.manifest)
    manifest = load_manifest(manifest_path)
    output_dir = Path(args.output_dir).resolve() if args.output_dir else None
    overrides = parse_output_overrides(args.output)

    prefix = sanitize_name(args.output_prefix or manifest_path.with_suffix("").name)
    summary_path = Path(f"{prefix}_deltaE_summary.txt")
    components_path = Path(f"{prefix}_deltaE_components.dat")
    results_path = Path(f"{prefix}_deltaE_results.dat")
    notes_path = Path(f"{prefix}_deltaE_warnings.txt")
    json_path = Path(args.json_output) if args.json_output else Path(f"{prefix}_deltaE_analysis.json")
    counterpoise_path_candidate = Path(f"{prefix}_counterpoise_summary.dat")

    resolved = [p.resolve() for p in [summary_path, components_path, results_path, notes_path, json_path, counterpoise_path_candidate]]
    if len(set(map(str, resolved))) < len(resolved):
        raise ValueError("Output paths collide. Use a different --output-prefix or --json-output.")

    components, notes = analyze_components(manifest, manifest_path, output_dir, overrides, args.prefer_correlated)
    notes.extend(check_consistency(components))

    quantities = quantities_from_args(args, manifest)
    results: List[DeltaEResult] = []
    cp_data: Optional[CounterpoiseData] = None

    if bool(manifest.get("counterpoise", False)) or str(manifest.get("mode", "")).lower() == "counterpoise":
        cp_comps = [c for c in components if c.role == "counterpoise_complex"]
        if cp_comps and cp_comps[0].output_file:
            cp_data = parse_counterpoise_output(Path(cp_comps[0].output_file))
        else:
            notes.append("Counterpoise manifest detected, but no counterpoise output file was found.")
    else:
        results, rnotes = compute_all_delta_results(components, quantities)
        notes.extend(rnotes)

    write_components_table(components_path, components, args.force)
    write_delta_table(results_path, results, args.force)

    cp_path = None
    if cp_data:
        cp_path = counterpoise_path_candidate
        write_counterpoise_table(cp_path, cp_data, args.force)

    if notes:
        write_text(notes_path, "\n".join(f"- {n}" for n in notes) + "\n", args.force)

    write_summary(summary_path, manifest, components, results, cp_data, notes, args.force)

    written = [str(summary_path), str(components_path), str(results_path)]
    if cp_path:
        written.append(str(cp_path))
    if notes:
        written.append(str(notes_path))

    payload = {
        "manifest": str(manifest_path),
        "mode": manifest.get("mode"),
        "thermo": manifest.get("thermo"),
        "quantities": quantities,
        "components": [asdict(c) for c in components],
        "delta_results": [asdict(r) for r in results],
        "counterpoise": asdict(cp_data) if cp_data else None,
        "notes": notes,
        "written_files": written + [str(json_path)],
    }
    write_text(json_path, json.dumps(payload, indent=2) + "\n", args.force)
    written.append(str(json_path))

    print(f"Wrote summary: {summary_path}")
    for f in written:
        if f != str(summary_path):
            print(f"Wrote: {f}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        if _DEBUG_REQUESTED:
            traceback.print_exc()
        raise SystemExit(2)
