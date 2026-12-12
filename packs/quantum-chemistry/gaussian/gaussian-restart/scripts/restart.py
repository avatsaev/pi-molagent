#!/usr/bin/env python3
"""restart.py -- the input that continues a failed, stopped or doubtful Gaussian optimization or SCF, chosen by
the cause gaussian-diagnose finds in its log:

    scf                                   the geometry of lowest RMS force, SCF=XQC; XQC already: SCF=QC
    coordinates                           the last geometry, Opt=Cartesian
    step_limit, opt_not_converged         the geometry of lowest RMS force
    freq_not_stationary                   the last geometry, Opt=CalcFC
    cut_off, memory, disk                 Opt=Restart from the job's checkpoint when it exists and the
                                          optimization took a step; else the last geometry

    restart.py <log> [--com <input>] [--output <new.com>] [--nprocshared N] [--mem-gb G] [--no-cartesian] [--write]

Exit 0 written or previewed, 1 error, 2 usage, 3 no restart for this log (its NEXT names the skill), 10 a NEED."""

import argparse
import os
import re
import sys
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
sys.path.insert(0, str(skill_dir("gaussian-diagnose") / "scripts"))
import diagnose as dg  # noqa: E402  (gaussian-diagnose; puts gaussian-parse-output and gaussian-input-builder on the path)
import parse_output as po  # noqa: E402  (gaussian-parse-output)
from molio import fmt_qc  # noqa: E402  (structure-convert)
from gaussian_input import (checkpoint_reference_status, com_text, has_gen_basis, has_scrf_read,  # noqa: E402
                            read_gaussian_input, resources, route_line, split_route_tokens, word_options)

GEOMETRY_CAUSES = {"scf": "lowest", "coordinates": "last", "step_limit": "lowest", "opt_not_converged": "lowest",
                   "freq_not_stationary": "last"}
STOPPED_CAUSES = {"cut_off", "memory", "disk"}
RMS_FORCE = re.compile(r"^\s*RMS\s+Force\s+([-+]?\d*\.\d+(?:[DEde][-+]?\d+)?)\s+\S+\s+(?:YES|NO)\s*$")


def need(lines: Sequence[str]) -> int:
    print("STATE=NEEDS_INPUT")
    for ln in lines:
        print("NEED: " + ln)
    return 10


def geometries(text: str) -> Tuple[List[int], List[Tuple[int, float]]]:
    """The line of each geometry block (the kind molio reads frames of: Input, else Z-Matrix, else Standard
    orientation) and the line and RMS force of each optimization step."""
    lines = text.split("\n")
    kind = next(k for k in fmt_qc.ORIENTATIONS["as given"] if any(ln.strip() == k for ln in lines))
    blocks = [i for i, ln in enumerate(lines) if ln.strip() == kind]
    forces = []
    for i, ln in enumerate(lines):
        m = RMS_FORCE.match(ln)
        if m:
            forces.append((i, float(m.group(1).replace("D", "E").replace("d", "e"))))
    return blocks, forces


def pick_geometry(text: str, which: str):
    """(molio structure, a line naming it): the last geometry, or that of the step of lowest RMS force (the block
    before its force table; the later step of equal force)."""
    blocks, forces = geometries(text)
    if which == "lowest" and forces:
        line, f = min(reversed(forces), key=lambda x: x[1])
        step = forces.index((line, f)) + 1
        frame = max(k for k, b in enumerate(blocks) if b < line) + 1  # molio counts frames from 1
        return fmt_qc.read_gaussian_output(text, frame), f"step {step} of {len(forces)}, RMS force {f:.6f}"
    return fmt_qc.read_gaussian_output(text, -1), f"the last geometry of the log ({len(forces)} optimization steps)"


def edit_word(tokens: List[str], names: Sequence[str], add: Sequence[str] = (), drop: Sequence[str] = (),
              new: Optional[str] = None) -> List[str]:
    """The route with the options of its word <names[0]> (or a synonym) extended by add and without drop (case
    ignored); no such word: new is appended (None: unchanged)."""
    out, found = [], False
    for tok in tokens:
        name, opts = word_options(tok)
        if name in names:
            found = True
            keep = [o for o in opts if o.lower() not in {d.lower() for d in drop}]
            keep += [a for a in add if a.lower() not in {o.lower() for o in keep}]
            label = tok.split("=")[0].split("(")[0]
            tok = label if not keep else f"{label}={keep[0]}" if len(keep) == 1 else f"{label}=({','.join(keep)})"
        out.append(tok)
    if not found and new:
        out.append(new)
    return out


def template_for(log: Path, com: Optional[str]):
    """The original input: --com, else <stem>.com or .gjf next to the log; None when there is none."""
    if com:
        return read_gaussian_input(Path(com), fragments=True)
    for ext in (".com", ".gjf"):
        c = log.with_suffix(ext)
        if c.is_file():
            return read_gaussian_input(c, fragments=True)
    return None


def unique(path: Path) -> Path:
    if not path.exists():
        return path
    k = 2
    while path.with_name(f"{path.stem}{k}{path.suffix}").exists():
        k += 1
    return path.with_name(f"{path.stem}{k}{path.suffix}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="The restart input of a failed or doubtful Gaussian optimization or SCF.", allow_abbrev=False)
    ap.add_argument("log")
    ap.add_argument("--com", help="the job's input (default: <log stem>.com or .gjf next to the log)")
    ap.add_argument("--output", help="the new input (default: <log stem>_restart.com next to the log)")
    ap.add_argument("--nprocshared", help="%%nprocshared (default: the job's)")
    ap.add_argument("--mem-gb", help="%%mem in GB (default: the job's)")
    ap.add_argument("--no-cartesian", action="store_true",
                    help="a coordinate failure: new redundant coordinates from the last geometry, not Opt=Cartesian")
    ap.add_argument("--write", action="store_true", help="write the file (default: a preview)")
    a = ap.parse_args(argv)
    log = Path(a.log)
    if not log.is_file():
        print(f"ERROR: no file {log}")
        return 2
    d = dg.diagnose(log)
    print(f"CAUSE={d.cause}")
    if d.cause not in GEOMETRY_CAUSES and d.cause not in STOPPED_CAUSES:
        print("STATE=NO_RESTART")
        print(f"NEXT={dg.NEXT.get(d.cause, dg.NEXT['unknown_error'])}")
        return 3
    text = po.read_text(log)
    if len(d.jobs) > 1 and not a.com:
        print(f"ERROR: the log holds {len(d.jobs)} jobs (Link1); the last one stopped ({d.route}): give --com <input> "
              "with that job alone")
        return 1
    try:
        tpl = template_for(log, a.com)
    except (OSError, ValueError) as e:
        print(f"ERROR: {e}")
        return 1
    try:
        src = po.log_source(log)
    except (ValueError, IndexError):
        print("STATE=NO_RESTART")
        print("NEXT=the job stopped before its first geometry: run the same input again")
        return 3
    route = tpl.route if tpl else src.route
    if not route:
        print("ERROR: no route in the log or an input: give --com <input>")
        return 1
    if not tpl and (has_gen_basis(route) or has_scrf_read(route) or "modredundant" in route.lower()):
        print(f"ERROR: the route reads blocks after the coordinates (Gen/GenECP, SCRF Read, ModRedundant), which the log "
              f"does not hold: give --com <input>")
        return 1
    tokens = split_route_tokens(route)
    opt_names = ("opt", "optimize")
    is_opt = any(word_options(t)[0] in opt_names for t in tokens)
    link0 = dict(tpl.link0) if tpl else dict(src.link0)
    if d.cause == "memory" and not a.mem_gb:
        return need([f"memory: the job ran out of memory with %mem={link0.get('mem', '(none)')}: give --mem-gb <GB> "
                     "above it, within the node's memory | stop"])
    mem = f"{a.mem_gb}GB" if a.mem_gb else None
    chk_name, chk_path, chk_ok = checkpoint_reference_status(link0.get("chk"), log.parent)
    out = Path(a.output) if a.output else unique(log.with_name(f"{log.stem}_restart.com"))

    if d.cause in STOPPED_CAUSES and is_opt and chk_ok and geometries(text)[1]:
        mode = "opt_restart"
        opts = next(word_options(t)[1] for t in tokens if word_options(t)[0] in opt_names)
        opts = [o for o in opts if o.lower() != "restart"] + ["Restart"]
        new_route = route_line([f"Opt=({','.join(opts)})" if len(opts) > 1 else "Opt=Restart"])
        try:
            m, n = resources(mem, a.nprocshared, a.write, tpl, src)
        except ValueError as e:
            print(f"ERROR: {e}")
            return 1
        body = com_text([("chk", chk_name if Path(chk_name).is_absolute() else os.path.relpath(chk_path.resolve(), out.resolve().parent)), ("mem", m), ("nprocshared", n)], new_route, None, None, None, [])
        where = f"the checkpoint {chk_path}"
        notes = ["Opt=Restart reads the geometry, the method and the optimizer's state from the checkpoint and writes "
                 "into it: keep a copy of it"]
        if any(word_options(t)[0] == "freq" for t in tokens):
            notes.append("the frequency step of the original job is not part of an Opt=Restart: gaussian-freq after it ends")
    else:
        mode = "from_geometry"
        which = "last" if d.cause in STOPPED_CAUSES else GEOMETRY_CAUSES[d.cause]
        notes = []
        if d.cause in STOPPED_CAUSES:
            notes.append("no checkpoint with an optimization step (" + (f"{chk_name} not found" if chk_name else "no %chk")
                         + "): the last geometry of the log")
        if d.cause == "scf":
            scf = next((word_options(t)[1] for t in tokens if word_options(t)[0] == "scf"), [])
            low = [o.lower() for o in scf]
            if "qc" in low:
                return need(["scf: SCF=QC failed too: another start (Guess=Read from a converged checkpoint of a "
                             "smaller basis or another charge state) or another method, written by the user | stop"])
            if any(t.lower().startswith("ro") for t in tokens):
                return need(["scf: SCF=QC is not available for RO methods: add Use=L506 by hand, or a U method | stop"])
            tokens = edit_word(tokens, ("scf",), add=["QC"] if "xqc" in low else ["XQC"], drop=["XQC", "YQC"],
                               new="SCF=XQC")
        if d.cause == "coordinates" and not a.no_cartesian:
            opts = [o.lower() for t in tokens if word_options(t)[0] in opt_names for o in word_options(t)[1]]
            if "modredundant" in opts or "readopt" in opts or "addgic" in opts:
                return need(["coordinates: Opt=Cartesian cannot keep the constraints of ModRedundant: --no-cartesian "
                             "(new redundant coordinates from the last geometry, the constraints kept) | stop"])
            tokens = edit_word(tokens, opt_names, add=["Cartesian"])
        if d.cause == "freq_not_stationary":
            tokens = edit_word(tokens, opt_names, add=["CalcFC"])
        tokens = [t for t in tokens if not (word_options(t)[0] in ("geom", "geometry", "guess") and
                  {o.lower() for o in word_options(t)[1]} & {"check", "allcheck", "read"})]
        try:
            mol, where = pick_geometry(text, which)
            m, n = resources(mem, a.nprocshared, a.write, tpl, src)
        except (ValueError, StopIteration) as e:
            print(f"ERROR: {e or 'the log holds no geometry'}")
            return 1
        cm = tpl.charge_mult if tpl and tpl.charge_mult else src.charge_mult
        if not cm:
            print("ERROR: no charge and multiplicity in the log or the input: give --com <input>")
            return 1
        atoms = [(x.el, x.x, x.y, x.z) for x in mol.atoms]
        title = (" ".join(tpl.title_lines) if tpl and tpl.title_lines else log.stem) + " restart"
        blocks = list(tpl.post_blocks) if tpl else []
        connect = any(word_options(t)[0] in ("geom", "geometry") and "connectivity" in
                      [o.lower() for o in word_options(t)[1]] for t in tokens)
        if blocks and not connect and fmt_qc.connectivity_table(blocks[0].splitlines(), len(atoms)) is not None:
            blocks = blocks[1:]
            notes.append("left out the input's connectivity table: the route has no Geom=Connectivity to read it")
        new_route = route_line(tokens)
        body = com_text([("chk", out.with_suffix(".chk").name), ("mem", m), ("nprocshared", n)], new_route, title,
                        cm[0], cm[1], atoms, blocks, tpl.fragment_pairs if tpl else ())
    print(f"MODE={mode}")
    print(f"GEOMETRY {where}")
    print(f"ROUTE {new_route}")
    for nt in notes:
        print(f"NOTE {nt}")
    if not a.write:
        print(body, end="")
        print("STATE=PREVIEW (add --write to write it)")
        return 0
    out.write_text(body)
    print(f"WROTE {out}")
    print("STATE=WRITTEN")
    return 0


if __name__ == "__main__":
    sys.exit(main())
