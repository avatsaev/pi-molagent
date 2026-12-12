#!/usr/bin/env python3
"""irc.py -- the IRC input that follows the reaction path down from a transition state, from the log of its
frequency job: gaussian-diagnose must find exactly one imaginary frequency first. With the job's checkpoint the
IRC reads the computed force constants, the geometry and the guess from it (IRC=RCFC, Geom=AllCheck, Guess=Read,
%OldChk); without it the IRC computes them at the first point (IRC=CalcFC) from the log's last geometry.

    irc.py <ts_log> [--chk <ts.chk>] [--com <ts input>] [--direction both|forward|reverse] [--maxpoints N]
           [--stepsize N] [--output <new.com>] [--nprocshared N] [--mem-gb G] [--write]

Exit 0 written or previewed, 1 error, 2 usage, 3 the log is no checked transition state (NEXT names the skill)."""

import argparse
import sys
from pathlib import Path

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
from gaussian_input import (checkpoint_reference_status, com_text, extract_scrf_read_blocks,  # noqa: E402
                            has_gen_basis, has_scrf_read, read_gaussian_input, replace_basis_with_chkbasis,
                            resources, route_line, split_route_tokens, word_options)

DROP = ("opt", "optimize", "freq", "frequency", "geom", "geometry", "guess", "irc", "sp", "pop", "population")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="The IRC input from a transition state's frequency log.", allow_abbrev=False)
    ap.add_argument("log")
    ap.add_argument("--chk", help="the transition state's checkpoint (default: the log's %%chk, next to the log)")
    ap.add_argument("--com", help="the transition state's input, for a Gen/GenECP basis or an SCRF Read block")
    ap.add_argument("--direction", default="both", choices=["both", "forward", "reverse"])
    ap.add_argument("--maxpoints", type=int, help="points in each direction (Gaussian's default: 10)")
    ap.add_argument("--stepsize", type=int, help="step size in 0.01 Bohr (Gaussian's default: 10)")
    ap.add_argument("--output", help="the new input (default: <log stem>_irc.com next to the log)")
    ap.add_argument("--nprocshared", help="%%nprocshared (default: the log's)")
    ap.add_argument("--mem-gb", help="%%mem in GB (default: the log's)")
    ap.add_argument("--write", action="store_true", help="write the file (default: a preview)")
    a = ap.parse_args(argv)
    log = Path(a.log)
    if not log.is_file():
        print(f"ERROR: no file {log}")
        return 2
    d = dg.diagnose(log, "saddle")
    imag = next((c for c in d.checks if c[0] == "imaginary"), None)
    print(f"TS_CHECK {imag[2] if imag else d.cause}")
    if d.verdict == "FAIL" or not imag or imag[1] != "ok":
        print("STATE=NOT_A_TS")
        print(f"CAUSE={d.cause}")
        print(f"NEXT={dg.NEXT.get(d.cause, dg.NEXT['unknown_error'])}")
        return 3
    src = po.log_source(log)
    try:
        tpl = read_gaussian_input(Path(a.com), fragments=True) if a.com else None
    except (OSError, ValueError) as e:
        print(f"ERROR: {e}")
        return 1
    route = d.route
    tokens = [t for t in split_route_tokens(route) if word_options(t)[0] not in DROP]
    opts = ["RCFC"]
    if a.direction != "both":
        opts.append(a.direction.capitalize())
    if a.maxpoints:
        opts.append(f"MaxPoints={a.maxpoints}")
    if a.stepsize:
        opts.append(f"StepSize={a.stepsize}")
    chk_name, chk_path, chk_ok = checkpoint_reference_status(a.chk or src.link0.get("chk"), log.parent)
    out = Path(a.output) if a.output else log.with_name(f"{log.stem}_irc.com")
    blocks = extract_scrf_read_blocks(tpl.post_blocks) if tpl else []
    if has_scrf_read(route) and not blocks:
        print("ERROR: the route reads an SCRF block (SCRF=Read) that the log does not hold: give --com <ts input>")
        return 1
    try:
        mem, nproc = resources(f"{a.mem_gb}GB" if a.mem_gb else None, a.nprocshared, a.write, tpl, src)
    except ValueError as e:
        print(f"ERROR: {e}")
        return 1
    if chk_ok:
        mode = "rcfc"
        if has_gen_basis(route):
            tokens = replace_basis_with_chkbasis(tokens)
        new_route = route_line(tokens + [f"IRC=({','.join(opts)})", "Geom=AllCheck", "Guess=Read"])
        body = com_text([("OldChk", chk_name if Path(chk_name).is_absolute() else _os.path.relpath(chk_path.resolve(), out.resolve().parent)), ("chk", out.with_suffix(".chk").name), ("mem", mem),
                         ("nprocshared", nproc)], new_route, None, None, None, [], blocks)
        where = f"the checkpoint {chk_path}: force constants, geometry, guess"
    else:
        mode = "calcfc"
        opts[0] = "CalcFC"
        if has_gen_basis(route):
            if not tpl:
                print("ERROR: a Gen/GenECP basis and no checkpoint: give --com <ts input> for the basis block")
                return 1
            blocks = tpl.post_blocks
        if not src.charge_mult:
            print("ERROR: no charge and multiplicity in the log")
            return 1
        new_route = route_line(tokens + [f"IRC=({','.join(opts)})"])
        body = com_text([("chk", out.with_suffix(".chk").name), ("mem", mem), ("nprocshared", nproc)], new_route,
                        f"{log.stem} IRC", src.charge_mult[0], src.charge_mult[1], src.atoms, blocks)
        where = ("the log's last geometry; force constants computed at the first point ("
                 + (f"{chk_name} not found" if chk_name else "no %chk in the log") + ")")
    print(f"MODE={mode}")
    print(f"GEOMETRY {where}")
    print(f"ROUTE {new_route}")
    if not a.write:
        print(body, end="")
        print("STATE=PREVIEW (add --write to write it)")
        return 0
    if out.exists():
        print(f"ERROR: {out} exists: give --output <new.com>")
        return 1
    out.write_text(body)
    print(f"WROTE {out}")
    print("STATE=WRITTEN")
    return 0


if __name__ == "__main__":
    sys.exit(main())
