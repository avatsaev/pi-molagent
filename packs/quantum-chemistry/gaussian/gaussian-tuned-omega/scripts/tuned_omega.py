#!/usr/bin/env python3
"""tuned_omega.py -- the Gaussian inputs of an optimally-tuned-omega workflow, one stage per run. It never runs
Gaussian or xtune, never submits a job and never writes an omega of its own: IOP(3/107=...) and IOP(3/108=...) are
copied from xtune's *-tuned.gjf or a tuned template.

Stages: prepare-tuning-input (the single point xtune tunes, and the xtune command), prepare-tuned-opt (the tuned
ground-state Opt from the *-tuned.gjf), prepare-tuned-freq (a separate tuned Freq from the finished tuned Opt),
fix-imag (a displaced tuned Opt when the tuned Freq has an imaginary mode), tddft-command (the gaussian-tddft
command that keeps the tuned IOPs), auto (chosen by the flags given).

Logs are read by gaussian-parse-output (the last geometry as given; fix-imag the Standard orientation, the frame of
the normal modes, with gaussian-fix-imag's mode reader, mode choice and displacement), inputs by
gaussian-input-builder's gaussian_input (their atoms by molio), a route's '#' marker and words by its strip_route_hash
and split_route_tokens, every input is written by its com_text. %mem and %nprocshared: the user's, else the starting
files'; none: --write stops."""

from __future__ import annotations

import argparse
import json
import math
import re
import shlex
import sys
import traceback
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
sys.path.insert(0, str(skill_dir("gaussian-fix-imag") / "scripts"))
import molio  # noqa: E402
from gaussian_input import (com_text, input_atoms, is_gaussian_input_path, link0_lines,  # noqa: E402  (gaussian-input-builder)
                            normalize_route_prefix, read_gaussian_input, remove_job_tokens, resources, split_route_tokens,
                            strip_route_hash)
import parse_output  # noqa: E402  (gaussian-parse-output: logs)
import fix_imaginary  # noqa: E402  (gaussian-fix-imag: normal modes, the chosen mode, the displacement)

EXCITED_SCRIPT = skill_dir("gaussian-tddft") / "scripts" / "excited_state.py"


@dataclass
class Source:
    """A starting file: Link 0 (keys lower case, without %), route, charge, multiplicity, atoms [(symbol, x, y, z)],
    the blocks after the coordinates, and a log's text."""
    path: Path
    link0: Dict[str, str] = field(default_factory=dict)
    route: str = ""
    charge: Optional[int] = None
    multiplicity: Optional[int] = None
    atoms: List[Tuple[str, float, float, float]] = field(default_factory=list)
    post_blocks: List[str] = field(default_factory=list)
    text: str = ""


@dataclass
class WorkflowResult:
    stage: str
    written_files: List[str] = field(default_factory=list)
    commands: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    manifest: Dict[str, object] = field(default_factory=dict)


# ----------------------------- route words -----------------------------


def sanitize_name(text: str) -> str:
    out = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text).strip())
    return out.strip("._") or "job"


def append_unique(route_body: str, keyword: str, pattern: str) -> str:
    tokens = split_route_tokens(route_body)
    if not any(re.search(pattern, tok, flags=re.IGNORECASE) for tok in tokens):
        tokens.append(keyword)
    return " ".join(tokens)


def remove_keywords(route_body: str, patterns: Sequence[str]) -> str:
    return " ".join(remove_job_tokens(split_route_tokens(route_body), patterns))


SYMMETRY_PATTERNS = [
    r"nosymm",
    r"symmetry(?:\s*=\s*[^\s]+|\s*=\s*\([^)]*\)|\([^)]*\))?",
]


def apply_symmetry_policy(route_body: str, args: argparse.Namespace) -> str:
    """--symmetry-keyword, else --symmetry: none removes NoSymm/Symmetry words, preserve keeps them, nosymm,
    follow and loose put that one word in their place."""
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
            # A mixed Guess=(Read,...) is removed whole.
            removed = True
            continue
        out.append(tok)
    return " ".join(out), removed


# ----------------------------- checkpoints -----------------------------


def matching_chk_for_input(path: Path) -> Optional[Path]:
    """<input stem>.chk beside the input, else in the working folder."""
    for p in (path.with_suffix(".chk"), Path.cwd() / f"{path.stem}.chk"):
        if p.exists():
            return p
    return None


def detect_chk_from_log_or_input(path: Path, link0: Dict[str, str]) -> Optional[Path]:
    """The file's %chk (else %OldChk), in the working folder or beside the file; else <stem>.chk beside it."""
    for key in ("chk", "oldchk"):
        if key in link0:
            chk = Path(link0[key])
            candidates = [chk] if chk.is_absolute() else [chk, path.parent / chk]
            for c in candidates:
                if c.exists():
                    return c
    c = path.with_suffix(".chk")
    return c if c.exists() else None


# ----------------------------- reading -----------------------------


def read_input(path: Path, with_atoms: bool = True) -> Source:
    """A .com/.gjf by gaussian-input-builder; with_atoms: its atoms by molio (labels as written, freeze flags
    understood, a Z-matrix stops), none when it has no charge and multiplicity line. A template gives only its
    Link 0, route, charge, multiplicity and blocks (with_atoms False)."""
    ginp = read_gaussian_input(path)
    charge, mult = ginp.charge_mult or (None, None)
    atoms = input_atoms(ginp) if with_atoms and ginp.coordinates and ginp.charge_mult else []
    return Source(path, dict(ginp.link0), ginp.route, charge, mult, atoms, list(ginp.post_blocks))


def read_log(path: Path, orientation: str = "as given") -> Source:
    """A log by gaussian-parse-output: the last geometry (as given: Input, else Z-Matrix, else Standard orientation;
    orientation="standard": Standard first), the first route as printed, the last charge and multiplicity line,
    %chk, %mem and %nprocshared (%nproc, else the processors the job used)."""
    text = molio.read_text(str(path))
    try:
        atoms = parse_output.log_source(path, orientation).atoms
    except ValueError:  # the job printed no geometry
        atoms = []
    charge, mult = parse_output.parse_charge_multiplicity(text)
    cards = parse_output.parse_route_cards(text.splitlines())
    link0 = {k: v for k, v in parse_output.parse_link0(text).items() if v}
    return Source(path, link0, cards[0] if cards else "", charge, mult, atoms, [], text)


def read_gaussian_file(path: Path) -> Source:
    return read_input(path) if is_gaussian_input_path(path) else read_log(path)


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
GEOM_PATTERN = r"geom(?:\s*=\s*[^\s]+|\s*=\s*\([^)]*\)|\([^)]*\))?"
GUESS_PATTERN = r"guess(?:\s*=\s*[^\s]+|\s*=\s*\([^)]*\)|\([^)]*\))?"


def clean_route_for_tuning(route: str) -> str:
    """The source route with its job words replaced by SP; the symmetry words as --symmetry says."""
    body = strip_route_hash(route)
    body = remove_keywords(body, JOB_PATTERNS)
    return append_unique(body, "SP", r"\bsp\b")


def clean_route_for_tuned_opt(route: str, keep_guess: bool) -> Tuple[str, bool]:
    """Job and Geom words replaced by Opt; IOPs, SCRF, method/basis kept; Guess=Read kept only with a checkpoint."""
    body = strip_route_hash(route)
    body = remove_keywords(body, JOB_PATTERNS + [GEOM_PATTERN])
    body = append_unique(body, "Opt", r"\bopt\b")
    return remove_guess_read_without_checkpoint(body, keep_guess=keep_guess)


def clean_route_for_tuned_freq(route: str, checkpoint_mode: bool) -> str:
    """Job, Geom and Guess words replaced by Freq; with a checkpoint Geom=Check Guess=Read."""
    body = strip_route_hash(route)
    body = remove_keywords(body, JOB_PATTERNS + [GEOM_PATTERN, GUESS_PATTERN])
    body = append_unique(body, "Freq", r"\bfreq\b")
    if checkpoint_mode:
        body = append_unique(body, "Geom=Check", r"\bgeom\s*(?:=|\()")
        body = append_unique(body, "Guess=Read", r"\bguess\s*(?:=|\()")
    return body


def extract_tuned_iops(route: str) -> List[str]:
    """The tuned-omega IOP word(s) of a route when both 3/107 and 3/108 are set: IOP(3/107=a) IOP(3/108=b), or
    IOP(3/107=a,3/108=b); none: []."""
    found_tokens: List[str] = []
    found_vals: Dict[int, str] = {}

    for tok in split_route_tokens(route):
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


def link0_pairs(primary: Source, args: argparse.Namespace, chk: str, oldchk: Optional[str], *sources: Source) -> List[Tuple[str, str]]:
    """%OldChk, %chk, then %mem and %nprocshared (the user's, else the first source that has them; none: stop),
    then the primary file's other Link 0 lines."""
    mem, nproc = resources(args.mem, str(args.nprocshared) if args.nprocshared else None, True, *sources)
    other = [(k, v) for k, v in primary.link0.items() if v and k not in ("chk", "oldchk", "mem", "nprocshared", "nproc")]
    return link0_lines(oldchk, chk, mem, nproc) + other


def write_input(out_file: Path, link0: List[Tuple[str, str]], route_body: str, title: str, charge: int, multiplicity: int,
                atoms: Sequence[Tuple[str, float, float, float]], post_blocks: Sequence[str]) -> None:
    out_file.write_text(com_text(link0, normalize_route_prefix(route_body), title.strip() or out_file.stem, charge, multiplicity,
                                 atoms, post_blocks), encoding="utf-8")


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


def get_charge_mult(data: Source, args: argparse.Namespace) -> Tuple[int, int]:
    charge = args.charge if args.charge is not None else data.charge
    mult = args.multiplicity if args.multiplicity is not None else data.multiplicity
    if charge is None or mult is None:
        raise ValueError("Charge/multiplicity could not be read. Provide --charge and --multiplicity.")
    return int(charge), int(mult)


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
    # --method and --basis together replace the first method/basis word (not an SCRF word).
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
    title = args.title or f"Omega tuning input from {source_path.name}"
    if args.write:
        link0 = link0_pairs(src, args, f"{out_file.stem}.chk", src.link0.get("oldchk"), src)
        write_input(out_file, link0, route, title, charge, mult, src.atoms, src.post_blocks)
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
    tuned = read_input(tuned_path, with_atoms=False)
    charge, mult = get_charge_mult(tuned, args)
    iops = ensure_tuned_iops_present(tuned.route)

    # The coordinates of --source when given, else those of the *-tuned.gjf.
    atoms: List[Tuple[str, float, float, float]] = []
    post_blocks = tuned.post_blocks
    sources = [tuned]
    if args.source:
        src = read_gaussian_file(Path(args.source))
        sources.append(src)
        atoms = src.atoms
        if src.post_blocks and not post_blocks:
            post_blocks = src.post_blocks
    if not atoms:
        atoms = read_input(tuned_path).atoms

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
    title = args.title or f"Tuned-omega GS optimization from {tuned_path.name}"
    if args.write:
        link0 = link0_pairs(tuned, args, f"{out_file.stem}.chk", oldchk, *sources)
        write_input(out_file, link0, route, title, charge, mult, atoms, post_blocks)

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
    opt = read_log(opt_path)
    tmpl = read_input(template_path, with_atoms=False)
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
    title = args.title or f"Tuned-omega GS frequency from {opt_path.name}"
    if args.write:
        link0 = link0_pairs(tmpl, args, f"{out_file.stem}.chk", chk if checkpoint_mode else None, tmpl, opt)
        write_input(out_file, link0, route, title, int(charge), int(mult), atoms, tmpl.post_blocks)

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


def choose_mode(modes: List["fix_imaginary.Mode"], threshold: float, imag_index: int) -> Optional["fix_imaginary.Mode"]:
    """The imag_index-th imaginary mode below threshold, the most negative first, by gaussian-fix-imag's
    choose_imaginary_mode (modes in the order given, a threshold it includes): the modes sorted by frequency and the
    threshold moved to the next float below it."""
    ordered = sorted(modes, key=lambda m: m.frequency)
    _, selected, _ = fix_imaginary.choose_imaginary_mode(ordered, math.nextafter(threshold, -math.inf), imag_index)
    return selected


def stage_fix_imag(args: argparse.Namespace) -> WorkflowResult:
    if not args.tuned_freq_output:
        raise ValueError("--tuned-freq-output is required for stage fix-imag.")
    if not args.template_input:
        raise ValueError("--template-input is required so tuned IOPs/solvent/basis are preserved.")
    freq_path = Path(args.tuned_freq_output)
    template_path = Path(args.template_input)
    freq = read_log(freq_path, orientation="standard")
    tmpl = read_input(template_path, with_atoms=False)
    charge = args.charge if args.charge is not None else (freq.charge if freq.charge is not None else tmpl.charge)
    mult = args.multiplicity if args.multiplicity is not None else (freq.multiplicity if freq.multiplicity is not None else tmpl.multiplicity)
    if charge is None or mult is None:
        raise ValueError("Charge/multiplicity could not be read. Provide --charge and --multiplicity.")
    if not freq.atoms:
        raise ValueError("Could not read final geometry from tuned frequency output.")
    iops = ensure_tuned_iops_present(tmpl.route)
    modes = fix_imaginary.parse_frequencies_and_modes(freq.text, len(freq.atoms))
    selected = choose_mode(modes, threshold=args.imag_threshold, imag_index=args.imag_index)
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
    # The displaced geometry is explicit: no OldChk, Geom or Guess.
    route = remove_keywords(route, [GEOM_PATTERN, GUESS_PATTERN])
    directions = [1, -1] if args.direction == "both" else ([1] if args.direction == "+1" else [-1])
    prefix = args.output_prefix or sanitize_name(freq_path.stem)
    start = [fix_imaginary.Atom(*a) for a in freq.atoms]
    for sign in directions:
        label = "plus" if sign > 0 else "minus"
        out_file = Path(f"{prefix}_imag{abs(selected.frequency):.1f}_{label}_tuned_opt.com")
        moved = fix_imaginary.displace_atoms(start, selected, amplitude=args.scale, sign=sign)
        title = args.title or f"Tuned omega imag-mode fix from {freq_path.name}; mode {selected.index}, {selected.frequency:.4f} cm-1, direction {label}"
        if args.write:
            link0 = link0_pairs(tmpl, args, f"{out_file.stem}.chk", None, tmpl, freq)
            write_input(out_file, link0, route, title, int(charge), int(mult), [(a.symbol, a.x, a.y, a.z) for a in moved], tmpl.post_blocks)
            result.written_files.append(str(out_file))
    result.warnings.append("For tuned omega, the imaginary-frequency fix generated tuned Opt input only. After running it, prepare a separate tuned Freq input again.")
    result.manifest["selected_mode_index"] = selected.index
    result.manifest["selected_frequency_cm-1"] = selected.frequency
    result.manifest["generated_tuned_opt_inputs"] = result.written_files
    return result


def stage_tddft_command(args: argparse.Namespace) -> WorkflowResult:
    if not args.template_input:
        raise ValueError("--template-input is required so gaussian-tddft can preserve tuned IOPs.")
    source_output = args.tuned_freq_output or args.tuned_opt_output or args.source
    if not source_output:
        raise ValueError("Provide --tuned-freq-output, --tuned-opt-output, or --source for the optimized/frequency-checked tuned geometry.")
    tmpl = read_input(Path(args.template_input), with_atoms=False)
    iops = ensure_tuned_iops_present(tmpl.route)
    request = args.tddft_request or "UV spectrum"
    cmd_parts = [
        "python3",
        str(args.excited_script),
        "--optimized-output", str(source_output),
        "--template-input", str(args.template_input),
        "--request", request,
        "--tuned-omega",
        "--write",
    ]
    if args.output_prefix:
        cmd_parts.extend(["--output-prefix", str(args.output_prefix)])
    cmd = " ".join(shlex.quote(part) for part in cmd_parts)
    result = WorkflowResult(stage="tddft-command")
    result.commands.append(cmd)
    result.notes.append("gaussian-tddft does not tune omega; it preserves the tuned IOPs from --template-input.")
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
    p = argparse.ArgumentParser(allow_abbrev=False,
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
    p.add_argument("--mem", help="%%mem, e.g. 64GB. Default: the starting files' %%mem; none: required with --write.")
    p.add_argument("--nprocshared", type=int, help="%%nprocshared. Default: the starting files'; none: required with --write.")

    p.add_argument("--xtune-script", default="xtune_g16_python3.py", help="Path/name of xtune script used in printed command.")
    p.add_argument("--criterion", default="Jn2", help="xtune criterion, default Jn2.")
    p.add_argument("--omega-bound", default="0.0,0.3", help="xtune omega bound, default 0.0,0.3.")

    p.add_argument("--imag-threshold", type=float, default=-20.0, help="Significant imaginary-frequency threshold in cm^-1, default -20.")
    p.add_argument("--imag-index", type=int, default=1, help="Which significant imaginary mode to fix, ordered most negative first.")
    p.add_argument("--direction", choices=["+1", "-1", "both"], default="+1")
    p.add_argument("--scale", type=float, default=1.0, help="Scale factor for Gaussian normal-mode vector displacement; default 1.0.")
    p.add_argument("--fix-imag", action="store_true", help="In --stage auto with --tuned-freq-output, generate displaced tuned Opt input if needed.")

    p.add_argument("--excited-script", default=str(EXCITED_SCRIPT),
                   help="gaussian-tddft script used in the printed TDDFT command. Default: scripts/excited_state.py of the gaussian-tddft skill ($MOLAGENT_SKILLS/gaussian-tddft, else this package's).")
    p.add_argument("--tddft-request", help="Request string for gaussian-tddft, e.g. 'UV spectrum' or 'optimize S1'.")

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
