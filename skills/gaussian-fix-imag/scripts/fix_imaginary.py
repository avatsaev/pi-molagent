#!/usr/bin/env python3
"""
Step 2-2: fix a significant imaginary frequency by displacing the geometry
along the imaginary normal mode and preparing a new Opt Freq Gaussian input.

This script does NOT edit a frequency output. It creates a new Gaussian input
from a displaced geometry.

Default behavior:
- imaginary-frequency threshold: -20 cm^-1
- direction: +1
- displacement amplitude: full +1 along the printed Gaussian normal-mode vector
- route, charge/multiplicity, %mem, %nprocshared, and %chk are read automatically from the log when possible
- new Gaussian job: Opt Freq only

Examples
--------
Check only:
    python 2-2_fix_imaginary_frequency.py --freq-output job.log

Generate one displaced Opt Freq input in the + direction using information from the log:
    python 2-2_fix_imaginary_frequency.py --freq-output job.log --write

Generate the - direction:
    python 2-2_fix_imaginary_frequency.py --freq-output job.log --direction=-1 --write

Generate both directions only if explicitly requested:
    python 2-2_fix_imaginary_frequency.py --freq-output job.log --direction both --write
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple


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

SYMBOL_TO_Z = {v: k for k, v in Z_TO_SYMBOL.items()}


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
class GaussianInputTemplate:
    link0: List[str] = field(default_factory=list)
    route: str = ""
    title: str = "imaginary_frequency_fix"
    charge: Optional[int] = None
    multiplicity: Optional[int] = None
    post_blocks: List[str] = field(default_factory=list)


def symbol_from_z(z: int) -> str:
    return Z_TO_SYMBOL.get(int(z), f"X{z}")


def read_text(path: Path) -> str:
    return path.read_text(errors="replace")


def parse_charge_multiplicity_from_output(text: str) -> Tuple[Optional[int], Optional[int]]:
    m = re.search(r"Charge\s*=\s*([+-]?\d+)\s+Multiplicity\s*=\s*(\d+)", text)
    if m:
        return int(m.group(1)), int(m.group(2))
    return None, None


def parse_link0_from_output(text: str) -> List[str]:
    """Read Link0 commands printed near the top of a Gaussian output/log file."""
    link0: List[str] = []
    seen: set[str] = set()
    for line in text.splitlines():
        s = line.strip()
        m = re.match(r"^(%[A-Za-z][A-Za-z0-9_]*\s*=\s*.+)$", s)
        if not m:
            continue
        item = re.sub(r"\s*=\s*", "=", m.group(1).strip(), count=1)
        key = item.split("=", 1)[0].lower()
        if key in {"%chk", "%mem", "%nprocshared", "%nproc", "%oldchk"}:
            if key not in seen:
                link0.append(item)
                seen.add(key)
    return link0


def parse_route_from_output(text: str) -> Optional[str]:
    """Read the user route section printed in a Gaussian output/log file."""
    lines = text.splitlines()
    # Gaussian usually prints the route between dashed separators near the top.
    for i, line in enumerate(lines):
        if not re.match(r"\s*-{5,}\s*$", line):
            continue
        route_lines: List[str] = []
        j = i + 1
        while j < len(lines) and not re.match(r"\s*-{5,}\s*$", lines[j]):
            s = lines[j].strip()
            if s:
                route_lines.append(s)
            j += 1
        if route_lines and route_lines[0].startswith("#"):
            return " ".join(route_lines)

    # Fallback: find a line beginning with # and continue until blank/dash.
    for i, line in enumerate(lines):
        if line.lstrip().startswith("#"):
            route_lines = []
            j = i
            while j < len(lines):
                s = lines[j].strip()
                if not s or re.match(r"-+$", s):
                    break
                route_lines.append(s)
                j += 1
            if route_lines:
                return " ".join(route_lines)
    return None


def default_title_from_output(freq_path: Path, text: str) -> str:
    # Keep this conservative; Gaussian title parsing from output is not always clean.
    return f"{freq_path.stem} imaginary-frequency fix"


def parse_last_standard_orientation(text: str) -> List[Atom]:
    """Parse the final Standard/Input orientation block from Gaussian output."""
    lines = text.splitlines()
    start_indices = [i for i, line in enumerate(lines) if "Standard orientation:" in line or "Input orientation:" in line]
    if not start_indices:
        raise ValueError("Could not find Standard orientation or Input orientation in Gaussian output.")

    for start in reversed(start_indices):
        # Gaussian orientation table has dashed separators; coordinate data starts after the second dashed line.
        dash_count = 0
        data_start = None
        for i in range(start + 1, min(start + 20, len(lines))):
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
                break
            try:
                atomic_num = int(parts[1])
                x, y, zc = float(parts[-3]), float(parts[-2]), float(parts[-1])
            except ValueError:
                break
            atoms.append(Atom(symbol_from_z(atomic_num), x, y, zc))
        if atoms:
            return atoms

    raise ValueError("Found orientation headers, but could not parse any coordinate table.")


def parse_frequencies_and_modes(text: str, natoms: int) -> List[Mode]:
    """Parse Gaussian normal mode frequencies and displacement vectors."""
    lines = text.splitlines()
    modes: List[Mode] = []
    i = 0
    mode_counter = 0

    freq_re = re.compile(r"^\s*Frequencies\s+--\s+(.+)$")
    disp_re = re.compile(r"^\s*(\d+)\s+(\d+)\s+([-+]?\d*\.\d+(?:[DEde][-+]?\d+)?|[-+]?\d+)\s+(.+)$")

    while i < len(lines):
        m = freq_re.match(lines[i])
        if not m:
            i += 1
            continue

        freqs = [float(x.replace("D", "E").replace("d", "e")) for x in m.group(1).split()]
        ncols = len(freqs)
        if ncols == 0:
            i += 1
            continue

        # Find the displacement table header after this frequency line.
        header_idx = None
        for j in range(i + 1, min(i + 25, len(lines))):
            if re.search(r"\bAtom\b", lines[j]) and re.search(r"\bAN\b", lines[j]):
                header_idx = j
                break
        if header_idx is None:
            i += 1
            continue

        vectors_by_mode: List[List[Tuple[float, float, float]]] = [[] for _ in range(ncols)]
        row_count = 0
        j = header_idx + 1
        while j < len(lines) and row_count < natoms:
            parts = lines[j].split()
            # Expected: atom_index atomic_number then 3*ncols floats.
            if len(parts) < 2 + 3 * ncols:
                break
            try:
                int(parts[0]); int(parts[1])
                floats = [float(x.replace("D", "E").replace("d", "e")) for x in parts[2:2 + 3 * ncols]]
            except ValueError:
                break
            for col in range(ncols):
                vectors_by_mode[col].append((floats[3 * col], floats[3 * col + 1], floats[3 * col + 2]))
            row_count += 1
            j += 1

        if row_count == natoms:
            for col, freq in enumerate(freqs):
                mode_counter += 1
                modes.append(Mode(index=mode_counter, frequency=freq, vectors=vectors_by_mode[col]))
            i = j
        else:
            i += 1

    if not modes:
        raise ValueError("Could not parse any Gaussian frequency normal modes from the output.")
    return modes


def parse_gaussian_input_template(path: Path) -> GaussianInputTemplate:
    lines = path.read_text(errors="replace").splitlines()
    tmpl = GaussianInputTemplate()

    idx = 0
    while idx < len(lines) and lines[idx].lstrip().startswith("%"):
        tmpl.link0.append(lines[idx].rstrip())
        idx += 1

    # Route starts at first line beginning with # and continues until blank.
    while idx < len(lines) and not lines[idx].lstrip().startswith("#"):
        idx += 1
    if idx >= len(lines):
        raise ValueError(f"No Gaussian route section found in template input {path}")

    route_lines: List[str] = []
    while idx < len(lines) and lines[idx].strip():
        route_lines.append(lines[idx].strip())
        idx += 1
    tmpl.route = " ".join(route_lines)

    # title block after blank
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    title_lines: List[str] = []
    while idx < len(lines) and lines[idx].strip():
        title_lines.append(lines[idx].rstrip())
        idx += 1
    tmpl.title = " ".join(title_lines).strip() or path.stem

    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    if idx < len(lines):
        m = re.match(r"\s*([+-]?\d+)\s+(\d+)\b", lines[idx])
        if m:
            tmpl.charge = int(m.group(1))
            tmpl.multiplicity = int(m.group(2))
            idx += 1

            # skip coordinates until first blank
            while idx < len(lines) and lines[idx].strip():
                idx += 1
            while idx < len(lines) and not lines[idx].strip():
                idx += 1
            if idx < len(lines):
                remaining = "\n".join(lines[idx:]).strip()
                if remaining:
                    # Preserve post-molecule sections as one block. This keeps Gen/GenECP/SCRF Read data.
                    tmpl.post_blocks = [remaining]

    return tmpl


def route_without_hash(route: str) -> str:
    return re.sub(r"^\s*#\s*[pPnNtT]?\s*", "", route.strip())


def split_route_tokens(route_body: str) -> List[str]:
    """Split route on whitespace outside parentheses."""
    tokens: List[str] = []
    current: List[str] = []
    depth = 0
    for ch in route_body:
        if ch == "(":
            depth += 1
            current.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            current.append(ch)
        elif ch.isspace() and depth == 0:
            if current:
                tokens.append("".join(current))
                current = []
        else:
            current.append(ch)
    if current:
        tokens.append("".join(current))
    return tokens


def normalize_route_to_optfreq(route: str) -> str:
    """Return a route section with explicit geometry and Opt Freq job.

    Removes checkpoint-geometry keywords because this script writes displaced
    coordinates explicitly. Preserves method/basis, SCRF, Pop, Integral, etc.
    """
    body = route_without_hash(route)
    tokens = split_route_tokens(body)
    kept: List[str] = []
    has_opt = False
    has_freq = False

    for tok in tokens:
        low = tok.lower()
        if low == "sp" or low.startswith("geom=") or low.startswith("guess=read") or low == "chkbas" or low == "chkbasis":
            continue
        if low.startswith("opt"):
            has_opt = True
            kept.append(tok)
            continue
        if low.startswith("freq"):
            has_freq = True
            kept.append(tok)
            continue
        kept.append(tok)

    if not has_opt:
        kept.append("Opt")
    if not has_freq:
        kept.append("Freq")

    return "#P " + " ".join(kept)


def replace_or_add_link0(link0: List[str], key: str, value: str) -> List[str]:
    out: List[str] = []
    found = False
    pattern = re.compile(rf"^\s*%{re.escape(key)}\s*=", re.IGNORECASE)
    for line in link0:
        if pattern.match(line):
            out.append(f"%{key}={value}")
            found = True
        else:
            out.append(line)
    if not found:
        out.append(f"%{key}={value}")
    return out


def remove_oldchk(link0: List[str]) -> List[str]:
    return [line for line in link0 if not re.match(r"^\s*%oldchk\s*=", line, flags=re.IGNORECASE)]


def displacement_sign(direction: str) -> int:
    key = str(direction).strip().lower()
    if key in {"+", "+1", "plus", "p"}:
        return 1
    if key in {"-", "-1", "minus", "m"}:
        return -1
    raise ValueError("direction must be +1/plus, -1/minus, or both")


def displace_atoms(
    atoms: List[Atom],
    mode: Mode,
    amplitude: float,
    sign: int,
    max_displacement: Optional[float] = None,
) -> List[Atom]:
    """Displace atoms along a Gaussian normal mode.

    Default behavior is the user's requested full +1/-1 displacement:
        new_coord = coord + sign * amplitude * printed_mode_vector

    If max_displacement is provided, the vector is normalized so the largest
    atomic displacement equals that value. This keeps the old 0.20 Å behavior
    available, but it is not the default.
    """
    if len(atoms) != len(mode.vectors):
        raise ValueError(f"Atom count mismatch: {len(atoms)} coordinates but {len(mode.vectors)} mode vectors.")

    if max_displacement is not None:
        max_norm = max(math.sqrt(dx * dx + dy * dy + dz * dz) for dx, dy, dz in mode.vectors)
        if max_norm <= 0:
            raise ValueError("Selected normal mode has zero displacement vector norm.")
        factor = sign * float(max_displacement) / max_norm
    else:
        factor = sign * float(amplitude)

    out: List[Atom] = []
    for atom, (dx, dy, dz) in zip(atoms, mode.vectors):
        out.append(Atom(atom.symbol, atom.x + factor * dx, atom.y + factor * dy, atom.z + factor * dz))
    return out


def coordinate_lines(atoms: List[Atom]) -> List[str]:
    return [f"{a.symbol:<3} {a.x:16.8f} {a.y:16.8f} {a.z:16.8f}" for a in atoms]


def build_gaussian_input(
    atoms: List[Atom],
    tmpl: GaussianInputTemplate,
    charge: int,
    multiplicity: int,
    title: str,
    chk: str,
    mem: Optional[str] = None,
    nprocshared: Optional[int] = None,
) -> str:
    link0 = remove_oldchk(tmpl.link0)
    link0 = replace_or_add_link0(link0, "chk", chk)
    if mem:
        link0 = replace_or_add_link0(link0, "mem", mem)
    if nprocshared:
        link0 = replace_or_add_link0(link0, "nprocshared", str(int(nprocshared)))

    route = normalize_route_to_optfreq(tmpl.route)

    lines: List[str] = []
    lines.extend(link0)
    lines.append(route)
    lines.append("")
    lines.append(title)
    lines.append("")
    lines.append(f"{charge} {multiplicity}")
    lines.extend(coordinate_lines(atoms))
    lines.append("")
    for block in tmpl.post_blocks:
        clean = block.strip()
        if clean:
            lines.extend(clean.splitlines())
            lines.append("")
    # Gaussian input files should end with a real blank line.
    # In text form this means the file must end with two newline characters
    # after the last coordinate/post-molecule line, not just one newline.
    body = "\n".join(lines).rstrip("\n")
    return body + "\n\n"


def choose_imaginary_mode(modes: List[Mode], threshold: float, imag_index: int = 1) -> Tuple[List[Mode], Optional[Mode], bool]:
    imag_modes = [m for m in modes if m.frequency < 0.0]
    significant = [m for m in imag_modes if m.frequency <= threshold]
    if not significant:
        return imag_modes, None, False
    if imag_index < 1 or imag_index > len(significant):
        raise ValueError(f"--imag-index {imag_index} is out of range; found {len(significant)} significant imaginary mode(s).")
    return imag_modes, significant[imag_index - 1], True


def default_output_name(freq_output: Path, mode: Mode, direction_label: str) -> str:
    safe_dir = "plus" if direction_label in {"+1", "plus", "+"} else "minus"
    freq_tag = f"{abs(mode.frequency):.1f}".replace(".", "p")
    return f"{freq_output.stem}_imag{freq_tag}_{safe_dir}_optfreq.com"


def print_summary(freq_output: Path, modes: List[Mode], imag_modes: List[Mode], selected: Optional[Mode], threshold: float) -> None:
    print("=" * 78)
    print("STEP 2-2: IMAGINARY FREQUENCY CHECK / DISPLACEMENT WORKFLOW")
    print("=" * 78)
    print(f"Frequency output : {freq_output}")
    print(f"Normal modes     : {len(modes)}")
    print(f"Imaginary modes  : {len(imag_modes)}")
    if imag_modes:
        vals = ", ".join(f"mode {m.index}: {m.frequency:.2f} cm^-1" for m in imag_modes)
        print(f"Imag frequencies : {vals}")
    print(f"Threshold        : {threshold:.2f} cm^-1")
    if selected:
        print(f"Selected mode    : mode {selected.index}, {selected.frequency:.2f} cm^-1")
    print("")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate a new Opt Freq Gaussian input by displacing a geometry along an imaginary frequency mode."
    )
    parser.add_argument("--freq-output", required=True, help="Gaussian frequency .log/.out file containing frequencies and normal modes.")
    parser.add_argument("--template-input", help="Optional Gaussian input template to preserve Gen/GenECP/SCRF Read blocks. Usually not needed for normal built-in basis jobs.")
    parser.add_argument("--route", help="Route override. If omitted, the route is read automatically from the Gaussian output/log.")
    parser.add_argument("--charge", type=int, help="Charge override. If omitted, read automatically from template/output.")
    parser.add_argument("--multiplicity", type=int, help="Multiplicity override. If omitted, read automatically from template/output.")
    parser.add_argument("--direction", default="+1", help="Displacement direction: +1/plus, -1/minus, or both. Default: +1.")
    parser.add_argument("--amplitude", type=float, default=1.0, help="Raw normal-mode amplitude. Default: 1.0, i.e., full +1/-1 displacement along the printed Gaussian mode vector.")
    parser.add_argument("--max-displacement", type=float, help="Optional old-style normalization: set largest atomic displacement to this Angstrom value, e.g. 0.20.")
    parser.add_argument("--threshold", type=float, default=-20.0, help="Significant imaginary frequency threshold in cm^-1. Default: -20")
    parser.add_argument("--fix-small", action="store_true", help="Allow displacement even if imaginary frequencies are above the threshold but still negative.")
    parser.add_argument("--imag-index", type=int, default=1, help="Which significant imaginary mode to displace, ordered by appearance. Default: 1")
    parser.add_argument("--output", help="Output .com file name. Only valid for one direction.")
    parser.add_argument("--chk", help="New checkpoint file name. Default derived from output name.")
    parser.add_argument("--mem", help="Override %%mem, e.g. 24GB.")
    parser.add_argument("--nprocshared", type=int, help="Override %%nprocshared.")
    parser.add_argument("--write", action="store_true", help="Write displaced Opt Freq Gaussian input file(s).")
    parser.add_argument("--details", action="store_true", help="Print additional notes.")
    args = parser.parse_args(argv)

    freq_path = Path(args.freq_output)
    text = read_text(freq_path)
    atoms = parse_last_standard_orientation(text)
    modes = parse_frequencies_and_modes(text, natoms=len(atoms))
    imag_modes, selected, has_significant = choose_imaginary_mode(modes, threshold=args.threshold, imag_index=args.imag_index)

    print_summary(freq_path, modes, imag_modes, selected, args.threshold)

    if not imag_modes:
        print("No imaginary frequency found. No displaced input is needed.")
        return 0

    if selected is None:
        smallest = min(imag_modes, key=lambda m: m.frequency)
        print(
            f"Only small imaginary frequency/frequencies were found; most negative is {smallest.frequency:.2f} cm^-1."
        )
        print("No displaced input was generated. Use --fix-small to force displacement.")
        if not args.fix_small:
            return 0
        selected = smallest

    if not args.write:
        print("Use --write to generate the displaced Opt Freq Gaussian input.")
        return 0

    q_out, m_out = parse_charge_multiplicity_from_output(text)
    if args.template_input:
        tmpl = parse_gaussian_input_template(Path(args.template_input))
        if args.route:
            tmpl.route = args.route
    else:
        route = args.route or parse_route_from_output(text)
        if not route:
            raise SystemExit("Could not determine the route section from the output. Provide --route or --template-input.")
        link0 = parse_link0_from_output(text)
        tmpl = GaussianInputTemplate(
            link0=link0,
            route=route,
            title=default_title_from_output(freq_path, text),
            charge=q_out,
            multiplicity=m_out,
        )

    # If the route needs external post-molecule blocks, the output file alone is not enough.
    route_body_low = route_without_hash(tmpl.route).lower()
    if not args.template_input and re.search(r"(^|\s)(gen|genecp|pseudo=read|extrabasis)($|\s)", route_body_low):
        raise SystemExit(
            "The route appears to use Gen/GenECP/Read-style external data. "
            "Provide --template-input so the basis/ECP/SCRF Read blocks can be copied."
        )

    charge = args.charge if args.charge is not None else tmpl.charge
    multiplicity = args.multiplicity if args.multiplicity is not None else tmpl.multiplicity
    if charge is None or multiplicity is None:
        charge = args.charge if args.charge is not None else q_out
        multiplicity = args.multiplicity if args.multiplicity is not None else m_out
    if charge is None or multiplicity is None:
        raise SystemExit("Could not determine charge/multiplicity. Provide --charge and --multiplicity.")

    directions: List[str]
    if str(args.direction).strip().lower() == "both":
        if args.output:
            raise SystemExit("--output cannot be used with --direction both. Let the script create two names.")
        directions = ["+1", "-1"]
    else:
        directions = [args.direction]

    written: List[str] = []
    for direction in directions:
        sign = displacement_sign(direction)
        displaced = displace_atoms(
            atoms,
            selected,
            amplitude=args.amplitude,
            sign=sign,
            max_displacement=args.max_displacement,
        )
        if args.output:
            out_path = Path(args.output)
        else:
            out_path = Path(default_output_name(freq_path, selected, "+1" if sign > 0 else "-1"))
        chk = args.chk or out_path.with_suffix(".chk").name
        title = f"{tmpl.title} imaginary-mode displacement {'plus' if sign > 0 else 'minus'}; Opt Freq"
        gaussian_text = build_gaussian_input(
            displaced,
            tmpl,
            int(charge),
            int(multiplicity),
            title=title,
            chk=chk,
            mem=args.mem,
            nprocshared=args.nprocshared,
        )
        out_path.write_text(gaussian_text, encoding="utf-8")
        written.append(str(out_path))

    print("Generated displaced Opt Freq input file(s):")
    for item in written:
        print(f"- {item}")
    if args.details:
        print("")
        print("Notes:")
        print("- The new input uses explicit displaced coordinates and an Opt Freq route.")
        print("- The sign of a normal mode is arbitrary; use --direction -1 if the + direction does not remove the imaginary mode.")
        if args.max_displacement is None:
            print("- Default displacement is full +1/-1: new_coord = coord +/- printed_mode_vector.")
        else:
            print(f"- Displacement was normalized so the largest atom movement is {args.max_displacement:.3f} Å.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
