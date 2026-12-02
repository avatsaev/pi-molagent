"""gaussian_input.py -- the text of a Gaussian input, for every gaussian skill: writing one (com_text: Link 0
lines, route, title, charge and multiplicity, coordinates, the blocks after them, the blank line Gaussian needs at
the end), reading one back into those parts (read_gaussian_input; its atoms by molio), the words of a route, the
blocks after the coordinates, %mem/%nprocshared (resources) and an old checkpoint (checkpoint_reference_status)."""

import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "structure-convert" / "scripts"))
import molio  # noqa: E402
from molio import fmt_qc  # noqa: E402

COM_SUFFIXES = {".com", ".gjf", ".gau", ".inp"}
SCRF_READ_RE = re.compile(r"scrf\s*=\s*\(([^)]*\bread\b[^)]*)\)", re.IGNORECASE)


# ----------------------------- writing -----------------------------

def route_line(chunks):
    """The route: '#' and the non-empty chunks, separated by spaces."""
    return "# " + " ".join(str(c).strip() for c in chunks if str(c).strip())


def com_text(link0, route, title, charge, multiplicity, atoms, blocks=()):
    """link0 [(key, value)] written %key=value; route a whole '#' line; atoms [(symbol, x, y, z)], positions at 8
    decimals; blocks [text], each followed by one blank line. The text ends with an empty line. title None: no
    title, charge, multiplicity or atoms (Geom=AllCheck reads them from the checkpoint)."""
    lines = [f"%{k}={v}" for k, v in link0]
    lines += [route, ""]
    if title is not None:
        lines += [title, "", f"{charge} {multiplicity}"]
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


def is_gaussian_input_path(path: Path) -> bool:
    return path.suffix.lower() in COM_SUFFIXES


def split_post_blocks(text: str) -> List[str]:
    if not text.strip():
        return []
    return [b.strip() for b in re.split(r"\n\s*\n", text.strip()) if b.strip()]


def read_gaussian_input(path: Path) -> GaussianInput:
    """The parts of a Gaussian input: Link 0 (keys lower case), route, title, charge and multiplicity, the
    coordinate lines as written and the blocks after them; Geom=AllCheck: no title, charge or coordinates.
    Comment lines ('!') before the route are skipped."""
    lines = molio.read_text(str(path)).splitlines()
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
        route_lines.append(lines[i].strip())
        i += 1
    route = " ".join(route_lines)
    while i < len(lines) and not lines[i].strip():
        i += 1
    title_lines: List[str] = []
    charge_mult: Optional[Tuple[int, int]] = None
    coords: List[str] = []
    if has_geom_allcheck(route):
        remaining = "\n".join(lines[i:]).strip()
        return GaussianInput(path, link0, route, title_lines, charge_mult, coords, split_post_blocks(remaining), lines)
    while i < len(lines) and lines[i].strip():
        title_lines.append(lines[i].rstrip())
        i += 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines):
        m = re.fullmatch(r"\s*([+-]?\d+)\s+([1-9]\d*)\s*", lines[i])
        if m:
            charge_mult = (int(m.group(1)), int(m.group(2)))
            i += 1
    while i < len(lines) and lines[i].strip():
        coords.append(lines[i].rstrip())
        i += 1
    remaining = "\n".join(lines[i:]).strip()
    return GaussianInput(path, link0, route, title_lines, charge_mult, coords, split_post_blocks(remaining), lines)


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


def route_lower(route: str) -> str:
    return strip_route_hash(route).lower()


def has_job(route: str, word: str) -> bool:
    """True when a route word is <word>, <word>=... or <word>(...) (opt, freq, td, nmr, irc)."""
    return any(re.fullmatch(rf"{word}(?:=.*|\(.*\))?", t.lower()) for t in split_route_tokens(route))


def has_geom_allcheck(route: str) -> bool:
    return "geom=allcheck" in route_lower(route).replace(" ", "")


def has_geom_check(route: str) -> bool:
    compact = route_lower(route).replace(" ", "")
    return "geom=check" in compact and "geom=allcheck" not in compact


def has_guess_read(route: str) -> bool:
    r = route_lower(route).replace(" ", "")
    return "guess=read" in r or "guess=(read" in r


def has_chkbasis(route: str) -> bool:
    return "/chkbasis" in route_lower(route)


def has_gen_basis(route: str) -> bool:
    r = route_lower(route)
    return "/gen" in r or "/genecp" in r


def has_scrf_read(route: str) -> bool:
    return SCRF_READ_RE.search(route) is not None


def remove_job_tokens(tokens: Sequence[str], patterns: Sequence[str]) -> List[str]:
    """The words that match none of the job patterns (regular expressions on the lower-case word)."""
    return [t for t in tokens if not any(re.fullmatch(p, t.lower()) for p in patterns)]


def is_method_basis_word(tok: str) -> bool:
    """A route word of the form method/basis: it holds a '/', does not start with one, and is no IOp(...) word."""
    return "/" in tok and not tok.startswith("/") and not re.match(r"iop\s*[(=]", tok, re.IGNORECASE)


def replace_method_basis(tokens: Sequence[str], method: Optional[str], basis: Optional[str]) -> List[str]:
    """The first method/basis word with the given method and/or basis; none: <method>/<basis or ChkBasis> first."""
    if not method and not basis:
        return list(tokens)
    out: List[str] = []
    replaced = False
    for tok in tokens:
        if not replaced and is_method_basis_word(tok):
            old_method, old_basis = tok.split("/", 1)
            out.append(f"{method or old_method}/{basis or old_basis}")
            replaced = True
        else:
            out.append(tok)
    if not replaced:
        if not method:
            raise ValueError("--basis was given but no method/basis token was found in the template route. Provide --method too.")
        out.insert(0, f"{method}/{basis or 'ChkBasis'}")
    return out


def replace_basis_with_chkbasis(tokens: Sequence[str]) -> List[str]:
    out: List[str] = []
    replaced = False
    for tok in tokens:
        if not replaced and is_method_basis_word(tok):
            out.append(f"{tok.split('/', 1)[0]}/ChkBasis")
            replaced = True
        else:
            out.append(tok)
    return out


# ----------------------------- the blocks after the coordinates -----------------------------

def has_scrf_read_lines(blocks: Sequence[str]) -> bool:
    """True when a block holds SCRF Read lines (Eps=, EpsInf=, Solvent...=)."""
    return any(re.search(r"\b(Eps|EpsInf|Solvent\w*)\s*=", b, re.IGNORECASE) for b in blocks)


def contains_basis_block(blocks: Sequence[str]) -> bool:
    return any("****" in b or re.search(r"^\s*[A-Z][a-z]?\s+0\s*$", b, re.MULTILINE) for b in blocks)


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
