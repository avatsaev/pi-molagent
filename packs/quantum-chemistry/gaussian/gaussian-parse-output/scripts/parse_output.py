#!/usr/bin/env python3
"""
Step 4-0: General Gaussian output parser for a future Gaussian agent.

This script reads a Gaussian .log/.out file and extracts the core information
needed by later workflow scripts:

- normal/error/incomplete termination
- route section and approximate job type
- Link0 values (%chk, %mem, %nprocshared)
- charge/multiplicity and spin label
- method, basis, solvation/SCRF
- formula, point group, molecular mass
- SCF/DFT energies
- optimization completion and final convergence table
- final geometry from the last Standard orientation block, with Input orientation fallback
- frequencies and imaginary-frequency count
- Gaussian thermochemistry corrections when present
- dipole moment and polarizability when present
- Mulliken and Hirshfeld/CM5 charge blocks when present

It does not submit jobs, repair jobs, or modify coordinates.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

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
import molio  # noqa: E402
from molio import elements, fmt_qc, fmt_xyz  # noqa: E402
from molio.model import Atom as MolioAtom, Structure  # noqa: E402
from gaussian_input import (GaussianInput, com_text, is_method_basis_word, method_basis_parts,  # noqa: E402
                            normalize_route_prefix, split_route_tokens, strip_route_hash,
                            word_options)  # (gaussian-input-builder)


HARTREE_TO_EV = 27.211386245988


def atomic_number_to_symbol(z: int) -> str:
    return elements.SYMBOLS[z] if 0 < z < len(elements.SYMBOLS) else "X"


def spin_label(multiplicity: Optional[int]) -> Optional[str]:
    labels = {
        1: "singlet",
        2: "doublet",
        3: "triplet",
        4: "quartet",
        5: "quintet",
        6: "sextet",
        7: "septet",
        8: "octet",
    }
    if multiplicity is None:
        return None
    return labels.get(int(multiplicity), f"multiplicity_{multiplicity}")


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def normalize_spaces(text: str) -> str:
    return re.sub(r"\s+", " ", str(text).strip())


def all_matches(pattern: str, text: str, flags: int = 0) -> List[re.Match[str]]:
    return list(re.finditer(pattern, text, flags))


def last_group(pattern: str, text: str, group: int | str = 1, flags: int = 0) -> Optional[str]:
    matches = all_matches(pattern, text, flags)
    if not matches:
        return None
    return str(matches[-1].group(group)).strip()


def parse_link0(text: str) -> Dict[str, Optional[str]]:
    def last_link0(key: str) -> Optional[str]:
        return last_group(rf"^\s*%\s*{re.escape(key)}\s*=\s*(\S+)", text, flags=re.IGNORECASE | re.MULTILINE)

    chk = last_link0("chk")
    mem = last_link0("mem")
    nprocshared = last_link0("nprocshared") or last_link0("nproc")

    # Gaussian often prints this even if %nprocshared is absent from the visible Link0 block.
    if nprocshared is None:
        nprocshared = last_group(r"Will use up to\s+(\d+)\s+processors", text, flags=re.IGNORECASE)

    return {"chk": chk, "mem": mem, "nprocshared": nprocshared}


IRC_POINT = re.compile(r"#\s+OF (POINTS ALONG THE PATH|STEPS)\b")  # an IRC step's lines, no route


def _dashed(line: str) -> bool:
    s = line.strip()
    return bool(s) and set(s) <= {"-"}


def _in_archive(lines: Sequence[str], i: int) -> bool:
    """Line i is in an archive block (it follows a ' 1\\1\\...' line within a few lines, none blank)."""
    for j in range(i - 1, max(-1, i - 11), -1):
        s = lines[j].strip()
        if not s:
            return False
        if s.startswith(("1\\1\\", "1|1|")):
            return True
    return False


def parse_route_cards(lines: Sequence[str]) -> List[str]:
    """Every route a log prints, in order, without repeats. A route starts at a line that begins with '#' (the first
    line given always; else not '##', the lines of anharmonic and SAC-CI tables, nor an IRC step's '# OF POINTS ALONG
    THE PATH' and '# OF STEPS' lines). Gaussian prints a route in lines of
    70 characters after a one-column margin and cuts words: a line that follows a full 70-character line goes on
    without a space, any other with one. The echo of a route (its '#' line after a dashed line, or the first line
    given, up to the next dashed line, no blank line between) is read whole: an IOp setting that starts a line
    (9/124=1), a backslash or a '#' in it are the route's. A route in an archive block (after a ' 1\\1\\...' line) is
    read up to the archive's '\\\\' that ends it. Any other route ends at a blank or dashed line, a line that starts
    with digits and '/' or a backslash, or its first backslash; after a short line, a line of more than 12 words is
    title text. Checked against the archive routes of the user's logs (test_folder/building-blocks/runs/
    route_probe.tsv)."""
    route_cards: List[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        start = line.lstrip()
        if start.startswith("#") and (i == 0 or not (start.startswith("##") or IRC_POINT.match(start))):
            text = line[1:] if line.startswith(" ") else line
            full = len(text.rstrip("\n")) >= 70
            end = None
            if i == 0 or _dashed(lines[i - 1]):
                end = next((j for j in range(i + 1, len(lines)) if not lines[j].strip() or _dashed(lines[j])), None)
                end = end if end is not None and _dashed(lines[end]) else None
            archive = end is None and _in_archive(lines, i)
            j = i + 1
            while j < len(lines):
                nxt = lines[j].strip()
                if end is not None:
                    if j == end:
                        break
                elif archive:
                    if not nxt or "\\\\" in text or "@" in text:
                        break
                # Stop at Gaussian dashed route footer, Link1 internal route, title separator, or blank line.
                elif not nxt or _dashed(nxt) or re.match(r"^\d+/", nxt) or re.match(r"^\d+\\", nxt):
                    break
                # After a short line, a line of many words is title text, not the route.
                elif not full and len(nxt.split()) > 12:
                    break
                piece = (lines[j][1:] if lines[j].startswith(" ") else lines[j]).rstrip("\n")
                text = text + piece if full else text.rstrip() + " " + piece.strip()
                full = len(piece) >= 70
                j += 1
            if end is not None:
                card = text
            elif archive:
                card = text.split("\\\\")[0].split("@")[0]
            else:
                card = text.split("\\")[0]
            route_cards.append(normalize_spaces(card))
            i = j
        i += 1
    # Remove duplicate internal echoes while preserving order.
    seen = set()
    unique: List[str] = []
    for r in route_cards:
        key = r.lower()
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique


def first_job_text(text: str) -> str:
    """The text of a log's first job: up to its second ' Initial command:' or ' Link1:  Proceeding to internal job step
    number' line (molio's fmt_qc.JOB_STARTS); the whole text for a log of one job."""
    lines = text.split("\n")
    starts = [i for i, ln in enumerate(lines) if ln.startswith(fmt_qc.JOB_STARTS)]
    return "\n".join(lines[:starts[1]]) if len(starts) > 1 else text


def clean_route_marker(route: Optional[str]) -> str:
    if not route:
        return ""
    return re.sub(r"^\s*#(?:\s*[PNTpnt]\b)?\s*", "", route).strip()


def parse_method_basis(route: Optional[str], text: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """(method, basis, the last SCF label of the log): the route's method/basis word (gaussian_input.is_method_basis_word:
    not a '/' that separates other words, as in td=(...)/6-31+g* or rhf/freq=(...)); an ONIOM route: its ONIOM(...)
    word and Mixed (Gaussian's archive name for its several basis sets); else the last SCF label and the last
    'Standard basis' line of the route's job, the first (the whole log's when that job prints none)."""
    method = None
    basis = None
    tokens = split_route_tokens(route or "")
    word = next((t for t in tokens if is_method_basis_word(t)), None)
    if word is not None:
        before, after = method_basis_parts(word)
        method = before.strip()
        # Basis may include trailing punctuation, but keep GenECP, 6-31G(d,p), etc.
        basis = after.strip().rstrip(",")
    else:
        oniom = next((t for t in tokens if re.match(r"oniom\s*(?:=\s*)?\(", t, re.IGNORECASE)), None)
        if oniom is not None:
            method, basis = oniom, "Mixed"
    first = first_job_text(text)

    scf_method = None
    m = all_matches(r"SCF Done:\s+E\(([^)]+)\)\s*=", text)
    if m:
        scf_method = m[-1].group(1).strip()
        if method is None:
            # Remove leading R/U only if route method is missing; preserve the actual SCF label separately.
            mf = all_matches(r"SCF Done:\s+E\(([^)]+)\)\s*=", first)
            method = mf[-1].group(1).strip() if mf else scf_method

    standard_basis = (last_group(r"Standard basis:\s+([^\n]+)", first, flags=re.IGNORECASE)
                      or last_group(r"Standard basis:\s+([^\n]+)", text, flags=re.IGNORECASE))
    if standard_basis:
        # Example: "6-31G(d,p) (6D, 7F)" -> "6-31G(d,p)": only the trailing (nD, nF) group goes
        std = re.sub(r"\s*\(\s*\d+D\s*,\s*\d+F\s*\)\s*$", "", standard_basis, flags=re.IGNORECASE).strip()
        if std:
            basis = basis or std

    return method, basis, scf_method


def infer_job_type(route: Optional[str]) -> str:
    body = clean_route_marker(route).lower()
    # Avoid false positives where "opt" appears inside an unrelated word by using loose token logic.
    has_freq = bool(re.search(r"\bfreq\b|\bfrequency\b", body))
    has_opt = bool(re.search(r"\bopt\b|\bopt\s*=|opt\(", body))
    has_td = bool(re.search(r"\btd\b|td\(|tddft|td-dft", body))
    has_nmr = bool(re.search(r"\bnmr\b|\bgiao\b", body))
    has_irc = bool(re.search(r"\birc\b", body))
    has_scan = "modredundant" in body or "scan" in body
    has_ts = "ts," in body or "ts)" in body or "transition" in body

    if has_opt and has_freq:
        return "optfreq"
    if has_td:
        return "tddft"
    if has_nmr:
        return "nmr"
    if has_irc:
        return "irc"
    if has_scan:
        return "scan"
    if has_ts:
        return "ts_opt"
    if has_freq:
        return "freq"
    if has_opt:
        return "opt"
    if body:
        return "sp"
    return "unknown"


def parse_solvation(route: Optional[str], text: str) -> Dict[str, Optional[str]]:
    route_text = route or ""
    scrf = None
    model = None
    solvent = None

    m = re.search(r"SCRF\s*=\s*(\([^)]*\)|[^\s]+)", route_text, flags=re.IGNORECASE)
    if m:
        scrf = m.group(0).strip()
        inside = m.group(1).strip()
        model_m = re.match(r"\(?\s*([^,\s)]+)", inside)
        if model_m:
            model = model_m.group(1)
        solvent_m = re.search(r"Solvent\s*=\s*([^,)\s]+)", inside, flags=re.IGNORECASE)
        if solvent_m:
            solvent = solvent_m.group(1)

    eps = last_group(r"^\s*Eps\s*=\s*([-+]?\d+(?:\.\d+)?(?:[Ee][-+]?\d+)?)", text, flags=re.IGNORECASE | re.MULTILINE)
    return {"scrf": scrf, "model": model, "solvent": solvent, "eps": float(eps) if eps is not None else None}


def _system_charge_line(rest: str) -> bool:
    """A charge line of the whole system: not a counterpoise fragment's ('in fragment 2.'), not an ONIOM line of the
    model or middle system ('for high level calculation on model system.'; the real system's line is kept)."""
    rest = rest.lower()
    return "in fragment" not in rest and ("level calculation on" not in rest or "real" in rest)


def parse_charge_multiplicity(text: str) -> Tuple[Optional[int], Optional[int]]:
    """The last charge and multiplicity line of the log that is the whole system's: in a counterpoise log the "in
    supermolecule" line, not a fragment's; in an ONIOM log the real system's, not the model or middle system's."""
    matches = [m for m in all_matches(r"Charge\s*=\s*([-+]?\d+)\s+Multiplicity\s*=\s*(\d+)([^\n]*)", text, flags=re.IGNORECASE)
               if _system_charge_line(m.group(3))]
    if matches:
        return int(matches[-1].group(1)), int(matches[-1].group(2))
    # Some outputs may print the input charge/multiplicity line as bare integers; do not guess from that here.
    return None, None


ORIENTATIONS = (("Input orientation:", "last_input_orientation"), ("Z-Matrix orientation:", "last_z_matrix_orientation"),
                ("Standard orientation:", "last_standard_orientation"))


def choose_final_geometry(text: str, orientation: str = "as given") -> Tuple[Optional[List[Dict[str, Any]]], Optional[str], Dict[str, int]]:
    """The last geometry of the log as molio reads it (as given: Input orientation, else Z-Matrix, else Standard;
    orientation="standard": Standard first, the frame of the normal modes; the last job's when it prints one), its
    source and the block counts (and translation_vectors, the number of a periodic geometry's translation vectors,
    which are no atoms)."""
    lines = text.split("\n")
    heads = [ln.strip() for ln in lines]
    counts = {"standard_orientation_blocks": heads.count("Standard orientation:"),
              "input_orientation_blocks": heads.count("Input orientation:")}
    kind = fmt_qc.last_geometry_kind(lines, orientation)
    if kind is None:
        return None, None, counts
    source = next(label for head, label in ORIENTATIONS if head == kind)
    m = fmt_qc.read_gaussian_output(text, -1, orientation=orientation)
    geom = [{"center": k, "atomic_number": elements.Z.get(a.el, 0), "atomic_type": 0, "symbol": a.el,
             "x": a.x, "y": a.y, "z": a.z} for k, a in enumerate(m.atoms, 1)]
    tv = 3 if m.cell is not None else next((int(n.split()[1]) for n in m.notes if "translation vectors" in n), 0)
    if tv:
        counts["translation_vectors"] = tv
    return geom, source, counts


@dataclass
class LogSource:
    """A finished job as the start of the next one: the last geometry as given, its charge and multiplicity,
    the first route, Link 0 (%chk, %mem, %nprocshared) and whether it optimized and ended normally."""
    path: Path
    atoms: List[Tuple[str, float, float, float]]
    orientation: str
    charge_mult: Optional[Tuple[int, int]]
    optimization_completed: bool
    normal_termination: bool
    route: Optional[str] = None
    link0: Dict[str, str] = field(default_factory=dict)


def log_source(path: Path, orientation: str = "as given") -> LogSource:
    """The LogSource of a Gaussian log (orientation: choose_final_geometry); normal_termination: parse_termination
    (the last job's). ValueError when it holds no orientation block, or its geometry is periodic (translation
    vectors, which a new input of the gaussian skills would not carry)."""
    text = molio.read_text(str(path))
    lines = text.splitlines()
    geom, source, counts = choose_final_geometry(text, orientation)
    if not geom:
        raise ValueError(
            f"Could not find a Standard orientation or Input orientation coordinate table in {path}. "
            "Use --oldchk mode or provide an optimized Gaussian input with coordinates."
        )
    if counts.get("translation_vectors"):
        raise ValueError(f"{path} is a periodic (PBC) job: its {counts['translation_vectors']} translation vectors "
                         "would not be written into the new input; write the periodic input by hand.")
    charge, mult = parse_charge_multiplicity(text)
    cards = parse_route_cards(lines)
    return LogSource(
        path=path,
        atoms=[(a["symbol"], a["x"], a["y"], a["z"]) for a in geom],
        orientation=next(head.rstrip(":") for head, label in ORIENTATIONS if label == source),
        charge_mult=(charge, mult) if charge is not None and mult is not None else None,
        optimization_completed=any("Optimization completed" in line for line in lines),
        normal_termination=parse_termination(text) == "normal_termination",
        route=normalize_route_prefix(cards[0]) if cards else None,
        link0={k: v for k, v in parse_link0(text).items() if v},
    )


def log_template(src: LogSource) -> Optional[GaussianInput]:
    """The log as a template input (route, Link 0, charge and multiplicity, title = the log's stem); None
    without a route."""
    if not src.route:
        return None
    return GaussianInput(path=src.path, link0=dict(src.link0), route=src.route, title_lines=[src.path.stem],
                         charge_mult=src.charge_mult, coordinates=[], post_blocks=[], raw_lines=[])


SCF_DONE = r"SCF Done:\s+E\(([^)]+)\)\s*=\s*([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)\s+A\.U\.\s+after\s+(\d+)\s+cycles"
COUNTERPOISE_STEP = re.compile(r"Counterpoise: doing (full-system calculation|calculation for fragment)"
                               r"|(Counterpoise corrected energy|Initial command:|Proceeding to internal job step number)")


def parse_scf_energies(text: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for m in re.finditer(SCF_DONE, text, flags=re.IGNORECASE):  # Gaussian prints 'A.U. after' and 'a.u. after'
        out.append({
            "method_label": m.group(1).strip(),
            "energy_hartree": float(m.group(2).replace("D", "E").replace("d", "e")),
            "scf_cycles": int(m.group(3)),
        })
    return out


def system_scf_energies(text: str) -> List[Dict[str, Any]]:
    """The SCF energies of the whole system, each with the offset in text where its SCF Done line starts
    (text.count("\\n", 0, offset) is its line index): in a counterpoise log the SCF energies of the fragment
    calculations ('Counterpoise: doing calculation for fragment ...', up to the next full-system calculation, the
    counterpoise summary or the next job) are left out; any other log gives every SCF energy (parse_scf_energies)."""
    full_system = "Counterpoise: doing" not in text
    steps = [] if full_system else [(m.start(), m.group(1) is None or m.group(1).startswith("full"))
                                    for m in COUNTERPOISE_STEP.finditer(text)]
    out: List[Dict[str, Any]] = []
    for m in re.finditer(SCF_DONE, text, flags=re.IGNORECASE):
        before = [full for at, full in steps if at < m.start()]
        if before and not before[-1]:
            continue
        out.append({"method_label": m.group(1).strip(),
                    "energy_hartree": float(m.group(2).replace("D", "E").replace("d", "e")),
                    "scf_cycles": int(m.group(3)), "offset": text.rfind("\n", 0, m.start()) + 1})
    return out


def parse_counterpoise(text: str) -> List[Dict[str, float]]:
    """Each 'Counterpoise corrected energy =' of a counterpoise log with the 'BSSE energy =' after it, in Hartree."""
    out: List[Dict[str, float]] = []
    for m in re.finditer(r"Counterpoise corrected energy\s*=\s*([-+]?\d+\.\d+)\s*\n\s*BSSE energy\s*=\s*([-+]?\d+\.\d+)", text):
        out.append({"corrected_energy_hartree": float(m.group(1)), "bsse_hartree": float(m.group(2))})
    return out



def parse_offset_list(text: Optional[str]) -> Optional[List[int]]:
    """Parse comma-separated non-negative integer offsets.

    HOMO-n uses n=0 for HOMO, n=1 for HOMO-1, etc.
    LUMO+m uses m=0 for LUMO, m=1 for LUMO+1, etc.
    """
    if text is None:
        return None
    vals: List[int] = []
    for part in re.split(r"[,;\s]+", str(text).strip()):
        if not part:
            continue
        val = int(part)
        if val < 0:
            raise ValueError("Orbital offsets must be non-negative integers.")
        vals.append(val)
    return sorted(set(vals))


def orbital_energy_record(label: str, offset: int, energy_hartree: float) -> Dict[str, Any]:
    return {
        "label": label,
        "offset": offset,
        "energy_hartree": energy_hartree,
        "energy_eV": energy_hartree * HARTREE_TO_EV,
    }


def parse_orbital_energies(
    text: str,
    orbital_window: int = 0,
    homo_offsets: Optional[Sequence[int]] = None,
    lumo_offsets: Optional[Sequence[int]] = None,
) -> Dict[str, Any]:
    """Parse the LAST Gaussian orbital-eigenvalue set.

    Gaussian can print occupied/virtual eigenvalues many times in one .log file
    because each optimization step may have its own SCF/population-analysis
    section.  For reporting HOMO/LUMO we must use the eigenvalue block that
    belongs to the last SCF calculation, not a concatenation of all previous
    blocks.  This routine therefore collects contiguous eigenvalue blocks and
    selects the last block that contains both occupied and virtual orbitals.
    """
    line_re = re.compile(
        r"^\s*(?:(Alpha|Beta)\s+)?(occ\.|virt\.)\s+eigenvalues\s+--\s+(.+)$",
        flags=re.IGNORECASE,
    )

    blocks: List[Dict[str, Dict[str, List[float]]]] = []
    current: Optional[Dict[str, Dict[str, List[float]]]] = None

    def has_values(block: Optional[Dict[str, Dict[str, List[float]]]]) -> bool:
        if not block:
            return False
        for vals in block.values():
            if vals.get("occupied_hartree") or vals.get("virtual_hartree"):
                return True
        return False

    for line in text.splitlines():
        m = line_re.match(line)
        if m:
            if current is None:
                current = {}
            spin = (m.group(1) or "alpha").lower()
            kind = "occupied_hartree" if m.group(2).lower().startswith("occ") else "virtual_hartree"
            ch = current.setdefault(spin, {"occupied_hartree": [], "virtual_hartree": []})
            for token in m.group(3).replace("D", "E").replace("d", "e").split():
                try:
                    ch[kind].append(float(token))
                except ValueError:
                    pass
        else:
            if has_values(current):
                blocks.append(current or {})
            current = None
    if has_values(current):
        blocks.append(current or {})

    complete_blocks = []
    for block in blocks:
        for vals in block.values():
            if vals.get("occupied_hartree") and vals.get("virtual_hartree"):
                complete_blocks.append(block)
                break

    channels = complete_blocks[-1] if complete_blocks else (blocks[-1] if blocks else {})

    requested_homo_offsets = sorted(set(homo_offsets if homo_offsets is not None else range(max(0, orbital_window) + 1)))
    requested_lumo_offsets = sorted(set(lumo_offsets if lumo_offsets is not None else range(max(0, orbital_window) + 1)))

    channel_results: Dict[str, Any] = {}
    all_homo_candidates: List[Tuple[str, float]] = []
    all_lumo_candidates: List[Tuple[str, float]] = []

    for spin, vals in channels.items():
        occ = vals.get("occupied_hartree", [])
        virt = vals.get("virtual_hartree", [])
        result: Dict[str, Any] = {
            "occupied_hartree": occ,
            "virtual_hartree": virt,
            "number_occupied": len(occ),
            "number_virtual": len(virt),
        }
        if occ:
            homo = occ[-1]
            result["homo_hartree"] = homo
            result["homo_eV"] = homo * HARTREE_TO_EV
            all_homo_candidates.append((spin, homo))
        if virt:
            lumo = virt[0]
            result["lumo_hartree"] = lumo
            result["lumo_eV"] = lumo * HARTREE_TO_EV
            all_lumo_candidates.append((spin, lumo))
        if occ and virt:
            gap = virt[0] - occ[-1]
            result["homo_lumo_gap_hartree"] = gap
            result["homo_lumo_gap_eV"] = gap * HARTREE_TO_EV

        selected_homos: List[Dict[str, Any]] = []
        for n in requested_homo_offsets:
            idx = len(occ) - 1 - n
            if 0 <= idx < len(occ):
                label = "HOMO" if n == 0 else f"HOMO-{n}"
                selected_homos.append(orbital_energy_record(label, n, occ[idx]))
        selected_lumos: List[Dict[str, Any]] = []
        for m_off in requested_lumo_offsets:
            if 0 <= m_off < len(virt):
                label = "LUMO" if m_off == 0 else f"LUMO+{m_off}"
                selected_lumos.append(orbital_energy_record(label, m_off, virt[m_off]))

        selected_gaps: List[Dict[str, Any]] = []
        for h in selected_homos:
            for l in selected_lumos:
                gap_h = l["energy_hartree"] - h["energy_hartree"]
                selected_gaps.append({
                    "from": h["label"],
                    "to": l["label"],
                    "gap_hartree": gap_h,
                    "gap_eV": gap_h * HARTREE_TO_EV,
                })
        result["selected_homos"] = selected_homos
        result["selected_lumos"] = selected_lumos
        result["selected_gaps"] = selected_gaps
        channel_results[spin] = result

    overall: Dict[str, Any] = {}
    if all_homo_candidates:
        spin, homo = max(all_homo_candidates, key=lambda x: x[1])
        overall["homo_spin"] = spin
        overall["homo_hartree"] = homo
        overall["homo_eV"] = homo * HARTREE_TO_EV
    if all_lumo_candidates:
        spin, lumo = min(all_lumo_candidates, key=lambda x: x[1])
        overall["lumo_spin"] = spin
        overall["lumo_hartree"] = lumo
        overall["lumo_eV"] = lumo * HARTREE_TO_EV
    if "homo_hartree" in overall and "lumo_hartree" in overall:
        gap = overall["lumo_hartree"] - overall["homo_hartree"]
        overall["homo_lumo_gap_hartree"] = gap
        overall["homo_lumo_gap_eV"] = gap * HARTREE_TO_EV

    return {
        "units": "Hartree for raw Gaussian eigenvalues; eV values use 1 Hartree = 27.211386245988 eV",
        "source": "last complete occupied/virtual eigenvalue block in the Gaussian output",
        "number_of_orbital_blocks_found": len(blocks),
        "number_of_complete_orbital_blocks_found": len(complete_blocks),
        "channels": channel_results,
        "overall": overall,
        "requested_homo_offsets": requested_homo_offsets,
        "requested_lumo_offsets": requested_lumo_offsets,
    }


def parse_optimization(text: str) -> Dict[str, Any]:
    completed = "Optimization completed" in text
    stationary = "Stationary point found" in text
    stopped = bool(re.search(r"Optimization stopped|Number of steps exceeded|Maximum number of cycles exceeded", text, flags=re.IGNORECASE))

    convergence_tables: List[Dict[str, Any]] = []
    current: Dict[str, Dict[str, Any]] = {}
    row_re = re.compile(
        r"^\s*(Maximum Force|RMS\s+Force|Maximum Displacement|RMS\s+Displacement)\s+"
        r"([-+]?\d*\.\d+(?:[DEde][-+]?\d+)?)\s+"
        r"([-+]?\d*\.\d+(?:[DEde][-+]?\d+)?)\s+"
        r"(YES|NO)\s*$",
        flags=re.IGNORECASE,
    )
    for line in text.splitlines():
        m = row_re.match(line)
        if m:
            label = normalize_spaces(m.group(1)).lower().replace(" ", "_")
            current[label] = {
                "value": float(m.group(2).replace("D", "E").replace("d", "e")),
                "threshold": float(m.group(3).replace("D", "E").replace("d", "e")),
                "converged": m.group(4).upper() == "YES",
            }
            if len(current) == 4:
                convergence_tables.append(current)
                current = {}

    final_conv = convergence_tables[-1] if convergence_tables else None
    opt_step_count = len(re.findall(r"\n\s*Step number\s+\d+", text, flags=re.IGNORECASE))
    if opt_step_count == 0:
        # Gaussian often does not print "Step number" in compact form; count convergence tables as a useful proxy.
        opt_step_count = len(convergence_tables) if convergence_tables else None

    rms_gradient_norm = None
    if final_conv and "rms_force" in final_conv:
        rms_gradient_norm = final_conv["rms_force"]["value"]

    return {
        "optimization_completed": completed,
        "stationary_point_found": stationary,
        "optimization_stopped_or_failed": stopped and not completed,
        "optimization_steps_estimate": opt_step_count,
        "final_convergence": final_conv,
        "rms_gradient_norm_hartree_per_bohr": rms_gradient_norm,
    }


def frequency_tables(text: str) -> List[Tuple[List[float], bool]]:
    """Each frequency table of a log, in order: its 'Frequencies --' values (unscaled) after a 'Harmonic frequencies
    (cm**-1)' header (the values before the first header, a log without headers: one table), and whether it is
    complete (a '- Thermochemistry -' block follows it before the next header)."""
    tables: List[Tuple[List[float], bool]] = [([], False)]
    for line in text.split("\n"):
        if "Harmonic frequencies (cm**-1)" in line:
            tables.append(([], False))
        elif line.strip() == "- Thermochemistry -":
            tables[-1] = (tables[-1][0], True)
        else:
            m = re.search(r"Frequencies\s+--\s+([^\n]+)", line)
            if m:
                for token in m.group(1).split():
                    try:
                        tables[-1][0].append(float(token))
                    except ValueError:
                        pass
    return [t for t in tables if t[0]]


def parse_frequencies(text: str, scale: float = 1.0) -> Dict[str, Any]:
    """The frequencies of the log's last complete frequency table (frequency_tables; none complete: its last
    table), times scale: a log of several frequency jobs or steps (Opt=CalcAll, IRC, an anharmonic job that prints
    its table again) gives its last table once."""
    tables = frequency_tables(text)
    complete = [t for t, done in tables if done]
    freqs = [f * scale for f in (complete[-1] if complete else tables[-1][0] if tables else [])]
    imag = [f for f in freqs if f < 0.0]
    low_positive = [f for f in freqs if f > 0.0]
    return {
        "frequency_scale_factor": scale,
        "frequencies_cm-1": freqs,
        "number_of_frequencies": len(freqs),
        "imaginary_frequencies_cm-1": imag,
        "number_of_imaginary_frequencies": len(imag),
        "most_negative_frequency_cm-1": min(imag) if imag else None,
        "lowest_positive_frequency_cm-1": min(low_positive) if low_positive else None,
        "low_frequencies_below_50_cm-1": [f for f in low_positive if f < 50.0],
        "low_frequencies_below_100_cm-1": [f for f in low_positive if f < 100.0],
    }


def parse_thermochemistry(text: str) -> Dict[str, Any]:
    thermo: Dict[str, Any] = {}
    m = all_matches(
        r"Temperature\s+([-+]?\d*\.\d+)\s+Kelvin\.\s+Pressure\s+([-+]?\d*\.\d+)\s+Atm\.",
        text,
        flags=re.IGNORECASE,
    )
    if m:
        thermo["temperature_K"] = float(m[-1].group(1))
        thermo["pressure_atm"] = float(m[-1].group(2))

    mass = last_group(r"Molecular mass:\s+([-+]?\d*\.\d+)\s+amu", text, flags=re.IGNORECASE)
    if mass is not None:
        thermo["molecular_mass_amu"] = float(mass)

    ignored_imag = last_group(r"(\d+)\s+imaginary frequencies ignored", text, flags=re.IGNORECASE)
    if ignored_imag is not None:
        thermo["imaginary_frequencies_ignored_in_thermochemistry"] = int(ignored_imag)

    correction_patterns = {
        "zero_point_correction_hartree": r"Zero-point correction=\s*([-+]?\d*\.\d+)",
        "thermal_correction_to_energy_hartree": r"Thermal correction to Energy=\s*([-+]?\d*\.\d+)",
        "thermal_correction_to_enthalpy_hartree": r"Thermal correction to Enthalpy=\s*([-+]?\d*\.\d+)",
        "thermal_correction_to_gibbs_free_energy_hartree": r"Thermal correction to Gibbs Free Energy=\s*([-+]?\d*\.\d+)",
        "sum_electronic_zero_point_hartree": r"Sum of electronic and zero-point Energies=\s*([-+]?\d*\.\d+)",
        "sum_electronic_thermal_energy_hartree": r"Sum of electronic and thermal Energies=\s*([-+]?\d*\.\d+)",
        "sum_electronic_thermal_enthalpy_hartree": r"Sum of electronic and thermal Enthalpies=\s*([-+]?\d*\.\d+)",
        "sum_electronic_thermal_free_energy_hartree": r"Sum of electronic and thermal Free Energies=\s*([-+]?\d*\.\d+)",
    }
    for key, pat in correction_patterns.items():
        val = last_group(pat, text, flags=re.IGNORECASE)
        if val is not None:
            thermo[key] = float(val)

    # Thermal table: E(Thermal), Cv, S.
    lines = text.splitlines()
    components: Dict[str, Dict[str, float]] = {}
    for i, line in enumerate(lines):
        if "E (Thermal)" in line and "CV" in line and "S" in line:
            for j in range(i + 1, min(i + 80, len(lines))):
                row = lines[j]
                mrow = re.match(
                    r"^\s*(Total|Electronic|Translational|Rotational|Vibrational)\s+"
                    r"([-+]?\d*\.\d+)\s+([-+]?\d*\.\d+)\s+([-+]?\d*\.\d+)",
                    row,
                    flags=re.IGNORECASE,
                )
                if mrow:
                    label = mrow.group(1).lower()
                    components[label] = {
                        "E_thermal_kcal_mol": float(mrow.group(2)),
                        "Cv_cal_mol_K": float(mrow.group(3)),
                        "S_cal_mol_K": float(mrow.group(4)),
                    }
                elif components and row.strip().startswith("Q"):
                    break
            break
    if components:
        thermo["thermal_components"] = components
        if "total" in components:
            thermo["E_thermal_kcal_mol"] = components["total"]["E_thermal_kcal_mol"]
            thermo["heat_capacity_Cv_cal_mol_K"] = components["total"]["Cv_cal_mol_K"]
            thermo["entropy_S_cal_mol_K"] = components["total"]["S_cal_mol_K"]

    return thermo


def parse_dipole(text: str) -> Optional[Dict[str, float]]:
    pattern = (
        r"Dipole moment[^\n]*Debye\):\s*\n"
        r"\s*X=\s*([-+]?\d*\.\d+)\s+Y=\s*([-+]?\d*\.\d+)\s+Z=\s*([-+]?\d*\.\d+)\s+Tot=\s*([-+]?\d*\.\d+)"
    )
    matches = all_matches(pattern, text, flags=re.IGNORECASE)
    if not matches:
        return None
    m = matches[-1]
    return {"x_debye": float(m.group(1)), "y_debye": float(m.group(2)), "z_debye": float(m.group(3)), "total_debye": float(m.group(4))}


def parse_polarizability(text: str) -> Optional[Dict[str, Any]]:
    iso_matches = all_matches(r"Isotropic polarizability[^\n]*?([-+]?\d*\.\d+)\s+Bohr\*\*3", text, flags=re.IGNORECASE)
    if iso_matches:
        return {"isotropic_au": float(iso_matches[-1].group(1)), "source": "Isotropic polarizability line"}

    exact_matches = all_matches(r"Exact polarizability:\s+([^\n]+)", text, flags=re.IGNORECASE)
    if exact_matches:
        vals: List[float] = []
        for token in exact_matches[-1].group(1).split():
            try:
                vals.append(float(token.replace("D", "E")))
            except ValueError:
                pass
        # Gaussian lower-triangular order: xx, yx, yy, zx, zy, zz.
        if len(vals) >= 6:
            iso = (vals[0] + vals[2] + vals[5]) / 3.0
            return {"isotropic_au": iso, "tensor_lower_triangular_au": vals[:6], "source": "Exact polarizability tensor"}
    return None


def parse_charges(text: str) -> Dict[str, Any]:
    charges: Dict[str, Any] = {}

    mulliken_blocks = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if re.match(r"\s*Mulliken charges:\s*$", lines[i], flags=re.IGNORECASE):
            block: List[Dict[str, Any]] = []
            j = i + 1
            while j < len(lines):
                row = lines[j]
                if "Sum of Mulliken charges" in row:
                    break
                m = re.match(r"^\s*(\d+)\s+([A-Za-z]{1,3})\s+([-+]?\d*\.\d+)", row)
                if m:
                    block.append({"atom_index": int(m.group(1)), "symbol": m.group(2), "charge": float(m.group(3))})
                j += 1
            if block:
                mulliken_blocks.append(block)
            i = j
        i += 1
    if mulliken_blocks:
        charges["mulliken"] = mulliken_blocks[-1]

    # The last full Hirshfeld block (every atom; with a CM5 column in Gaussian 16): its raw text and its rows.
    # The 'hydrogens summed into heavy atoms' block and the blocks of earlier steps are not taken.
    full = [i for i, line in enumerate(lines)
            if "Hirshfeld" in line and "charge" in line and "summed into heavy atoms" not in line]
    if full:
        i = full[-1]
        has_cm5 = "CM5" in lines[i] or (i + 1 < len(lines) and "CM5" in lines[i + 1])
        raw: List[str] = []
        rows: List[Dict[str, Any]] = []
        for j in range(i, min(i + 100000, len(lines))):
            row = lines[j]
            raw.append(row.rstrip())
            if j > i and (not row.strip() or "Tot" in row or "Dipole moment" in row or "Mulliken" in row):
                break
            m = re.match(r"^\s*(\d+)\s+([A-Za-z]{1,3})\s+([-+]?\d*\.\d+)(?:\s+[-+]?\d*\.\d+){0,6}\s*$", row)
            if m:
                nums = [float(x) for x in re.findall(r"[-+]?\d*\.\d+", row)]
                rows.append({"atom_index": int(m.group(1)), "symbol": m.group(2), "numeric_columns": nums,
                             "hirshfeld_charge_guess": nums[0], "cm5_charge_guess": nums[-1] if has_cm5 else None})
        charges["hirshfeld_cm5_raw_block"] = raw
        if rows:
            charges["hirshfeld_cm5_rows_guess"] = rows

    return charges


CM5_HEADER = "Hirshfeld charges, spin densities, dipoles, and CM5 charges"


def cm5_rows(text: str) -> Tuple[List[Tuple[int, str, float]], float]:
    """The atom rows of the last Hirshfeld/CM5 block of a Pop=Hirshfeld log, [(index, symbol, CM5 charge)]
    (rows of 8 fields: index, symbol, Q-H, S-H, Dx, Dy, Dz, Q-CM5), and the CM5 total of its Tot row (0.0 when
    the row is missing). ValueError when the log holds no such block."""
    lines = text.split("\n")
    header_positions = [i for i, l in enumerate(lines) if CM5_HEADER in l]
    if not header_positions:
        raise ValueError("CM5 header not found")
    rows: List[Tuple[int, str, float]] = []
    tot_q = 0.0
    i = header_positions[-1] + 2
    while i < len(lines):
        toks = lines[i].split()
        if not toks:
            break
        if toks[0].lower() == "tot":
            try:
                tot_q = float(toks[-1])
            except ValueError:
                pass
            break
        if len(toks) >= 8 and toks[0].isdigit():
            try:
                rows.append((int(toks[0]), toks[1], float(toks[7])))
            except ValueError:
                break
        i += 1
    return rows, tot_q


def detect_common_errors(text: str) -> List[str]:
    checks = [
        (r"Error termination", "Gaussian error termination"),
        (r"Convergence failure", "SCF or optimization convergence failure"),
        (r"SCF has not converged", "SCF did not converge"),
        (r"Maximum number of cycles exceeded", "Maximum cycles exceeded"),
        (r"Number of steps exceeded", "Optimization step limit exceeded"),
        (r"Erroneous write|FileIO operation", "File I/O error"),
        (r"No such file or directory", "Missing file/path"),
        (r"End of file in ZSymb|Error in Z-matrix|Z-matrix error|Problem with the distance matrix", "Input geometry/Z-matrix problem"),
        (r"Atomic number out of range|basis set data|No basis functions", "Basis-set problem"),
        (r"The combination of multiplicity", "Charge/multiplicity inconsistency"),
        (r"Warning -- assumption of classical behavior for rotation", "Thermochemistry rotation warning"),
        (r"imaginary frequencies ignored", "Thermochemistry ignored imaginary frequencies"),
    ]
    found = []
    for pat, msg in checks:
        if re.search(pat, text, flags=re.IGNORECASE):
            if msg not in found:
                found.append(msg)
    return found


def parse_termination(text: str) -> str:
    """How the log's last job ended, judged on its text (after its last ' Initial command:' or ' Link1:  Proceeding
    to internal job step number' line, molio's fmt_qc.last_job_start): normal_termination when it prints Normal
    termination of Gaussian and no Error termination after it, error_termination when it prints Error termination,
    else incomplete_or_still_running (an Opt Freq killed in its Freq step, a job still running)."""
    lines = text.split("\n")
    text = "\n".join(lines[fmt_qc.last_job_start(lines):])
    if "Normal termination of Gaussian" in text:
        # If an error occurs after a normal termination in the same job, error wins only if it appears later.
        normal_positions = [m.start() for m in re.finditer(r"Normal termination of Gaussian", text)]
        error_positions = [m.start() for m in re.finditer(r"Error termination", text)]
        if error_positions and error_positions[-1] > normal_positions[-1]:
            return "error_termination"
        return "normal_termination"
    if "Error termination" in text:
        return "error_termination"
    return "incomplete_or_still_running"


def parse_gaussian_output(
    path: Path,
    frequency_scale: float = 1.0,
    orbital_window: int = 0,
    homo_offsets: Optional[Sequence[int]] = None,
    lumo_offsets: Optional[Sequence[int]] = None,
) -> Dict[str, Any]:
    text = read_text(path)
    lines = text.splitlines()
    route_cards = parse_route_cards(lines)
    route = route_cards[0] if route_cards else None
    method, basis, scf_method_label = parse_method_basis(route, text)
    charge, multiplicity = parse_charge_multiplicity(text)
    geom, geom_source, geom_counts = choose_final_geometry(text)
    scf_energies = parse_scf_energies(text)
    system_scf = system_scf_energies(text)
    final_scf = system_scf[-1] if system_scf else None
    counterpoise = parse_counterpoise(text)
    frequencies = parse_frequencies(text, scale=frequency_scale)
    orbitals = parse_orbital_energies(text, orbital_window=orbital_window, homo_offsets=homo_offsets, lumo_offsets=lumo_offsets)
    thermo = parse_thermochemistry(text)
    opt = parse_optimization(text)
    link0 = parse_link0(text)

    gaussian_version = last_group(r"Gaussian\s+16:\s+([^\n]+)", text)
    if gaussian_version:
        gaussian_version = normalize_spaces(gaussian_version)
    formula = last_group(r"Stoichiometry\s+([^\n]+)", text)
    point_group = last_group(r"Full point group\s+([A-Za-z0-9_\-]+)", text)
    rotational_constants = None
    rot = last_group(r"Rotational constants \(GHZ\):\s+([^\n]+)", text)
    if rot:
        vals = []
        for token in rot.split():
            try:
                vals.append(float(token))
            except ValueError:
                pass
        if vals:
            rotational_constants = vals

    data: Dict[str, Any] = {
        "file": str(path),
        "file_type": path.suffix.lower(),
        "termination": parse_termination(text),
        "gaussian_version": gaussian_version,
        "route": route,
        "all_route_cards": route_cards,
        "job_type": infer_job_type(route),
        "link0": link0,
        "method": method,
        "scf_method_label": scf_method_label,
        "basis": basis,
        "solvation": parse_solvation(route, text),
        "formula": formula.strip() if formula else None,
        "charge": charge,
        "multiplicity": multiplicity,
        "spin_label": spin_label(multiplicity),
        "point_group": point_group,
        "rotational_constants_GHz": rotational_constants,
        "scf_energies": scf_energies,
        "final_scf_energy_hartree": final_scf["energy_hartree"] if final_scf else None,
        "final_scf_method_label": final_scf["method_label"] if final_scf else None,
        "optimization": opt,
        "final_geometry_source": geom_source,
        "final_geometry_block_counts": geom_counts,
        "natoms": len(geom) if geom else None,
        "final_geometry": geom,
        "frequencies": frequencies,
        "thermochemistry": thermo,
        "dipole_moment": parse_dipole(text),
        "polarizability": parse_polarizability(text),
        "charges": parse_charges(text),
        "orbitals": orbitals,
        "common_warnings_or_errors": detect_common_errors(text),
    }

    if counterpoise:
        data["counterpoise_corrected_energy_hartree"] = counterpoise[-1]["corrected_energy_hartree"]
        data["bsse_hartree"] = counterpoise[-1]["bsse_hartree"]
    # Duplicate common thermochemistry keys at top level for easy table display.
    if "molecular_mass_amu" in thermo:
        data["molecular_mass_amu"] = thermo["molecular_mass_amu"]
    return data


def fmt(value: Any, digits: int = 6) -> str:
    if value is None:
        return "N/A"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.{digits}f}".rstrip("0").rstrip(".")
    return str(value)


def fmt_energy(value: Any, digits: int = 12) -> str:
    """Print Hartree-scale energies without unnecessarily truncating them."""
    if value is None:
        return "N/A"
    try:
        return f"{float(value):.{digits}f}".rstrip("0").rstrip(".")
    except Exception:
        return str(value)


def summary_lines(data: Dict[str, Any]) -> List[str]:
    solvation = data.get("solvation") or {}
    opt = data.get("optimization") or {}
    freq = data.get("frequencies") or {}
    thermo = data.get("thermochemistry") or {}
    dipole = data.get("dipole_moment") or {}
    pol = data.get("polarizability") or {}
    link0 = data.get("link0") or {}
    orbitals = data.get("orbitals") or {}
    overall_orb = orbitals.get("overall") or {}

    rows: List[Tuple[str, Any, str]] = [
        ("File", data.get("file"), ""),
        ("File Type", data.get("file_type"), ""),
        ("Termination", data.get("termination"), ""),
        ("Calculation Type", data.get("job_type"), ""),
        ("Route", data.get("route"), ""),
        ("Checkpoint", link0.get("chk"), ""),
        ("Calculation Method", data.get("final_scf_method_label") or data.get("method"), ""),
        ("Basis Set", data.get("basis"), ""),
        ("Formula", data.get("formula"), ""),
        ("Charge", data.get("charge"), ""),
        ("Spin", data.get("spin_label"), ""),
        ("Solvation", solvation.get("scrf") or "None", ""),
        ("E(electronic)", data.get("final_scf_energy_hartree"), "Hartree"),
        *([("Counterpoise corrected energy", data["counterpoise_corrected_energy_hartree"], "Hartree"),
           ("BSSE energy", data["bsse_hartree"], "Hartree")] if "counterpoise_corrected_energy_hartree" in data else []),
        ("HOMO", overall_orb.get("homo_hartree"), "Hartree"),
        ("HOMO", overall_orb.get("homo_eV"), "eV"),
        ("LUMO", overall_orb.get("lumo_hartree"), "Hartree"),
        ("LUMO", overall_orb.get("lumo_eV"), "eV"),
        ("HOMO-LUMO Gap", overall_orb.get("homo_lumo_gap_hartree"), "Hartree"),
        ("HOMO-LUMO Gap", overall_orb.get("homo_lumo_gap_eV"), "eV"),
        ("Optimization Completed", opt.get("optimization_completed"), ""),
        ("RMS Gradient Norm", opt.get("rms_gradient_norm_hartree_per_bohr"), "Hartree/Bohr"),
        ("Imaginary Freq", freq.get("number_of_imaginary_frequencies"), ""),
        ("Most Negative Freq", freq.get("most_negative_frequency_cm-1"), "cm^-1"),
        ("Dipole Moment", dipole.get("total_debye") if dipole else None, "Debye"),
        ("Polarizability (alpha)", pol.get("isotropic_au") if pol else None, "a.u."),
        ("Point Group", data.get("point_group"), ""),
        ("Molecular Mass", data.get("molecular_mass_amu"), "amu"),
        ("Final Geometry", f"{data.get('natoms')} atoms from {data.get('final_geometry_source')}" if data.get("natoms") else None, ""),
    ]

    lines: List[str] = []
    lines.append("Gaussian Output Summary")
    lines.append("=" * 72)
    for key, value, unit in rows:
        if key in {"E(electronic)", "HOMO", "LUMO", "HOMO-LUMO Gap"} and unit == "Hartree":
            v = fmt_energy(value, 12)
        elif key in {"HOMO", "LUMO", "HOMO-LUMO Gap"} and unit == "eV":
            v = fmt(value, 8)
        else:
            v = fmt(value)
        if unit and v != "N/A":
            v = f"{v} {unit}"
        lines.append(f"{key:<28}: {v}")

    if freq.get("number_of_frequencies"):
        lines.append("")
        lines.append("Frequency Summary")
        lines.append("-" * 72)
        lines.append(f"Total frequencies           : {freq.get('number_of_frequencies')}")
        lines.append(f"Imaginary frequencies       : {freq.get('number_of_imaginary_frequencies')}")
        if freq.get("imaginary_frequencies_cm-1"):
            vals = ", ".join(fmt(v, 4) for v in freq["imaginary_frequencies_cm-1"])
            lines.append(f"Imaginary values (cm^-1)    : {vals}")
        lines.append(f"Lowest positive freq        : {fmt(freq.get('lowest_positive_frequency_cm-1'), 4)} cm^-1")
        if freq.get("low_frequencies_below_100_cm-1"):
            lines.append(f"Positive modes <100 cm^-1   : {len(freq.get('low_frequencies_below_100_cm-1'))}")

    if thermo:
        lines.append("")
        lines.append("Thermochemistry")
        lines.append("-" * 72)
        thermo_rows = [
            ("Temperature", thermo.get("temperature_K"), "K"),
            ("Pressure", thermo.get("pressure_atm"), "atm"),
            ("Frequency scaled by", freq.get("frequency_scale_factor"), ""),
            ("ZPE correction", thermo.get("zero_point_correction_hartree"), "Hartree"),
            ("Thermal correction to Energy", thermo.get("thermal_correction_to_energy_hartree"), "Hartree"),
            ("Thermal correction to Enthalpy", thermo.get("thermal_correction_to_enthalpy_hartree"), "Hartree"),
            ("Thermal correction to Free Energy", thermo.get("thermal_correction_to_gibbs_free_energy_hartree"), "Hartree"),
            ("EE + ZPE", thermo.get("sum_electronic_zero_point_hartree"), "Hartree"),
            ("EE + Thermal Energy", thermo.get("sum_electronic_thermal_energy_hartree"), "Hartree"),
            ("EE + Thermal Enthalpy", thermo.get("sum_electronic_thermal_enthalpy_hartree"), "Hartree"),
            ("EE + Thermal Free Energy", thermo.get("sum_electronic_thermal_free_energy_hartree"), "Hartree"),
            ("E(Thermal)", thermo.get("E_thermal_kcal_mol"), "kcal/mol"),
            ("Heat Capacity Cv", thermo.get("heat_capacity_Cv_cal_mol_K"), "cal/mol-K"),
            ("Entropy S", thermo.get("entropy_S_cal_mol_K"), "cal/mol-K"),
        ]
        for key, value, unit in thermo_rows:
            v = fmt(value)
            if unit and v != "N/A":
                v = f"{v} {unit}"
            lines.append(f"{key:<32}: {v}")

    # Detailed frontier orbital table only becomes longer when the user asks for
    # HOMO-n/LUMO+m values through --orbital-window or explicit offsets.
    channels = (orbitals.get("channels") or {}) if isinstance(orbitals, dict) else {}
    show_detailed_orbitals = False
    for ch_data in channels.values():
        if len(ch_data.get("selected_homos", [])) > 1 or len(ch_data.get("selected_lumos", [])) > 1:
            show_detailed_orbitals = True
            break
    if show_detailed_orbitals:
        lines.append("")
        lines.append("Frontier Orbital Details")
        lines.append("-" * 72)
        for spin, ch_data in channels.items():
            lines.append(f"Spin channel: {spin}")
            for item in ch_data.get("selected_homos", []):
                lines.append(f"  {item['label']:<8}: {fmt(item['energy_hartree'], 8)} Hartree  {fmt(item['energy_eV'], 6)} eV")
            for item in ch_data.get("selected_lumos", []):
                lines.append(f"  {item['label']:<8}: {fmt(item['energy_hartree'], 8)} Hartree  {fmt(item['energy_eV'], 6)} eV")
            gaps = ch_data.get("selected_gaps", [])
            if gaps:
                lines.append("  Selected gaps:")
                for gap in gaps:
                    lines.append(f"    {gap['from']} -> {gap['to']}: {fmt(gap['gap_hartree'], 8)} Hartree  {fmt(gap['gap_eV'], 6)} eV")

    saved_files = data.get("saved_files") or []
    if saved_files:
        lines.append("")
        lines.append("Saved Files")
        lines.append("-" * 72)
        for item in saved_files:
            if isinstance(item, dict):
                lines.append(f"- {item.get('label', 'file')}: {item.get('path')}")
            else:
                lines.append(f"- {item}")

    if data.get("geometry_com_notes"):
        lines.append("")
        lines.append("Final Geometry .com")
        lines.append("-" * 72)
        for note in data["geometry_com_notes"]:
            lines.append(f"- {note}")

    if data.get("common_warnings_or_errors"):
        lines.append("")
        lines.append("Warnings / Flags")
        lines.append("-" * 72)
        for w in data["common_warnings_or_errors"]:
            lines.append(f"- {w}")

    return lines


def write_geometry_xyz(data: Dict[str, Any], output: Path) -> None:
    geom = data.get("final_geometry") or []
    if not geom:
        raise SystemExit("No final geometry was found; cannot write XYZ file.")
    st = Structure()
    st.title = f"Extracted from {data.get('file')} using {data.get('final_geometry_source')}"
    st.atoms = [MolioAtom(a["symbol"], a["x"], a["y"], a["z"]) for a in geom]
    molio.write_text(str(output), fmt_xyz.write(st)[0])


# The options of a log's route that its .com cannot carry out: (option prefix, the summary's name, the reason).
COM_DROPS = {
    "opt": (("modred", "ModRedundant", "the log carries no ModRedundant lines"),),
    "geom": (("modred", "ModRedundant", "the log carries no ModRedundant lines"),
             ("connect", "Geom=Connectivity", "the log carries no connectivity table"),
             ("allcheck", "Geom=AllCheck", "the .com carries the coordinates"),
             ("check", "Geom=Check", "the .com carries the coordinates"),
             ("step", "Geom=Step", "the .com carries the coordinates"),
             ("ngeom", "Geom=NGeom", "the .com carries the coordinates")),
    "guess": (("read", "Guess=Read", "the .com's %chk is a new checkpoint, without the log's orbitals"),
              ("tcheck", "Guess=TCheck", "the .com's %chk is a new checkpoint, without the log's orbitals")),
}


def com_route(data: Dict[str, Any]) -> Tuple[str, List[str]]:
    """The route of the .com written from a log, and what was left out of it (COM_DROPS): the ModRedundant option of
    an Opt or Geom word (a log carries no ModRedundant lines; an Opt without them is a plain optimization),
    Geom=Connectivity (a log carries no connectivity table, and Gaussian stops without it: 'End of file reading
    connectivity'), Geom=Check, AllCheck or Step (the .com carries the coordinates; Gaussian stops: 'Atom
    specifications unexpectedly found in input stream') and Guess=Read or TCheck (the .com's %chk is new; Guess=Read
    stops with 'No data on chk file.')."""
    route = data.get("route") or "#P SP"
    route = str(route).strip()
    if not route.startswith("#"):
        route = "#P " + route
    words, notes, changed = [], [], False
    for tok in split_route_tokens(route):
        name, opts = word_options(tok)
        rules = COM_DROPS.get(name, ())
        kept = []
        for o in opts:
            rule = next((r for r in rules if o.lower().startswith(r[0])), None)
            if rule is None:
                kept.append(o)
                continue
            note = f"{rule[1]} left out of the route: {rule[2]}"
            if note not in notes:
                notes.append(note)
        if len(kept) == len(opts):
            words.append(tok)
            continue
        changed = True
        if kept or name == "opt":
            words.append(tok[:len(name)] + ("" if not kept else f"={kept[0]}" if len(kept) == 1 else f"=({','.join(kept)})"))
    if not changed:
        return route, []
    return route[:len(route) - len(strip_route_hash(route))] + " ".join(words), notes


def route_for_com(data: Dict[str, Any]) -> str:
    return com_route(data)[0]


def write_geometry_com(data: Dict[str, Any], output: Path) -> None:
    """Write final geometry as a Gaussian .com file using route/link0 info from the log.

    The route section is kept from the Gaussian output when available, without
    what the log cannot give (com_route; data["geometry_com_notes"] says what was
    left out). The new checkpoint name is changed to <output_stem>.chk so running
    this extracted input does not overwrite the old calculation checkpoint.
    """
    geom = data.get("final_geometry") or []
    if not geom:
        raise SystemExit("No final geometry was found; cannot write Gaussian .com file.")
    tv = (data.get("final_geometry_block_counts") or {}).get("translation_vectors")
    if tv:
        raise SystemExit(f"The log is periodic (PBC): its {tv} translation vectors would not be written; cannot write "
                         "its Gaussian .com.")
    link0 = data.get("link0") or {}
    charge = data.get("charge")
    multiplicity = data.get("multiplicity")
    if charge is None or multiplicity is None:
        raise SystemExit("Charge/multiplicity was not found; cannot write Gaussian .com safely.")

    link = [("chk", output.with_suffix(".chk").name)]
    link += [(k, link0[k]) for k in ("mem", "nprocshared") if link0.get(k)]
    title = f"{Path(str(data.get('file', output.stem))).stem} final geometry from Gaussian output"
    atoms = [(a["symbol"], a["x"], a["y"], a["z"]) for a in geom]
    route, notes = com_route(data)
    output.write_text(com_text(link, route, title, charge, multiplicity, atoms), encoding="utf-8")
    if notes:
        data["geometry_com_notes"] = notes


def write_geometry(data: Dict[str, Any], output: Path, geometry_format: str) -> None:
    fmt_key = geometry_format.lower().strip()
    if fmt_key in {"com", "gjf", "gaussian"}:
        write_geometry_com(data, output)
    elif fmt_key == "xyz":
        write_geometry_xyz(data, output)
    else:
        raise SystemExit(f"Unsupported geometry output format '{geometry_format}'. Use com or xyz.")


def write_scf_energy_trajectory(data: Dict[str, Any], output: Path) -> None:
    """Write all SCF Done energies in file order.

    For an optimization this is usually the optimization energy trajectory, but
    for Opt Freq jobs the final frequency-step SCF may also appear at the end.
    The file therefore states that these are SCF energies in output order.
    """
    energies = data.get("scf_energies") or []
    lines = [
        "# SCF energies extracted from Gaussian output in file order",
        "# index | method_label | energy_hartree | energy_eV | scf_cycles",
    ]
    for i, item in enumerate(energies, start=1):
        e_h = item.get("energy_hartree")
        e_ev = float(e_h) * HARTREE_TO_EV if e_h is not None else None
        lines.append(
            f"{i:6d} | {item.get('method_label','')} | {fmt_energy(e_h, 12)} | {fmt(e_ev, 8)} | {item.get('scf_cycles','')}"
        )
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_charges_report(data: Dict[str, Any], output: Path) -> None:
    """Write available charge analyses in a predictable order.

    Order follows the user preference: Hirshfeld first, then CM5, then Mulliken.
    Missing sections are explicitly reported rather than silently omitted.
    """
    charges = data.get("charges") or {}
    lines: List[str] = []
    lines.append(f"# Charges extracted from {data.get('file')}")
    lines.append("# Order: Hirshfeld, CM5, Mulliken")
    lines.append("")

    rows = charges.get("hirshfeld_cm5_rows_guess") or []
    lines.append("[Hirshfeld charges]")
    if rows:
        lines.append("# atom_index symbol charge")
        for row in rows:
            val = row.get("hirshfeld_charge_guess")
            if val is not None:
                lines.append(f"{int(row.get('atom_index')):6d} {str(row.get('symbol')):<3} {float(val): .10f}")
    else:
        lines.append("# Not found in this Gaussian output.")
    lines.append("")

    lines.append("[CM5 charges]")
    if rows:
        lines.append("# atom_index symbol charge")
        for row in rows:
            val = row.get("cm5_charge_guess")
            if val is not None:
                lines.append(f"{int(row.get('atom_index')):6d} {str(row.get('symbol')):<3} {float(val): .10f}")
    else:
        lines.append("# Not found in this Gaussian output.")
    lines.append("")

    mulliken = charges.get("mulliken") or []
    lines.append("[Mulliken charges]")
    if mulliken:
        lines.append("# atom_index symbol charge")
        for row in mulliken:
            lines.append(f"{int(row.get('atom_index')):6d} {str(row.get('symbol')):<3} {float(row.get('charge')): .10f}")
    else:
        lines.append("# Not found in this Gaussian output.")
    lines.append("")

    output.write_text("\n".join(lines), encoding="utf-8")


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(allow_abbrev=False,
        description="Parse Gaussian .log/.out output and extract termination, energies, geometry, frequencies, thermochemistry, and charges."
    )
    p.add_argument("gaussian_output", nargs="?", help="Gaussian .log/.out file to parse.")
    p.add_argument("--input", "--log", "--out", dest="gaussian_output_opt", help="Gaussian .log/.out file to parse.")
    p.add_argument("--json", action="store_true", help="Print full parsed data as JSON instead of text summary.")
    p.add_argument("--json-output", help="Write full parsed data to this JSON file.")
    p.add_argument("--summary-output", help="Write text summary to this file. Default: <input>_summary.txt")
    p.add_argument("--no-summary-file", action="store_true", help="Do not write the default <input>_summary.txt file.")
    p.add_argument("--write-geometry", action="store_true", help="Write final geometry. Default format is Gaussian .com.")
    p.add_argument("--geometry-format", choices=["com", "gjf", "xyz"], default="com", help="Geometry output format when --write-geometry is used. Default: com")
    p.add_argument("--geometry-output", help="Output geometry file name. Default: <input>_final_geometry.com or .xyz")
    p.add_argument("--write-scf-energies", "--write-optimization-energy", action="store_true", help="Write all SCF energies in output order to <input>_optimizationEnergy.txt.")
    p.add_argument("--energy-output", help="Output file for --write-scf-energies. Default: <input>_optimizationEnergy.txt")
    p.add_argument("--write-charges", action="store_true", help="Write available Hirshfeld/CM5/Mulliken charges to <input>_Charges.txt.")
    p.add_argument("--charges-output", help="Output file for --write-charges. Default: <input>_Charges.txt")
    p.add_argument("--frequency-scale", type=float, default=1.0, help="Scale factor applied to reported harmonic frequencies for summary/JSON. Default: 1.0")
    p.add_argument("--orbital-window", type=int, default=0, help="Include HOMO..HOMO-N and LUMO..LUMO+N details/gaps in summary/JSON. Default: 0")
    p.add_argument("--homo-offsets", help="Comma-separated HOMO-n offsets to report, e.g. 0,1,2 for HOMO/HOMO-1/HOMO-2.")
    p.add_argument("--lumo-offsets", help="Comma-separated LUMO+m offsets to report, e.g. 0,1,2 for LUMO/LUMO+1/LUMO+2.")
    p.add_argument("--quiet", action="store_true", help="Do not print text summary when writing JSON/geometry files.")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    input_path_text = args.gaussian_output_opt or args.gaussian_output
    if not input_path_text:
        raise SystemExit("Please provide a Gaussian .log/.out file.")
    path = Path(input_path_text)
    if not path.exists():
        raise SystemExit(f"File not found: {path}")

    data = parse_gaussian_output(
        path,
        frequency_scale=float(args.frequency_scale),
        orbital_window=int(args.orbital_window),
        homo_offsets=parse_offset_list(args.homo_offsets),
        lumo_offsets=parse_offset_list(args.lumo_offsets),
    )

    saved_files: List[Dict[str, str]] = []

    summary_path: Optional[Path] = None
    if not args.no_summary_file:
        summary_path = Path(args.summary_output) if args.summary_output else path.with_name(path.stem + "_summary.txt")
        saved_files.append({"label": "summary", "path": str(summary_path)})

    json_path: Optional[Path] = None
    if args.json_output:
        json_path = Path(args.json_output)
        saved_files.append({"label": "json", "path": str(json_path)})

    geometry_path: Optional[Path] = None
    if args.write_geometry:
        if args.geometry_output:
            geometry_path = Path(args.geometry_output)
        else:
            suffix = ".xyz" if args.geometry_format == "xyz" else ".com"
            geometry_path = path.with_name(path.stem + "_final_geometry" + suffix)
        saved_files.append({"label": "final geometry", "path": str(geometry_path)})

    energy_path: Optional[Path] = None
    if args.write_scf_energies:
        energy_path = Path(args.energy_output) if args.energy_output else path.with_name(path.stem + "_optimizationEnergy.txt")
        saved_files.append({"label": "SCF/optimization energies", "path": str(energy_path)})

    charges_path: Optional[Path] = None
    if args.write_charges:
        charges_path = Path(args.charges_output) if args.charges_output else path.with_name(path.stem + "_Charges.txt")
        saved_files.append({"label": "charges", "path": str(charges_path)})

    # The files of their own first; the summary and the JSON list only the files that were written.
    failed: Optional[str] = None
    later: List[str] = []  # the "Wrote" lines of these files, printed after the summary's and the JSON's
    written: List[Dict[str, str]] = [e for e in saved_files if e["label"] in ("summary", "json")]
    for label, p, write in (("final geometry", geometry_path, lambda q: write_geometry(data, q, args.geometry_format)),
                            ("SCF/optimization energies", energy_path, lambda q: write_scf_energy_trajectory(data, q)),
                            ("charges", charges_path, lambda q: write_charges_report(data, q))):
        if p is None or failed:
            continue
        try:
            write(p)
        except SystemExit as exc:
            failed = str(exc.code or exc)
            continue
        written.append({"label": label, "path": str(p)})
        later.append(f"Wrote {label}: {p}")
    data["saved_files"] = [e for e in saved_files if e in written]
    text_summary = "\n".join(summary_lines(data))

    if summary_path is not None:
        summary_path.write_text(text_summary + "\n", encoding="utf-8")
        if not args.quiet:
            print(f"Wrote summary: {summary_path}")

    if json_path is not None:
        json_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        if not args.quiet:
            print(f"Wrote JSON: {json_path}")

    if not args.quiet:
        for line in later:
            print(line)
    if failed:
        raise SystemExit(failed)

    if args.json:
        print(json.dumps(data, indent=2))
    elif not args.quiet:
        print(text_summary)

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
