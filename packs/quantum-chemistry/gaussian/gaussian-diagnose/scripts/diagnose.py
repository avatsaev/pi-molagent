#!/usr/bin/env python3
"""diagnose.py -- the verdict on one Gaussian log: how it ended, why it failed, or whether its result is what the
job was for (an optimization converged, the imaginary frequencies of a minimum or a saddle point, spin, connectivity),
and the next step with the skill that does it. Reads the log with gaussian-parse-output, the bonds with
gaussian-structure-check. It changes no file.

    diagnose.py <log> [--expect auto|minimum|saddle|opt|sp]

Prints CHECK lines, then CAUSE=, NEXT=, VERDICT=. Exit 0 PASS, 1 FAIL, 3 DOUBT, 2 usage or an unreadable file."""

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
sys.path.insert(0, str(skill_dir("gaussian-parse-output") / "scripts"))
sys.path.insert(0, str(skill_dir("gaussian-structure-check") / "scripts"))
import parse_output as po  # noqa: E402  (gaussian-parse-output)
from molio import fmt_qc  # noqa: E402  (structure-convert, on parse_output's path)
from gaussian_input import has_job, split_route_tokens, word_options  # noqa: E402  (gaussian-input-builder)

# The failures of an ended job: (cause, the log's words). The first that fits wins; searched in the last TAIL lines
# before the Error termination line, the step limit in the whole last job.
TAIL = 200
FAILURES = [
    ("route", r"QPErr|syntax error was detected"),
    ("charge_multiplicity", r"The combination of multiplicity \d+ and +\d+ electrons is impossible"),
    ("basis", r"Atomic number out of range for .* basis|No basis functions|basis set data|ECP .*not found"),
    ("molecule", r"End of file in ZSymb|End of file reading|Error in Z-matrix|Z-matrix error|Small interatomic distances"
                 r"|Problem with the distance matrix"),
    ("scf", r"SCF has not converged|Convergence failure -- run terminated"),
    ("coordinates", r"FormBX had a problem|Tors failed for dihedral|Bend failed for angle|Linear angle in (?:Tors|Bend)"
                    r"|Error in internal coordinate system"),
    ("memory", r"could not allocate memory|Out-of-memory error|galloc:"),
    ("disk", r"Erroneous write|FileIO operation|No space left on device|Disk quota exceeded|write error"),
    ("missing_file", r"No such file or directory|Unable to open"),
]
STEP_LIMIT = r"Number of steps exceeded"
CURVATURE = r"Wrong number of Negative eigenvalues"
SMALL_IMAGINARY = -20.0  # cm-1: gaussian-fix-imag's threshold of a significant mode

NEXT = {
    "route": "gaussian-input-builder: correct the route word the DETAIL names",
    "charge_multiplicity": "ask the user for charge and multiplicity, then gaussian-input-builder",
    "charge_multiplicity_fragment": "a fragment's charge and multiplicity: ask the user for each fragment's pair, then gaussian-deltae",
    "basis": "gaussian-input-builder: a basis for the elements the DETAIL names (its basis step)",
    "molecule": "gaussian-structure-check on the input structure, then gaussian-input-builder",
    "scf": "gaussian-restart (SCF=XQC, then QC)",
    "coordinates": "gaussian-restart (Opt=Cartesian from the last geometry)",
    "step_limit": "gaussian-restart (from the geometry of lowest RMS force)",
    "wrong_curvature": "the TS optimization left the region of one negative curvature: a new transition-state guess from the user (or their yes to Opt=(TS,CalcAll) from the last geometry)",
    "no_route": "only the ending was read: give the log with its route card, or say what the job was for (--expect)",
    "memory": "gaussian-restart with more memory (--mem-gb)",
    "disk": "free space where Gaussian writes (GAUSS_SCRDIR, the quota), then gaussian-restart",
    "missing_file": "the file the DETAIL names (%OldChk, a basis or ECP file) must exist where Gaussian runs; then the same input again",
    "cut_off_freq": "gaussian-freq from this log's optimized geometry; a job still running: wait",
    "cut_off": "gaussian-restart (Opt=Restart from the checkpoint, else the last geometry); a job still running: wait",
    "unknown_error": "read the DETAIL lines with the user; no skill knows this failure",
    "opt_not_converged": "gaussian-restart (from the geometry of lowest RMS force)",
    "freq_not_stationary": "gaussian-restart (a new Opt=CalcFC from the last geometry)",
    "extra_imaginary": "gaussian-fix-imag",
    "small_imaginary": "gaussian-fix-imag, which asks whether to fix modes this small (often numerical: a finer integration grid)",
    "ts_no_imaginary": "the structure is a minimum, no transition state: a new transition-state guess from the user",
    "ts_extra_imaginary": "a saddle point of higher order: a new transition-state guess, or follow the extra modes with gaussian-fix-imag",
    "no_frequencies": "gaussian-freq on this optimization",
    "spin_contaminated": "check the wavefunction: gaussian-sp with --extra-keyword Stable=Opt; report the <S**2> to the user",
    "connectivity_changed": "show the user the bonds formed and broken; a new start structure if they were not meant",
    "none": "the result answers the job: gaussian-parse-output for its values",
}


@dataclass
class Diagnosis:
    verdict: str = "PASS"
    cause: str = "none"
    checks: List[Tuple[str, str, str]] = field(default_factory=list)  # (check, ok|fail|doubt|skip, detail)
    detail: List[str] = field(default_factory=list)
    ending: str = ""
    link: Optional[str] = None
    expect: str = ""
    route: str = ""
    jobs: List[str] = field(default_factory=list)  # the route of each job of the input (Gaussian's own freq step of Opt Freq left out)

    def add(self, name, state, text=""):
        self.checks.append((name, state, text))
        if state == "fail" and self.verdict != "FAIL":
            self.verdict = "FAIL"
            self.cause = text.split(":")[0] if text.split(":")[0] in NEXT else self.cause
        elif state == "doubt" and self.verdict == "PASS":
            self.verdict = "DOUBT"


def user_jobs(cards: List[str]) -> List[str]:
    """The route of each job of the input: Gaussian's own frequency step after an Opt Freq route (a Freq card that
    follows a card with both Opt and Freq) is part of that job, not a job of its own."""
    jobs = []
    for c in cards:
        if jobs and has_job(c, "freq") and has_job(jobs[-1], "freq") and (has_job(jobs[-1], "opt") or has_job(jobs[-1], "optimize")):
            continue
        jobs.append(c)
    return jobs


def opt_options(route: str) -> List[str]:
    for tok in split_route_tokens(route):
        name, opts = word_options(tok)
        if name in ("opt", "optimize"):
            return [o.lower() for o in opts]
    return []


def expected(route: str) -> str:
    """What the job is for, from its route: saddle (Opt=TS, QST2, QST3), minimum (Opt Freq, Freq), opt, sp, or
    other (a scan, an IRC: only the ending is judged)."""
    opts = opt_options(route)
    r = route.lower()
    if has_job(route, "irc") or has_job(route, "scan") or "modredundant" in opts and re.search(r"\bscan\b", r):
        return "other"
    is_opt = has_job(route, "opt") or has_job(route, "optimize")
    if is_opt and ({"ts", "qst2", "qst3"} & set(opts)):
        return "saddle"
    if has_job(route, "freq"):
        return "minimum"
    return "opt" if is_opt else "sp"


def error_cause(job_lines: List[str]) -> Tuple[str, List[str], Optional[str]]:
    """The cause of an Error termination of the last job, the lines that show it, and the link that stopped."""
    end = max((i for i, ln in enumerate(job_lines) if "Error termination" in ln), default=len(job_lines) - 1)
    link = None
    m = re.search(r"Error termination (?:via \S+ in \S*?(l\d+)\.exe|request processed by link (\d+))", job_lines[end])
    if m:
        link = m.group(1) or "l" + m.group(2)
    window = job_lines[max(0, end - TAIL):end + 1]
    text = "\n".join(job_lines)
    if re.search(CURVATURE, text):
        return "wrong_curvature", [ln.strip() for ln in job_lines if re.search(CURVATURE, ln)][:2], link
    if re.search(STEP_LIMIT, text):
        return "step_limit", [ln.strip() for ln in job_lines if re.search(STEP_LIMIT, ln)][:2], link
    for cause, pat in FAILURES:
        hits = [ln.strip() for ln in window if re.search(pat, ln)]
        if hits:
            if cause == "charge_multiplicity" and any("Counterpoise: doing calculation for fragment" in ln for ln in window):
                cause = "charge_multiplicity_fragment"
            return cause, hits[-3:], link
    before = [ln.strip() for ln in window[-12:-1] if ln.strip() and not ln.lstrip().startswith(("Job cpu", "Elapsed", "File lengths"))]
    return "unknown_error", before[-6:], link


def spin_check(text: str, mult: Optional[int]) -> Optional[Tuple[str, str]]:
    """<S**2> after annihilation against s(s+1), within 10 %; a singlet: after against 10 % of before (a broken-
    symmetry diradical). None without an S**2 line."""
    m = None
    for m in re.finditer(r"S\*\*2 before annihilation\s+([-\d.]+),\s+after\s+([-\d.]+)", text):
        pass
    if not m or mult is None:
        return None
    before, after = float(m.group(1)), float(m.group(2))
    s = (mult - 1) / 2
    want = s * (s + 1)
    if mult == 1:
        bad = after > 0.10 * before
    else:
        bad = abs(after - want) > 0.10 * want
    return ("doubt" if bad else "ok"), f"<S**2> {before:.4f} before, {after:.4f} after annihilation; expected {want:.4f}"


MARGIN = 1.10  # a bond changes only when its distance crosses the cutoff by 10 % (no flicker at the cutoff)


def geometry_of(text: str, frame: int):
    """The StructureRecord of a geometry of the log (molio's frame: 1 the first, -1 the last)."""
    import check_structure as cs  # (gaussian-structure-check)
    return cs.structure_from_molio(fmt_qc.read_gaussian_output(text, frame), Path("log"), "gaussian", {})


def connectivity_check(text: str) -> Optional[Tuple[str, str]]:
    """The bonds of the first and the last geometry of the log by gaussian-structure-check's distance rule (H-H left
    out): a bond formed is one of the last geometry whose first distance lay beyond the cutoff times MARGIN; a bond
    broken, one of the first whose last distance lies beyond it."""
    import check_structure as cs  # (gaussian-structure-check)
    try:
        g1, g2 = geometry_of(text, 1), geometry_of(text, -1)
    except (ValueError, IndexError) as e:
        return "skip", f"the bonds were not compared: {e}"
    if len(g1.atoms) != len(g2.atoms):
        return "skip", "the first and the last geometry have different atom counts"
    bonds = lambda g: {(i, j) for i, j, _ in cs.build_distance_bonds(g, cs.DEFAULT_TOL, cs.DEFAULT_METAL_TOL)}

    def far(g, i, j):
        a, b = g.atoms[i], g.atoms[j]
        factor = cs.DEFAULT_METAL_TOL if (cs.is_metal(a.atomic_num) or cs.is_metal(b.atomic_num)) else cs.DEFAULT_TOL
        return cs.distance(a, b) > MARGIN * factor * (cs.covalent_radius(a.symbol) + cs.covalent_radius(b.symbol))
    made = sorted(b for b in bonds(g2) - bonds(g1) if far(g1, *b))
    broken = sorted(b for b in bonds(g1) - bonds(g2) if far(g2, *b))
    if not made and not broken:
        return "ok", "the same bonds in the first and the last geometry"
    name = lambda b: (f"{g1.atoms[b[0]].symbol}{b[0] + 1}-{g1.atoms[b[1]].symbol}{b[1] + 1} "
                      f"({cs.distance(g1.atoms[b[0]], g1.atoms[b[1]]):.2f} -> {cs.distance(g2.atoms[b[0]], g2.atoms[b[1]]):.2f} A)")
    return "doubt", ("formed " + (", ".join(map(name, made)) or "none") + "; broken " + (", ".join(map(name, broken)) or "none"))


def freq_step_stationary(job_lines: List[str]) -> Optional[str]:
    """The convergence table of the frequency step of an Opt Freq log: 'yes' (four YES), 'flat' (both forces YES,
    a displacement NO: a flat mode, the point is stationary), 'no' (a force NO); None without a table there."""
    opt = po.parse_optimization("\n".join(job_lines))
    t = opt.get("final_convergence")
    if not t:
        return None
    if all(v["converged"] for v in t.values()):
        return "yes"
    forces = [v["converged"] for k, v in t.items() if k.endswith("force")]
    return "flat" if forces and all(forces) else "no"


def diagnose(path: Path, expect: str = "auto") -> Diagnosis:
    text = po.read_text(path)
    lines = text.split("\n")
    d = Diagnosis()
    cards = po.parse_route_cards(lines)
    d.jobs = user_jobs(cards)
    d.route = d.jobs[-1] if d.jobs else ""
    judged = " ".join(d.jobs)
    d.expect = expected(judged) if expect == "auto" else expect
    job_lines = lines[fmt_qc.last_job_start(lines):]
    d.ending = po.parse_termination(text)
    if d.ending == "error_termination":
        cause, d.detail, d.link = error_cause(job_lines)
        d.add("ending", "fail", f"{cause}: Error termination" + (f" in {d.link}" if d.link else ""))
        d.cause = cause
        return d
    if d.ending != "normal_termination":
        d.detail = [ln.strip() for ln in lines[-6:] if ln.strip()]
        in_freq = len(cards) > 1 and has_job(cards[-1], "freq") and "Optimization completed" in text
        d.cause = "cut_off_freq" if in_freq else "cut_off"
        d.add("ending", "fail", f"{d.cause}: no Normal or Error termination (killed, out of time, or still running)"
              + ("; the optimization had completed, the frequency step was cut off" if in_freq else ""))
        return d
    d.add("ending", "ok", "Normal termination")
    if not cards:
        d.add("route", "doubt", "no_route: no route card found; only the ending was read")
        d.cause = "no_route"
        return d
    opt = po.parse_optimization(text)
    if has_job(judged, "opt") or has_job(judged, "optimize"):
        if opt["optimization_completed"] or opt["stationary_point_found"]:
            d.add("optimization", "ok", "Optimization completed")
        else:
            d.add("optimization", "fail", "opt_not_converged: no 'Optimization completed'")
    if d.expect in ("minimum", "saddle"):
        freq = po.parse_frequencies(text)
        n = freq["number_of_imaginary_frequencies"]
        if not freq["number_of_frequencies"]:
            d.add("frequencies", "doubt", "no_frequencies: the log has no frequency table")
        elif d.expect == "minimum":
            vals = ", ".join(f"{f:.1f}" for f in freq["imaginary_frequencies_cm-1"])
            if n == 0:
                d.add("imaginary", "ok", "0 imaginary (a minimum has 0)")
            elif min(freq["imaginary_frequencies_cm-1"]) > SMALL_IMAGINARY:
                d.add("imaginary", "doubt", f"small_imaginary: {n} imaginary, {vals} cm-1, all above "
                      f"{SMALL_IMAGINARY:.0f} cm-1 (a minimum has 0)")
            else:
                d.add("imaginary", "fail", f"extra_imaginary: {n} imaginary, {vals} cm-1 (a minimum has 0)")
        else:
            if n == 1:
                d.add("imaginary", "ok", f"1 imaginary, {freq['most_negative_frequency_cm-1']:.1f} cm-1 (a transition state has 1)")
            elif n == 0:
                d.add("imaginary", "fail", "ts_no_imaginary: 0 imaginary (a transition state has 1)")
            else:
                d.add("imaginary", "fail", f"ts_extra_imaginary: {n} imaginary, "
                      f"{', '.join(f'{f:.1f}' for f in freq['imaginary_frequencies_cm-1'])} cm-1 (a transition state has 1)")
        if len(cards) > 1 and has_job(cards[-1], "freq"):
            st = freq_step_stationary(job_lines)
            if st == "no":
                d.add("freq_step", "doubt", "freq_not_stationary: the frequency step's forces are not converged")
            elif st == "flat":
                d.add("freq_step", "ok", "the frequency step's forces are converged, a displacement is not (a flat mode)")
            elif st:
                d.add("freq_step", "ok", "the frequency step finds the same stationary point")
    sp = spin_check(text, po.parse_charge_multiplicity(text)[1])
    if sp:
        d.add("spin", sp[0], ("spin_contaminated: " if sp[0] == "doubt" else "") + sp[1])
    if d.expect in ("minimum", "opt") and (has_job(judged, "opt") or has_job(judged, "optimize")):
        cc = connectivity_check(text)
        if cc:
            d.add("connectivity", cc[0], ("connectivity_changed: " if cc[0] == "doubt" else "") + cc[1])
    if d.verdict == "DOUBT" and d.cause == "none":
        d.cause = next(t.split(":")[0] for _, s, t in d.checks if s == "doubt")
    return d


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="The verdict on one Gaussian log and the next step.", allow_abbrev=False)
    ap.add_argument("log")
    ap.add_argument("--expect", default="auto", choices=["auto", "minimum", "saddle", "opt", "sp"],
                    help="what the job was for (default: from its route)")
    a = ap.parse_args(argv)
    p = Path(a.log)
    if not p.is_file():
        print(f"ERROR: no file {p}")
        return 2
    try:
        d = diagnose(p, a.expect)
    except (OSError, UnicodeDecodeError) as e:
        print(f"ERROR: cannot read {p}: {e}")
        return 2
    print(f"LOG {p}")
    print(f"ROUTE {d.route or '(none found)'}")
    if len(d.jobs) > 1:
        print(f"JOBS {len(d.jobs)} (Link1): ROUTE is the last job's; all are judged")
    print(f"EXPECT {d.expect}")
    for name, state, text in d.checks:
        print(f"CHECK {name} {state.upper()} {text}")
    for ln in d.detail:
        print(f"DETAIL {ln}")
    if d.expect == "other" and d.verdict == "PASS":
        print("NOTE the path of a scan or an IRC is not judged: gaussian-scan-analysis for a scan")
    print(f"CAUSE={d.cause}")
    print(f"NEXT={NEXT.get(d.cause, NEXT['unknown_error'])}")
    print(f"VERDICT={d.verdict}")
    return {"PASS": 0, "FAIL": 1, "DOUBT": 3}[d.verdict]


if __name__ == "__main__":
    sys.exit(main())
