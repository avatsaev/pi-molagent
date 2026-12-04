#!/usr/bin/env python3
"""excited_state.py -- writes Gaussian TDDFT/TDA excited-state inputs from an optimized log (--optimized-output), a
prepared .com (--input-com, with its related log when there is one) or a checkpoint (--oldchk): vertical singlets,
triplets or 50-50 (a UV/Vis spectrum: TD=(Singlets,NStates=30)), excited-state Opt, Opt Freq and Freq of S1, S2, T1,
... (NStates = Root + 3, or max(Roots) + 3), and for adiabatic excitation energies a matching ground-state Opt.

Every TD/TDA route gets NoSymm; excited-state Opt and Opt Freq get Integral(Grid=UltraFine) and SCF=XQC. Existing
IOP(3/107=...)/IOP(3/108=...) tuned-omega values are kept, never invented. A source with imaginary frequencies stops
(gaussian-fix-imag first). The log is read by gaussian-parse-output (the last geometry as given), the atoms of a .com
by molio, every input is written by gaussian-input-builder's gaussian_input. %mem and %nprocshared: the user's, else
the source's; none: give them. It never runs Gaussian."""

from __future__ import annotations

import argparse
import json
import re
import sys
import traceback
from dataclasses import asdict, dataclass, field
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
sys.path.insert(0, str(skill_dir("gaussian-scan") / "scripts"))
import molio  # noqa: E402
from molio import fmt_qc  # noqa: E402  (molio: the test of a connectivity table)
from gaussian_input import (  # noqa: E402  (gaussian-input-builder: the text of a Gaussian input)
    com_text, has_scrf_read_lines, input_atoms, link0_lines, read_gaussian_input, resources, split_route_tokens)
import parse_output  # noqa: E402  (gaussian-parse-output: the log)
from scan_workflow import modredundant_line  # noqa: E402  (gaussian-scan: Gaussian's ModRedundant line syntax)


@dataclass
class Atom:
    symbol: str
    x: float
    y: float
    z: float


@dataclass
class GaussianTemplate:
    path: Optional[str] = None
    link0: Dict[str, str] = field(default_factory=dict)
    route: str = ""
    title: str = "excited-state calculation"
    charge: Optional[int] = None
    multiplicity: Optional[int] = None
    atoms: List[Atom] = field(default_factory=list)
    post_molecule_blocks: List[str] = field(default_factory=list)
    source_kind: str = "unknown"  # input_com, optimized_output, oldchk, generated
    normal_termination: Optional[bool] = None
    optimization_completed: Optional[bool] = None
    frequencies: List[float] = field(default_factory=list)
    imaginary_frequencies: List[float] = field(default_factory=list)
    fragment_pairs: List[Tuple[int, int]] = field(default_factory=list)  # a counterpoise/Guess=Fragment charge line
    blocks_from: Optional[str] = None  # the .com whose blocks are post_molecule_blocks
    geometry_from: Optional[str] = None  # the log the atoms come from


@dataclass
class JobSpec:
    label: str
    family: str  # singlets, triplets, both/50-50
    root: Optional[int]
    nstates: int
    theory: str  # TD or TDA
    job: str     # vertical, opt, optfreq, freq
    route: str
    output_file: str
    notes: List[str] = field(default_factory=list)


def norm(text: Optional[str]) -> str:
    if text is None:
        return ""
    return re.sub(r"\s+", " ", str(text).strip().lower().replace("_", " "))


def sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name).strip())
    cleaned = cleaned.strip("._")
    return cleaned or "excited_state"


def strip_route_prefix(route: str) -> str:
    """Remove only Gaussian route print flags (#, #P, #N, #T, #P...).

    Do not strip the method name.  For example,
    "# B3LYP/6-31G(d,p) Opt" must become "B3LYP/6-31G(d,p) Opt",
    not "/6-31G(d,p) Opt".
    """
    text = route.strip()
    return re.sub(r"^\s*#\s*[PNTHpnth]*\b\s*", "", text).strip()


def ensure_route_prefix(route_body: str) -> str:
    route_body = strip_route_prefix(route_body)
    return "#P " + route_body


def first_existing(paths: Iterable[Path]) -> Optional[Path]:
    for p in paths:
        if p.exists():
            return p
    return None


def normalize_method_label(method: str) -> str:
    m = str(method).strip()
    # Gaussian often reports RB3LYP/UB3LYP/ROM062X in output; route normally wants B3LYP/M062X.
    up = m.upper()
    for prefix in ("RO", "R", "U"):
        if up.startswith(prefix) and len(up) > len(prefix) + 2:
            # Avoid changing real method names like RM1 accidentally; only strip for common DFT labels.
            stripped = m[len(prefix):]
            if re.search(r"B3LYP|M062X|M06|PBE|WB97|CAM", stripped, flags=re.IGNORECASE):
                return stripped
    return m


def parse_method_basis_from_route(route: str) -> Tuple[Optional[str], Optional[str]]:
    body = strip_route_prefix(route)
    tokens = split_route_tokens(body)

    # Standard Gaussian form: Method/Basis.
    for tok in tokens:
        if "/" in tok and not tok.upper().startswith("SCRF"):
            method, basis = tok.split("/", 1)
            return method.strip(), basis.strip()

    # Conservative fallback for hand-written routes such as "B3LYP Gen Opt".
    # Gaussian inputs should normally use B3LYP/Gen, but this lets the script
    # avoid inserting a second unrelated Method/Basis token.
    route_keywords = {"opt", "freq", "sp", "td", "tda", "nmr", "irc", "nosymm"}
    for i, tok in enumerate(tokens):
        low = tok.lower()
        if low in {"gen", "genecp", "chkbasis"} and i > 0:
            prev = tokens[i - 1].strip()
            prev_low = prev.lower()
            if (
                prev
                and "/" not in prev
                and "=" not in prev
                and "(" not in prev
                and prev_low not in route_keywords
            ):
                return prev, tok
    return None, None


def replace_method_basis_in_route(route: str, method: str, basis: str) -> str:
    body = strip_route_prefix(route)
    tokens = split_route_tokens(body)
    replaced = False
    out: List[str] = []
    i = 0
    route_keywords = {"opt", "freq", "sp", "td", "tda", "nmr", "irc", "nosymm"}
    while i < len(tokens):
        tok = tokens[i]
        low = tok.lower()
        if not replaced and "/" in tok and not tok.upper().startswith("SCRF"):
            out.append(f"{method}/{basis}")
            replaced = True
            i += 1
            continue
        # Handle hand-written "B3LYP Gen"/"B3LYP GenECP" as one method/basis pair.
        if (
            not replaced
            and low in {"gen", "genecp", "chkbasis"}
            and out
            and "/" not in out[-1]
            and "=" not in out[-1]
            and "(" not in out[-1]
            and out[-1].lower() not in route_keywords
        ):
            out[-1] = f"{method}/{basis}"
            replaced = True
            i += 1
            continue
        out.append(tok)
        i += 1
    if not replaced:
        # If a standalone Gen/GenECP token remains, avoid making a corrupted route
        # like wB97XD/6-31G(d,p) ... Gen.  A properly prepared template should use
        # Method/Gen or Method/GenECP.
        if any(t.lower() in {"gen", "genecp"} for t in tokens):
            raise ValueError(
                "Route contains standalone Gen/GenECP but no clear Method/Basis token. "
                "Use a prepared template with Method/Gen or Method/GenECP, or pass a clean route."
            )
        out.insert(0, f"{method}/{basis}")
    return " ".join(out)

def has_keyword(route_body: str, keyword_regex: str) -> bool:
    return re.search(keyword_regex, route_body, flags=re.IGNORECASE) is not None


def append_unique_keyword(route_body: str, keyword: str, regex: Optional[str] = None) -> str:
    rgx = regex or re.escape(keyword)
    if has_keyword(route_body, rgx):
        return route_body
    return (route_body.rstrip() + " " + keyword).strip()


def route_keyword_name(token: str) -> Optional[str]:
    """Return the top-level Gaussian route keyword name for a token.

    IOP tokens are intentionally not deduplicated because tuned omega commonly
    requires two separate IOP tokens, IOP(3/107=...) and IOP(3/108=...).
    """
    t = token.strip()
    if not t:
        return None
    low = t.lower()
    if low.startswith("iop("):
        return None
    if "/" in t and not low.startswith("scrf"):
        return "__method_basis__"
    if low == "nosymm":
        return "nosymm"
    if low == "optfreq":
        return "optfreq"
    m = re.match(r"^([a-z][a-z0-9_-]*)\s*(?:=|\(|$)", low, flags=re.IGNORECASE)
    if m:
        return m.group(1).lower()
    return None


def remove_route_keywords(route_body: str, keyword_names: Iterable[str]) -> str:
    remove = {k.lower() for k in keyword_names}
    kept: List[str] = []
    for tok in split_route_tokens(route_body):
        name = route_keyword_name(tok)
        if name and name.lower() in remove:
            continue
        kept.append(tok)
    return " ".join(kept)


def split_keyword_options(token: str, keyword: str) -> List[str]:
    """Best-effort extraction of options from keyword=value or keyword(...)."""
    t = token.strip()
    pat = rf"^{re.escape(keyword)}\s*(?:=\s*)?\((.*)\)$"
    m = re.match(pat, t, flags=re.IGNORECASE)
    if m:
        return [x.strip() for x in m.group(1).split(",") if x.strip()]
    pat2 = rf"^{re.escape(keyword)}\s*=\s*(.+)$"
    m2 = re.match(pat2, t, flags=re.IGNORECASE)
    if m2:
        return [m2.group(1).strip()] if m2.group(1).strip() else []
    return []


def ensure_nosymm_for_td(route_body: str) -> str:
    """TD/TDA policy: force NoSymm and remove conflicting symmetry controls."""
    body = remove_route_keywords(route_body, {"nosymm", "symmetry"})
    return append_unique_keyword(body, "NoSymm", r"\bnosymm\b")


def ensure_scf_xqc(route_body: str) -> str:
    """Ensure exactly one SCF keyword is present and that it includes XQC."""
    tokens = split_route_tokens(route_body)
    kept: List[str] = []
    options: List[str] = []
    for tok in tokens:
        if route_keyword_name(tok) == "scf":
            options.extend(split_keyword_options(tok, "scf"))
        else:
            kept.append(tok)
    # Remove other QC/XQC-like algorithm options and append XQC once.
    clean_opts: List[str] = []
    seen = set()
    for opt in options:
        key = opt.strip().lower()
        if key in {"qc", "xqc"}:
            continue
        if key not in seen:
            seen.add(key)
            clean_opts.append(opt.strip())
    clean_opts.append("XQC")
    scf_token = "SCF=XQC" if clean_opts == ["XQC"] else "SCF=(" + ",".join(clean_opts) + ")"
    kept.append(scf_token)
    return " ".join(kept)


def ensure_integral_ultrafine(route_body: str) -> str:
    """Ensure exactly one Integral/Int keyword and that it uses Grid=UltraFine."""
    tokens = split_route_tokens(route_body)
    kept: List[str] = []
    options: List[str] = []
    for tok in tokens:
        name = route_keyword_name(tok)
        if name in {"integral", "int"}:
            # Integral and Int are synonyms.  Preserve non-grid options such as NoXCTest.
            opts = split_keyword_options(tok, name)
            if not opts and re.match(r"^(integral|int)\s*$", tok, flags=re.IGNORECASE):
                opts = []
            options.extend(opts)
        else:
            kept.append(tok)
    clean_opts: List[str] = []
    seen = set()
    for opt in options:
        low = re.sub(r"\s+", "", opt.lower())
        # Remove old grid choices; force Grid=UltraFine below.
        if low in {"ultrafine", "grid=ultrafine"} or low.startswith("grid="):
            continue
        if low not in seen:
            seen.add(low)
            clean_opts.append(opt.strip())
    clean_opts.insert(0, "Grid=UltraFine")
    token = "Integral(Grid=UltraFine)" if clean_opts == ["Grid=UltraFine"] else "Integral=(" + ",".join(clean_opts) + ")"
    kept.append(token)
    return " ".join(kept)


def dedupe_top_level_route(route_body: str) -> str:
    """Remove accidental duplicate route keywords while preserving IOP tokens.

    For duplicate normal keywords, keep the last occurrence because later route
    entries usually represent the most explicit override.  Method/basis and IOP
    tokens are preserved separately.
    """
    tokens = split_route_tokens(route_body)
    keep_last_for = {
        "td", "tda", "opt", "optfreq", "freq", "sp", "nmr", "irc",
        "nosymm", "symmetry", "scf", "integral", "int", "geom", "guess", "scrf",
    }
    last_index: Dict[str, int] = {}
    for idx, tok in enumerate(tokens):
        name = route_keyword_name(tok)
        if name in keep_last_for:
            last_index[name] = idx
    out: List[str] = []
    for idx, tok in enumerate(tokens):
        name = route_keyword_name(tok)
        if name in keep_last_for and last_index.get(name) != idx:
            continue
        out.append(tok)
    return " ".join(out)


# ----------------------------- the route and blocks an input carries -----------------------------

ROUTE_WORD = re.compile(r"([A-Za-z][A-Za-z0-9_-]*)\s*(?:=\s*\((.*)\)|\((.*)\)|=\s*(.*))?", re.DOTALL)
IOP_WORD = re.compile(r"iop\s*(?:[(=]|$)", re.IGNORECASE)  # IOp(3/107=...), IOp=(...), IOp before its (...)
COUNTERPOISE = re.compile(r"counter(?:p(?:o(?:i(?:se?)?)?)?)?")  # Gaussian also reads Counterpoise=N as Counter=N
FRAGMENT_LABEL = re.compile(r"\([^)]*\bfrag\w*\s*=", re.IGNORECASE)  # O(Fragment=1), H(Frag=2), C(Iso=13,Fragment=1)
GEOM_WORDS = ("geom", "geometry")
# The options that read the checkpoint, which an input of explicit coordinates under a new %chk cannot have.
CHECKPOINT_READS = {**{g: (lambda o: o.startswith(("check", "allcheck", "step"))) for g in GEOM_WORDS},
                    "guess": lambda o: o.startswith(("read", "checkpoint", "tcheck"))}
CONNECTIVITY = {g: (lambda o: o.startswith("connect")) for g in GEOM_WORDS}


def word_options(tok: str) -> Tuple[str, List[str]]:
    """A route word's keyword in lower case and its options as written: Geom=Check, Geom=(Check,NewDefinition),
    Geom(Check), Guess=Fragment=2; ('', []) for a method/basis word."""
    m = ROUTE_WORD.fullmatch(tok.strip())
    if not m:
        return "", []
    inner = next((g for g in m.groups()[1:] if g is not None), "")
    return m.group(1).lower(), [o.strip() for o in inner.split(",") if o.strip()]


def drop_options(route: str, drop) -> Tuple[str, List[str]]:
    """The route words (no '#' prefix) without the options drop[<keyword>] accepts (lower case); a word left without
    options goes. Returns the words and the options left out, as <keyword>=<option> as the route spells them."""
    out: List[str] = []
    removed: List[str] = []
    for tok in split_route_tokens(route):
        name, opts = word_options(tok)
        keep = [o for o in opts if not (name in drop and drop[name](o.lower()))]
        if len(keep) == len(opts):
            out.append(tok)
            continue
        word = re.split(r"[=(]", tok, maxsplit=1)[0]
        removed += [f"{word}={o}" for o in opts if o not in keep]
        if keep:
            out.append(f"{word}={keep[0]}" if len(keep) == 1 else f"{word}=({','.join(keep)})")
    return " ".join(out), removed


def has_option(route: str, names: Sequence[str], test) -> bool:
    return any(name in names and any(test(o.lower()) for o in opts) for name, opts in map(word_options, split_route_tokens(route)))


def has_iop_word(route: str) -> bool:
    return any(IOP_WORD.match(tok) for tok in split_route_tokens(route))


def fragment_keyword(route: str) -> Optional[str]:
    """The route word that reads each fragment's charge and multiplicity: Counterpoise=N, Guess=Fragment=N."""
    for tok in split_route_tokens(route):
        name, opts = word_options(tok)
        if COUNTERPOISE.fullmatch(name) or (name == "guess" and any(o.lower().startswith("frag") for o in opts)):
            return tok
    return None


def connectivity_block(block: str, natoms: int) -> bool:
    """True when the block is a connectivity table (molio's test) of natoms atoms (0: of its own line count)."""
    lines = [ln for ln in block.splitlines() if ln.strip()]
    return fmt_qc.connectivity_table(lines, natoms or len(lines)) is not None


def modredundant_block(block: str) -> bool:
    """True when every line of the block is a ModRedundant line (gaussian-scan's modredundant_line)."""
    kinds = [modredundant_line(ln) for ln in block.splitlines() if ln.strip()]
    return bool(kinds) and None not in kinds and any(kinds)


def fit_input(route: str, source: GaussianTemplate, eps_blocks: Sequence[str], natoms: int, why_no_table: str,
              notes: List[str]) -> Tuple[str, List[str]]:
    """The route and the blocks after the atoms of one input: the source's blocks, then eps_blocks (--eps). Left out,
    each with a note: blocks of ModRedundant lines only (the job written reads none: its Opt is a plain one); with
    --eps the source's SCRF Read block (Gaussian reads only the first PCM block); a connectivity table under a route
    without Geom=Connectivity (Gaussian would read it as the next section); Geom=Connectivity when no table is
    written (Gaussian stops: 'End of file reading connectivity')."""
    src = source.blocks_from or source.path or "the source"
    blocks = list(source.post_molecule_blocks)
    if not has_option(route, GEOM_WORDS + ("opt",), lambda o: o.startswith(("modred", "addred"))):
        lines = [ln.strip() for b in blocks if modredundant_block(b) for ln in b.splitlines() if ln.strip()]
        if lines:
            blocks = [b for b in blocks if not modredundant_block(b)]
            notes.append(f"Left out the ModRedundant lines of {src} (the job written reads none): " + "; ".join(lines))
    if eps_blocks:
        pcm = [b for b in blocks if has_scrf_read_lines([b])]
        if pcm:
            blocks = [b for b in blocks if not has_scrf_read_lines([b])]
            notes.append(f"Left out the SCRF Read block of {src} ({' '.join(pcm[0].split())}): --eps writes its own, "
                         "and Gaussian reads only the first PCM block.")
    table = bool(blocks) and connectivity_block(blocks[0], natoms)
    if has_option(route, GEOM_WORDS, lambda o: o.startswith("connect")):
        if not table:
            body, removed = drop_options(route, CONNECTIVITY)
            route = ensure_route_prefix(body)
            notes.append(f"Left out {' '.join(removed)}: no connectivity table is written ({why_no_table}).")
    elif table:
        blocks = blocks[1:]
        notes.append(f"Left out the connectivity table of {src}: the route written has no Geom=Connectivity, so "
                     "Gaussian would read the table as the next section.")
    return route, blocks + list(eps_blocks)


def charge_pairs(route: str, source: GaussianTemplate, checkpoint_mode: bool, notes: List[str]) -> List[Tuple[int, int]]:
    """The fragments' (charge, multiplicity) pairs written after the whole system's on the charge line. A source line of
    several pairs: all of them when the route written keeps Counterpoise= or Guess=Fragment (with one pair Gaussian
    makes every fragment neutral), else none, with a note (an ONIOM route stops: its layers are not written). Stops, as
    Gaussian could not run the input: such a route on atoms without Fragment= numbers, or with a log's pair only."""
    keyword = fragment_keyword(route)
    if keyword and not checkpoint_mode and source.atoms and not any(FRAGMENT_LABEL.search(a.symbol) for a in source.atoms):
        why = f"they come from {source.geometry_from}" if source.geometry_from else \
            f"a fragment number after the coordinates of {source.path} is not kept"
        raise ValueError(f"The route keeps {keyword}, which needs each atom's Fragment= number, but the atoms written carry "
                         f"none ({why}): use the checkpoint (--oldchk <chk> --template-input <com>), or a .com of the "
                         "geometry with each atom written as O(Fragment=1).")
    pairs = list(source.fragment_pairs)
    if pairs:
        line = " ".join(f"{q} {m}" for q, m in [(source.charge, source.multiplicity)] + pairs)
        if keyword:
            notes.append(f"Charge line written whole for {keyword}: '{line}' (the whole system's pair, then each fragment's).")
            return pairs
        if any(re.match(r"oniom\s*[(=]", tok, re.IGNORECASE) for tok in split_route_tokens(route)):
            raise ValueError(f"{source.blocks_from or source.path}: its charge line '{line}' gives the pairs of the ONIOM "
                             "layers, and the atoms written carry no layers: write the ONIOM input by hand.")
        notes.append(f"Left out the fragments' pairs of the charge line '{line}': the route written has no Counterpoise= "
                     f"or Guess=Fragment that reads them, so only '{source.charge} {source.multiplicity}' is written.")
        return []
    if keyword and source.source_kind == "optimized_output" and not source.blocks_from:
        raise ValueError(f"The route keeps {keyword}, which reads each fragment's charge and multiplicity; a log gives "
                         "only the whole system's: give --template-input with the .com's whole charge line.")
    return []


def opt_freq_steps(route: str, blocks: Sequence[str], natoms: int) -> Tuple[str, Tuple[str, List[str]]]:
    """An Opt Freq route with IOp words as two job steps, since Gaussian passes no route IOp to the Freq step of Opt
    Freq (gaussian.com/iop): the Opt step's route (the Freq word left out), and the Freq step on its checkpoint: the
    same words with Freq for Opt and Geom=AllCheck Guess=Read for its Geom and Guess words (the IOps repeated), with
    the blocks but a connectivity table (Geom=AllCheck reads the bonds from the checkpoint)."""
    tokens = split_route_tokens(route)
    opt = [t for t in tokens if route_keyword_name(t) != "freq"]
    freq = [t for t in tokens if route_keyword_name(t) not in {"opt", "geom", "geometry", "guess"}]
    freq_blocks = [b for k, b in enumerate(blocks) if not (k == 0 and connectivity_block(b, natoms))]
    return ensure_route_prefix(" ".join(opt)), (ensure_route_prefix(" ".join(freq + ["Geom=AllCheck", "Guess=Read"])), freq_blocks)


def read_gaussian_output(path: Path) -> GaussianTemplate:
    """A finished log as the source: gaussian-parse-output's last geometry as given, charge and multiplicity,
    first route, Link 0 and frequencies; the title Gaussian printed before 'Symbolic Z-matrix'."""
    text = molio.read_text(str(path))
    try:
        src = parse_output.log_source(path)
    except ValueError:
        src = None
    freqs = parse_output.parse_frequencies(text)["frequencies_cm-1"]
    title = path.stem
    mtitle = re.search(r"\n\s*-{3,}\s*\n\s*(.*?)\s*\n\s*-{3,}\s*\n\s*Symbolic Z-matrix", text, flags=re.DOTALL)
    if mtitle:
        possible = " ".join(mtitle.group(1).split())
        if possible and not possible.startswith("#"):
            title = possible
    cards = parse_output.parse_route_cards(text.splitlines())
    route = cards[0] if cards else ""  # as the log prints it
    if src is None:
        charge, mult = parse_output.parse_charge_multiplicity(text)
        link0 = {k: v for k, v in parse_output.parse_link0(text).items() if v}
        atoms = []
    else:
        charge, mult = src.charge_mult or (None, None)
        link0, atoms = dict(src.link0), [Atom(*a) for a in src.atoms]
    return GaussianTemplate(
        path=str(path),
        link0=link0,
        route=route,
        title=title,
        charge=charge,
        multiplicity=mult,
        atoms=atoms,
        source_kind="optimized_output",
        normal_termination=("Normal termination of Gaussian" in text),
        optimization_completed=("Optimization completed" in text or "Stationary point found" in text),
        frequencies=freqs,
        imaginary_frequencies=[f for f in freqs if f < 0.0],
        geometry_from=str(path),
    )


def parse_gaussian_input(path: Path, notes: List[str]) -> GaussianTemplate:
    """A .com as the source: gaussian-input-builder's reader for its parts (its first job: a later job after
    '--Link1--' is left out, with a note; a counterpoise or Guess=Fragment charge line with its fragments' pairs), molio
    for its atoms (labels as written; none for a Geom=Check input)."""
    ginp = read_gaussian_input(path, fragments=True)
    if ginp.charge_mult is None:
        raise ValueError(f"Could not find charge/multiplicity line in {path}")
    if ginp.link1_line is not None:
        notes.append(f"{path}: left out everything from line {ginp.link1_line + 1} ('--Link1--', a second job) on.")
    title = " ".join(t.strip() for t in ginp.title_lines if t.strip()) or path.stem
    return GaussianTemplate(
        path=str(path),
        link0=dict(ginp.link0),
        route=ginp.route,
        title=title,
        charge=ginp.charge_mult[0],
        multiplicity=ginp.charge_mult[1],
        atoms=[Atom(*a) for a in input_atoms(ginp)] if ginp.coordinates else [],
        post_molecule_blocks=list(ginp.post_blocks),
        source_kind="input_com",
        fragment_pairs=list(ginp.fragment_pairs),
        blocks_from=str(path),
    )


def detect_related_output(input_com: Path) -> Optional[Path]:
    stem = input_com.with_suffix("").name
    parent = input_com.parent
    candidates = [
        parent / f"{stem}.log",
        parent / f"{stem}.out",
        parent / f"{stem}_opt.log",
        parent / f"{stem}_opt.out",
        parent / f"{stem}_optfreq.log",
        parent / f"{stem}_optfreq.out",
    ]
    return first_existing(candidates)


def detect_existing_chk(template: GaussianTemplate) -> Optional[Path]:
    chk = template.link0.get("chk") or template.link0.get("oldchk")
    if not chk:
        return None
    p = Path(chk)
    if p.is_absolute() and p.exists():
        return p
    base_dir = Path(template.path).parent if template.path else Path.cwd()
    p2 = base_dir / chk
    if p2.exists():
        return p2
    p3 = Path.cwd() / chk
    if p3.exists():
        return p3
    return None


def infer_job_from_request(request: str, explicit_job: Optional[str]) -> str:
    if explicit_job:
        return norm(explicit_job)
    key = norm(request)
    if "adiabatic" in key:
        return "opt"
    if any(x in key for x in ["opt freq", "opt+freq", "optimization and frequency", "optimize and frequency", "optfreq"]):
        return "optfreq"
    if any(x in key for x in ["frequency", "freq"]):
        return "freq"
    if any(x in key for x in ["optimize", "optimization", "excited-state optimization", "excited state optimization"]):
        return "opt"
    if any(x in key for x in ["uv", "uv-vis", "uvvis", "absorption", "spectrum", "vertical", "tddft", "td-dft", "excited states"]):
        return "vertical"
    return "vertical"


def infer_theory_from_request(request: str, use_tda: bool, explicit: Optional[str]) -> str:
    if explicit:
        return "TDA" if norm(explicit).startswith("tda") else "TD"
    if use_tda or re.search(r"\btda\b", request, flags=re.IGNORECASE):
        return "TDA"
    return "TD"


def parse_state_labels(text: str) -> List[Tuple[str, int]]:
    labels: List[Tuple[str, int]] = []
    for m in re.finditer(r"\b([ST])\s*([0-9]+)\b", text, flags=re.IGNORECASE):
        family = "singlets" if m.group(1).upper() == "S" else "triplets"
        root = int(m.group(2))
        if root >= 1:
            labels.append((family, root))
    # Deduplicate preserving order.
    seen = set()
    out = []
    for fam, root in labels:
        key = (fam, root)
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def parse_int_list(text: Optional[str]) -> List[int]:
    if not text:
        return []
    out: List[int] = []
    for part in re.split(r"[,;\s]+", text.strip()):
        if not part:
            continue
        try:
            v = int(part)
        except ValueError as exc:
            raise ValueError(f"Could not parse root/state value '{part}'. Use integers such as 1,2,3.") from exc
        if v < 1:
            raise ValueError("Root/state indices must be positive integers.")
        out.append(v)
    return out


def infer_family_from_request(request: str, explicit: Optional[str]) -> str:
    if explicit:
        key = norm(explicit)
    else:
        key = norm(request)
    if "both" in key or "50-50" in key or "5050" in key or "singlet and triplet" in key:
        return "both"
    if "triplet" in key or re.search(r"\bT\s*\d+\b", request, flags=re.IGNORECASE):
        return "triplets"
    if "singlet" in key or re.search(r"\bS\s*\d+\b", request, flags=re.IGNORECASE):
        return "singlets"
    # UV/Vis default.
    return "singlets"


def make_td_option(theory: str, family: str, nstates: int, root: Optional[int]) -> str:
    keyword = "TDA" if theory.upper() == "TDA" else "TD"
    if family == "both":
        fam_key = "50-50"
    elif family == "triplets":
        fam_key = "Triplets"
    else:
        fam_key = "Singlets"
    opts = [fam_key, f"NStates={int(nstates)}"]
    if root is not None:
        opts.append(f"Root={int(root)}")
    return f"{keyword}=(" + ",".join(opts) + ")"


def remove_existing_td_tda_and_job_keywords(route_body: str) -> str:
    """Remove old TD/TDA and mutually exclusive top-level job keywords.

    Handles common Gaussian forms such as TD(...), TD=(...), Opt(...),
    Opt=(...), Freq(...), Freq=(...), and OptFreq.
    """
    return remove_route_keywords(route_body, {"td", "tda", "opt", "optfreq", "freq", "sp", "nmr", "irc"})

def apply_solvent_override(route_body: str, scrf_model: Optional[str], solvent: Optional[str], eps: Optional[float], scrf_raw: Optional[str]) -> Tuple[str, List[str], List[str]]:
    notes: List[str] = []
    read_blocks: List[str] = []
    if not (scrf_model or solvent or eps is not None or scrf_raw):
        return route_body, notes, read_blocks
    # Remove old SCRF token conservatively.
    tokens = [t for t in split_route_tokens(route_body) if not t.lower().startswith("scrf")]
    route_body = " ".join(tokens)
    if scrf_raw:
        scrf = scrf_raw.strip()
        if not scrf.lower().startswith("scrf"):
            scrf = "SCRF=" + scrf
        route_body = append_unique_keyword(route_body, scrf, r"scrf")
        return route_body, notes + ["Using user-provided SCRF route override."], read_blocks
    model = (scrf_model or "IEFPCM").strip() or "IEFPCM"
    if eps is not None:
        route_body = append_unique_keyword(route_body, f"SCRF=({model},Read)", r"scrf")
        read_blocks.append(f"Eps={float(eps):.12g}")
        notes.append("Using SCRF Read dielectric override for excited-state input.")
    elif solvent:
        route_body = append_unique_keyword(route_body, f"SCRF=({model},Solvent={solvent})", r"scrf")
        notes.append("Using named-solvent SCRF override for excited-state input.")
    return route_body, notes, read_blocks


def method_is_b3lyp(method: str) -> bool:
    key = re.sub(r"[^a-z0-9]", "", method.lower())
    return key in {"b3lyp", "rb3lyp", "ub3lyp"}


def method_is_wb97xd(method: str) -> bool:
    key = re.sub(r"[^a-z0-9ω]", "", method.lower())
    return key in {"wb97xd", "rwb97xd", "uwb97xd", "ωb97xd"}


def choose_source_template(args) -> Tuple[GaussianTemplate, List[str]]:
    notes: List[str] = []
    if args.optimized_output:
        out_path = Path(args.optimized_output)
        if not out_path.exists():
            raise FileNotFoundError(f"Optimized output/log not found: {out_path}")
        t = read_gaussian_output(out_path)
        notes.append(f"Read final geometry/checkpoint information from optimized output: {out_path}")
        if not t.optimization_completed:
            notes.append("Warning: optimized output did not clearly contain 'Optimization completed' or 'Stationary point found'.")
        if t.imaginary_frequencies:
            notes.append(
                "Warning: frequency output contains imaginary frequencies. Route through gaussian-fix-imag before production TDDFT if this should be a minimum."
            )
        if args.template_input:
            tin = parse_gaussian_input(Path(args.template_input), notes)
            # Use route/post blocks from template, geometry/status from output.
            t.route = tin.route or t.route
            t.post_molecule_blocks = tin.post_molecule_blocks
            t.blocks_from = tin.blocks_from
            t.fragment_pairs = tin.fragment_pairs
            t.title = t.title or tin.title
            t.charge = t.charge if t.charge is not None else tin.charge
            t.multiplicity = t.multiplicity if t.multiplicity is not None else tin.multiplicity
            # Keep output chk if present, otherwise template chk.
            t.link0 = {**tin.link0, **t.link0}
            notes.append(f"Used route/post-molecule sections from template input: {args.template_input}")
        return t, notes

    if args.oldchk:
        if not args.template_input and not args.input_com:
            raise ValueError("--oldchk mode requires --template-input or --input-com so method/basis/title/charge can be copied.")
        base_input = Path(args.template_input or args.input_com)
        t = parse_gaussian_input(base_input, notes)
        t.link0["oldchk"] = args.oldchk
        t.source_kind = "oldchk"
        t.atoms = []  # Geometry will be read by Gaussian.
        notes.append(f"Using checkpoint source via %OldChk={args.oldchk}")
        return t, notes

    if args.input_com:
        p = Path(args.input_com)
        if not p.exists():
            raise FileNotFoundError(f"Input .com not found: {p}")
        t = parse_gaussian_input(p, notes)
        notes.append(f"Read prepared Gaussian input: {p}")
        related = detect_related_output(p)
        if related and args.use_related_output:
            tout = read_gaussian_output(related)
            # Prefer final optimized geometry if related log has one; keep route/post from input.
            if tout.atoms:
                t.atoms = tout.atoms
                t.geometry_from = str(related)
                t.source_kind = "related_output_geometry"
                notes.append(f"Found related Gaussian output and used its final geometry: {related}")
            if tout.link0.get("chk"):
                t.link0["oldchk"] = tout.link0["chk"]
                notes.append(f"Related output reports checkpoint {tout.link0['chk']}; will use it only if checkpoint mode is requested/available.")
            if tout.optimization_completed is False:
                notes.append("Warning: related output did not clearly show completed optimization.")
            if tout.imaginary_frequencies:
                notes.append("Warning: related frequency output has imaginary frequency/frequencies; route through gaussian-fix-imag if needed.")
        else:
            notes.append("No related optimized output was used; TDDFT will be based on the coordinates in the input .com.")
        return t, notes

    raise ValueError("Provide --input-com, --optimized-output, or --oldchk.")


def prepare_state_requests(args, request: str, job: str, theory: str) -> Tuple[List[Tuple[str, Optional[int]]], Dict[str, int], List[str]]:
    notes: List[str] = []
    explicit_family = infer_family_from_request(request, args.manifold)
    state_labels = parse_state_labels(request)
    root_list = parse_int_list(args.roots)

    state_requests: List[Tuple[str, Optional[int]]] = []
    if state_labels:
        state_requests = state_labels
    elif root_list:
        for r in root_list:
            if explicit_family == "both":
                # For rooted jobs, 50-50 root numbering is ambiguous. Generate
                # separate singlet and triplet jobs for each requested root.
                state_requests.append(("singlets", r))
                state_requests.append(("triplets", r))
            else:
                state_requests.append((explicit_family, r))
        if explicit_family == "both":
            notes.append("Roots were requested with manifold=both; generated separate Singlets and Triplets jobs for each root to avoid ambiguous 50-50 root numbering.")
    else:
        if job in {"opt", "optfreq", "freq"}:
            # Excited-state root jobs need a root; default to S1 for optimization/frequency if user did not specify.
            fam = explicit_family if explicit_family != "both" else "singlets"
            state_requests = [(fam, 1)]
            notes.append("No excited-state root was specified for root-dependent job; defaulting to S1/Root=1.")
        else:
            state_requests = [(explicit_family, None)]

    # If user asked multiple roots of same family, use common NStates=max(root)+3.
    nstates_by_family: Dict[str, int] = {}
    explicit_nstates = args.nstates
    if explicit_nstates is not None:
        if int(explicit_nstates) < 1:
            raise ValueError("--nstates must be positive.")
        for fam, root in state_requests:
            nstates_by_family[fam] = max(int(explicit_nstates), int(root or 0))
    else:
        for fam, root in state_requests:
            if root is None:
                # UV/Vis default. If not UV but vertical triplets/both, default still 30 unless user chooses otherwise.
                nstates_by_family[fam] = 30
            else:
                nstates_by_family[fam] = max(nstates_by_family.get(fam, 0), root + 3)

    # Add note for multiple state handling.
    roots_by_family: Dict[str, List[int]] = {}
    for fam, root in state_requests:
        if root is not None:
            roots_by_family.setdefault(fam, []).append(root)
    for fam, roots in roots_by_family.items():
        if len(roots) > 1 and args.nstates is None:
            notes.append(
                f"Multiple {fam} roots requested; using common NStates={nstates_by_family[fam]} for all roots in this family."
            )
        elif len(roots) == 1 and args.nstates is None:
            notes.append(f"One {fam} root requested; using default NStates=Root+3 -> {nstates_by_family[fam]}.")

    if any(fam == "both" and root is not None for fam, root in state_requests):
        notes.append(
            "Warning: root optimization/frequency with 50-50 is ambiguous. Prefer explicit S1/S2/T1/T2 labels and separate Singlets/Triplets routes."
        )

    return state_requests, nstates_by_family, notes


def build_excited_route(
    base_route: str,
    method: str,
    basis: str,
    td_option: str,
    job: str,
    args,
    source: GaussianTemplate,
) -> Tuple[str, List[str], List[str]]:
    notes: List[str] = []
    post_blocks_extra: List[str] = []
    body = replace_method_basis_in_route(base_route or f"# {method}/{basis}", method, basis)
    body = remove_existing_td_tda_and_job_keywords(body)

    # Preserve internal IOPs if present. Do not invent tuned omega IOPs.
    if args.tuned_omega:
        notes.append(
            "Tuned omega requested: this script does not tune omega; it only preserves existing tuned IOP values from the template route."
        )
    if method_is_b3lyp(method):
        notes.append(
            "Warning: B3LYP is usually not recommended for long-range charge-transfer excited states; consider wB97XD/CAM-B3LYP/LC-type functionals."
        )
    if method_is_wb97xd(method) and not args.tuned_omega:
        notes.append("wB97XD selected; using default omega unless a tuned-omega workflow was already used.")

    # TD/TDA keyword: remove any old one first, then add exactly one.
    body = remove_route_keywords(body, {"td", "tda"})
    body = append_unique_keyword(body, td_option, r"\b(td|tda)\s*(?:=|\()")

    # Job keyword: add exactly the requested job.  OptFreq is written as Opt Freq
    # for clarity and to avoid a single stale OptFreq token surviving in templates.
    body = remove_route_keywords(body, {"opt", "optfreq", "freq", "sp", "nmr", "irc"})
    if job == "vertical":
        pass
    elif job == "opt":
        body = append_unique_keyword(body, "Opt", r"\bopt\s*(?:=|\(|\b)")
    elif job == "optfreq":
        body = append_unique_keyword(body, "Opt", r"\bopt\s*(?:=|\(|\b)")
        body = append_unique_keyword(body, "Freq", r"\bfreq\s*(?:=|\(|\b)")
    elif job == "freq":
        body = append_unique_keyword(body, "Freq", r"\bfreq\s*(?:=|\(|\b)")

    # Strict TD/TDA policy: every TD/TDA job generated here uses NoSymm.
    body = ensure_nosymm_for_td(body)

    # Strict excited-state optimization policy.
    # Only TD/TDA Opt or OptFreq gets UltraFine/XQC by default.  Vertical/freq
    # jobs get them only if explicitly requested by flags.
    if job in {"opt", "optfreq"} or args.add_ultrafine:
        body = ensure_integral_ultrafine(body)
    if job in {"opt", "optfreq"} or args.add_xqc:
        body = ensure_scf_xqc(body)

    # Solvent overrides if requested.
    body, solvent_notes, read_blocks = apply_solvent_override(body, args.scrf_model, args.solvent, args.eps, args.scrf)
    notes.extend(solvent_notes)
    post_blocks_extra.extend(read_blocks)
    if read_blocks:
        notes.append(f"EpsInf: --eps writes only {read_blocks[0]}, so EpsInf, the optical dielectric that affects "
                     "excitation energies, is Gaussian's default for the route's solvent (water, as the route names "
                     "none); to give EpsInf, use a template or source with its own EpsInf line in its SCRF Read block, "
                     "and no --eps.")

    # Checkpoint geometry mode.
    if args.oldchk or source.source_kind == "oldchk" or (args.use_checkpoint_if_available and detect_existing_chk(source)):
        body = remove_route_keywords(body, {"geom", "guess"})
        body = append_unique_keyword(body, "Geom=Check", r"\bgeom\s*(?:=|\()")
        body = append_unique_keyword(body, "Guess=Read", r"\bguess\s*(?:=|\()")
        notes.append("Checkpoint mode: adding Geom=Check Guess=Read.")
    else:
        # Coordinates under a new %chk: Gaussian stops on Geom=Check ('Atom specifications unexpectedly found in input
        # stream') and on Guess=Read ('No data on chk file').
        body, removed = drop_options(body, CHECKPOINT_READS)
        if removed:
            notes.append(f"Left out {' '.join(removed)}: the geometry is written as coordinates under a new %chk, "
                         "which holds no geometry or orbitals to read.")

    body = dedupe_top_level_route(body)
    return ensure_route_prefix(body), notes, post_blocks_extra


def source_is_same_level_gs_reference(args, source: GaussianTemplate) -> bool:
    """Best-effort test for whether the source output can serve as GS reference."""
    if args.gs_reference_output:
        return True
    if args.force_gs_reference_opt:
        return False
    if source.source_kind not in {"optimized_output", "related_output_geometry", "oldchk"}:
        return False
    if source.optimization_completed is False:
        return False
    # If user changes the level/solvent now, the old optimized source is not a
    # guaranteed same-level GS reference for adiabatic energy.
    if any([args.method, args.basis, args.solvent, args.scrf_model, args.eps is not None, args.scrf]):
        return False
    return True


def build_gs_reference_route(
    base_route: str,
    method: str,
    basis: str,
    args,
) -> Tuple[str, List[str], List[str]]:
    """Build a same-level ground-state Opt route for adiabatic reference.

    Important: this is a GS optimization route, so we do NOT force NoSymm and do
    NOT add Integral(Grid=UltraFine)/SCF=XQC by default.  Those defaults are for
    excited-state optimization in this workflow.
    """
    notes: List[str] = []
    post_blocks_extra: List[str] = []
    body = replace_method_basis_in_route(base_route or f"# {method}/{basis}", method, basis)
    body = remove_existing_td_tda_and_job_keywords(body)
    # This is a GS optimization route.  Do not force or preserve the TD/TDA
    # optimization stabilizers/symmetry policy from excited-state templates.
    body = remove_route_keywords(body, {"geom", "guess", "nosymm", "symmetry", "scf", "integral", "int"})
    body = append_unique_keyword(body, "Opt", r"\bopt\s*(?:=|\(|\b)")
    body, solvent_notes, read_blocks = apply_solvent_override(body, args.scrf_model, args.solvent, args.eps, args.scrf)
    notes.extend(solvent_notes)
    post_blocks_extra.extend(read_blocks)
    body = dedupe_top_level_route(body)
    return ensure_route_prefix(body), notes, post_blocks_extra


def make_job_label(family: str, root: Optional[int], theory: str, job: str, nstates: int) -> str:
    theory_part = theory.lower()
    if root is None:
        fam = "5050" if family == "both" else ("triplets" if family == "triplets" else "singlets")
        return f"{theory_part}_{fam}_n{nstates}_{job}"
    prefix = "S" if family == "singlets" else ("T" if family == "triplets" else "ST")
    return f"{theory_part}_{prefix}{root}_{job}"


def choose_chk_name(base: str, label: str) -> str:
    return f"{sanitize_name(base)}_{sanitize_name(label)}.chk"


def write_gaussian_input(
    path: Path,
    source: GaussianTemplate,
    route: str,
    title: str,
    chk: str,
    oldchk: Optional[str],
    mem: str,
    nproc: str,
    atoms: List[Atom],
    post_blocks: Sequence[str],
    checkpoint_mode: bool,
    fragment_pairs: Sequence[Tuple[int, int]] = (),
    freq_step: Optional[Tuple[str, Sequence[str]]] = None,
) -> None:
    """One input by com_text: Link 0, route, title, charge and multiplicity (and the fragments' pairs), the atoms
    (none in checkpoint mode, Geom=Check), the blocks; freq_step (route, blocks): a second job step after --Link1-- on
    the same %chk (Geom=AllCheck: no title, charge or atoms; no %OldChk, which would overwrite the optimized
    checkpoint)."""
    if source.charge is None or source.multiplicity is None:
        raise ValueError("Charge/multiplicity are required to write Gaussian input.")
    if not checkpoint_mode and not atoms:
        raise ValueError("No coordinates available for explicit-coordinate Gaussian input.")
    xyz = [] if checkpoint_mode else [(a.symbol, a.x, a.y, a.z) for a in atoms]
    text = com_text(link0_lines(oldchk, chk, mem, nproc), route, title, source.charge, source.multiplicity, xyz,
                    post_blocks, fragment_pairs)
    if freq_step:
        text += "--Link1--\n" + com_text(link0_lines(None, chk, mem, nproc), freq_step[0], None, source.charge,
                                         source.multiplicity, [], freq_step[1])
    path.write_text(text, encoding="utf-8")


def generate_jobs(args) -> Tuple[List[JobSpec], GaussianTemplate, List[str]]:
    source, notes = choose_source_template(args)
    request = args.request or ""
    adiabatic_requested = bool(args.adiabatic or re.search(r"\badiabatic\b", request, flags=re.IGNORECASE))
    job = infer_job_from_request(request, args.job)
    if adiabatic_requested and job == "vertical":
        job = "opt"
        notes.append("Adiabatic excitation energy requested; using excited-state optimization rather than vertical TDDFT.")
    theory = infer_theory_from_request(request, args.tda, args.theory)
    state_requests, nstates_by_family, state_notes = prepare_state_requests(args, request, job, theory)
    notes.extend(state_notes)

    method0, basis0 = parse_method_basis_from_route(source.route)
    method = args.method or (normalize_method_label(method0) if method0 else "wB97XD")
    basis = args.basis or (basis0 if basis0 else "6-31G(d,p)")

    if args.method is None and not method0:
        notes.append("No method found in template; using wB97XD default for excited-state calculation.")
    if args.basis is None and not basis0:
        notes.append("No basis found in template; using 6-31G(d,p) default.")

    if source.imaginary_frequencies and not args.allow_imaginary_source:
        msg = (
            f"Source frequency output contains {len(source.imaginary_frequencies)} imaginary frequency/frequencies "
            f"(most negative {min(source.imaginary_frequencies):.4f} cm^-1). "
            "Do not prepare production TDDFT from this geometry by default. "
            "First run gaussian-fix-imag on the frequency output, reoptimize/recheck, "
            "then run this script again. Use --allow-imaginary-source only if you intentionally want to proceed."
        )
        raise RuntimeError(msg)

    if source.optimization_completed is None and source.source_kind in {"input_com", "related_output_geometry"}:
        notes.append("No completed-optimization flag was confirmed from the source; for production TDDFT, use an optimized and frequency-checked geometry if available.")

    if args.input_com and not args.optimized_output and source.source_kind == "input_com":
        notes.append(
            "Input appears to be a prepared/starting .com. For production vertical TDDFT, use an optimized geometry and preferably a frequency-checked minimum."
        )

    # If user asks for TDDFT from raw structure, remind about Opt/Freq workflow.
    if not (args.optimized_output or args.oldchk) and args.warn_about_geometry:
        notes.append(
            "Recommended workflow before TDDFT: ground-state optimization -> frequency check -> fix imaginary frequencies if present -> TDDFT/TDA."
        )

    if job == "freq" and args.tuned_omega:
        notes.append(
            "For tuned-omega excited-state frequency, restart from the TD optimization and copy the exact tuned IOP values from that calculation. This script preserves existing IOPs but does not generate new ones."
        )

    base = args.output_prefix or (Path(source.path).with_suffix("").name if source.path else "excited_state")
    if base.endswith("_final_geometry"):
        base = base[: -len("_final_geometry")]

    if args.output and len(state_requests) > 1:
        notes.append(f"Warning: --output {args.output} was ignored because multiple excited-state jobs are generated.")

    all_jobs: List[JobSpec] = []
    mem, nproc = resources(args.mem, str(args.nprocshared) if args.nprocshared else None, args.write, source)
    # Why a route's Geom=Connectivity has no table: a log carries none, else the source .com has none.
    why_no_table = ("a log carries none" if source.source_kind == "optimized_output" and not args.template_input
                    else f"{source.blocks_from or source.path} has none")

    # Adiabatic excitation-energy bookkeeping.  The electronic adiabatic energy
    # later requires E(ES optimized geometry) - E(GS optimized geometry) at the
    # same method/basis/solvent/tuned-IOP level.  This script prepares the needed
    # inputs but does not parse final energies here.
    if adiabatic_requested:
        if args.gs_reference_output:
            notes.append(
                f"Adiabatic workflow: using provided GS optimized reference output at same level: {args.gs_reference_output}"
            )
        elif source_is_same_level_gs_reference(args, source):
            notes.append(
                f"Adiabatic workflow: source optimized output is treated as the same-level GS reference: {source.path}"
            )
        else:
            gs_label = "gs_reference_opt"
            gs_out_file = f"{sanitize_name(base)}_{gs_label}.com"
            gs_chk = choose_chk_name(base, gs_label)
            gs_route, gs_notes, gs_extra_blocks = build_gs_reference_route(source.route, method, basis, args)
            gs_job_notes = list(gs_notes)
            if not source.atoms:
                msg = "Adiabatic workflow needs a GS reference, but no coordinates are available to prepare GS optimization."
                gs_job_notes.append(msg)
                if args.write:
                    raise RuntimeError(msg)
            gs_route, gs_blocks = fit_input(gs_route, source, gs_extra_blocks, len(source.atoms), why_no_table, gs_job_notes)
            gs_pairs = charge_pairs(gs_route, source, False, gs_job_notes)
            if args.write:
                write_gaussian_input(
                    Path(gs_out_file),
                    source,
                    gs_route,
                    f"{base} {gs_label}",
                    chk=gs_chk,
                    oldchk=None,
                    mem=mem,
                    nproc=nproc,
                    atoms=source.atoms,
                    post_blocks=gs_blocks,
                    checkpoint_mode=False,
                    fragment_pairs=gs_pairs,
                )
                gs_job_notes.append(f"Wrote Gaussian input: {gs_out_file}")
            notes.append(
                "Adiabatic workflow: no same-level GS optimized reference was provided/confirmed, so a matching GS Opt input was prepared."
            )
            notes.append("Adiabatic energy formula later: E_ad = E_excited_state_opt - E_ground_state_opt at the same level.")
            all_jobs.append(
                JobSpec(
                    label=gs_label,
                    family="ground_state",
                    root=None,
                    nstates=0,
                    theory="GS",
                    job="opt",
                    route=gs_route,
                    output_file=gs_out_file,
                    notes=gs_job_notes,
                )
            )

    for family, root in state_requests:
        nstates = int(args.nstates) if args.nstates is not None else nstates_by_family[family]
        if root is not None and nstates < root:
            nstates = root
        td_option = make_td_option(theory, family, nstates, root)
        route, route_notes, extra_blocks = build_excited_route(source.route, method, basis, td_option, job, args, source)
        job_notes = list(route_notes)
        label = make_job_label(family, root, theory, job, nstates)
        out_file = args.output if len(state_requests) == 1 and args.output else f"{sanitize_name(base)}_{label}.com"
        chk = choose_chk_name(base, label)

        # Determine checkpoint mode and OldChk file.
        oldchk: Optional[str] = None
        checkpoint_mode = False
        if args.oldchk:
            oldchk = args.oldchk
            checkpoint_mode = True
        elif args.use_checkpoint_if_available:
            existing = detect_existing_chk(source)
            if existing:
                oldchk = str(existing)
                checkpoint_mode = True
                job_notes.append(f"Using existing checkpoint as %OldChk: {oldchk}")
        elif source.source_kind == "oldchk":
            oldchk = source.link0.get("oldchk")
            checkpoint_mode = True

        # If no explicit coordinates and not checkpoint mode, cannot write.
        if not checkpoint_mode and not source.atoms:
            msg = "No explicit coordinates available; use --oldchk or provide an optimized output/input with coordinates."
            job_notes.append(msg)
            if args.write:
                raise RuntimeError(msg)

        natoms = 0 if checkpoint_mode and not source.atoms else len(source.atoms)
        route, post_blocks = fit_input(route, source, extra_blocks, natoms, why_no_table, job_notes)
        pairs = charge_pairs(route, source, checkpoint_mode, job_notes)
        freq_step = None
        if job == "optfreq" and has_iop_word(route):
            route, freq_step = opt_freq_steps(route, post_blocks, natoms)
            job_notes.append(f"IOp words in the route: {out_file} is an Opt step and a --Link1-- Freq step on its "
                             f"checkpoint that repeats them (Gaussian passes no route IOp to the Freq step of Opt Freq): "
                             f"{freq_step[0]}")

        if args.write:
            write_gaussian_input(
                Path(out_file),
                source,
                route,
                f"{base} {label}",
                chk=chk,
                oldchk=oldchk,
                mem=mem,
                nproc=nproc,
                atoms=source.atoms,
                post_blocks=post_blocks,
                checkpoint_mode=checkpoint_mode,
                fragment_pairs=pairs,
                freq_step=freq_step,
            )
            job_notes.append(f"Wrote Gaussian input: {out_file}")

        all_jobs.append(JobSpec(label=label, family=family, root=root, nstates=nstates, theory=theory, job=job, route=route, output_file=out_file, notes=job_notes))

    # Summary file if writing or requested.
    if args.write or args.summary_output:
        summary_path = Path(args.summary_output or f"{sanitize_name(base)}_excited_state_summary.txt")
        write_summary(summary_path, source, all_jobs, notes)
        notes.append(f"Wrote summary: {summary_path}")

    return all_jobs, source, notes


def is_important_note(note: str) -> bool:
    low = note.lower()
    important_keys = [
        "warning",
        "imaginary",
        "b3lyp",
        "charge-transfer",
        "error",
        "no coordinates",
        "checkpoint mode",
        "using existing checkpoint",
        "tuned omega requested",
        "adiabatic",
        "same-level gs",
        "ground_state",
        "wrote gaussian input",
        "--output",
        "left out",
        "--link1--",
        "charge line",
        "epsinf:",
    ]
    return any(k in low for k in important_keys)


def write_summary(path: Path, source: GaussianTemplate, jobs: Sequence[JobSpec], notes: Sequence[str]) -> None:
    """Write a compact user-facing summary.

    Do not include general workflow reminders.  Keep only the generated job
    information and actionable warnings/important notes.
    """
    lines: List[str] = []
    lines.append("Excited-State Gaussian Workflow Summary")
    lines.append("=" * 72)
    lines.append(f"Source file        : {source.path or 'N/A'}")
    lines.append(f"Source type        : {source.source_kind}")
    lines.append(f"Charge/multiplicity: {source.charge} {source.multiplicity}")
    lines.append(f"Atoms available    : {len(source.atoms)}")
    if source.normal_termination is not None:
        lines.append(f"Normal termination : {source.normal_termination}")
    if source.optimization_completed is not None:
        lines.append(f"Optimization done  : {source.optimization_completed}")
    if source.imaginary_frequencies:
        lines.append(f"Imaginary freqs    : {', '.join(f'{x:.4f}' for x in source.imaginary_frequencies)} cm^-1")
    lines.append("")
    lines.append("Generated/Planned Jobs")
    lines.append("-" * 72)
    for j in jobs:
        lines.append(f"Label       : {j.label}")
        lines.append(f"Output file : {j.output_file}")
        lines.append(f"Theory      : {j.theory}")
        lines.append(f"Family      : {j.family}")
        lines.append(f"Root        : {j.root if j.root is not None else 'none'}")
        lines.append(f"NStates     : {j.nstates}")
        lines.append(f"Job         : {j.job}")
        lines.append(f"Route       : {j.route}")
        important_job_notes = [n for n in j.notes if is_important_note(n)]
        if important_job_notes:
            lines.append("Important job notes:")
            for n in important_job_notes:
                lines.append(f"  - {n}")
        lines.append("")

    important_general = [n for n in notes if is_important_note(n)]
    if important_general:
        lines.append("Important Notes / Warnings")
        lines.append("-" * 72)
        for n in important_general:
            lines.append(f"- {n}")
        lines.append("")

    while lines and lines[-1] == "":
        lines.pop()
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

def print_summary(jobs: Sequence[JobSpec], source: GaussianTemplate, notes: Sequence[str]) -> None:
    print("=" * 72)
    print("EXCITED-STATE WORKFLOW")
    print("=" * 72)
    print(f"Source file : {source.path or 'N/A'}")
    print(f"Source kind : {source.source_kind}")
    print(f"Charge/mult : {source.charge} {source.multiplicity}")
    print(f"Atoms       : {len(source.atoms)}")
    print(f"Route in    : {source.route or 'N/A'}")
    print("")
    print("Jobs:")
    for j in jobs:
        print(f"- {j.label}")
        print(f"  output : {j.output_file}")
        print(f"  route  : {j.route}")
        for n in j.notes:
            if is_important_note(n):
                print(f"  note   : {n}")
    if notes:
        print("")
        print("General notes:")
        for n in notes:
            if is_important_note(n):
                print(f"- {n}")


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(allow_abbrev=False,
        description="Prepare/check Gaussian TDDFT/TDA excited-state inputs from a prepared .com, optimized log, or checkpoint."
    )
    src = p.add_argument_group("Source")
    src.add_argument("--input-com", help="Prepared Gaussian .com/.gjf, e.g. from gaussian-input-builder.")
    src.add_argument("--optimized-output", "--optimized-log", dest="optimized_output", help="Gaussian optimized/optfreq .log/.out; the last geometry as given is read by gaussian-parse-output.")
    src.add_argument("--oldchk", help="Old checkpoint file to use as %%OldChk for Geom=Check Guess=Read input.")
    src.add_argument("--template-input", help="Template .com used with --optimized-output or --oldchk to copy route/basis/SCRF/post blocks.")
    src.add_argument("--use-related-output", action="store_true", default=True, help="With --input-com, look for related .log/.out and use final geometry if found. Default: on.")
    src.add_argument("--no-related-output", dest="use_related_output", action="store_false", help="Do not auto-use related .log/.out with --input-com.")
    src.add_argument("--use-checkpoint-if-available", action="store_true", help="If %%chk exists as a file, generate Geom=Check Guess=Read input using it as %%OldChk.")

    req = p.add_argument_group("Excited-state request")
    req.add_argument("--request", default="", help="Natural-language request, e.g. 'UV spectrum', 'optimize S1 S2 S3', 'triplet TDDFT'.")
    req.add_argument("--job", choices=["vertical", "opt", "optfreq", "freq"], help="Excited-state job type. Default inferred from request.")
    req.add_argument("--theory", choices=["TD", "TDA", "td", "tda"], help="Use TD or TDA. Default TD unless request contains TDA.")
    req.add_argument("--tda", action="store_true", help="Shortcut for --theory TDA.")
    req.add_argument("--manifold", choices=["singlets", "triplets", "both", "Singlets", "Triplets", "Both"], help="Excited-state manifold for vertical jobs or unlabeled roots.")
    req.add_argument("--nstates", type=int, help="Number of states. If omitted: UV vertical uses 30; root jobs use Root+3 or max(Roots)+3.")
    req.add_argument("--roots", help="Comma/space-separated root list, e.g. '1,2,3'. Prefer S1/T1 labels in --request for mixed singlet/triplet work.")
    req.add_argument("--adiabatic", action="store_true", help="Prepare workflow for adiabatic electronic excitation energy: ES optimized energy minus same-level GS optimized energy.")
    req.add_argument("--gs-reference-output", help="Existing same-level GS optimized Gaussian output/log for adiabatic excitation-energy reference.")
    req.add_argument("--force-gs-reference-opt", action="store_true", help="For adiabatic workflow, always prepare a matching GS optimization input even if the source looks like a GS optimized output.")

    route = p.add_argument_group("Route overrides")
    route.add_argument("--method", help="Override functional/method, e.g. wB97XD, CAM-B3LYP, M062X.")
    route.add_argument("--basis", help="Override basis. For complicated Gen/GenECP, use a prepared template from gaussian-input-builder.")
    route.add_argument("--solvent", help="Override/add named solvent, e.g. water, chloroform.")
    route.add_argument("--scrf-model", default=None, help="SCRF model for --solvent/--eps, e.g. IEFPCM, PCM, SMD.")
    route.add_argument("--eps", type=float, help="Use SCRF=(model,Read) and Eps=value.")
    route.add_argument("--scrf", help="Raw SCRF route override, e.g. 'SCRF=(SMD,Solvent=water)'.")
    route.add_argument("--tuned-omega", action="store_true", help="Flag tuned-omega intent. This script warns and preserves existing IOPs but does not tune omega.")
    route.add_argument("--add-ultrafine", action="store_true", help="Add Integral(Grid=UltraFine) even for vertical/freq jobs.")
    route.add_argument("--add-xqc", action="store_true", help="Add SCF=XQC even for vertical/freq jobs.")

    out = p.add_argument_group("Output")
    out.add_argument("--write", action="store_true", help="Write Gaussian input file(s). Without this, only print planned route(s).")
    out.add_argument("--output", help="Output .com filename when exactly one job is generated.")
    out.add_argument("--output-prefix", help="Prefix for generated files. Default from source file stem.")
    out.add_argument("--summary-output", help="Summary filename. Default: <base>_excited_state_summary.txt when --write is used.")
    out.add_argument("--json-output", help="Optional JSON output with planned jobs.")
    out.add_argument("--mem", help="%%mem, e.g. 64GB. Default: the source's %%mem; none: required with --write.")
    out.add_argument("--nprocshared", type=int, help="%%nprocshared. Default: the source's; none: required with --write.")
    out.add_argument("--allow-imaginary-source", action="store_true", help="Allow TDDFT input generation even if source frequency output has imaginary frequencies. Default: stop and route to gaussian-fix-imag.")
    out.add_argument("--warn-about-geometry", action="store_true", default=True, help="Warn that optimized/frequency-checked geometry is recommended. Default: on.")
    out.add_argument("--no-geometry-warning", dest="warn_about_geometry", action="store_false", help="Suppress optimized/frequency-check recommendation.")
    out.add_argument("--verbose", action="store_true", help="Print full traceback for debugging if an error occurs.")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    try:
        jobs, source, notes = generate_jobs(args)
        if args.json_output:
            data = {
                "source": {
                    "path": source.path,
                    "source_kind": source.source_kind,
                    "route": source.route,
                    "charge": source.charge,
                    "multiplicity": source.multiplicity,
                    "natoms": len(source.atoms),
                    "normal_termination": source.normal_termination,
                    "optimization_completed": source.optimization_completed,
                    "imaginary_frequencies_cm-1": source.imaginary_frequencies,
                },
                "jobs": [asdict(j) for j in jobs],
                "adiabatic_requested": bool(args.adiabatic or re.search(r"\badiabatic\b", args.request or "", flags=re.IGNORECASE)),
                "adiabatic_energy_formula": "E_ad = E_excited_state_opt - E_ground_state_opt at the same method/basis/solvent/tuned-IOP level",
                "gs_reference_output": args.gs_reference_output,
                "notes": notes,
            }
            Path(args.json_output).write_text(json.dumps(data, indent=2), encoding="utf-8")
            notes = list(notes) + [f"Wrote JSON: {args.json_output}"]
        print_summary(jobs, source, notes)
        return 0
    except SystemExit:
        raise
    except Exception as exc:
        if getattr(args, "verbose", False):
            traceback.print_exc()
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
