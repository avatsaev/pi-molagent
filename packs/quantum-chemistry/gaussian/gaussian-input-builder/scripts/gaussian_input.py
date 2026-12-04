"""gaussian_input.py -- the text of a Gaussian input, for every gaussian skill: writing one (com_text: Link 0
lines, route, title, charge and multiplicity, coordinates, the blocks after them, the blank line Gaussian needs at
the end), reading one back into those parts (read_gaussian_input; its atoms by molio), the words of a route, the
blocks after the coordinates, %mem/%nprocshared (resources) and an old checkpoint (checkpoint_reference_status)."""

import functools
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
import molio  # noqa: E402
from molio import fmt_qc  # noqa: E402

COM_SUFFIXES = {".com", ".gjf", ".gau", ".inp"}
LINK1_RE = re.compile(r"\s*--link1--\s*", re.IGNORECASE)
DATA = Path(__file__).resolve().parents[1] / "data"


# ----------------------------- writing -----------------------------

def route_line(chunks):
    """The route: '#' and the non-empty chunks, separated by spaces."""
    return "# " + " ".join(str(c).strip() for c in chunks if str(c).strip())


def com_text(link0, route, title, charge, multiplicity, atoms, blocks=(), fragment_pairs=()):
    """link0 [(key, value)] written %key=value, a key without a value (None or '') %key (%NoSave); route a whole
    '#' line; atoms [(symbol, x, y, z)], positions at 8 decimals; blocks [text], each followed by one blank line.
    The text ends with an empty line. title None: no title, charge, multiplicity or atoms (Geom=AllCheck reads them
    from the checkpoint). fragment_pairs [(charge, multiplicity)]: written after the system's pair on the charge line
    (a counterpoise or Guess=Fragment job)."""
    lines = [f"%{k}" if v is None or str(v) == "" else f"%{k}={v}" for k, v in link0]
    lines += [route, ""]
    if title is not None:
        lines += [title, "", " ".join([f"{charge} {multiplicity}"] + [f"{q} {m}" for q, m in fragment_pairs])]
        lines += [f"{el:<3} {x:>16.8f} {y:>16.8f} {z:>16.8f}" for el, x, y, z in atoms]
        lines.append("")
    for block in blocks:
        clean = str(block).strip()
        if clean:
            lines.extend(clean.splitlines())
            lines.append("")
    while len(lines) >= 2 and lines[-1] == "" and lines[-2] == "":
        lines.pop()
    return "\n".join(lines).rstrip("\n") + "\n\n"


def link0_lines(oldchk: Optional[str], chk: str, mem: str, nproc: str) -> List[Tuple[str, str]]:
    """The Link 0 pairs of a follow-up job, in Gaussian's order, the empty ones left out."""
    pairs = [("OldChk", oldchk), ("chk", chk), ("mem", mem), ("nprocshared", nproc)]
    return [(k, v) for k, v in pairs if v]


# ----------------------------- reading -----------------------------

@dataclass
class GaussianInput:
    path: Path
    link0: Dict[str, str]
    route: str
    title_lines: List[str]
    charge_mult: Optional[Tuple[int, int]]
    coordinates: List[str]
    post_blocks: List[str]
    raw_lines: List[str]
    fragment_pairs: List[Tuple[int, int]] = field(default_factory=list)
    link1_line: Optional[int] = None


def is_gaussian_input_path(path: Path) -> bool:
    return path.suffix.lower() in COM_SUFFIXES


def split_post_blocks(text: str) -> List[str]:
    if not text.strip():
        return []
    return [b.strip() for b in re.split(r"\n\s*\n", text.strip()) if b.strip()]


def read_gaussian_input(path: Path, fragments: bool = False) -> GaussianInput:
    """The parts of a Gaussian input: Link 0 (keys lower case), route, title, charge and multiplicity, the
    coordinate lines as written and the blocks after them; Geom=AllCheck: no title, charge or coordinates.
    Comment lines ('!') before the route are skipped; a '!' and the rest of its line are no part of the route (a
    route line that is only a comment adds nothing). Only the first job is read: link1_line is the index in
    raw_lines of its '--Link1--' line (a second job), None without one. The numbers of a charge line may be separated
    by commas, and an inline '!' comment is no part of it. A charge line of several pairs (a counterpoise or
    Guess=Fragment job): with fragments, charge_mult is the whole system's pair and fragment_pairs the fragments';
    without, charge_mult is None and the line stays the first coordinate line, for callers that write one pair."""
    raw = molio.read_text(str(path)).splitlines()
    link1 = next((n for n, ln in enumerate(raw) if LINK1_RE.fullmatch(ln)), None)
    lines = raw if link1 is None else raw[:link1]
    i = 0
    link0: Dict[str, str] = {}
    while i < len(lines) and lines[i].strip().startswith(("%", "!")):
        line = lines[i].strip()
        i += 1
        if line.startswith("!"):
            continue
        if "=" in line:
            k, v = line[1:].split("=", 1)
            link0[k.strip().lower()] = v.strip()
        else:
            link0[line[1:].strip().lower()] = ""
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i >= len(lines) or not lines[i].lstrip().startswith("#"):
        raise ValueError(f"Could not find Gaussian route section in {path}")
    route_lines: List[str] = []
    while i < len(lines) and lines[i].strip():
        text = lines[i].split("!", 1)[0].strip()
        if text:
            route_lines.append(text)
        i += 1
    route = " ".join(route_lines)
    while i < len(lines) and not lines[i].strip():
        i += 1
    title_lines: List[str] = []
    charge_mult: Optional[Tuple[int, int]] = None
    pairs: List[Tuple[int, int]] = []
    coords: List[str] = []
    if has_geom_allcheck(route):
        remaining = "\n".join(lines[i:]).strip()
        return GaussianInput(path, link0, route, title_lines, charge_mult, coords, split_post_blocks(remaining), raw,
                             pairs, link1)
    while i < len(lines) and lines[i].strip():
        title_lines.append(lines[i].rstrip())
        i += 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines):
        found = charge_pairs(lines[i])
        if found and (len(found) == 1 or fragments):
            charge_mult, pairs = found[0], found[1:]
            i += 1
    while i < len(lines) and lines[i].strip():
        coords.append(lines[i].rstrip())
        i += 1
    remaining = "\n".join(lines[i:]).strip()
    return GaussianInput(path, link0, route, title_lines, charge_mult, coords, split_post_blocks(remaining), raw,
                         pairs, link1)


def charge_pairs(line: str) -> Optional[List[Tuple[int, int]]]:
    """The (charge, multiplicity) pairs of a charge and multiplicity line, the whole system's first: 'q m', 'q,m', a
    counterpoise or Guess=Fragment line of several pairs (a fragment's multiplicity may be negative: its spin
    down); an inline '!' comment aside. None for any other line."""
    text = line.split("!", 1)[0].strip()
    if not re.fullmatch(r"[-+]?\d+(?:\s*,\s*[-+]?\d+|\s+[-+]?\d+)*", text):
        return None
    v = [int(x) for x in re.split(r"\s*,\s*|\s+", text)]
    if len(v) < 2 or len(v) % 2 or v[1] < 1 or 0 in v[3::2]:
        return None
    return [(v[k], v[k + 1]) for k in range(0, len(v), 2)]


def input_atoms(ginp: GaussianInput) -> List[Tuple[str, float, float, float]]:
    """The atoms of a .com as molio reads them, each with its label as written (Bq, O1, C(Fragment=1), 6)."""
    mol = fmt_qc.read_gaussian_input("\n".join(ginp.raw_lines), 1, str(ginp.path))
    return [(a.name or a.el, a.x, a.y, a.z) for a in mol.atoms]


# ----------------------------- the route -----------------------------

def strip_route_hash(route: str) -> str:
    """The route without its '#', '#P', '#N' or '#T': P, N or T is the print flag only as a word of its own, so
    '# PBE1PBE/...', '#PBE1PBE/...' and '# pop=...' keep their first word (the rule of the other skills' readers)."""
    return re.sub(r"^\s*#(?:\s*[PNTpnt]\b)?\s*", "", route.strip()).strip()


def normalize_route_prefix(route: str, prefix: str = "#P") -> str:
    return f"{prefix} {strip_route_hash(route)}".strip()


def split_route_tokens(route: str) -> List[str]:
    """The words of a route without its '#' prefix; a parenthesized group stays one word."""
    tokens: List[str] = []
    buf: List[str] = []
    depth = 0
    for ch in strip_route_hash(route):
        if ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch.isspace() and depth == 0:
            if buf:
                tokens.append("".join(buf))
                buf = []
        else:
            buf.append(ch)
    if buf:
        tokens.append("".join(buf))
    return tokens


def has_job(route: str, word: str) -> bool:
    """True when a route word is <word>, <word>=... or <word>(...) (opt, freq, td, nmr, irc)."""
    return any(re.fullmatch(rf"{word}(?:=.*|\(.*\))?", t.lower()) for t in split_route_tokens(route))


def _cut_outside(text: str, seps: str) -> Tuple[List[str], List[str]]:
    """text cut at each character of seps that stands outside parentheses: the parts, and the separator after each
    part but the last."""
    parts: List[str] = []
    cuts: List[str] = []
    buf: List[str] = []
    depth = 0
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch in seps and depth == 0:
            parts.append("".join(buf))
            cuts.append(ch)
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return parts, cuts


def _split_outside(text: str, seps: str) -> List[str]:
    """text cut at each character of seps that stands outside parentheses."""
    return _cut_outside(text, seps)[0]


def word_options(tok: str) -> Tuple[str, List[str]]:
    """The name (lower case) and the options (as written) of a route word: 'Geom=(Check,NewDefinition)' -> ('geom',
    ['Check', 'NewDefinition']), 'SCRF(PCM,Read)' -> ('scrf', ['PCM', 'Read']), 'Guess=Read' -> ('guess', ['Read']),
    'Opt' -> ('opt', []); a word of no such form (B3LYP/6-31G(d)) -> (the word in lower case, [])."""
    m = re.fullmatch(r"([A-Za-z][\w+-]*)\s*(?:=\s*\((.*)\)|\((.*)\)|=\s*(.*))?", tok.strip(), re.DOTALL)
    if not m:
        return tok.strip().lower(), []
    inner = next((g for g in m.groups()[1:] if g is not None), "")
    return m.group(1).lower(), [o.strip() for o in _split_outside(inner, ",") if o.strip()]


def _oniom_levels(item: str) -> List[str]:
    """The levels of an ONIOM(...) or ONIOM=(...) word ('b3lyp/6-31g*', 'uff'); [] for any other word."""
    m = re.match(r"oniom\s*(?:=\s*)?\(", item, re.IGNORECASE)
    if not m:
        return []
    depth, inner = 1, []
    for ch in item[m.end():]:
        depth += (ch == "(") - (ch == ")")
        if depth == 0:
            break
        inner.append(ch)
    return _split_outside("".join(inner), ":")


def route_items(route: str) -> List[str]:
    """The items of a route: its words cut at the commas and '/' outside parentheses (Gaussian separates items by
    spaces, commas or slashes), and the items of each level of an ONIOM(...) word."""
    items: List[str] = []
    for tok in split_route_tokens(route):
        for item in _split_outside(tok, ",/"):
            if item.strip():
                items.append(item.strip())
                for level in _oniom_levels(item):
                    items.extend(x.strip() for x in _split_outside(level, ",/") if x.strip())
    return items


def _has_option(route: str, name: str, test) -> bool:
    return any(word_options(it)[0] == name and any(test(o.lower()) for o in word_options(it)[1]) for it in route_items(route))


def has_geom_allcheck(route: str) -> bool:
    """A Geom word with the option AllCheck (Geom=AllCheck, Geom=(AllCheck), Geom(AllCheck,...))."""
    return _has_option(route, "geom", lambda o: o.startswith("allcheck"))


def has_geom_check(route: str) -> bool:
    """A Geom word with the option Check or Checkpoint (Geom=Check, Geom=(Check,NewDefinition)), and none with AllCheck."""
    return _has_option(route, "geom", lambda o: o.startswith("check")) and not has_geom_allcheck(route)


def has_guess_read(route: str) -> bool:
    """A Guess word with the option Read (Guess=Read, Guess=(Mix,Read), Guess(Read))."""
    return _has_option(route, "guess", lambda o: o.startswith("read"))


def has_chkbasis(route: str) -> bool:
    """A ChkBasis item: B3LYP/ChkBasis, a word of its own, or in an ONIOM level."""
    return any(re.fullmatch(r"chkbas(?:is)?", it, re.IGNORECASE) for it in route_items(route))


def has_gen_basis(route: str) -> bool:
    """A Gen or GenECP item: B3LYP/Gen, a word of its own (B3LYP Gen), or in an ONIOM level."""
    return any(it.lower() in ("gen", "genecp") for it in route_items(route))


def has_scrf_read(route: str) -> bool:
    """An SCRF word with the option Read: SCRF=(PCM,Read), SCRF(PCM,Read), SCRF=Read."""
    return _has_option(route, "scrf", lambda o: o == "read")


def remove_job_tokens(tokens: Sequence[str], patterns: Sequence[str]) -> List[str]:
    """The words that match none of the job patterns (regular expressions on the lower-case word)."""
    return [t for t in tokens if not any(re.fullmatch(p, t.lower()) for p in patterns)]


# Keywords that are no method; one of them before or after a '/' makes the '/' a plain separator (td=(...)/6-31+g*,
# stable=icdiag/3-21g, rhf/freq=(...)).
NOT_METHODS = frozenset((
    "td", "tda", "stable", "freq", "frequency", "opt", "optimize", "scrf", "geom", "geometry", "guess", "iop", "pop",
    "population", "int", "integral", "scf", "nmr", "polar", "irc", "ircmax", "scan", "force", "sp", "symmetry", "symm",
    "nosymm", "nosymmetry", "density", "output", "prop", "test", "units", "counterpoise", "extrabasis", "pseudo",
    "cphf", "admp", "bomd", "volume", "punch", "transformation", "tran", "sparse", "field", "fmm", "maxdisk",
    "restart", "temperature", "pressure", "empiricaldispersion", "charge", "nonstd", "oniom"))
METHOD_PREFIXES = ("ro", "r", "u", "g")
WAVEFUNCTION_METHODS = (
    "hf", "mp2", "mp3", "mp4", "mp4dq", "mp4sdq", "mp4sdtq", "mp5", "ccd", "ccsd", "ccsdt", "qcisd", "qcid", "cid",
    "cisd", "cis", "bd", "casscf", "cas", "gvb", "sac-ci", "eomccsd", "eom-ccsd", "ept", "ovgf")
SEMIEMPIRICAL_METHODS = ("am1", "pm3", "pm3mm", "pm6", "pm6d3", "pm7", "pm7mopac", "pddg", "mndo", "mindo3", "cndo",
                         "indo", "zindo", "huckel", "extendedhuckel", "dftb", "dftba")
COMPOUND_METHODS = ("g1", "g2", "g2mp2", "g3", "g3mp2", "g3b3", "g3mp2b3", "g4", "g4mp2", "cbs-4m", "cbs-4o",
                    "cbs-lq", "cbs-q", "cbs-qb3", "cbs-apno", "w1u", "w1bd", "w1ro")
MM_METHODS = ("amber", "uff", "dreiding")


def _table_rows(path: Path, section: str) -> List[List[str]]:
    rows, inside = [], False
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            inside = line.lower() == section
        elif inside and line and not line.startswith("#"):
            rows.append([p.strip() for p in line.split("|")])
    return rows


def _basis_key(word: str) -> str:
    """A basis name as compared: lower case, without its polarization group, stars and plus signs, def2- as def2."""
    key = re.sub(r"\(.*\)$", "", word.strip().lower()).replace("*", "").replace("+", "")
    return re.sub(r"^def2-", "def2", key)


@functools.lru_cache(maxsize=None)
def level_names() -> Tuple[frozenset, frozenset]:
    """(method names, basis keys): the functionals of data/functionals.txt (keyword, route keyword, aliases), each
    exchange part with each correlation part (BLYP, PW91PW91, with 1 or 3 between: mPW1PW91; LC- before), the
    wavefunction, semi-empirical, compound and MM methods; the basis sets of data/basis_sets.txt (name, aliases),
    Gen, GenECP and ChkBasis."""
    fdb, bdb = DATA / "functionals.txt", DATA / "basis_sets.txt"
    methods = set(WAVEFUNCTION_METHODS + SEMIEMPIRICAL_METHODS + COMPOUND_METHODS + MM_METHODS)
    for row in _table_rows(fdb, "[functional_keywords]"):
        methods.update(n.lower() for n in [row[0]] + row[2:3] + (row[3].split(",") if len(row) > 3 else []) if n.strip())
    xs = [r[0].lower() for r in _table_rows(fdb, "[combinable_exchange_components]") if r and r[0]]
    cs = [r[0].lower() for r in _table_rows(fdb, "[combinable_correlation_components]") if r and r[0]]
    for x in xs:
        for c in cs:
            methods.update((x + c, x + "1" + c, x + "3" + c, "lc-" + x + c))
    bases = {"gen", "genecp", "chkbasis", "chkbas"}
    for row in _table_rows(bdb, "[basis_availability]"):
        bases.update(_basis_key(n) for n in [row[0]] + (row[1].split(",") if len(row) > 1 else []) if n.strip())
    return frozenset(m.strip() for m in methods if m.strip()), frozenset(bases)


def _name(item: str) -> str:
    m = re.match(r"[A-Za-z][\w+-]*", item.strip())
    return m.group(0).lower() if m else ""


def _bare_names(name: str) -> List[str]:
    """The name, and the name without an R, U, RO or G before it."""
    return [name] + [name[len(p):] for p in METHOD_PREFIXES if name.startswith(p) and len(name) > len(p)]


def is_method_item(item: str) -> bool:
    """A route item that names a method (level_names()), options aside (MP2(Full), CISD=Full), an R, U, RO or G
    before it aside (UB3LYP, ROHF)."""
    methods = level_names()[0]
    return any(n in methods for n in _bare_names(_name(item)))


def is_basis_item(item: str) -> bool:
    """A route item that names a basis set (level_names()): 6-31+G(d,p), def2TZVP, aug-cc-pVTZ, Gen, ChkBasis."""
    return "=" not in item and _basis_key(item) in level_names()[1]


def is_method_basis_word(tok: str) -> bool:
    """A route word method/basis[/...] (B3LYP/6-31G(d), rmp2=full/3-21g, CCSD(T)/cc-pVTZ): a '/' outside parentheses
    after a part that starts with a letter, neither part a keyword of NOT_METHODS (td=(...)/6-31+g*,
    stable=icdiag/3-21g, rhf/freq=(...) use the '/' as a separator); no IOp(...) or ONIOM(...) word."""
    parts = _split_outside(tok, "/")
    if len(parts) < 2 or not parts[0].strip() or not parts[1].strip():
        return False
    first = _name(parts[0])
    if not first or first.startswith("iop") or any(n in NOT_METHODS for n in _bare_names(first)):
        return False
    return _name(parts[1]) not in NOT_METHODS and len(_split_outside(parts[1], "=")) == 1


def method_basis_parts(tok: str) -> Tuple[str, str]:
    """The method and the basis of a method/basis word: the part before its first '/' outside parentheses, and the
    rest (B3LYP/6-31G(d)/Auto -> B3LYP, 6-31G(d)/Auto)."""
    parts = _split_outside(tok, "/")
    return parts[0], "/".join(parts[1:])


def _level_words(tokens: Sequence[str]):
    """Where the route's own method and basis are: ('word', k) for its method/basis word; else ('items', methods,
    bases) with the (word, item) places of its separate method and basis items; ('oniom',) for an ONIOM route."""
    for k, tok in enumerate(tokens):
        if is_method_basis_word(tok):
            return ("word", k)
    if any(_oniom_levels(t) for t in tokens):
        return ("oniom",)
    methods, bases = [], []
    for k, tok in enumerate(tokens):
        if re.match(r"iop", tok, re.IGNORECASE):
            continue
        for j, item in enumerate(_split_outside(tok, ",/")):
            if item.strip() and is_method_item(item):
                methods.append((k, j))
            elif item.strip() and is_basis_item(item):
                bases.append((k, j))
    return ("items", methods, bases)


def _put(tokens: List[str], place: Tuple[int, int], text: str) -> None:
    parts, cuts = _cut_outside(tokens[place[0]], ",/")
    parts[place[1]] = text
    tokens[place[0]] = "".join(p + c for p, c in zip(parts, cuts + [""]))


def _item_at(tokens: Sequence[str], place: Tuple[int, int]) -> str:
    return _split_outside(tokens[place[0]], ",/")[place[1]]


def replace_method_basis(tokens: Sequence[str], method: Optional[str], basis: Optional[str],
                         chkbasis: bool = False) -> List[str]:
    """The route words with the given method and/or basis in place of the route's own: in its method/basis word
    (is_method_basis_word; its first part is the method, the rest the basis), else in its separate method and basis
    items (B3LYP 6-31G(d), 6-31g(d,p) m062x; is_method_item, is_basis_item), each replaced where it stands. A route
    with neither: <method>/<basis> first; a method alone there: <method>/ChkBasis with chkbasis (an input that reads
    its basis from the checkpoint, Geom=Check), else a ValueError. A ValueError too for a basis where the route has no
    method or basis item, a method where it has a basis item but no method item, a basis where it has a method item
    but no basis item, several method or basis items, and an ONIOM route (its levels are not replaced)."""
    if not method and not basis:
        return list(tokens)
    out = list(tokens)
    where = _level_words(out)
    if where[0] == "word":
        old_method, old_basis = method_basis_parts(out[where[1]])
        out[where[1]] = f"{method or old_method}/{basis or old_basis}"
        return out
    if where[0] == "oniom":
        raise ValueError("The template route is an ONIOM route: its levels are not replaced by --method/--basis; "
                         "write the ONIOM route by hand.")
    _, methods, bases = where
    route = " ".join(out)
    if len(methods) > 1 or len(bases) > 1:
        raise ValueError(f"The template route has several method or basis words "
                         f"({', '.join(_item_at(out, p) for p in methods + bases)}): write it with one method/basis word "
                         f"('{route}').")
    if methods and bases:
        if method:
            _put(out, methods[0], method)
        if basis:
            _put(out, bases[0], basis)
        return out
    if methods:
        if basis:
            raise ValueError(f"The template route has the method word '{_item_at(out, methods[0])}' but no basis word "
                             f"known to data/basis_sets.txt: write it with a method/basis word ('{route}').")
        _put(out, methods[0], method)
        return out
    if bases:
        if method:
            raise ValueError(f"The template route has the basis word '{_item_at(out, bases[0])}' but no method word "
                             f"known to data/functionals.txt: write it with a method/basis word ('{route}').")
        _put(out, bases[0], basis)
        return out
    if not method:
        raise ValueError("--basis was given but no method/basis token was found in the template route. Provide --method too.")
    if not basis and not chkbasis:
        raise ValueError(f"The template route has no method or basis word and --method was given alone: give --basis "
                         f"too ('{route}').")
    out.insert(0, f"{method}/{basis or 'ChkBasis'}")
    return out


def replace_basis_with_chkbasis(tokens: Sequence[str]) -> List[str]:
    """The route words with ChkBasis in place of the basis: of the method/basis word, else of the separate basis item
    (a Gen or GenECP word too); a route with neither unchanged; an ONIOM route a ValueError."""
    out = list(tokens)
    where = _level_words(out)
    if where[0] == "word":
        out[where[1]] = f"{method_basis_parts(out[where[1]])[0]}/ChkBasis"
    elif where[0] == "oniom":
        raise ValueError("The template route is an ONIOM route: its basis is not replaced by ChkBasis; "
                         "write the ONIOM route by hand.")
    elif len(where[2]) == 1:
        _put(out, where[2][0], "ChkBasis")
    elif len(where[2]) > 1:
        raise ValueError(f"The template route has several basis words: write it with one method/basis word "
                         f"('{' '.join(out)}').")
    return out


# ----------------------------- the blocks after the coordinates -----------------------------

def has_scrf_read_lines(blocks: Sequence[str]) -> bool:
    """True when a block holds SCRF Read lines (Eps=, EpsInf=, Solvent...=)."""
    return any(re.search(r"\b(Eps|EpsInf|Solvent\w*)\s*=", b, re.IGNORECASE) for b in blocks)


BASIS_HEADER = re.compile(r"^\s*-?[A-Za-z]{1,2}(?:\s+-?[A-Za-z]{1,2})*\s+0\s*$", re.MULTILINE)


def contains_basis_block(blocks: Sequence[str]) -> bool:
    """True when a block is a basis set or ECP section: a '****' line, or a header line of element symbols ending in
    0 ('C 0', 'C H 0', 'Pt I Pb 0', 'PT 0'; Gaussian reads symbols in any case)."""
    return any("****" in b or BASIS_HEADER.search(b) for b in blocks)


def extract_scrf_read_blocks(blocks: Sequence[str]) -> List[str]:
    return [b for b in blocks if has_scrf_read_lines([b])]


# ----------------------------- resources and checkpoints -----------------------------

def link0_value(ginp: Optional[GaussianInput], key: str, default: Optional[str] = None) -> Optional[str]:
    if ginp and key.lower() in ginp.link0:
        return ginp.link0[key.lower()]
    return default


def resources(mem: Optional[str], nproc: Optional[str], write: bool, *sources: Optional[GaussianInput]) -> Tuple[str, str]:
    """%mem and %nprocshared: the user's, else the first source (.com, log) that has them (%nproc counts as
    %nprocshared). Missing: with write a ValueError naming --mem/--nprocshared; a preview shows the option to give."""
    mem = mem or next((v for g in sources if (v := link0_value(g, "mem"))), None)
    nproc = nproc or next((v for g in sources if (v := link0_value(g, "nprocshared") or link0_value(g, "nproc"))), None)
    missing = [opt for opt, v in (("--mem", mem), ("--nprocshared", nproc)) if not v]
    if missing and write:
        raise ValueError(f"%mem/%nprocshared: give {' and '.join(missing)} (not given, and the starting file has none).")
    return str(mem or "(give --mem)"), str(nproc or "(give --nprocshared)")


def checkpoint_reference_status(chk_text: Optional[str], base_dir: Path) -> Tuple[Optional[str], Optional[Path], bool]:
    """(the name as written, the path found, whether it exists): a relative name is looked for next to the log
    (base_dir), then in the working folder."""
    if not chk_text:
        return None, None, False
    raw = str(chk_text).strip().strip("\"'")
    if not raw:
        return None, None, False
    pth = Path(raw)
    if pth.is_absolute():
        return raw, pth, pth.exists()
    for cand in (base_dir / pth, Path.cwd() / pth):
        if cand.exists():
            return raw, cand, True
    return raw, base_dir / pth, False
