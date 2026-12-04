#!/usr/bin/env python3
"""sp_workflow.py -- checks a Gaussian single-point (SP) input and writes one from a finished optimization: its log
(--optimized-output), its checkpoint (--oldchk, Geom=Check/AllCheck + Guess=Read), a .com holding the optimized
coordinates (--optimized-input), or a prepared input whose related log or checkpoint is found (--input-com --write).

The log is read by gaussian-parse-output (route, Link 0, charge and multiplicity, the last geometry as given), the
atoms of a .com by molio, and the input is written by gaussian-input-builder's gaussian_input.com_text. The route
keeps the method, basis, solvent and population keywords of the source, drops Opt/Freq/TD/NMR/IRC/Force and adds SP;
a Gen/GenECP basis becomes ChkBasis in checkpoint mode unless the level is changed. Left out, each with a note:
Geom=Connectivity without a connectivity table, a connectivity table under a route without Geom=Connectivity,
Geom=Check/AllCheck/Step and Guess=Read/TCheck when the geometry is written as coordinates, a block of ModRedundant
lines only. A counterpoise or Guess=Fragment route gets the source's whole charge line. %mem and %nprocshared: the user's, else the source's; none: give them. It never runs Gaussian."""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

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
from molio import fmt_qc  # noqa: E402
from gaussian_input import (  # noqa: E402  (gaussian-input-builder: the text of a Gaussian input)
    GaussianInput, checkpoint_reference_status, com_text, contains_basis_block, extract_scrf_read_blocks,
    has_gen_basis, has_geom_allcheck, has_geom_check, has_guess_read, has_job, has_scrf_read, has_scrf_read_lines,
    input_atoms, is_gaussian_input_path, link0_lines, link0_value, normalize_route_prefix, read_gaussian_input,
    remove_job_tokens, replace_basis_with_chkbasis, replace_method_basis, resources, split_route_tokens)
from parse_output import LogSource, log_source, log_template  # noqa: E402  (gaussian-parse-output: the log)
from scan_workflow import modredundant_line  # noqa: E402  (gaussian-scan: Gaussian's ModRedundant line syntax)

# Route job keywords that should not survive when converting a previous route
# into a single-point route.
JOB_KEYWORD_PATTERNS = [
    r"^sp$",
    r"^freq(?:=.*|\(.*\))?$",
    r"^opt(?:=.*|\(.*\))?$",
    r"^td(?:=.*|\(.*\))?$",
    r"^nmr(?:=.*|\(.*\))?$",
    r"^irc(?:=.*|\(.*\))?$",
    r"^force$",
]


@dataclass
class SPCheckResult:
    status: str
    detected_job: str
    messages: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    suggestions: List[str] = field(default_factory=list)


# ------------------- route words and blocks the input written can carry -------------------

ROUTE_WORD = re.compile(r"([A-Za-z][A-Za-z0-9_-]*)(?:=\((.*)\)|\((.*)\)|=(.*))?")
COUNTERPOISE = re.compile(r"counter(?:p(?:o(?:i(?:se?)?)?)?)?")  # Gaussian also reads Counterpoise=N as Counter=N
FRAGMENT_LABEL = re.compile(r"\([^)]*\bfrag\w*\s*=", re.IGNORECASE)  # O(Fragment=1), H(Frag=2), C(Iso=13,Fragment=1)
GEOM_WORDS = ("geom", "geometry")


def route_word(tok: str) -> Tuple[str, List[str]]:
    """A route word's keyword in lower case and its options as written: Geom=Check, Geom=(Check,NewDefinition),
    Geom(Check), Guess=Fragment=2; ('', []) for a method/basis word."""
    m = ROUTE_WORD.fullmatch(tok.strip())
    if not m:
        return "", []
    inner = next((g for g in m.groups()[1:] if g is not None), "")
    return m.group(1).lower(), [o.strip() for o in inner.split(",") if o.strip()]


def drop_route_options(route: str, drop: Dict[str, Callable[[str], bool]]) -> Tuple[str, List[str]]:
    """The route without the options drop[<keyword>] accepts (in lower case) of its <keyword> words; a word left
    without options goes. Returns the route and the options left out, as <keyword>=<option> as the route spells them."""
    out, removed = [], []
    for tok in split_route_tokens(route):
        name, opts = route_word(tok)
        keep = [o for o in opts if not (name in drop and drop[name](o.lower()))]
        if len(keep) == len(opts):
            out.append(tok)
            continue
        word = re.split(r"[=(]", tok, maxsplit=1)[0]
        removed += [f"{word}={o}" for o in opts if o not in keep]
        if keep:
            out.append(f"{word}={keep[0]}" if len(keep) == 1 else f"{word}=({','.join(keep)})")
    return (normalize_route_prefix("# " + " ".join(out)) if removed else route), removed


def fragment_keyword(route: str) -> Optional[str]:
    """The route word that reads each fragment's charge and multiplicity: Counterpoise=N, Guess=Fragment=N."""
    for tok in split_route_tokens(route):
        name, opts = route_word(tok)
        if COUNTERPOISE.fullmatch(name) or (name == "guess" and any(o.lower().startswith("frag") for o in opts)):
            return tok
    return None


def without_checkpoint_reads(route: str, notes: List[str]) -> str:
    """Coordinate mode: the route without Geom=Check/AllCheck/Step and Guess=Read/TCheck (the input carries the
    geometry and a new %chk, so there is no checkpoint to read them from), with a note."""
    route, changed = drop_route_options(route, {
        **{g: lambda o: o in ("check", "checkpoint", "allcheck") or o.startswith("step") for g in GEOM_WORDS},
        "guess": lambda o: o in ("read", "checkpoint", "tcheck")})
    if changed:
        notes.append(f"Left out {' '.join(changed)}: the geometry is written as coordinates under a new %chk, "
                     "so there is no checkpoint to read it from.")
    return route


def has_connectivity(route: str) -> bool:
    """True when a Geom word of the route has the Connectivity option (Geom=Connectivity, Geom=Connect)."""
    return any(name in GEOM_WORDS and any(o.lower().startswith("connect") for o in opts)
               for name, opts in map(route_word, split_route_tokens(route)))


def without_dangling_connectivity(blocks: Sequence[str], route: str, natoms: int, source: Path,
                                  notes: List[str]) -> List[str]:
    """The blocks without the first one when it is a connectivity table of the natoms atoms and the route has no
    Geom=Connectivity (Gaussian would read it as the next section, e.g. the basis or the ReadIsotopes input), with a
    note: gaussian-scan's and gaussian-deltae's rule."""
    if blocks and natoms and not has_connectivity(route) and fmt_qc.connectivity_table(blocks[0].splitlines(), natoms) is not None:
        notes.append(f"Left out the connectivity table of {source}: the route has no Geom=Connectivity, so Gaussian "
                     "would read the table as the next section.")
        return list(blocks[1:])
    return list(blocks)


def without_unread_connectivity(route: str, blocks: Sequence[str], natoms: int, why: str, notes: List[str]) -> str:
    """The route without Geom=Connectivity when no block written is a connectivity table of the natoms atoms (a log
    carries none; a checkpoint input writes none), with a note giving why."""
    if natoms and any(fmt_qc.connectivity_table(b.splitlines(), natoms) is not None for b in blocks):
        return route
    route, changed = drop_route_options(route, {g: lambda o: o.startswith("connect") for g in GEOM_WORDS})
    if changed:
        notes.append(f"Left out {' '.join(changed)}: no connectivity table is written ({why}).")
    return route


def without_modredundant_blocks(blocks: Sequence[str], route: str, source: Path, notes: List[str],
                                job: str = "a single point") -> List[str]:
    """The blocks without those made only of ModRedundant lines (gaussian-scan's rule: Gaussian would read them as
    the next section, e.g. the PCM input), with a note; kept when the route reads them (Geom=ModRedundant,
    Freq=ModRedundant)."""
    for tok in split_route_tokens(route):
        name, opts = route_word(tok)
        if name in GEOM_WORDS + ("freq",) and any(o.lower().startswith(("modred", "addred")) for o in opts):
            return list(blocks)
    kept, dropped = [], []
    for block in blocks:
        kinds = [modredundant_line(ln) for ln in block.splitlines() if ln.strip()]
        if kinds and None not in kinds and any(kinds):
            dropped += [ln.strip() for ln in block.splitlines() if ln.strip()]
        else:
            kept.append(block)
    if dropped:
        notes.append(f"Left out the ModRedundant lines of {source} ({job} reads none): " + "; ".join(dropped))
    return kept


def charge_line(args, route: str, line_source: Optional[GaussianInput], others: Sequence[Optional[Tuple[int, int]]] = (),
                from_log: bool = False) -> Tuple[Optional[Tuple[int, int]], List[Tuple[int, int]]]:
    """(charge, multiplicity) and the fragments' pairs written after it. line_source: the .com whose charge line is
    written; others: the pairs used before it (the user's first, e.g. the log's). A charge line of several pairs
    (counterpoise, Guess=Fragment): the whole line, when the route keeps Counterpoise= or Guess=Fragment; only that
    line knows each fragment's pair, so --charge/--multiplicity stop. A counterpoise or Guess=Fragment route from a
    log (from_log, no such .com) stops too: a log gives only the whole system's pair."""
    keyword = fragment_keyword(route)
    pairs = list(line_source.fragment_pairs) if line_source else []
    if pairs:
        whole = " ".join(f"{q} {m}" for q, m in [line_source.charge_mult] + pairs)
        if args.charge_mult:
            raise ValueError(f"{line_source.path}: its charge line '{whole}' gives each fragment's charge and "
                             "multiplicity too, and only it knows them: leave out --charge and --multiplicity.")
        if not keyword:
            raise ValueError(f"{line_source.path}: its charge line '{whole}' has several charge and multiplicity "
                             "pairs, but the route has no Counterpoise= or Guess=Fragment that reads them.")
        return line_source.charge_mult, pairs
    if keyword and from_log:
        raise ValueError(f"The route keeps {keyword}, which reads each fragment's charge and multiplicity; a log "
                         "gives only the whole system's: give --template-input with the .com's whole charge line.")
    cm = args.charge_mult or next((c for c in others if c), None) or (line_source.charge_mult if line_source else None)
    return cm, []


def require_fragment_labels(route: str, atoms: Sequence[Tuple[str, float, float, float]], source: Path) -> None:
    """A counterpoise or Guess=Fragment route needs each atom's Fragment= number; atoms that carry none (a log's
    geometry) stop."""
    keyword = fragment_keyword(route)
    if keyword and not any(FRAGMENT_LABEL.search(str(a[0])) for a in atoms):
        raise ValueError(f"The route keeps {keyword}, which needs each atom's Fragment= number, but the geometry of "
                         f"{source} carries none: use its checkpoint (--oldchk <chk> --template-input <com>) or a .com "
                         "with the optimized coordinates and their Fragment= labels (--optimized-input).")


# ----------------------------- route checks -------------------------------

def has_explicit_sp(route: str) -> bool:
    return any(t.lower() == "sp" for t in split_route_tokens(route))


def detect_job(route: str) -> str:
    opt = has_job(route, "opt")
    freq = has_job(route, "freq")
    td = has_job(route, "td")
    nmr = has_job(route, "nmr")
    irc = has_job(route, "irc")
    force = has_job(route, "force")
    checkpoint_geom = has_geom_allcheck(route) or has_geom_check(route)
    if opt and freq:
        return "optfreq"
    if opt:
        return "opt"
    if freq:
        return "freq"
    if td:
        return "td"
    if nmr:
        return "nmr"
    if irc:
        return "irc"
    if force:
        return "force"
    if checkpoint_geom:
        return "sp_from_checkpoint"
    # In Gaussian, route with method/basis and no explicit job keyword is a SP.
    return "sp"


def interpret_sp_request(text: Optional[str]) -> str:
    if not text or not text.strip():
        return "sp_required"
    key = text.strip().lower()
    key = key.replace("_", " ").replace("-", " ").replace("+", " ")
    key = re.sub(r"\s+", " ", key)
    if any(w in key for w in ["single point", "singlepoint", "sp", "energy", "single-point"]):
        return "sp"
    if any(w in key for w in ["opt", "optimization", "optimisation", "optimize", "optimise"]):
        return "not_sp_opt"
    if any(w in key for w in ["freq", "frequency", "vibration"]):
        return "not_sp_freq"
    return "sp_required"


def check_sp_input(ginp: GaussianInput, request: Optional[str] = None) -> SPCheckResult:
    messages: List[str] = []
    warnings: List[str] = []
    suggestions: List[str] = []
    detected = detect_job(ginp.route)
    expected = interpret_sp_request(request)

    if expected.startswith("not_sp"):
        warnings.append("The user request does not look like a single-point request. Confirm whether this SP workflow is the correct checker.")

    if detected not in {"sp", "sp_from_checkpoint"}:
        messages.append(f"Route appears to be '{detected}', not a single-point job.")
        suggestions.append("For a single-point calculation, remove Opt/Freq/TD/NMR/IRC/Force job keywords or use this workflow to convert from an optimized geometry/checkpoint.")
        return SPCheckResult("REVIEW_REQUIRED", detected, messages, warnings, suggestions)

    if detected == "sp":
        if has_explicit_sp(ginp.route):
            messages.append("Route contains explicit SP keyword.")
        else:
            messages.append("Route has no Opt/Freq/TD/NMR/IRC/Force keyword; Gaussian will treat it as a single-point job.")
        if not ginp.coordinates:
            warnings.append("SP input has no coordinate block and no Geom=Check/AllCheck. Check whether checkpoint geometry was intended.")
        else:
            messages.append(f"Coordinate block found with {len(ginp.coordinates)} atoms/lines.")

    if detected == "sp_from_checkpoint":
        if has_geom_allcheck(ginp.route):
            messages.append("Checkpoint-based SP job uses Geom=AllCheck; title, charge/multiplicity, and geometry are read from checkpoint.")
        elif has_geom_check(ginp.route):
            messages.append("Checkpoint-based SP job uses Geom=Check; geometry is read from checkpoint and charge/multiplicity should be written explicitly.")
            if ginp.charge_mult is None:
                warnings.append("Geom=Check is present, but charge/multiplicity were not found after the title section.")
        if "oldchk" not in ginp.link0 and "chk" not in ginp.link0:
            warnings.append("Checkpoint geometry is requested, but neither %OldChk nor %Chk was found.")
        if "oldchk" in ginp.link0 and "chk" not in ginp.link0:
            warnings.append("%OldChk is present but %Chk is missing. Add a new %Chk for the SP job.")
        if not has_guess_read(ginp.route):
            warnings.append("Checkpoint-based SP jobs commonly include Guess=Read when continuing at the same level.")

    if has_scrf_read(ginp.route):
        if not has_scrf_read_lines(ginp.post_blocks):
            warnings.append("Route has SCRF=(...,Read), but no SCRF Read data such as Eps=... was found after the molecule/basis sections.")
        else:
            messages.append("SCRF Read data found after the molecule/basis sections.")

    if has_gen_basis(ginp.route) and not has_geom_allcheck(ginp.route) and not has_geom_check(ginp.route):
        if not contains_basis_block(ginp.post_blocks):
            warnings.append("Route uses Gen/GenECP, but no obvious basis block was found after coordinates.")

    status = "PASS" if not warnings else "WARNING"
    return SPCheckResult(status, detected, messages, warnings, suggestions)


# --------------------------- route construction ---------------------------

def is_scrf_token(tok: str) -> bool:
    return tok.strip().lower().startswith("scrf")


def is_population_token(tok: str) -> bool:
    low = tok.strip().lower()
    return low == "pop" or low.startswith("pop=") or low.startswith("population=")


def population_keyword_from_args(args) -> Optional[str]:
    """Return the Gaussian population-analysis keyword requested by CLI/user text."""
    if getattr(args, "pop_keyword", None):
        kw = str(args.pop_keyword).strip()
        if not kw:
            return None
        if kw.lower().startswith(("pop", "population")):
            return kw
        return f"Pop={kw}"

    population = getattr(args, "population", None)
    if population:
        pop = str(population).strip().lower().replace("_", "-")
        if pop in {"none", "no", "off"}:
            return None
        if pop in {"cm5", "hirshfeld", "hirshfeld-cm5", "cm5-hirshfeld"}:
            # Gaussian prints Hirshfeld analysis and CM5 charges through Pop=Hirshfeld.
            return "Pop=Hirshfeld"
        if pop in {"mulliken", "full"}:
            return "Pop=Full"
        if pop in {"mk", "merz-kollman", "merz-kollman", "esp"}:
            return "Pop=MK"
        raise ValueError(f"Unknown --population value: {population}")

    if not getattr(args, "no_auto_pop_from_request", False):
        req = str(getattr(args, "request", "") or "").lower()
        req_clean = re.sub(r"[\s_\-]+", " ", req)
        if re.search(r"\b(cm5|hirshfeld)\b", req_clean):
            return "Pop=Hirshfeld"
        if re.search(r"\b(charge analysis|charge calculation|partial charges?|atomic charges?|population analysis)\b", req_clean):
            # Use a useful default for charge-analysis requests when the user did not
            # specify a charge scheme. The agent skill can still ask/override later.
            return "Pop=Hirshfeld"
    return None


def scrf_token_from_args(args) -> Optional[str]:
    """Return SCRF keyword requested through CLI, or None if no SCRF override/addition."""
    if getattr(args, "remove_scrf", False):
        return None
    model = getattr(args, "scrf_model", None)
    solvent = getattr(args, "solvent", None)
    eps = getattr(args, "eps", None)
    if not model and not solvent and eps is None:
        return None
    model = str(model or "IEFPCM").strip()
    if eps is not None:
        return f"SCRF=({model},Read)"
    if solvent:
        return f"SCRF=({model},Solvent={str(solvent).strip()})"
    return f"SCRF=({model})"


def apply_scrf_and_population_options(tokens: Sequence[str], args) -> List[str]:
    """Apply user-requested solvent and charge/population options to route tokens."""
    out = list(tokens)

    scrf_requested = (
        getattr(args, "remove_scrf", False)
        or getattr(args, "scrf_model", None)
        or getattr(args, "solvent", None)
        or getattr(args, "eps", None) is not None
    )
    if scrf_requested:
        out = [t for t in out if not is_scrf_token(t)]
        scrf_kw = scrf_token_from_args(args)
        if scrf_kw:
            out.append(scrf_kw)

    pop_kw = population_keyword_from_args(args)
    if pop_kw:
        out = [t for t in out if not is_population_token(t)]
        out.append(pop_kw)

    return out


def build_sp_route_from_template(
    route: str,
    checkpoint_mode: bool = False,
    method: Optional[str] = None,
    basis: Optional[str] = None,
    add_guess_read: bool = True,
    geom_mode: str = "check",
    include_sp_keyword: bool = True,
    extra_keywords: Optional[Sequence[str]] = None,
    args=None,
    notes: Optional[List[str]] = None,
) -> str:
    """The SP route from a source route; coordinate mode (not checkpoint_mode) leaves out the source's Geom=Check/
    AllCheck/Step and Guess=Read/TCheck, with a note in notes."""
    tokens = split_route_tokens(route)
    tokens = remove_job_tokens(tokens, JOB_KEYWORD_PATTERNS)

    # Apply user method/basis override before ChkBasis logic.
    user_overrode_level = bool(method or basis)
    tokens = replace_method_basis(tokens, method, basis, chkbasis=checkpoint_mode)

    if checkpoint_mode:
        # If original template used Gen/GenECP and user did not override the level,
        # read basis from the checkpoint instead of trying to repeat long blocks.
        if not user_overrode_level and has_gen_basis(" ".join(tokens)):
            tokens = replace_basis_with_chkbasis(tokens)
        geom_kw = "Geom=AllCheck" if str(geom_mode).lower() == "allcheck" else "Geom=Check"
        if include_sp_keyword and not any(t.lower() == "sp" for t in tokens):
            tokens.append("SP")
        tokens.append(geom_kw)
        if add_guess_read:
            tokens.append("Guess=Read")
    else:
        tokens = split_route_tokens(without_checkpoint_reads(" ".join(tokens), notes if notes is not None else []))
        if include_sp_keyword and not any(t.lower() == "sp" for t in tokens):
            tokens.append("SP")

    for kw in extra_keywords or []:
        if str(kw).strip():
            tokens.append(str(kw).strip())

    if args is not None:
        tokens = apply_scrf_and_population_options(tokens, args)

    cleaned: List[str] = []
    seen_lower: set[str] = set()
    for tok in tokens:
        key = tok.lower()
        # Remove duplicate common keywords only.
        if key in seen_lower and key in {"sp", "geom=check", "geom=allcheck", "guess=read"}:
            continue
        cleaned.append(tok)
        seen_lower.add(key)
    return normalize_route_prefix("# " + " ".join(cleaned))


def build_sp_route_from_args(args, checkpoint_mode: bool = False) -> str:
    if not args.method:
        raise ValueError("--method is required when no template route is available.")
    basis = args.basis or ("ChkBasis" if checkpoint_mode else "6-31G(d,p)")
    tokens = [f"{args.method}/{basis}", "SP"]
    if checkpoint_mode:
        geom_kw = "Geom=AllCheck" if str(args.geom_mode).lower() == "allcheck" else "Geom=Check"
        tokens.append(geom_kw)
        if not args.no_guess_read:
            tokens.append("Guess=Read")
    for kw in args.extra_keyword or []:
        if kw.strip():
            tokens.append(kw.strip())
    tokens = apply_scrf_and_population_options(tokens, args)
    return normalize_route_prefix("# " + " ".join(tokens))


# ---------------------------- output builders -----------------------------

def default_sp_chk(old_or_input: Path) -> str:
    stem = old_or_input.stem
    stem = re.sub(r"_(opt|freq|optfreq|opt_freq|sp|singlepoint|single_point)$", "", stem, flags=re.IGNORECASE)
    return f"{stem}_sp.chk"


def output_path_from_source(src: Path, suffix: str = "_sp.com") -> Path:
    stem = re.sub(r"_(opt|freq|optfreq|opt_freq|sp|singlepoint|single_point)$", "", src.stem, flags=re.IGNORECASE)
    return src.with_name(f"{stem}{suffix}")


def with_scrf_read_lines(blocks: Sequence[str], route: str, args) -> List[str]:
    """The blocks with the PCM input of --eps and --scrf-read-line, under SCRF=(...,Read) only. Gaussian reads the
    first PCM block only: --eps writes one block, Eps=<e> and the lines, in place of the source's SCRF Read blocks;
    --scrf-read-line alone adds its lines to the source's block; a source without one gets a new last block."""
    lines = [str(line).strip() for line in args.scrf_read_line or [] if str(line).strip()]
    eps = [f"Eps={args.eps:g}"] if args.eps is not None else []
    if not has_scrf_read(route) or not (eps or lines):
        return list(blocks)
    first = next((i for i, b in enumerate(blocks) if has_scrf_read_lines([b])), None)
    if first is None:
        return list(blocks) + ["\n".join(eps + lines)]
    if eps:
        return [("\n".join(eps + lines) if i == first else b) for i, b in enumerate(blocks)
                if i == first or not has_scrf_read_lines([b])]
    return [(b.rstrip() + "\n" + "\n".join(lines) if i == first else b) for i, b in enumerate(blocks)]


def assemble_coordinate_input(chk, mem, nproc, route, title, charge_mult, atoms, post_blocks, fragment_pairs=()) -> str:
    return com_text(link0_lines(None, chk, mem, nproc), normalize_route_prefix(route), title or "single point",
                    charge_mult[0], charge_mult[1], atoms, post_blocks, fragment_pairs)


def assemble_checkpoint_input(oldchk, chk, mem, nproc, route, title, charge_mult, post_blocks, geom_mode,
                              fragment_pairs=()) -> str:
    if str(geom_mode).lower() == "allcheck":
        return com_text(link0_lines(oldchk, chk, mem, nproc), normalize_route_prefix(route), None, 0, 0, [], post_blocks)
    if charge_mult is None:
        raise ValueError("Geom=Check checkpoint input needs charge/multiplicity. Provide --charge and --multiplicity or a template/log containing them.")
    return com_text(link0_lines(oldchk, chk, mem, nproc), normalize_route_prefix(route),
                    title or "single point from checkpoint", charge_mult[0], charge_mult[1], [], post_blocks,
                    fragment_pairs)


def build_from_optimized_input(ginp: GaussianInput, args) -> str:
    if not ginp.coordinates:
        raise ValueError("Optimized input has no coordinates. Use --oldchk mode instead.")

    route = build_sp_route_from_template(
        ginp.route,
        checkpoint_mode=False,
        method=args.method,
        basis=args.basis,
        include_sp_keyword=not args.no_explicit_sp,
        extra_keywords=args.extra_keyword,
        args=args,
        notes=args._notes,
    )
    chk = args.chk or default_sp_chk(ginp.path)
    mem, nproc = resources(args.mem, args.nprocshared, args.write, ginp)
    title = args.title or ((ginp.title_lines[0] + " single point") if ginp.title_lines else f"{ginp.path.stem}_sp")
    charge_mult, pairs = charge_line(args, route, ginp)
    if charge_mult is None:
        raise ValueError("Could not determine charge/multiplicity from optimized input. Provide --charge and --multiplicity.")

    atoms = input_atoms(ginp)
    require_fragment_labels(route, atoms, ginp.path)
    post_blocks = without_dangling_connectivity(without_modredundant_blocks(ginp.post_blocks, route, ginp.path, args._notes),
                                                route, len(atoms), ginp.path, args._notes)
    post_blocks = with_scrf_read_lines(post_blocks, route, args)
    route = without_unread_connectivity(route, post_blocks, len(atoms), "the source has none", args._notes)
    return assemble_coordinate_input(chk, mem, nproc, route, title, charge_mult, atoms, post_blocks, pairs)


def build_from_oldchk(oldchk: Path, template: Optional[GaussianInput], args, log: Optional[GaussianInput] = None) -> str:
    route_source = template.route if template else None
    if route_source:
        route = build_sp_route_from_template(
            route_source,
            checkpoint_mode=True,
            method=args.method,
            basis=args.basis,
            add_guess_read=not args.no_guess_read,
            geom_mode=args.geom_mode,
            include_sp_keyword=not args.no_explicit_sp,
            extra_keywords=args.extra_keyword,
            args=args,
        )
        title = args.title or ((template.title_lines[0] + " single point") if template.title_lines else f"{oldchk.stem}_sp")
        post_blocks = extract_scrf_read_blocks(template.post_blocks) if has_scrf_read(route) else []
    else:
        route = build_sp_route_from_args(args, checkpoint_mode=True)
        title = args.title or f"{oldchk.stem} single point"
        post_blocks = []

    post_blocks = with_scrf_read_lines(post_blocks, route, args)
    route = without_unread_connectivity(route, post_blocks, 0, "a checkpoint input writes none", args._notes)
    charge_mult, pairs = None, []
    if str(args.geom_mode).lower() != "allcheck":
        from_log = log is not None and template is not None and template.path == log.path
        charge_mult, pairs = charge_line(args, route, template, from_log=from_log)

    new_chk = args.chk or default_sp_chk(oldchk)
    mem, nproc = resources(args.mem, args.nprocshared, args.write, template, log)
    return assemble_checkpoint_input(
        oldchk=str(oldchk),
        chk=new_chk,
        mem=mem,
        nproc=nproc,
        route=route,
        title=title,
        charge_mult=charge_mult,
        post_blocks=post_blocks,
        geom_mode=args.geom_mode,
        fragment_pairs=pairs,
    )


def build_from_optimized_output(gout: LogSource, template: Optional[GaussianInput], args) -> str:
    log = log_template(gout)
    effective_template = template or log
    from_log = effective_template is not None and effective_template.path == gout.path
    if effective_template:
        route = build_sp_route_from_template(
            effective_template.route,
            checkpoint_mode=False,
            method=args.method,
            basis=args.basis,
            include_sp_keyword=not args.no_explicit_sp,
            extra_keywords=args.extra_keyword,
            args=args,
            notes=args._notes,
        )
        post_blocks = without_dangling_connectivity(
            without_modredundant_blocks(effective_template.post_blocks, route, effective_template.path, args._notes),
            route, len(gout.atoms), effective_template.path, args._notes)
    else:
        route = build_sp_route_from_args(args, checkpoint_mode=False)
        post_blocks = []

    require_fragment_labels(route, gout.atoms, gout.path)
    charge_mult, pairs = charge_line(args, route, effective_template, [gout.charge_mult], from_log=from_log)
    if charge_mult is None:
        raise ValueError("Could not determine charge/multiplicity from optimized output. Provide --charge and --multiplicity, or provide --template-input.")

    post_blocks = with_scrf_read_lines(post_blocks, route, args)
    route = without_unread_connectivity(route, post_blocks, len(gout.atoms),
                                        "a log carries none" if from_log else "the template has none", args._notes)
    chk = args.chk or default_sp_chk(gout.path)
    title = args.title or f"{gout.path.stem} single point from final optimized geometry"
    mem, nproc = resources(args.mem, args.nprocshared, args.write, template, log)
    return assemble_coordinate_input(chk, mem, nproc, route, title, charge_mult, gout.atoms, post_blocks, pairs)


def build_from_optimized_output_auto(gout: LogSource, template: Optional[GaussianInput], args) -> str:
    """Build a SP input from output, preferring %OldChk when usable; the notes go to args._notes."""
    log = log_template(gout)
    effective_template = template or log

    oldchk_text: Optional[str] = None
    if args.oldchk:
        oldchk_text = str(args.oldchk)
    elif not args.no_auto_oldchk:
        oldchk_text = gout.link0.get("chk") or (link0_value(template, "chk") if template else None)

    if oldchk_text:
        chk_ref, chk_path, exists = checkpoint_reference_status(oldchk_text, gout.path.parent)
        if exists or args.force_oldchk_from_output or args.oldchk:
            if not exists:
                args._notes.append(f"WARNING: using %OldChk={chk_ref}, but the checkpoint file was not found at {chk_path}. Gaussian will fail unless it exists where the job runs.")
            else:
                args._notes.append(f"Using checkpoint mode with %OldChk={chk_ref}.")
            return build_from_oldchk(Path(chk_ref), effective_template, args, log)
        args._notes.append(f"Checkpoint name was found ({chk_ref}), but the file was not found next to the log/current directory. Falling back to final coordinates from the log.")

    return build_from_optimized_output(gout, effective_template, args)


# ------------------------ prepared-input auto mode -------------------------

def related_stems(stem: str) -> List[str]:
    stems = [stem]
    base = re.sub(r"_(sp|singlepoint|single_point)$", "", stem, flags=re.IGNORECASE)
    stems.extend([
        base + "_opt",
        base + "_optfreq",
        base + "_opt_freq",
        base + "_freq",
        base + "_optimization",
    ])
    # If the prepared input itself is opt-like, also try the base name.
    base2 = re.sub(r"_(opt|freq|optfreq|opt_freq)$", "", stem, flags=re.IGNORECASE)
    stems.append(base2)
    out: List[str] = []
    seen: set[str] = set()
    for s in stems:
        if s and s not in seen:
            out.append(s)
            seen.add(s)
    return out


def find_related_output(input_path: Path) -> Optional[Path]:
    parent = input_path.parent
    candidates: List[Path] = []
    for stem in related_stems(input_path.stem):
        for ext in (".log", ".out"):
            candidates.append(parent / f"{stem}{ext}")
    # Prefer files that exist and contain an optimization completion line.
    existing = [p for p in candidates if p.exists()]
    if not existing:
        return None
    for p in existing:
        try:
            txt = molio.read_text(str(p))
            if "Optimization completed" in txt:
                return p
        except Exception:
            pass
    return existing[0]


def build_auto_from_prepared_input(ginp: GaussianInput, args) -> Tuple[Optional[str], List[str]]:
    notes: List[str] = []

    related_output: Optional[Path] = None
    if not args.no_related_output:
        related_output = find_related_output(ginp.path)

    if related_output:
        notes.append(f"Related Gaussian output found: {related_output}")
        gout = log_source(related_output)
        if not gout.optimization_completed:
            notes.append("WARNING: related output does not contain 'Optimization completed'. Be careful using its final geometry for SP.")
        if not gout.normal_termination:
            notes.append("NOTE: related output: the optimization completed, but the log's last step or job did not end normally (a Freq step that failed or was cut, or a later job); its last geometry is used." if gout.optimization_completed
                         else "WARNING: related output does not contain normal Gaussian termination.")
        text = build_from_optimized_output_auto(gout, ginp, args)
        return text, notes + args._notes

    # If no output exists, optionally use prepared-input %chk as oldchk.
    if args.force_oldchk_from_input and "chk" in ginp.link0:
        oldchk = ginp.link0["chk"]
        notes.append(f"No related .log/.out found. Using prepared input %Chk as %OldChk because --force-oldchk-from-input was set: {oldchk}")
        text = build_from_oldchk(Path(oldchk), ginp, args)
        return text, notes + args._notes

    if args.allow_input_coordinates:
        notes.append("No related optimized output/checkpoint was found. Using coordinates from the prepared input because --allow-input-coordinates was set.")
        text = build_from_optimized_input(ginp, args)
        return text, notes + args._notes

    notes.append("No related optimized .log/.out file was found. Double-check completed only; no new SP input was generated.")
    notes.append("Use --optimized-output <opt.log>, --oldchk <opt.chk>, or --allow-input-coordinates if you really want to build from the current .com coordinates.")
    return None, notes


# ----------------------------- reporting/writing --------------------------

def print_check_report(path: Path, result: SPCheckResult, ginp: GaussianInput) -> None:
    print("Single-point workflow check")
    print("===========================")
    print(f"Input: {path}")
    print(f"Detected job: {result.detected_job}")
    print(f"Status: {result.status}")
    print(f"Route: {normalize_route_prefix(ginp.route)}")
    if ginp.charge_mult:
        print(f"Charge/multiplicity: {ginp.charge_mult[0]} {ginp.charge_mult[1]}")
    if ginp.coordinates:
        print(f"Coordinate lines: {len(ginp.coordinates)}")
    if result.messages:
        print("\nMessages:")
        for msg in result.messages:
            print(f"- {msg}")
    if result.warnings:
        print("\nWarnings:")
        for w in result.warnings:
            print(f"- {w}")
    if result.suggestions:
        print("\nSuggestions:")
        for s in result.suggestions:
            print(f"- {s}")


def write_output(text: str, out: Path, write: bool) -> None:
    if write:
        out.write_text(text)
        # Ensure final blank line is really present.
        data = out.read_bytes()
        if not data.endswith(b"\n\n"):
            out.write_bytes(data.rstrip(b"\n") + b"\n\n")
        print(f"Wrote Gaussian input: {out}")
    else:
        print(text, end="")


# ----------------------------- CLI ----------------------------------------

def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(allow_abbrev=False,
        description="Step 2-0: double-check prepared Gaussian single-point inputs and build SP inputs from optimized outputs/checkpoints."
    )
    p.add_argument("--input-com", "--prepared-input", help="A prepared Gaussian input (e.g. from gaussian-input-builder) to check as a single point; with --write, build the SP from its related log or checkpoint.")
    p.add_argument("--request", help="User request text, e.g. 'single point', 'SP energy', 'do single-point from optimized geometry'.")
    p.add_argument("--no-related-output", action="store_true", help="With --input-com, do not auto-search for a related .log/.out file.")
    p.add_argument("--force-oldchk-from-input", action="store_true", help="With --input-com, use the input %%Chk as %%OldChk even if no related output is found. Use only if it will exist where Gaussian runs.")
    p.add_argument("--allow-input-coordinates", action="store_true", help="With --input-com and no related output/checkpoint, allow building from the input coordinates. Usually only for testing because they may not be optimized.")

    p.add_argument("--optimized-input", help="Gaussian input containing already optimized coordinates. Build SP input from its coordinates.")
    p.add_argument("--optimized-output", "--optimized-log", help="Gaussian .log/.out from a completed Opt or Opt Freq job. Read final geometry and build SP input.")
    p.add_argument("--oldchk", help="Old checkpoint from a completed optimization/optfreq job. Build SP input using checkpoint geometry.")
    p.add_argument("--template-input", help="Gaussian input template used to copy method/basis/SCRF/settings for --oldchk or --optimized-output mode.")
    p.add_argument("--no-auto-oldchk", action="store_true", help="With --optimized-output, do not infer %%OldChk from the log/template; always use final coordinates from the log/output.")
    p.add_argument("--force-oldchk-from-output", action="store_true", help="With --optimized-output, use inferred %%OldChk even if the checkpoint file is not found locally. Use only if the checkpoint will exist where Gaussian runs.")
    p.add_argument("--geom-mode", choices=["check", "allcheck"], default="check", help="For checkpoint mode: 'check' writes title and charge/multiplicity; 'allcheck' reads title/charge/multiplicity/geometry from checkpoint. Default: check.")

    p.add_argument("--method", help="Override or provide method/functional for the SP job, e.g. M062X, wb97xd, PBE1PBE.")
    p.add_argument("--basis", help="Override or provide basis for the SP job, e.g. def2SVP, 6-31G(d,p), Gen, GenECP, ChkBasis.")
    p.add_argument("--scrf-model", help="Add or override SCRF model for SP job, e.g. IEFPCM, PCM, SMD. If omitted with --solvent/--eps, default is IEFPCM.")
    p.add_argument("--solvent", help="Add or override solvent for SP job, e.g. water, chlorobenzene.")
    p.add_argument("--eps", type=float, help="Add Eps=<value> read line, usually with SCRF=(PCM/IEFPCM,Read).")
    p.add_argument("--scrf-read-line", action="append", help="Extra SCRF Read line to append. Can be used multiple times.")
    p.add_argument("--remove-scrf", action="store_true", help="Remove any SCRF keyword copied from the template/log route.")
    p.add_argument("--population", "--charge-analysis", help="Population/charge analysis to add to the SP route. Examples: hirshfeld, cm5, mulliken, mk, none. CM5 and Hirshfeld map to Pop=Hirshfeld.")
    p.add_argument("--pop-keyword", help="Exact Gaussian population keyword to add, e.g. Pop=Hirshfeld or Hirshfeld. Overrides --population.")
    p.add_argument("--no-auto-pop-from-request", action="store_true", help="Do not infer Pop=Hirshfeld from request text such as 'CM5 charges' or 'Hirshfeld charges'.")
    p.add_argument("--extra-keyword", action="append", help="Extra route keyword to append. Can be used multiple times.")
    p.add_argument("--no-explicit-sp", action="store_true", help="Do not add explicit SP keyword to generated route. Gaussian still treats no-job-keyword route as SP.")
    p.add_argument("--no-guess-read", action="store_true", help="For checkpoint mode, do not add Guess=Read. Useful if method/basis changed and reading old orbitals is not desired.")

    p.add_argument("--chk", help="New checkpoint file for SP job. Default: <old/input>_sp.chk")
    p.add_argument("--mem", help="Memory for the SP job, e.g. 32GB. Default: the starting .com's or log's %%mem; none: required with --write.")
    p.add_argument("--nprocshared", help="Cores for the SP job. Default: the starting .com's or log's %%nprocshared; none: required with --write.")
    p.add_argument("--title", help="Title for generated SP input.")
    p.add_argument("--charge", type=int, help="Charge if it cannot be parsed.")
    p.add_argument("--multiplicity", type=int, help="Multiplicity if it cannot be parsed.")
    p.add_argument("--output", "-o", help="Output Gaussian input path.")
    p.add_argument("--write", action="store_true", help="Actually write output. Without this, print preview or only report check results.")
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

        # Be forgiving: if a .com/.gjf was accidentally supplied to --optimized-output,
        # treat it as --input-com, because this workflow's main role is double-checking.
        if args.optimized_output and is_gaussian_input_path(Path(args.optimized_output)):
            if args.input_com:
                raise ValueError("Do not provide both --input-com and a Gaussian input file to --optimized-output.")
            print("NOTE: --optimized-output expects a .log/.out file. The supplied file looks like a Gaussian input, so it is being treated as --input-com.")
            args.input_com = args.optimized_output
            args.optimized_output = None

        if args.input_com:
            path = Path(args.input_com)
            ginp = read_gaussian_input(path, fragments=True)
            result = check_sp_input(ginp, args.request)
            print_check_report(path, result, ginp)
            if args.write:
                text, notes = build_auto_from_prepared_input(ginp, args)
                for note in notes:
                    print(note)
                if text is not None:
                    out = Path(args.output) if args.output else output_path_from_source(path)
                    write_output(text, out, True)
            return 0 if result.status in {"PASS", "WARNING"} else 2

        if args.optimized_input:
            ginp = read_gaussian_input(Path(args.optimized_input), fragments=True)
            text = build_from_optimized_input(ginp, args)
            out = Path(args.output) if args.output else output_path_from_source(ginp.path)
            write_output(text, out, args.write)
            for note in args._notes:
                print(note)
            return 0

        if args.optimized_output:
            gout = log_source(Path(args.optimized_output))
            template = read_gaussian_input(Path(args.template_input), fragments=True) if args.template_input else None
            text = build_from_optimized_output_auto(gout, template, args)
            out = Path(args.output) if args.output else output_path_from_source(Path(args.optimized_output).with_suffix(".com"))
            write_output(text, out, args.write)
            for note in args._notes:
                print(note)
            if not gout.optimization_completed:
                print("WARNING: output does not contain 'Optimization completed'. Make sure this is a valid optimized geometry source.")
            if not gout.normal_termination:
                print("NOTE: output: the optimization completed, but the log's last step or job did not end normally (a Freq step that failed or was cut, or a later job); its last geometry is used." if gout.optimization_completed
                      else "WARNING: output does not contain normal Gaussian termination.")
            return 0

        if args.oldchk:
            template = read_gaussian_input(Path(args.template_input), fragments=True) if args.template_input else None
            text = build_from_oldchk(Path(args.oldchk), template, args)
            out = Path(args.output) if args.output else output_path_from_source(Path(args.oldchk).with_suffix(".com"))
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
