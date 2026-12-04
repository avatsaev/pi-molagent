#!/usr/bin/env python3
"""freq_workflow.py -- checks a Gaussian frequency input (Freq, Opt Freq, from a checkpoint) and writes one from a
finished optimization: its log (--optimized-output), its checkpoint (--oldchk, Geom=Check/AllCheck + Guess=Read), a
.com holding the optimized coordinates (--optimized-input), or a prepared input whose related log or checkpoint is
found (--input-com --write). Freq options: Raman, NoRaman, VCD, ROA, Anharmonic, Hindered, Projected, ReadFC,
ReadIsotopes (with its temperature/pressure/scale/isotope block), HPModes, any other by --freq-option; Stable=Opt.

The log is read by gaussian-parse-output (route, Link 0, charge and multiplicity, the last geometry as given), the
atoms of a .com by molio, the input is written by gaussian-input-builder's gaussian_input. The route keeps the
template's method, basis and other words, drops Opt/Freq/SP/TD/NMR/IRC and adds the Freq word; a Gen/GenECP basis
becomes ChkBasis in checkpoint mode. Left out, each with a note (gaussian-sp's rules): Geom=Connectivity without a
connectivity table, a connectivity table under a route without Geom=Connectivity, Geom=Check/AllCheck/Step and
Guess=Read/TCheck when the geometry is written as coordinates, a block of ModRedundant lines only; a counterpoise or
Guess=Fragment route gets the source's whole charge line. The ReadIsotopes block goes before the first basis, ECP or
PCM block; --eps and --scrf-read-line act only in checkpoint mode under SCRF=(...,Read), else they stop. %mem and
%nprocshared: the user's, else the source's; none: give them. It never runs Gaussian; frequencies mean something only
at a stationary point of the same method and basis."""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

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
sys.path.insert(0, str(skill_dir("gaussian-sp") / "scripts"))
from gaussian_input import (  # noqa: E402  (gaussian-input-builder: the text of a Gaussian input)
    GaussianInput, checkpoint_reference_status, com_text, contains_basis_block, extract_scrf_read_blocks,
    has_chkbasis, has_gen_basis, has_geom_allcheck, has_geom_check, has_guess_read, has_job, has_scrf_read,
    has_scrf_read_lines, input_atoms, is_gaussian_input_path, link0_lines, link0_value, normalize_route_prefix,
    read_gaussian_input, remove_job_tokens, replace_basis_with_chkbasis, resources, split_route_tokens)
from parse_output import LogSource, log_source, log_template  # noqa: E402  (gaussian-parse-output: the log)
from sp_workflow import (  # noqa: E402  (gaussian-sp: what an input written from a source can carry)
    charge_line, require_fragment_labels, without_checkpoint_reads, without_dangling_connectivity,
    without_modredundant_blocks, without_unread_connectivity)


JOB_KEYWORD_PATTERNS = [
    r"^sp$",
    r"^freq(?:=.*)?$",
    r"^opt(?:=.*|\(.*\))?$",
    r"^td(?:=.*|\(.*\))?$",
    r"^nmr(?:=.*|\(.*\))?$",
    r"^irc(?:=.*|\(.*\))?$",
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
class FrequencyCheckResult:
    status: str
    detected_job: str
    messages: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    suggestions: List[str] = field(default_factory=list)


# ----------------------------- basic parsing -----------------------------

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


def refuse_scrf_lines_with_coordinates(args) -> None:
    """--eps and --scrf-read-line change nothing in an input written with coordinates (its solvent is the source's,
    and only checkpoint mode writes SCRF Read lines): stop, saying what they take."""
    lines = [line for line in args.scrf_read_line or [] if line.strip()]
    if args.eps is None and not lines:
        return
    given = " and ".join(o for o, v in (("--eps", args.eps is not None), ("--scrf-read-line", lines)) if v)
    raise ValueError(f"{given}: a frequency input written with coordinates keeps its source's solvent and writes no "
                     f"SCRF Read lines, so {given} would change nothing. It takes a checkpoint input: --oldchk <chk> "
                     "with a --template-input whose route has SCRF=(<model>,Read), or with --method and --scrf-model "
                     "<model> and no template.")


def with_isotope_block(blocks: Sequence[str], args) -> List[str]:
    """The blocks with the ReadIsotopes block before the first basis, ECP or PCM block (Gaussian's input order:
    connectivity, ModRedundant, isotopes, basis, ECP, PCM; its test0325), at the end when there is none."""
    isotope_block = build_isotope_read_block(args)
    if not isotope_block:
        return list(blocks)
    k = next((i for i, b in enumerate(blocks) if contains_basis_block([b]) or has_scrf_read_lines([b])), len(blocks))
    return list(blocks[:k]) + [isotope_block] + list(blocks[k:])


# --------------------------- Gaussian output parsing ------------------------

# ----------------------------- route checks -------------------------------

def detect_job(route: str) -> str:
    opt = has_job(route, "opt")
    freq = has_job(route, "freq")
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

    if not has_job(ginp.route, "freq"):
        messages.append("Route section does not contain Freq.")
        suggestions.append("Use --job freq or --job optfreq in gaussian-input-builder, or use this workflow to build a frequency input from an optimized geometry/checkpoint.")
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
        if not has_scrf_read_lines(ginp.post_blocks):
            warnings.append("Route has SCRF=(...,Read), but no SCRF Read data such as Eps=... was found after the molecule/basis sections.")
        else:
            messages.append("SCRF Read data was found after the molecule/basis sections.")

    if has_gen_basis(ginp.route) and not has_geom_allcheck(ginp.route):
        if not contains_basis_block(ginp.post_blocks):
            warnings.append("Route uses Gen/GenECP, but no obvious basis block was found after coordinates.")

    status = "PASS" if not warnings else "WARNING"
    return FrequencyCheckResult(status, detected, messages, warnings, suggestions)


# --------------------------- route construction ---------------------------

def build_freq_route_from_template(route: str, checkpoint_mode: bool = False, freq_options: Optional[Sequence[str]] = None,
                                   stable_check: bool = False, geom_mode: str = "check",
                                   notes: Optional[List[str]] = None) -> str:
    """The Freq route from a template route; coordinate mode (not checkpoint_mode) leaves out the template's
    Geom=Check/AllCheck/Step and Guess=Read/TCheck, with a note in notes."""
    tokens = split_route_tokens(route)
    tokens = remove_job_tokens(tokens, JOB_KEYWORD_PATTERNS)

    if checkpoint_mode:
        # For Gen/GenECP templates, read basis from checkpoint instead of repeating
        # long basis/ECP blocks.
        if has_gen_basis(" ".join(tokens)):
            tokens = replace_basis_with_chkbasis(tokens)
        geom_kw = "Geom=AllCheck" if str(geom_mode).lower() == "allcheck" else "Geom=Check"
        tokens.extend([freq_keyword_from_options(freq_options or []), geom_kw, "Guess=Read"])
    else:
        tokens = split_route_tokens(without_checkpoint_reads(" ".join(tokens), notes if notes is not None else []))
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
    refuse_scrf_lines_with_coordinates(args)

    route = build_freq_route_from_template(
        ginp.route,
        checkpoint_mode=False,
        freq_options=collect_freq_options_from_args(args),
        stable_check=getattr(args, "stable_check", False),
        notes=args._notes,
    )
    chk = args.chk or default_freq_chk(ginp.path)
    mem, nproc = resources(args.mem, args.nprocshared, args.write, ginp)
    title = args.title or ((ginp.title_lines[0] + " frequency") if ginp.title_lines else f"{ginp.path.stem}_freq")
    charge_mult, pairs = charge_line(args, route, ginp)
    if charge_mult is None:
        raise ValueError("Could not determine charge/multiplicity from optimized input. Provide --charge and --multiplicity.")

    # Keep post-molecule blocks because Gen/GenECP basis blocks and SCRF Read
    # data may be required when coordinates are explicitly present.
    atoms = input_atoms(ginp)
    require_fragment_labels(route, atoms, ginp.path)
    post_blocks = without_dangling_connectivity(
        without_modredundant_blocks(ginp.post_blocks, route, ginp.path, args._notes, "a frequency job"),
        route, len(atoms), ginp.path, args._notes)
    post_blocks = with_isotope_block(post_blocks, args)
    route = without_unread_connectivity(route, post_blocks, len(atoms), "the source has none", args._notes)
    return assemble_coordinate_input(
        chk=chk,
        mem=mem,
        nproc=str(nproc),
        route=route,
        title=title,
        charge_mult=charge_mult,
        atoms=atoms,
        post_blocks=post_blocks,
        fragment_pairs=pairs,
    )


def build_from_optimized_output_auto(gout: LogSource, template: Optional[GaussianInput], args) -> str:
    """Build from optimized output, automatically preferring %OldChk when usable; the notes go to args._notes.

    Priority:
      1. If --oldchk is supplied, use it.
      2. Otherwise, unless --no-auto-oldchk is set, infer old checkpoint from
         template %Chk first, then Gaussian output %Chk. Use checkpoint mode only
         if the file exists, unless --force-oldchk-from-output is supplied.
      3. If no usable checkpoint is available, write explicit final coordinates
         from the last Standard/Input orientation block.
    """
    notes = args._notes
    log = log_template(gout)
    effective_template = template or log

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
            return build_from_oldchk(Path(chk_ref), effective_template, args, log)
        notes.append(f"Checkpoint name was found ({chk_ref}), but the file was not found next to the log/current directory. Falling back to final coordinates from the log.")

    return build_from_optimized_output(gout, effective_template, args)


def build_from_optimized_output(gout: LogSource, template: Optional[GaussianInput], args) -> str:
    """Build a frequency input using the final geometry parsed from a .log/.out file."""
    refuse_scrf_lines_with_coordinates(args)
    log = log_template(gout)
    effective_template = template or log
    from_log = effective_template is not None and effective_template.path == gout.path
    if effective_template:
        route = build_freq_route_from_template(
            effective_template.route,
            checkpoint_mode=False,
            freq_options=collect_freq_options_from_args(args),
            stable_check=getattr(args, "stable_check", False),
            notes=args._notes,
        )
        post_blocks = without_dangling_connectivity(
            without_modredundant_blocks(effective_template.post_blocks, route, effective_template.path, args._notes,
                                        "a frequency job"),
            route, len(gout.atoms), effective_template.path, args._notes)
    else:
        route = build_freq_route_from_args_for_coordinates(args)
        post_blocks = []

    require_fragment_labels(route, gout.atoms, gout.path)
    charge_mult, pairs = charge_line(args, route, effective_template, [gout.charge_mult], from_log=from_log)
    if charge_mult is None:
        raise ValueError(
            "Could not determine charge/multiplicity from optimized output. "
            "Provide --charge and --multiplicity, or provide --template-input containing charge/multiplicity."
        )

    post_blocks = with_isotope_block(post_blocks, args)
    route = without_unread_connectivity(route, post_blocks, len(gout.atoms),
                                        "a log carries none" if from_log else "the template has none", args._notes)
    chk = args.chk or default_freq_chk(gout.path)
    title = args.title or f"{gout.path.stem} frequency from final optimized geometry"
    mem, nproc = resources(args.mem, args.nprocshared, args.write, template, log)
    text = assemble_coordinate_input(
        chk=chk,
        mem=mem,
        nproc=str(nproc),
        route=route,
        title=title,
        charge_mult=charge_mult,
        atoms=gout.atoms,
        post_blocks=post_blocks,
        fragment_pairs=pairs,
    )

    if not gout.optimization_completed:
        args._notes.append("WARNING: 'Optimization completed' was not found in the output. Make sure this is really an optimized geometry.")
    if not gout.normal_termination:
        args._notes.append("NOTE: output: the optimization completed, but the log's last step or job did not end normally (a Freq step that failed or was cut, or a later job); its last geometry is used." if gout.optimization_completed
                           else "WARNING: 'Normal termination of Gaussian' was not found in the output.")
    args._notes.append(f"Final geometry source: last {gout.orientation} block in {gout.path}")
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


def build_from_oldchk(oldchk: Path, template: Optional[GaussianInput], args, log: Optional[GaussianInput] = None) -> str:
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
    mem, nproc = resources(args.mem, args.nprocshared, args.write, template, log)

    blocks: List[str] = []
    if template and has_scrf_read(template.route):
        blocks.extend(extract_scrf_read_blocks(template.post_blocks))
    lines = [line.strip() for line in args.scrf_read_line or [] if line.strip()]
    if (args.eps is not None or lines) and not has_scrf_read(route):
        given = " and ".join(o for o, v in (("--eps", args.eps is not None), ("--scrf-read-line", lines)) if v)
        if template:
            raise ValueError(f"{given}: the route has no SCRF=(<model>,Read) ({template.path}'s has none), so Gaussian "
                             "would not read the lines and the job would run in the gas phase. A frequency job keeps "
                             "its template's solvent: use a template whose route has SCRF=(<model>,Read), or leave out "
                             "--template-input and give --method, --scrf-model <model> and --eps <e>.")
        raise ValueError(f"{given}: the route has no SCRF=(<model>,Read), so Gaussian would not read the lines and the "
                         "job would run in the gas phase: --scrf-model <model> with --eps <e> writes SCRF=(<model>,Read).")
    if args.eps is not None and not has_scrf_read_lines(blocks):
        blocks.append(f"Eps={format_eps(args.eps)}")
    for line in lines:
        if blocks:
            blocks[-1] = blocks[-1].rstrip() + "\n" + line
        else:
            blocks.append(line)

    blocks = with_isotope_block(blocks, args)
    route = without_unread_connectivity(route, blocks, 0, "a checkpoint input writes none", args._notes)

    geom_mode = str(getattr(args, "geom_mode", "check")).lower()
    title = args.title or ((template.title_lines[0] + " frequency") if template and template.title_lines else oldchk.stem + " frequency")
    charge_mult, pairs = None, []
    if geom_mode != "allcheck":
        from_log = log is not None and template is not None and template.path == log.path
        charge_mult, pairs = charge_line(args, route, template, from_log=from_log)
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
        fragment_pairs=pairs,
    )


def assemble_coordinate_input(chk, mem, nproc, route, title, charge_mult, atoms, post_blocks, fragment_pairs=()) -> str:
    return com_text(link0_lines(None, chk, mem, nproc), route, title, charge_mult[0], charge_mult[1], atoms, post_blocks,
                    fragment_pairs)


def assemble_checkpoint_input(oldchk, chk, mem, nproc, route, title, charge_mult, geom_mode, post_blocks,
                              fragment_pairs=()) -> str:
    link0 = link0_lines(oldchk, chk, mem, nproc)
    if str(geom_mode).lower() == "allcheck":
        return com_text(link0, route, None, 0, 0, [], post_blocks)
    if charge_mult is None:
        raise ValueError("charge_mult is required for Geom=Check checkpoint input")
    return com_text(link0, route, title or "frequency from checkpoint", charge_mult[0], charge_mult[1], [], post_blocks,
                    fragment_pairs)


def format_eps(value: float) -> str:
    text = f"{float(value):.8g}"
    return text


# ------------------------ prepared-input auto workflow ------------------------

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
    generated by gaussian-input-builder.  This function then:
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
        gout = log_source(related_output)
        text = build_from_optimized_output_auto(gout, ginp, args)
        return text, notes + args._notes

    chk_ref, chk_path, chk_exists = checkpoint_from_prepared_input(ginp)
    if chk_ref and (chk_exists or getattr(args, "force_oldchk_from_input", False)):
        if chk_exists:
            notes.append(f"Checkpoint from prepared input found: {chk_ref}; using it as %OldChk.")
        else:
            notes.append(f"WARNING: using %OldChk={chk_ref}, but checkpoint file was not found at {chk_path}. Gaussian will fail unless it exists where the job runs.")
        text = build_from_oldchk(Path(chk_ref), ginp, args)
        return text, notes + args._notes

    if detected in {"freq", "optfreq", "freq_from_checkpoint"}:
        notes.append("No related completed output/checkpoint was found. The prepared input itself already contains a frequency workflow; only validation was performed.")
        return None, notes

    if detected == "opt" and expected in {"freq", "opt_then_freq"}:
        notes.append("Prepared input is Opt-only and no related completed .log/.out or checkpoint was found. Run the optimization first; then this script can build the frequency input from the final geometry or checkpoint.")
        return None, notes

    if ginp.coordinates and getattr(args, "allow_initial_coordinates", False):
        notes.append("WARNING: using coordinates from the prepared input because --allow-initial-coordinates was given. These may be starting coordinates, not optimized coordinates.")
        text = build_from_optimized_input(ginp, args)
        return text, notes + args._notes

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
    p = argparse.ArgumentParser(allow_abbrev=False,
        description="Step 2-1: double-check prepared Gaussian frequency inputs and build follow-up frequency inputs when a related optimized output/checkpoint exists."
    )
    p.add_argument("--input-com", "--prepared-input", help="Existing Gaussian input to validate for frequency workflow.")
    p.add_argument("--no-related-output", action="store_true", help="With --input-com, do not auto-search for a related .log/.out file.")
    p.add_argument("--force-oldchk-from-input", action="store_true", help="With --input-com, use the input %%Chk as %%OldChk even if the checkpoint file is not found locally. Use only if it will exist where Gaussian runs.")
    p.add_argument("--allow-initial-coordinates", action="store_true", help="With --input-com and no related output/checkpoint, allow building from the input coordinates. This is usually only for testing because they may not be optimized.")
    p.add_argument("--request", help="User request text, e.g. 'freq', 'opt freq', 'opt+freq', 'optimization then frequency'.")

    p.add_argument("--optimized-input", help="Gaussian input containing an already optimized geometry. Build a frequency-only input from its coordinates.")
    p.add_argument("--optimized-output", "--optimized-log", help="Gaussian .log/.out from a completed optimization. Read the final geometry and build a frequency-only input from it.")
    p.add_argument("--oldchk", help="Old checkpoint from a completed optimization. Build frequency input using checkpoint geometry. Also accepted with --optimized-output to override automatic checkpoint detection.")
    p.add_argument("--no-auto-oldchk", action="store_true", help="With --optimized-output, do not infer %%OldChk from the log/template; always use final coordinates from the .log/.out file.")
    p.add_argument("--force-oldchk-from-output", action="store_true", help="With --optimized-output, use the inferred %%OldChk even if the checkpoint file is not found locally. Use only if the checkpoint will exist where Gaussian runs.")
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
    p.add_argument("--mem", help="Memory for the frequency job, e.g. 32GB. Default: the starting .com's or log's %%mem; none: required with --write.")
    p.add_argument("--nprocshared", help="Cores for the frequency job. Default: the starting .com's or log's %%nprocshared; none: required with --write.")
    p.add_argument("--title", help="Title for coordinate-based frequency input.")
    p.add_argument("--charge", type=int, help="Charge if building from optimized input and charge/multiplicity cannot be parsed.")
    p.add_argument("--multiplicity", type=int, help="Multiplicity if building from optimized input and charge/multiplicity cannot be parsed.")
    p.add_argument("--output", "-o", help="Output Gaussian input path.")
    p.add_argument("--write", action="store_true", help="Actually write output. Without this, print preview.")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    args._notes = []  # what the input written leaves out of its source, and why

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
            ginp = read_gaussian_input(path, fragments=True)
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
            ginp = read_gaussian_input(path, fragments=True)
            text = build_from_optimized_input(ginp, args)
            out = Path(args.output) if args.output else output_path_from_source(path)
            write_output(text, out, args.write)
            for note in args._notes:
                print(note)
            # Also run self-check on generated text via temporary parse.
            return 0

        if args.optimized_output:
            path = Path(args.optimized_output)
            template = read_gaussian_input(Path(args.template_input), fragments=True) if args.template_input else None
            gout = log_source(path)
            text = build_from_optimized_output_auto(gout, template, args)
            out = Path(args.output) if args.output else output_path_from_source(path.with_suffix(".com"))
            write_output(text, out, args.write)
            for note in args._notes:
                print(note)
            return 0

        if args.oldchk:
            oldchk = Path(args.oldchk)
            template = read_gaussian_input(Path(args.template_input), fragments=True) if args.template_input else None
            text = build_from_oldchk(oldchk, template, args)
            out = Path(args.output) if args.output else output_path_from_source(oldchk.with_suffix(".com"))
            write_output(text, out, args.write)
            for note in args._notes:
                print(note)
            return 0

        raise ValueError("Use one of --input-com, --optimized-input, --optimized-output, or --oldchk.")

    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
