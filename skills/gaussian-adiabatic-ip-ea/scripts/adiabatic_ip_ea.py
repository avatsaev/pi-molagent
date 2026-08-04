#!/usr/bin/env python3
"""Prepare/analyze Gaussian adiabatic IP/EA workflows.

No job submission is performed.  This script intentionally mirrors the existing
molagent Gaussian skill style: write inputs, or parse completed outputs.
"""
from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

HARTREE_TO_EV = 27.211386245988

ELEMENT_SYMBOLS = [
    "X", "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne", "Na", "Mg", "Al", "Si", "P", "S", "Cl", "Ar",
    "K", "Ca", "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn", "Ga", "Ge", "As", "Se", "Br", "Kr",
    "Rb", "Sr", "Y", "Zr", "Nb", "Mo", "Tc", "Ru", "Rh", "Pd", "Ag", "Cd", "In", "Sn", "Sb", "Te", "I", "Xe",
]
SYMBOL_TO_Z = {s.upper(): i for i, s in enumerate(ELEMENT_SYMBOLS) if s != "X"}

@dataclass
class Atom:
    symbol: str
    x: float
    y: float
    z: float


def sanitize_name(text: str) -> str:
    out = re.sub(r"[^A-Za-z0-9_.+-]+", "_", str(text).strip())
    return out.strip("_") or "job"


def strip_route_prefix(route: str) -> str:
    return re.sub(r"^\s*#\s*[PNTHpnth]*\b\s*", "", str(route).strip()).strip()


def route_with_hash(route: str) -> str:
    return "#P " + strip_route_prefix(route)


def split_route_tokens(route: str) -> List[str]:
    text = strip_route_prefix(route)
    tokens: List[str] = []
    cur: List[str] = []
    depth = 0
    for ch in text:
        if ch == "(":
            depth += 1; cur.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1); cur.append(ch)
        elif ch.isspace() and depth == 0:
            if cur:
                tokens.append("".join(cur)); cur = []
        else:
            cur.append(ch)
    if cur:
        tokens.append("".join(cur))
    return tokens


def route_keyword_name(token: str) -> str:
    t = token.strip()
    if not t:
        return ""
    if "/" in t and not t.lower().startswith("scrf"):
        return "methodbasis"
    return re.split(r"[=(]", t, 1)[0].lower()


def remove_job_keywords(route: str) -> str:
    remove = {"opt", "freq", "sp", "scan", "irc", "force", "td", "tda"}
    kept = [tok for tok in split_route_tokens(route) if route_keyword_name(tok) not in remove]
    return " ".join(kept)


def make_opt_route(route: str, extra_keywords: Sequence[str] = ()) -> str:
    body = remove_job_keywords(route)
    tokens = split_route_tokens(body)
    if not any(route_keyword_name(t) == "opt" for t in tokens):
        tokens.append("Opt")
    # Keep NoSymm if present; do not force symmetry policy here.
    existing = {route_keyword_name(t) for t in tokens}
    for kw in extra_keywords:
        kw = kw.strip()
        if kw and route_keyword_name(kw) not in existing:
            tokens.append(kw); existing.add(route_keyword_name(kw))
    return route_with_hash(" ".join(tokens))


def parse_link0(lines: Sequence[str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in lines:
        s = line.strip()
        if not s.startswith("%"):
            continue
        if "=" in s:
            k, v = s[1:].split("=", 1)
            out[k.lower()] = v.strip()
    return out


def normalize_symbol(sym: str) -> str:
    s = re.sub(r"[^A-Za-z]", "", sym)
    if not s:
        raise ValueError(f"Bad element symbol: {sym}")
    s = s[0].upper() + s[1:].lower()
    if s.upper() not in SYMBOL_TO_Z:
        raise ValueError(f"Unsupported element symbol: {sym}")
    return s


def parse_gaussian_input_route(path: Path) -> Tuple[str, Dict[str, str]]:
    lines = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n").splitlines()
    link0 = parse_link0(lines)
    for i, line in enumerate(lines):
        if line.lstrip().startswith("#"):
            block = [line.strip()]
            for j in range(i + 1, len(lines)):
                if not lines[j].strip() or lines[j].lstrip().startswith("#"):
                    break
                block.append(lines[j].strip())
            return " ".join(block), link0
    raise ValueError(f"No Gaussian route found in template input {path}")


def parse_orientation_blocks(text: str, name: str) -> List[List[Atom]]:
    lines = text.splitlines()
    blocks: List[List[Atom]] = []
    for i, line in enumerate(lines):
        if name.lower() not in line.lower():
            continue
        j = i + 1
        dash = 0
        while j < len(lines):
            if re.match(r"\s*-{5,}\s*$", lines[j]):
                dash += 1
                if dash == 2:
                    j += 1; break
            j += 1
        atoms: List[Atom] = []
        while j < len(lines):
            if re.match(r"\s*-{5,}\s*$", lines[j]):
                break
            parts = lines[j].split()
            if len(parts) >= 6 and parts[0].isdigit():
                try:
                    z = int(parts[1])
                    sym = ELEMENT_SYMBOLS[z] if 0 < z < len(ELEMENT_SYMBOLS) else str(z)
                    atoms.append(Atom(sym, float(parts[3]), float(parts[4]), float(parts[5])))
                except Exception:
                    pass
            j += 1
        if atoms:
            blocks.append(atoms)
    return blocks


def final_geometry_from_log(path: Path) -> List[Atom]:
    text = path.read_text(encoding="utf-8", errors="replace")
    blocks = (parse_orientation_blocks(text, "Standard orientation") or
              parse_orientation_blocks(text, "Input orientation") or
              parse_orientation_blocks(text, "Z-Matrix orientation"))
    if not blocks:
        raise ValueError(f"No final orientation geometry found in {path}")
    return blocks[-1]


def repair_route_wraps(route: str) -> str:
    route = re.sub(r"\bN\s+oSymm\b", "NoSymm", route, flags=re.I)
    route = re.sub(r"\bN\s+oVarAcc\b", "NoVarAcc", route, flags=re.I)
    return route


def looks_like_output_not_route(line: str) -> bool:
    s = line.strip()
    if not s or re.match(r"^-{5,}$", s) or re.match(r"^\d+/", s):
        return True
    if re.search(r"\b(Leave Link|Enter |Symbolic Z-matrix|Charge\s*=|Multiplicity\s*=|Standard orientation|Input orientation|Z-Matrix orientation)\b", s, re.I):
        return True
    if re.match(r"^[A-Z][a-z]?\s+[-+]?\d+(?:\.\d*)?\s+[-+]?\d", s):
        return True
    return False


def extract_route_from_log(path: Path) -> Tuple[str, Dict[str, str]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    link0 = parse_link0(lines)
    candidates: List[str] = []
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("#"):
            continue
        block = [line.strip()]
        for j in range(i + 1, len(lines)):
            nxt = lines[j]
            if nxt.lstrip().startswith("#") or looks_like_output_not_route(nxt):
                break
            block.append(nxt.strip())
        route = repair_route_wraps(" ".join(block))
        body = strip_route_prefix(route)
        if re.match(r"^\d+/", body):
            continue
        if "/" in body or re.search(r"\b(opt|freq|sp|td|tda)\b", body, re.I):
            candidates.append(route)
    if not candidates:
        raise ValueError(f"No usable Gaussian route found in {path}; provide --template-input")
    return candidates[-1], link0


def parse_charge_mult_from_log(path: Path) -> Tuple[int, int]:
    text = path.read_text(encoding="utf-8", errors="replace")
    matches = re.findall(r"Charge\s*=\s*([-+]?\d+)\s+Multiplicity\s*=\s*(\d+)", text)
    if matches:
        c, m = matches[-1]
        return int(c), int(m)
    return 0, 1


def write_gaussian_input(path: Path, atoms: Sequence[Atom], route: str, charge: int, mult: int,
                         title: str, chk: str, mem: str, nproc: int, force: bool) -> None:
    if path.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite {path}; use --force")
    lines: List[str] = []
    if chk:
        lines.append(f"%chk={chk}")
    if mem:
        lines.append(f"%mem={mem}")
    if nproc:
        lines.append(f"%nprocshared={nproc}")
    lines += [route_with_hash(route), "", title, "", f"{charge} {mult}"]
    for a in atoms:
        lines.append(f"{a.symbol:<3} {a.x:16.8f} {a.y:16.8f} {a.z:16.8f}")
    lines += [""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def parse_final_scf_energy(path: Path) -> float:
    text = path.read_text(encoding="utf-8", errors="replace")
    vals = re.findall(r"SCF Done:\s+E\([^)]*\)\s+=\s+([-+]?\d+\.\d+(?:[DEde][-+]?\d+)?)", text)
    if not vals:
        raise ValueError(f"No SCF Done energy found in {path}")
    return float(vals[-1].replace("D", "E").replace("d", "E"))


def normal_termination(path: Path) -> bool:
    return "Normal termination of Gaussian" in path.read_text(encoding="utf-8", errors="replace")


def cmd_prepare(args: argparse.Namespace) -> int:
    neutral_log = Path(args.neutral_log)
    if args.template_input:
        route, link0 = parse_gaussian_input_route(Path(args.template_input))
    else:
        route, link0 = extract_route_from_log(neutral_log)
    atoms = final_geometry_from_log(neutral_log)
    inferred_charge, inferred_mult = parse_charge_mult_from_log(neutral_log)
    neutral_charge = args.neutral_charge if args.neutral_charge is not None else inferred_charge
    neutral_mult = args.neutral_multiplicity if args.neutral_multiplicity is not None else inferred_mult
    cation_charge = args.cation_charge if args.cation_charge is not None else neutral_charge + 1
    anion_charge = args.anion_charge if args.anion_charge is not None else neutral_charge - 1
    cation_mult = args.cation_multiplicity
    anion_mult = args.anion_multiplicity
    outdir = Path(args.output_dir)
    prefix = sanitize_name(args.prefix or neutral_log.stem)
    opt_route = make_opt_route(route, args.extra_keyword or [])
    mem = args.mem or link0.get("mem", "24GB")
    nproc = args.nprocshared or int(link0.get("nprocshared", "8"))
    cat = outdir / f"{prefix}_cation_opt.com"
    an = outdir / f"{prefix}_anion_opt.com"
    write_gaussian_input(cat, atoms, opt_route, cation_charge, cation_mult, f"{prefix} adiabatic IP cation optimization", cat.with_suffix(".chk").name, mem, nproc, args.force)
    write_gaussian_input(an, atoms, opt_route, anion_charge, anion_mult, f"{prefix} adiabatic EA anion optimization", an.with_suffix(".chk").name, mem, nproc, args.force)
    summary = outdir / f"{prefix}_adiabatic_ip_ea_prepare_summary.txt"
    summary.write_text(
        "ADIABATIC IP/EA PREPARE SUMMARY\n" + "="*72 + "\n"
        f"Neutral log: {neutral_log}\n"
        f"Route: {opt_route}\n"
        f"Neutral charge/mult: {neutral_charge} {neutral_mult}\n"
        f"Cation charge/mult: {cation_charge} {cation_mult}\n"
        f"Anion charge/mult: {anion_charge} {anion_mult}\n"
        f"Cation input: {cat}\n"
        f"Anion input: {an}\n",
        encoding="utf-8",
    )
    print(f"Wrote: {cat}")
    print(f"Wrote: {an}")
    print(f"Wrote: {summary}")
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    nlog = Path(args.neutral_log); clog = Path(args.cation_log); alog = Path(args.anion_log)
    for p in [nlog, clog, alog]:
        if not p.exists():
            raise FileNotFoundError(p)
    En = parse_final_scf_energy(nlog)
    Ec = parse_final_scf_energy(clog)
    Ea = parse_final_scf_energy(alog)
    ip = (Ec - En) * HARTREE_TO_EV
    ea = (En - Ea) * HARTREE_TO_EV
    prefix = Path(args.output_prefix or sanitize_name(nlog.stem))
    tsv = prefix.with_name(prefix.name + "_adiabatic_ip_ea_summary.tsv")
    md = prefix.with_name(prefix.name + "_adiabatic_ip_ea_summary.md")
    if (tsv.exists() or md.exists()) and not args.force:
        raise FileExistsError("Summary output exists; use --force")
    tsv.write_text(
        "neutral_log\tcation_log\tanion_log\tneutral_normal\tcation_normal\tanion_normal\tE_neutral_Ha\tE_cation_Ha\tE_anion_Ha\tIP_ad_eV\tEA_ad_eV\n"
        f"{nlog}\t{clog}\t{alog}\t{int(normal_termination(nlog))}\t{int(normal_termination(clog))}\t{int(normal_termination(alog))}\t{En:.12f}\t{Ec:.12f}\t{Ea:.12f}\t{ip:.6f}\t{ea:.6f}\n",
        encoding="utf-8",
    )
    md.write_text(
        "# Adiabatic IP/EA summary\n\n"
        f"| Quantity | Value |\n|---|---:|\n"
        f"| E neutral (Ha) | {En:.12f} |\n"
        f"| E cation (Ha) | {Ec:.12f} |\n"
        f"| E anion (Ha) | {Ea:.12f} |\n"
        f"| IP_ad (eV) | {ip:.6f} |\n"
        f"| EA_ad (eV) | {ea:.6f} |\n",
        encoding="utf-8",
    )
    print(f"IP_ad = {ip:.6f} eV")
    print(f"EA_ad = {ea:.6f} eV")
    print(f"Wrote: {tsv}")
    print(f"Wrote: {md}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Prepare/analyze Gaussian adiabatic IP/EA workflows; no job submission.")
    sub = p.add_subparsers(dest="cmd", required=True)
    prep = sub.add_parser("prepare", help="Write cation/anion optimization inputs from optimized neutral log")
    prep.add_argument("--neutral-log", required=True)
    prep.add_argument("--template-input", help="Optional Gaussian input template whose route/link0 should be preserved")
    prep.add_argument("--output-dir", default=".")
    prep.add_argument("--prefix")
    prep.add_argument("--neutral-charge", type=int)
    prep.add_argument("--neutral-multiplicity", type=int)
    prep.add_argument("--cation-charge", type=int)
    prep.add_argument("--anion-charge", type=int)
    prep.add_argument("--cation-multiplicity", type=int, default=2)
    prep.add_argument("--anion-multiplicity", type=int, default=2)
    prep.add_argument("--extra-keyword", action="append", default=[])
    prep.add_argument("--mem")
    prep.add_argument("--nprocshared", type=int)
    prep.add_argument("--force", action="store_true")
    prep.set_defaults(func=cmd_prepare)

    ana = sub.add_parser("analyze", help="Compute IP/EA from completed neutral/cation/anion logs")
    ana.add_argument("--neutral-log", required=True)
    ana.add_argument("--cation-log", required=True)
    ana.add_argument("--anion-log", required=True)
    ana.add_argument("--output-prefix")
    ana.add_argument("--force", action="store_true")
    ana.set_defaults(func=cmd_analyze)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)

if __name__ == "__main__":
    raise SystemExit(main())
