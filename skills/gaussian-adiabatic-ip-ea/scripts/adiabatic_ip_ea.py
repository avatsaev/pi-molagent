#!/usr/bin/env python3
"""adiabatic_ip_ea.py -- the adiabatic ionization potential and electron affinity of a molecule with Gaussian.

prepare: the cation and anion optimization inputs from the optimized neutral log -- its last geometry as given, the
log's first route (or --template-input's route) with its job words replaced by Opt (method, basis, solvent,
tuned-omega IOPs and every other word kept), charge neutral+1 and neutral-1, multiplicity 2 -- and a summary.
analyze: IP_ad = E(cation) - E(neutral) and EA_ad = E(neutral) - E(anion) from the last SCF Done of each log, in eV
(1 Hartree = 27.211386245988 eV), with a warning for each log that did not finish its optimization.

Logs are read by gaussian-parse-output, a template by gaussian-input-builder's gaussian_input, every input is written
by its com_text. %mem and %nprocshared: the user's, else the template's, then the log's; none: prepare stops. It
never runs Gaussian and never submits a job."""
from __future__ import annotations

import argparse
import errno
import os
import re
import sys
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

_SKILLS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_SKILLS / "structure-convert" / "scripts"))
sys.path.insert(0, str(_SKILLS / "gaussian-input-builder" / "scripts"))
sys.path.insert(0, str(_SKILLS / "gaussian-parse-output" / "scripts"))
import molio  # noqa: E402
from gaussian_input import (com_text, link0_lines, normalize_route_prefix, read_gaussian_input,  # noqa: E402  (gaussian-input-builder)
                            resources, split_route_tokens)
import parse_output  # noqa: E402  (gaussian-parse-output: logs)

HARTREE_TO_EV = parse_output.HARTREE_TO_EV  # 27.211386245988
JOB_WORDS = {"opt", "freq", "sp", "scan", "irc", "force", "td", "tda"}


def sanitize_name(text: str) -> str:
    out = re.sub(r"[^A-Za-z0-9_.+-]+", "_", str(text).strip())
    return out.strip("_") or "job"


def route_keyword_name(token: str) -> str:
    """The name of a route word: 'methodbasis' for a word with a slash (an IOP too), unless it starts with SCRF;
    else the part before '=' or '(' in lower case."""
    t = token.strip()
    if not t:
        return ""
    if "/" in t and not t.lower().startswith("scrf"):
        return "methodbasis"
    return re.split(r"[=(]", t, 1)[0].lower()


def make_opt_route(route: str, extra_keywords: Sequence[str] = ()) -> str:
    """The route as an optimization: every Opt, Freq, SP, Scan, IRC, Force, TD and TDA word removed, Opt added, then
    each extra keyword whose name the route does not have yet; '#P'."""
    tokens = [tok for tok in split_route_tokens(route) if route_keyword_name(tok) not in JOB_WORDS]
    tokens.append("Opt")
    existing = {route_keyword_name(t) for t in tokens}
    for kw in extra_keywords:
        kw = kw.strip()
        if kw and route_keyword_name(kw) not in existing:
            tokens.append(kw)
            existing.add(route_keyword_name(kw))
    return normalize_route_prefix(" ".join(tokens))


def missing(path: Path) -> FileNotFoundError:
    return FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(path))


def write_input(path: Path, text: str, force: bool) -> None:
    if path.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite {path}; use --force")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def cmd_prepare(args: argparse.Namespace) -> int:
    neutral_log = Path(args.neutral_log)
    template = read_gaussian_input(Path(args.template_input)) if args.template_input else None
    if not neutral_log.exists():
        raise missing(neutral_log)
    if template is None and not parse_output.parse_route_cards(molio.read_text(str(neutral_log)).splitlines()):
        raise ValueError(f"No usable Gaussian route found in {neutral_log}; provide --template-input")
    try:
        src = parse_output.log_source(neutral_log)
    except ValueError as exc:
        if "Could not find a Standard orientation" in str(exc):
            raise ValueError(f"No final orientation geometry found in {neutral_log}") from None
        raise
    route = template.route if template else src.route
    inferred_charge, inferred_mult = src.charge_mult or (0, 1)
    neutral_charge = args.neutral_charge if args.neutral_charge is not None else inferred_charge
    neutral_mult = args.neutral_multiplicity if args.neutral_multiplicity is not None else inferred_mult
    cation_charge = args.cation_charge if args.cation_charge is not None else neutral_charge + 1
    anion_charge = args.anion_charge if args.anion_charge is not None else neutral_charge - 1
    cation_mult = args.cation_multiplicity
    anion_mult = args.anion_multiplicity
    outdir = Path(args.output_dir)
    prefix = sanitize_name(args.prefix or neutral_log.stem)
    opt_route = make_opt_route(route, args.extra_keyword or [])
    mem, nproc = resources(args.mem, str(args.nprocshared) if args.nprocshared else None, True, *([template] if template else []), src)
    cat = outdir / f"{prefix}_cation_opt.com"
    an = outdir / f"{prefix}_anion_opt.com"
    for path, charge, mult, title in ((cat, cation_charge, cation_mult, f"{prefix} adiabatic IP cation optimization"),
                                      (an, anion_charge, anion_mult, f"{prefix} adiabatic EA anion optimization")):
        text = com_text(link0_lines(None, path.with_suffix(".chk").name, mem, nproc), opt_route, title, charge, mult, src.atoms)
        write_input(path, text, args.force)
    summary = outdir / f"{prefix}_adiabatic_ip_ea_prepare_summary.txt"
    summary.write_text(
        "ADIABATIC IP/EA PREPARE SUMMARY\n" + "=" * 72 + "\n"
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
    if not src.optimization_completed:
        print(f"WARNING: {neutral_log} does not contain 'Optimization completed'. Make sure this is a valid optimized geometry source.")
    if not src.normal_termination:
        print(f"WARNING: {neutral_log} does not contain normal Gaussian termination.")
    return 0


def read_result(path: Path) -> Tuple[float, bool, bool]:
    """The last SCF Done energy of a log (gaussian-parse-output), whether it ended normally (any 'Normal
    termination of Gaussian' line) and whether its optimization completed."""
    text = molio.read_text(str(path))
    energies = parse_output.parse_scf_energies(text)
    if not energies:
        raise ValueError(f"No SCF Done energy found in {path}")
    normal = "Normal termination of Gaussian" in text
    return energies[-1]["energy_hartree"], normal, parse_output.parse_optimization(text)["optimization_completed"]


def cmd_analyze(args: argparse.Namespace) -> int:
    nlog = Path(args.neutral_log); clog = Path(args.cation_log); alog = Path(args.anion_log)
    for p in [nlog, clog, alog]:
        if not p.exists():
            raise missing(p)
    (En, n_ok, n_opt), (Ec, c_ok, c_opt), (Ea, a_ok, a_opt) = read_result(nlog), read_result(clog), read_result(alog)
    ip = (Ec - En) * HARTREE_TO_EV
    ea = (En - Ea) * HARTREE_TO_EV
    warnings: List[str] = []
    for role, path, ok, opt in (("neutral", nlog, n_ok, n_opt), ("cation", clog, c_ok, c_opt), ("anion", alog, a_ok, a_opt)):
        if not opt:
            warnings.append(f"the {role} log {path} does not contain 'Optimization completed': its energy is not that of an optimized geometry.")
        if not ok:
            warnings.append(f"the {role} log {path} does not contain normal Gaussian termination.")
    prefix = Path(args.output_prefix or sanitize_name(nlog.stem))
    tsv = prefix.with_name(prefix.name + "_adiabatic_ip_ea_summary.tsv")
    md = prefix.with_name(prefix.name + "_adiabatic_ip_ea_summary.md")
    if (tsv.exists() or md.exists()) and not args.force:
        raise FileExistsError("Summary output exists; use --force")
    tsv.write_text(
        "neutral_log\tcation_log\tanion_log\tneutral_normal\tcation_normal\tanion_normal\tE_neutral_Ha\tE_cation_Ha\tE_anion_Ha\tIP_ad_eV\tEA_ad_eV\n"
        f"{nlog}\t{clog}\t{alog}\t{int(n_ok)}\t{int(c_ok)}\t{int(a_ok)}\t{En:.12f}\t{Ec:.12f}\t{Ea:.12f}\t{ip:.6f}\t{ea:.6f}\n",
        encoding="utf-8",
    )
    md.write_text(
        "# Adiabatic IP/EA summary\n\n"
        f"| Quantity | Value |\n|---|---:|\n"
        f"| E neutral (Ha) | {En:.12f} |\n"
        f"| E cation (Ha) | {Ec:.12f} |\n"
        f"| E anion (Ha) | {Ea:.12f} |\n"
        f"| IP_ad (eV) | {ip:.6f} |\n"
        f"| EA_ad (eV) | {ea:.6f} |\n"
        + ("\n## Warnings\n\n" + "".join(f"- {w}\n" for w in warnings) if warnings else ""),
        encoding="utf-8",
    )
    print(f"IP_ad = {ip:.6f} eV")
    print(f"EA_ad = {ea:.6f} eV")
    for w in warnings:
        print(f"WARNING: {w}")
    print(f"Wrote: {tsv}")
    print(f"Wrote: {md}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Prepare the cation and anion optimizations of an adiabatic IP/EA from the optimized "
                                            "neutral Gaussian log, or compute IP_ad and EA_ad from the finished logs; no job is run "
                                            "or submitted.")
    sub = p.add_subparsers(dest="cmd", required=True)
    prep = sub.add_parser("prepare", help="Write the cation and anion optimization inputs from the optimized neutral log")
    prep.add_argument("--neutral-log", required=True, help="The optimized neutral Gaussian log: its last geometry, first route, charge, %%mem, %%nprocshared.")
    prep.add_argument("--template-input", help="A Gaussian input (.com, .gjf) whose route, %%mem and %%nprocshared go before the log's.")
    prep.add_argument("--output-dir", default=".", help="The folder of the written files, made when missing. Default: the working folder.")
    prep.add_argument("--prefix", help="The start of the file names. Default: the neutral log's stem.")
    prep.add_argument("--neutral-charge", type=int, help="The neutral's charge. Default: the log's last 'Charge =' line, else 0.")
    prep.add_argument("--neutral-multiplicity", type=int, help="The neutral's multiplicity, for the summary. Default: the log's, else 1.")
    prep.add_argument("--cation-charge", type=int, help="Default: the neutral's charge + 1.")
    prep.add_argument("--anion-charge", type=int, help="Default: the neutral's charge - 1.")
    prep.add_argument("--cation-multiplicity", type=int, default=2, help="Default: 2.")
    prep.add_argument("--anion-multiplicity", type=int, default=2, help="Default: 2.")
    prep.add_argument("--extra-keyword", action="append", default=[],
                      help="A route word written after Opt, unless the route has a word of that name already (repeatable).")
    prep.add_argument("--mem", help="%%mem, e.g. 16GB. Default: the template's, then the log's; none: required.")
    prep.add_argument("--nprocshared", type=int, help="%%nprocshared. Default: the template's, then the log's (%%nproc counts); none: required.")
    prep.add_argument("--force", action="store_true", help="Overwrite the cation and anion inputs.")
    prep.set_defaults(func=cmd_prepare)

    ana = sub.add_parser("analyze", help="Compute IP_ad and EA_ad from the finished neutral, cation and anion logs")
    ana.add_argument("--neutral-log", required=True, help="The neutral optimization log.")
    ana.add_argument("--cation-log", required=True, help="The cation optimization log.")
    ana.add_argument("--anion-log", required=True, help="The anion optimization log.")
    ana.add_argument("--output-prefix", help="The start of the summary names; a folder in it must exist. Default: the neutral log's stem.")
    ana.add_argument("--force", action="store_true", help="Overwrite the summaries.")
    ana.set_defaults(func=cmd_analyze)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
