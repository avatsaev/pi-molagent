#!/usr/bin/env python3
"""adiabatic_ip_ea.py -- the adiabatic ionization potential and electron affinity of a molecule with Gaussian.

prepare: the cation and anion optimization inputs from the optimized neutral log -- its last geometry as given, the
log's first route (or --template-input's route) with its job words replaced by Opt (method, basis, solvent,
tuned-omega IOPs and every other word kept), each --extra-keyword in place of the route's words of its name, the
template's basis/ECP, SCRF Read and connectivity blocks the route needs, Geom=Check/AllCheck and Guess=Read taken out
(the inputs carry the coordinates and a new %chk), charge neutral+1 and neutral-1, multiplicity 2 -- and a summary;
a Counterpoise or Guess=Fragment route stops.
analyze: IP_ad = E(cation) - E(neutral) and EA_ad = E(neutral) - E(anion) from the whole system's last SCF Done of each
log (an Opt Freq whose route has IOp words: the optimization's last, with a note, as Gaussian runs its Freq step without
them), in eV (1 Hartree = 27.211386245988 eV), with a warning for each log without 'Optimization completed' or normal
termination (gaussian-parse-output parse_termination) and for logs whose routes differ in method/basis, IOp values, SCRF
or EmpiricalDispersion; a log of several jobs gives the energy and the route compared of the job its last SCF Done is in.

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
sys.path.insert(0, str(skill_dir("gaussian-sp") / "scripts"))
import molio  # noqa: E402
from gaussian_input import (GaussianInput, com_text, contains_basis_block, has_scrf_read_lines,  # noqa: E402  (gaussian-input-builder)
                            link0_lines, normalize_route_prefix, read_gaussian_input, resources, split_route_tokens)
import parse_output  # noqa: E402  (gaussian-parse-output: logs)
from sp_workflow import fragment_keyword  # noqa: E402  (gaussian-sp: a Counterpoise=N or Guess=Fragment=N word)

HARTREE_TO_EV = parse_output.HARTREE_TO_EV  # 27.211386245988
JOB_WORDS = {"opt", "freq", "sp", "scan", "irc", "force", "td", "tda"}
BASIS_BLOCK_WORDS = {"gen", "genecp", "extrabasis", "extradensitybasis"}
NEW_CHK = "the ion inputs carry their own coordinates and a new %chk"
NEW_GUESS = "the ion inputs start a new %chk; Gaussian makes its own guess"


def sanitize_name(text: str) -> str:
    out = re.sub(r"[^A-Za-z0-9_.+-]+", "_", str(text).strip())
    return out.strip("_") or "job"


def iop_settings(token: str) -> Optional[Dict[str, str]]:
    """The settings of an IOp word, {'3/107': '0157300000', ...}; None for any other word."""
    m = re.fullmatch(r"iop\s*=?\s*\((.*)\)", token.strip(), re.IGNORECASE)
    if not m:
        return None
    return {k.replace(" ", ""): v.strip() for k, v in (p.split("=", 1) for p in m.group(1).split(",") if "=" in p)}


def route_keyword_name(token: str) -> str:
    """The name of a route word: an IOp word by its settings ('iop(3/107,3/108)'); 'methodbasis' for another word
    with a slash, unless it starts with SCRF; else the part before '=' or '(' in lower case."""
    t = token.strip()
    if not t:
        return ""
    settings = iop_settings(t)
    if settings is not None:
        return "iop(" + ",".join(sorted(settings)) + ")"
    if "/" in t and not t.lower().startswith("scrf"):
        return "methodbasis"
    return re.split(r"[=(]", t, 1)[0].lower()


def word_options(token: str) -> Tuple[str, List[str]]:
    """The name and the options of a route word: 'Geom=(Check,NewDefinition)' -> ('geom', ['Check', 'NewDefinition'])."""
    m = re.fullmatch(r"([A-Za-z][\w-]*)\s*(?:=\s*\((.*)\)|\((.*)\)|=\s*(.*))?", token.strip())
    if not m:
        return token.strip().lower(), []
    inner = next((g for g in m.groups()[1:] if g is not None), "")
    return m.group(1).lower(), [o.strip() for o in inner.split(",") if o.strip()]


def make_opt_route(route: str, extra_keywords: Sequence[str] = ()) -> Tuple[List[str], List[str]]:
    """The words of the ion route and the notes: every Opt, Freq, SP, Scan, IRC, Force, TD and TDA word removed, Opt
    added, then each extra keyword in place of the route's words of its name (an IOp word: in place of the IOp words
    whose settings it sets), else at the end."""
    tokens = [tok for tok in split_route_tokens(route) if route_keyword_name(tok) not in JOB_WORDS]
    tokens.append("Opt")
    notes: List[str] = []
    for kw in extra_keywords:
        kw = kw.strip()
        if not kw:
            continue
        new = iop_settings(kw)
        if new is None:
            hits = [i for i, t in enumerate(tokens) if route_keyword_name(t) == route_keyword_name(kw)]
        else:
            hits = [i for i, t in enumerate(tokens) if set(iop_settings(t) or ()) & set(new)]
            for i in hits:
                own = set(iop_settings(tokens[i]))
                if own - set(new):
                    raise ValueError(f"--extra-keyword {kw} sets {', '.join(sorted(own & set(new)))} of the route's {tokens[i]} but not "
                                     f"{', '.join(sorted(own - set(new)))}: give one --extra-keyword with all of them")
        if not hits:
            tokens.append(kw)
            continue
        old = [tokens[i] for i in hits]
        if [w.lower() for w in old] == [kw.lower()]:
            continue
        tokens[hits[0]] = kw
        for i in reversed(hits[1:]):
            del tokens[i]
        notes.append(f"--extra-keyword {kw} replaces the route's {' and '.join(old)}")
    return tokens, notes


def without_options(token: str, drop: Callable[[str], bool], reason: str, notes: List[str]) -> Optional[str]:
    """The route word without the options for which drop(option in lower case) is true, None when no option is
    left; each change named in notes."""
    opts = word_options(token)[1]
    kept = [o for o in opts if not drop(o.lower())]
    if len(kept) == len(opts):
        return token
    if not kept:
        notes.append(f"removed {token} from the route: {reason}")
        return None
    head = re.match(r"[A-Za-z][\w-]*", token.strip()).group(0)
    new = f"{head}=({','.join(kept)})"
    notes.append(f"{token} became {new} in the route: {reason}")
    return new


def connectivity_table(block: str, natoms: int) -> bool:
    """True when the block is the connectivity table of natoms atoms: line k is k, then pairs of atom and bond order."""
    rows = [line.split() for line in block.splitlines()]

    def row(k: int, r: List[str]) -> bool:
        return bool(r) and r[0] == str(k) and len(r) % 2 == 1 and all(
            a.isdigit() and 1 <= int(a) <= natoms and re.fullmatch(r"\d+(?:\.\d*)?", o) for a, o in zip(r[1::2], r[2::2]))

    return len(rows) == natoms and all(row(k, r) for k, r in enumerate(rows, 1))


def route_inputs(tokens: Sequence[str], template: Optional[GaussianInput], natoms: int) -> Tuple[List[str], List[str], List[str]]:
    """The ion route words, the template's blocks they need and the notes. Geom=Check/AllCheck/Step and Guess=Read are
    taken out; Geom=Connectivity stays with the template's connectivity table, else it is taken out; Gen, GenECP,
    ExtraBasis, ExtraDensityBasis, Pseudo=Read and SCRF=(...,Read) take the template's basis/ECP blocks and SCRF Read
    lines, and without them -- as for ChkBasis -- the run stops; Counterpoise=N and Guess=Fragment=N stop (the ion inputs
    carry the log's atoms without Fragment= numbers and one charge line)."""
    blocks = list(template.post_blocks) if template else []  # the first job's (read_gaussian_input stops at --Link1--)
    table = bool(blocks) and connectivity_table(blocks[0], natoms)
    where = str(template.path) if template else "a log"
    out: List[str] = []
    notes: List[str] = []
    need: Dict[str, List[str]] = {"basis": [], "scrf": [], "chk": [], "fragment": []}
    keep_table = False
    for tok in tokens:
        name, opts = word_options(tok)
        low, lopts = tok.lower(), {o.lower() for o in opts}
        word: Optional[str] = tok
        if fragment_keyword(tok):
            need["fragment"].append(tok)
        if name == "geom":
            word = without_options(tok, lambda o: o in ("check", "checkpoint", "allcheck", "allcheckpoint") or o.startswith("step"),
                                   NEW_CHK, notes)
            if word is not None and any(o.lower().startswith("connect") for o in word_options(word)[1]):
                keep_table = table
                if not table:
                    word = without_options(word, lambda o: o.startswith("connect"),
                                           f"{where} holds no connectivity table of the {natoms} atoms" if template else
                                           "a log holds no connectivity table (--template-input with the neutral's input keeps it)", notes)
        elif name == "guess":
            word = without_options(tok, lambda o: o in ("read", "check", "checkpoint"), NEW_GUESS, notes)
        elif low in ("chkbasis", "chkbas") or re.search(r"/chkbas(?:is)?\b", low):
            need["chk"].append(tok)
        elif low in BASIS_BLOCK_WORDS or re.search(r"/gen(?:ecp)?\b", low) or (name == "pseudo" and lopts & {"read", "cards"}):
            need["basis"].append(tok)
        elif name == "scrf" and "read" in lopts:
            need["scrf"].append(tok)
        if word is not None:
            out.append(word)
    first = next((i for i, b in enumerate(blocks) if contains_basis_block([b])), None)
    scrf = {i for i, b in enumerate(blocks) if has_scrf_read_lines([b])}
    basis = {i for i in range(first, len(blocks)) if i not in scrf} if first is not None else set()
    stops = [f"{' and '.join(need[kind])} need{'s' * (len(need[kind]) == 1)} {what}, which {where} does not hold"
             + ("" if template else ": give --template-input with the neutral's input file")
             for kind, found, what in (("basis", basis, "a basis/ECP block"), ("scrf", scrf, "SCRF Read lines (Eps=...)"))
             if need[kind] and not found]
    if need["chk"]:
        stops.append(f"{' and '.join(need['chk'])} read{'s' * (len(need['chk']) == 1)} the basis from the neutral's checkpoint, "
                     "which the ion inputs do not use: give --template-input whose route names the basis")
    if need["fragment"]:
        stops.append(f"{' and '.join(need['fragment'])} need{'s' * (len(need['fragment']) == 1)} each atom's Fragment= number and each "
                     "fragment's charge and multiplicity, which the ion inputs (the log's atoms, one charge line) do not carry: "
                     "give --template-input whose route has no Counterpoise= or Guess=Fragment")
    if stops:
        raise ValueError("; ".join(stops))
    keep = ({0} if keep_table else set()) | (basis if need["basis"] else set()) | (scrf if need["scrf"] else set())
    return out, [blocks[i] for i in sorted(keep)], notes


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
    tokens, notes = make_opt_route(route, args.extra_keyword or [])
    tokens, blocks, removed = route_inputs(tokens, template, len(src.atoms))
    opt_route = normalize_route_prefix(" ".join(tokens))
    mem, nproc = resources(args.mem, str(args.nprocshared) if args.nprocshared else None, True, *([template] if template else []), src)
    cat = outdir / f"{prefix}_cation_opt.com"
    an = outdir / f"{prefix}_anion_opt.com"
    for path, charge, mult, title in ((cat, cation_charge, cation_mult, f"{prefix} adiabatic IP cation optimization"),
                                      (an, anion_charge, anion_mult, f"{prefix} adiabatic EA anion optimization")):
        text = com_text(link0_lines(None, path.with_suffix(".chk").name, mem, nproc), opt_route, title, charge, mult, src.atoms, blocks)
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
    for note in notes + removed:
        print(f"NOTE: {note}")
    if not src.optimization_completed:
        print(f"WARNING: {neutral_log} does not contain 'Optimization completed'. Make sure this is a valid optimized geometry source.")
    if not src.normal_termination:
        print(f"NOTE: {neutral_log}: the optimization completed, but the log's last step or job did not end normally (a Freq step that failed or was cut, or a later job); its last geometry is used." if src.optimization_completed
              else f"WARNING: {neutral_log} does not contain normal Gaussian termination.")
    return 0


def is_dispersion(name: str) -> bool:
    """True for the name of the EmpiricalDispersion word, whole or shortened down to Empiri, as Gaussian reads it (its
    own test inputs write Empiri=PFD)."""
    return len(name) >= 6 and "empiricaldispersion".startswith(name.lower())


def level_of_theory(text: str) -> Dict[str, Tuple[object, str]]:
    """The level of theory of a log or one of its jobs, each part as (value compared, text shown): the method and basis
    of its first route card (gaussian-parse-output parse_method_basis), the IOp settings (values as integers), the SCRF
    options and the EmpiricalDispersion options (GD3BJ, ...; options as a set in lower case)."""
    cards = parse_output.parse_route_cards(text.splitlines())
    tokens = split_route_tokens(cards[0]) if cards else []
    method, basis, _ = parse_output.parse_method_basis(cards[0] if cards else None, text)
    iops = [t for t in tokens if iop_settings(t) is not None]
    scrf = [t for t in tokens if word_options(t)[0] == "scrf"]
    disp = [t for t in tokens if is_dispersion(word_options(t)[0])]
    values = {k: int(v) if re.fullmatch(r"[+-]?\d+", v) else v.lower() for t in iops for k, v in iop_settings(t).items()}
    return {"method/basis": ((method, basis), f"{method or 'none'}/{basis or 'none'}" if method or basis else "none"),
            "IOp values": (values, " ".join(iops) or "none"),
            "solvent": ({o.lower() for t in scrf for o in word_options(t)[1]}, " ".join(scrf) or "none"),
            "dispersion": ({o.lower() for t in disp for o in word_options(t)[1]}, " ".join(disp) or "none")}


def same_level(part: str, a: object, b: object) -> bool:
    """Equal parts of two levels of theory; method and basis case aside, and an R, U or RO before the method aside."""
    if part != "method/basis":
        return a == b
    (ma, ba), (mb, bb) = [tuple((x or "").lower() for x in v) for v in (a, b)]
    bare = lambda m: {m} | ({m[2:]} if m.startswith("ro") else set()) | ({m[1:]} if m[:1] in ("r", "u") else set())  # noqa: E731
    return ba == bb and bool(bare(ma) & bare(mb))


FREQ_STEP = " Link1:  Proceeding to internal job step number"  # Gaussian's own next step of a job (the Freq of Opt Freq)
JOB_START = re.compile(r"^ Initial command:", re.MULTILINE)  # a job of the input; a later one follows an earlier one's end
JOB_END = re.compile(r"Normal termination of Gaussian|Error termination")


def freq_step_energies(text: str) -> Optional[Tuple[float, float]]:
    """(the last SCF energy, the last before Gaussian's internal job step) of a log's job when its first route card has
    IOp words, its last SCF Done comes after that step and the two differ: Gaussian runs the Freq step of an Opt Freq
    without the route's IOp words; else None."""
    cards = parse_output.parse_route_cards(text.splitlines())
    at = text.rfind(FREQ_STEP)
    if at < 0 or not cards or not any(iop_settings(t) is not None for t in split_route_tokens(cards[0])):
        return None
    before, after = parse_output.system_scf_energies(text[:at]), parse_output.system_scf_energies(text[at:])
    if not before or not after or after[-1]["energy_hartree"] == before[-1]["energy_hartree"]:
        return None
    return after[-1]["energy_hartree"], before[-1]["energy_hartree"]


def energy_job(text: str) -> Tuple[int, int, str]:
    """(the job of the input holding the log's last SCF Done, the number of jobs, that job's text): a later job starts
    at an ' Initial command:' line after a termination line (an input's --Link1--); Gaussian's own steps (the Freq of
    Opt Freq) belong to their job."""
    cuts = [0] + [m.start() for m in JOB_START.finditer(text) if JOB_END.search(text, 0, m.start())] + [len(text)]
    last = [m.start() for m in re.finditer(parse_output.SCF_DONE, text, flags=re.IGNORECASE)][-1]
    k = max(i for i in range(len(cuts) - 1) if cuts[i] <= last)
    return k + 1, len(cuts) - 1, text[cuts[k]:cuts[k + 1]]


def read_result(path: Path) -> Tuple[float, bool, bool, Dict[str, Tuple[object, str]], Optional[Tuple[float, float]], Tuple[int, int]]:
    """The energy of a log, from the job of the input holding its last SCF Done (energy_job): that job's whole system's
    last SCF Done (gaussian-parse-output system_scf_energies: a counterpoise log's fragment calculations left out), for
    an Opt Freq whose route has IOp words the optimization's last (freq_step_energies); whether the log ended normally
    (parse_termination), whether its optimization completed, the level of theory of that job's route, freq_step_energies
    and (the job, the number of jobs)."""
    text = molio.read_text(str(path))
    if not parse_output.system_scf_energies(text):
        raise ValueError(f"No SCF Done energy found in {path}")
    job, jobs, job_text = energy_job(text)
    step = freq_step_energies(job_text)
    energy = step[1] if step else parse_output.system_scf_energies(job_text)[-1]["energy_hartree"]
    normal = parse_output.parse_termination(text) == "normal_termination"
    return (energy, normal, parse_output.parse_optimization(text)["optimization_completed"], level_of_theory(job_text), step,
            (job, jobs))


def cmd_analyze(args: argparse.Namespace) -> int:
    nlog = Path(args.neutral_log); clog = Path(args.cation_log); alog = Path(args.anion_log)
    for p in [nlog, clog, alog]:
        if not p.exists():
            raise missing(p)
    logs = (("neutral", nlog), ("cation", clog), ("anion", alog))
    res = {role: read_result(path) for role, path in logs}
    (En, n_ok, _, n_lvl, _, _), (Ec, c_ok, _, c_lvl, _, _), (Ea, a_ok, _, a_lvl, _, _) = res["neutral"], res["cation"], res["anion"]
    ip = (Ec - En) * HARTREE_TO_EV
    ea = (En - Ea) * HARTREE_TO_EV
    notes: List[str] = []
    warnings: List[str] = []
    for role, path in logs:
        _, ok, opt, _, step, (job, jobs) = res[role]
        if jobs > 1:
            notes.append(f"the {role} log {path} holds {jobs} jobs: its energy and the level of theory compared are job {job}'s.")
        if step:
            notes.append(f"the {role} log {path} is an Opt Freq whose route has IOp words, which Gaussian's Freq step runs without: the "
                         f"optimization's last SCF Done ({step[1]:.10f} Ha) is used, not the Freq step's ({step[0]:.10f} Ha).")
        if not opt:
            warnings.append(f"the {role} log {path} does not contain 'Optimization completed': its energy is not that of an optimized geometry.")
        if not ok:
            warnings.append(f"the {role} log {path} does not contain normal Gaussian termination.")
    for part in n_lvl:
        (vn, sn), (vc, sc), (va, sa) = n_lvl[part], c_lvl[part], a_lvl[part]
        if not (same_level(part, vn, vc) and same_level(part, vn, va) and same_level(part, vc, va)):
            warnings.append(f"the logs differ in {part} (neutral {sn}, cation {sc}, anion {sa}): IP_ad and EA_ad need one level of theory.")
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
        + ("\n## Notes\n\n" + "".join(f"- {n}\n" for n in notes) if notes else "")
        + ("\n## Warnings\n\n" + "".join(f"- {w}\n" for w in warnings) if warnings else ""),
        encoding="utf-8",
    )
    print(f"IP_ad = {ip:.6f} eV")
    print(f"EA_ad = {ea:.6f} eV")
    for n in notes:
        print(f"NOTE: {n}")
    for w in warnings:
        print(f"WARNING: {w}")
    print(f"Wrote: {tsv}")
    print(f"Wrote: {md}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(allow_abbrev=False, description="Prepare the cation and anion optimizations of an adiabatic IP/EA from the optimized "
                                            "neutral Gaussian log, or compute IP_ad and EA_ad from the finished logs; no job is run "
                                            "or submitted.")
    sub = p.add_subparsers(dest="cmd", required=True)
    prep = sub.add_parser("prepare", allow_abbrev=False, help="Write the cation and anion optimization inputs from the optimized neutral log")
    prep.add_argument("--neutral-log", required=True, help="The optimized neutral Gaussian log: its last geometry, first route, charge, %%mem, %%nprocshared.")
    prep.add_argument("--template-input", help="A Gaussian input (.com, .gjf) whose route, %%mem and %%nprocshared go before the log's; "
                                               "its basis/ECP, SCRF Read and connectivity blocks are written when the route needs them.")
    prep.add_argument("--output-dir", default=".", help="The folder of the written files, made when missing. Default: the working folder.")
    prep.add_argument("--prefix", help="The start of the file names. Default: the neutral log's stem.")
    prep.add_argument("--neutral-charge", type=int, help="The neutral's charge. Default: the log's last 'Charge =' line, else 0.")
    prep.add_argument("--neutral-multiplicity", type=int, help="The neutral's multiplicity, for the summary. Default: the log's, else 1.")
    prep.add_argument("--cation-charge", type=int, help="Default: the neutral's charge + 1.")
    prep.add_argument("--anion-charge", type=int, help="Default: the neutral's charge - 1.")
    prep.add_argument("--cation-multiplicity", type=int, default=2, help="Default: 2.")
    prep.add_argument("--anion-multiplicity", type=int, default=2, help="Default: 2.")
    prep.add_argument("--extra-keyword", action="append", default=[],
                      help="A route word (repeatable): it replaces the route's words of its name (Opt=Tight replaces Opt; an IOp word "
                           "the IOp words whose settings it sets), with a NOTE line; else it is written after Opt.")
    prep.add_argument("--mem", help="%%mem, e.g. 16GB. Default: the template's, then the log's; none: required.")
    prep.add_argument("--nprocshared", type=int, help="%%nprocshared. Default: the template's, then the log's (%%nproc counts); none: required.")
    prep.add_argument("--force", action="store_true", help="Overwrite the cation and anion inputs.")
    prep.set_defaults(func=cmd_prepare)

    ana = sub.add_parser("analyze", allow_abbrev=False, help="Compute IP_ad and EA_ad from the finished neutral, cation and anion logs")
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
