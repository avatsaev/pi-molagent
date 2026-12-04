#!/usr/bin/env python3
"""fix_imaginary.py -- reads a Gaussian frequency log, finds its imaginary normal modes (significant: below
--threshold, -20 cm^-1), moves the last geometry along the chosen mode (+1, -1 or both; the full printed vector, or
scaled to --max-displacement) and writes a new Opt Freq input per direction. It never edits the log.

The geometry is the last Standard orientation (the frame Gaussian prints the normal modes in; the Input orientation
when the job has none, e.g. NoSymm), read by gaussian-parse-output with molio; route, charge, multiplicity and Link 0
come from the log or --template-input (read by gaussian-input-builder's gaussian_input, its first job), the input is
written by its com_text. A route with IOp words gives an Opt step and a --Link1-- Freq step that repeats them (Gaussian
passes no route IOp to the Freq step of Opt Freq). %mem and %nprocshared: the user's, else the template's, then the
log's; none: give them."""

from __future__ import annotations

import argparse
import math
import re
import sys
from dataclasses import dataclass, field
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
sys.path.insert(0, str(skill_dir("structure-convert") / "scripts"))
sys.path.insert(0, str(skill_dir("gaussian-input-builder") / "scripts"))
sys.path.insert(0, str(skill_dir("gaussian-parse-output") / "scripts"))
sys.path.insert(0, str(skill_dir("gaussian-scan") / "scripts"))
import molio  # noqa: E402
from molio import fmt_qc  # noqa: E402  (molio: the test of a connectivity table)
from gaussian_input import com_text, read_gaussian_input, resources, split_route_tokens  # noqa: E402  (gaussian-input-builder)
import parse_output  # noqa: E402  (gaussian-parse-output: the log)
from scan_workflow import modredundant_line  # noqa: E402  (gaussian-scan: Gaussian's ModRedundant line syntax)

IOP_WORD = re.compile(r"iop\s*(?:[(=]|$)", re.IGNORECASE)  # IOp(3/107=...), IOp=(...), IOp before its (...)
# A route word that reads each fragment's charge, multiplicity and Fragment= numbers: Counterpoise=N, Guess=Fragment=N.
FRAGMENT_WORD = re.compile(r"counter(?:p(?:o(?:i(?:se?)?)?)?)?\s*[=(]|guess\s*[=(].*\bfrag", re.IGNORECASE)
# %NoSave (and its synonym %ErrorSave) deletes, at the end of its job step, the files named before it: in a two-step
# input only the last step has it, so the Freq step finds the Opt step's checkpoint.
LAST_STEP_ONLY = {"nosave", "errorsave"}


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
    link0: Dict[str, str] = field(default_factory=dict)  # key lower case, as gaussian_input reads it
    route: str = ""
    title: str = "imaginary_frequency_fix"
    charge: Optional[int] = None
    multiplicity: Optional[int] = None
    post_blocks: List[str] = field(default_factory=list)


def read_log(freq_path: Path) -> Tuple[str, List[Atom], "parse_output.LogSource"]:
    """The log's text, its last geometry in the frame of the normal modes (Standard orientation, else Input) and
    its LogSource (charge, multiplicity, route, %chk/%mem/%nprocshared), by gaussian-parse-output."""
    text = molio.read_text(str(freq_path))
    try:
        src = parse_output.log_source(freq_path, orientation="standard")
    except ValueError:
        raise ValueError("Could not find Standard orientation or Input orientation in Gaussian output.") from None
    return text, [Atom(*a) for a in src.atoms], src


def read_template(path: Path, notes: Optional[List[str]] = None) -> GaussianInputTemplate:
    """A template input: Link 0, route, title, charge and multiplicity, the blocks after the coordinates
    (Gen/GenECP, SCRF Read), by gaussian-input-builder; its first job only (a later job after '--Link1--' is left
    out, with a note in notes)."""
    ginp = read_gaussian_input(path)
    if ginp.link1_line is not None and notes is not None:
        notes.append(f"{path}: left out everything from line {ginp.link1_line + 1} ('--Link1--', a second job) on.")
    cm = ginp.charge_mult or (None, None)
    return GaussianInputTemplate(link0=dict(ginp.link0), route=ginp.route,
                                 title=" ".join(ginp.title_lines).strip() or path.stem,
                                 charge=cm[0], multiplicity=cm[1], post_blocks=list(ginp.post_blocks))


def modredundant_block(block: str) -> bool:
    """True when every line of the block is a ModRedundant line (gaussian-scan's modredundant_line)."""
    kinds = [modredundant_line(ln) for ln in block.splitlines() if ln.strip()]
    return bool(kinds) and None not in kinds and any(kinds)


@dataclass
class InputPlan:
    """The route and blocks of the displaced input; freq_route and freq_blocks: the Freq step after --Link1-- of a
    route with IOp words (None: one Opt Freq job)."""
    route: str
    blocks: List[str]
    freq_route: Optional[str] = None
    freq_blocks: List[str] = field(default_factory=list)


def input_plan(tmpl: GaussianInputTemplate, natoms: int, source: str, notes: List[str]) -> InputPlan:
    """The route as Opt Freq (normalize_route_to_optfreq) and the template's blocks, without a connectivity table (the
    route keeps no Geom word, so Gaussian would read the table as the next section, e.g. the basis), with a note. A
    route with IOp words: the Opt step (its Freq word left out) and a Freq step on the same checkpoint with Freq for
    Opt, Geom=AllCheck Guess=Read and the same other words (the IOps repeated), its blocks without ModRedundant lines.
    A Counterpoise or Guess=Fragment route stops: the log's atoms carry no Fragment= numbers."""
    route = normalize_route_to_optfreq(tmpl.route)
    word = next((t for t in split_route_tokens(route) if FRAGMENT_WORD.match(t)), None)
    if word:
        raise ValueError(f"The route keeps {word}, which needs each atom's Fragment= number, but the displaced geometry "
                         "comes from the log, whose atoms carry none: give --route without it, or write that input by hand.")
    blocks = list(tmpl.post_blocks)
    if blocks and fmt_qc.connectivity_table([ln for ln in blocks[0].splitlines() if ln.strip()], natoms) is not None:
        blocks = blocks[1:]
        notes.append(f"Left out the connectivity table of {source}: the route written has no Geom=Connectivity, so "
                     "Gaussian would read the table as the next section.")
    tokens = split_route_tokens(route)
    if not any(IOP_WORD.match(t) for t in tokens):
        return InputPlan(route, blocks)
    opt = [t for t in tokens if not t.lower().startswith("freq")]
    freq = [t for t in tokens if not t.lower().startswith(("opt", "geom", "guess"))] + ["Geom=AllCheck", "Guess=Read"]
    plan = InputPlan("#P " + " ".join(opt), blocks, "#P " + " ".join(freq), [b for b in blocks if not modredundant_block(b)])
    notes.append("IOp words in the route: each input is an Opt step and a --Link1-- Freq step on its checkpoint that "
                 f"repeats them (Gaussian passes no route IOp to the Freq step of Opt Freq): {plan.freq_route}")
    return plan


def build_gaussian_input(atoms: List[Atom], tmpl: GaussianInputTemplate, charge: int, multiplicity: int, title: str,
                         chk: str, mem: str, nproc: str, plan: InputPlan) -> str:
    """The Opt Freq input by com_text: %chk, the template's other Link 0 lines (not %OldChk), %mem, %nprocshared; with
    a Freq step, its Link 0 the same (a %NoSave only there: it would delete the checkpoint at the end of the Opt step)."""
    other = [(k, v) for k, v in tmpl.link0.items() if k not in {"chk", "oldchk", "mem", "nprocshared", "nproc"}]
    link0 = [("chk", chk)] + other + [("mem", mem), ("nprocshared", nproc)]
    xyz = [(a.symbol, a.x, a.y, a.z) for a in atoms]
    if plan.freq_route is None:
        return com_text(link0, plan.route, title, charge, multiplicity, xyz, plan.blocks)
    first = [(k, v) for k, v in link0 if k not in LAST_STEP_ONLY]
    return (com_text(first, plan.route, title, charge, multiplicity, xyz, plan.blocks) + "--Link1--\n"
            + com_text(link0, plan.freq_route, None, charge, multiplicity, [], plan.freq_blocks))


def default_title_from_output(freq_path: Path, text: str) -> str:
    # Keep this conservative; Gaussian title parsing from output is not always clean.
    return f"{freq_path.stem} imaginary-frequency fix"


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


def route_without_hash(route: str) -> str:
    return re.sub(r"^\s*#(?:\s*[PNTpnt]\b)?\s*", "", route.strip())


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
    parser = argparse.ArgumentParser(allow_abbrev=False,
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
    parser.add_argument("--mem", help="%%mem, e.g. 24GB. Default: the template's or the log's; none: required with --write.")
    parser.add_argument("--nprocshared", type=int, help="%%nprocshared. Default: the template's or the log's; none: required with --write.")
    parser.add_argument("--write", action="store_true", help="Write displaced Opt Freq Gaussian input file(s).")
    parser.add_argument("--details", action="store_true", help="Print additional notes.")
    args = parser.parse_args(argv)

    try:
        return run(args)
    except (ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


def run(args) -> int:
    freq_path = Path(args.freq_output)
    text, atoms, src = read_log(freq_path)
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

    q_out, m_out = src.charge_mult or (None, None)
    log_tmpl = GaussianInputTemplate(link0=dict(src.link0), route=src.route or "",
                                     title=default_title_from_output(freq_path, text), charge=q_out, multiplicity=m_out)
    notes: List[str] = []
    if args.template_input:
        tmpl = read_template(Path(args.template_input), notes)
        if args.route:
            tmpl.route = args.route
    else:
        if not (args.route or src.route):
            raise ValueError("Could not determine the route section from the output. Provide --route or --template-input.")
        tmpl = log_tmpl
        if args.route:
            tmpl.route = args.route

    # If the route needs external post-molecule blocks, the output file alone is not enough.
    route_body_low = route_without_hash(tmpl.route).lower()
    if not args.template_input and re.search(r"(^|[\s/])(gen|genecp|pseudo=read|extrabasis)($|\s)", route_body_low):
        raise ValueError(
            "The route appears to use Gen/GenECP/Read-style external data. "
            "Provide --template-input so the basis/ECP/SCRF Read blocks can be copied."
        )

    charge = args.charge if args.charge is not None else tmpl.charge
    multiplicity = args.multiplicity if args.multiplicity is not None else tmpl.multiplicity
    if charge is None or multiplicity is None:
        charge = args.charge if args.charge is not None else q_out
        multiplicity = args.multiplicity if args.multiplicity is not None else m_out
    if charge is None or multiplicity is None:
        raise ValueError("Could not determine charge/multiplicity. Provide --charge and --multiplicity.")
    plan = input_plan(tmpl, len(atoms), args.template_input or str(freq_path), notes)

    directions: List[str]
    if str(args.direction).strip().lower() == "both":
        if args.output:
            raise ValueError("--output cannot be used with --direction both. Let the script create two names.")
        directions = ["+1", "-1"]
    else:
        directions = [args.direction]

    mem, nproc = resources(args.mem, str(args.nprocshared) if args.nprocshared else None, True, tmpl, log_tmpl)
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
            mem=mem,
            nproc=nproc,
            plan=plan,
        )
        out_path.write_text(gaussian_text, encoding="utf-8")
        written.append(str(out_path))

    print("Generated displaced Opt Freq input file(s):")
    for item in written:
        print(f"- {item}")
    if notes or args.details:
        print("")
        print("Notes:")
        for note in notes:
            print(f"- {note}")
    if args.details:
        print("- The new input uses explicit displaced coordinates and an Opt Freq route.")
        print("- The sign of a normal mode is arbitrary; use --direction -1 if the + direction does not remove the imaginary mode.")
        if args.max_displacement is None:
            print("- Default displacement is full +1/-1: new_coord = coord +/- printed_mode_vector.")
        else:
            print(f"- Displacement was normalized so the largest atom movement is {args.max_displacement:.3f} Å.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
