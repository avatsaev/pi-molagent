#!/usr/bin/env python3
"""finalize.py <workdir> [--R N] [--best-available] [--zero-fill-missing]
                         [--improper-style harmonic|cvff] [--assembled]
finalize.py chain <named.mol2> <FF.txt> <out.lmp> [--improper-style harmonic|cvff] [--masses <ref.lmp>]
finalize.py export-ff <final.lmp> <FF.txt>

Builds final.lmp, final.mol2, final.FF.txt and final.data in <workdir> from the LigParGen
output of every fragment of <workdir>/design.json (<name>.lammps.lmp, <name>.mol2,
<name>_info.json).

  whole route       compress LigParGen's file to chemical-environment types, let VMD build the
                    topology of the input mol2, apply the coefficients, LigParGen's masses and
                    charges
  fragmented route  compress each fragment, stitch the molecule's terms from them onto the VMD
                    topology, re-compress the result
  --assembled       final.lmp is the stand-in assembly: re-compress it
then on every route: each improper as its centre atom, then its three outer atoms in ascending atom id;
the improper style, one type per distinct improper, the named mol2 and FF.txt.

chain: a structure whose atoms are named with chemical-environment types (a chain built from a
stored polymer force field) gets the coefficients of <FF.txt>: VMD builds the topology, the
coefficients are applied, each improper ordered as on every route, the improper style applied,
and the masses taken from <ref.lmp> (LigParGen's atomic weights) when it is given.

export-ff: the name-keyed FF.txt of a final.lmp, as the whole route writes final.FF.txt.

A term without coefficients stops every route, naming its atoms: nothing is written as zero.
Only --zero-fill-missing, given by the user, lets the stitch write zeros (listed in
final.lmp.MISSES.txt, which verification fails).

Every step writes its log into <workdir>. Exit 0 when final.lmp is written; the exit code of
the step that failed otherwise (1 for a failed stitch, 3 for terms without coefficients);
2 on a usage error.
"""

import argparse
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from ff_steps import STEPS, lammps_full  # noqa: E402


class StepFailed(Exception):
    def __init__(self, name, code, log):
        super().__init__(f"{name} exited {code} — see {log}")
        self.code = code or 1
        self.log = log


def missing_lines(log, starts=("MISSING",)):
    """The lines of a step's log that name terms without coefficients."""
    p = Path(log)
    return [ln for ln in p.read_text(errors="replace").splitlines() if ln.startswith(starts)] if p.is_file() else []


def run(fname, log, argv, cwd=None, env=None, must=True):
    """Run the step <fname> in this process as `python3 fname argv` ran it from <cwd> with <env>
    added, its output into <log>: a step of ff_steps.py by its old file name, else main() of the
    script <fname> of this folder, loaded fresh inside <cwd>. Returns the exit code; raises
    StepFailed on a non-zero code when <must>."""
    old_argv, old_cwd, old_env = sys.argv, os.getcwd(), dict(os.environ)
    buf, code = io.StringIO(), 0
    try:
        sys.argv = [fname] + [str(a) for a in argv]
        if cwd:
            os.chdir(cwd)
        os.environ.update(env or {})
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            try:
                if fname in STEPS:
                    STEPS[fname]()
                else:
                    spec = importlib.util.spec_from_file_location("step_" + Path(fname).stem, HERE / fname)
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    mod.main()
            except SystemExit as e:
                if e.code is None or isinstance(e.code, int):
                    code = e.code or 0
                else:
                    buf.write(f"{e.code}\n")
                    code = 1
            except Exception:
                traceback.print_exc(file=buf)
                code = 1
    finally:
        sys.argv = old_argv
        os.chdir(old_cwd)
        os.environ.clear()
        os.environ.update(old_env)
        Path(log).write_text(buf.getvalue())
    if code and must:
        raise StepFailed(fname, code, log)
    return code


def vmd(log, argv):
    """vmd_topology.sh, its output into <log>; StepFailed when it fails."""
    with open(log, "w") as fh:
        code = subprocess.run(["bash", str(HERE / "vmd_topology.sh")] + [str(a) for a in argv],
                              stdout=fh, stderr=subprocess.STDOUT).returncode
    if code:
        raise StepFailed("vmd_topology.sh", code, log)


def replace_if_ok(fname, log, argv, lmp):
    """A step that writes <lmp>.tmp; it replaces <lmp> only when the step exits 0."""
    tmp = Path(str(lmp) + ".tmp")
    if run(fname, log, argv, must=False) == 0 and tmp.is_file():
        tmp.replace(lmp)


def compress_fragment(work, frag, name):
    d = work / f"{frag}_comp"
    d.mkdir(parents=True, exist_ok=True)
    shutil.copy(work / f"{frag}.lammps.lmp", d / f"{frag}.lmp")
    env = {"OPLS_OUTDIR": str(d)}
    if frag == "whole":
        env["OPLS_PREFIX_NAME"] = name
    run("06_index_merge.py", d / "compress.log", [f"{frag}.lmp"], cwd=d, env=env)


def cvff_integers(lmp):
    """improper_style cvff needs d and n as integers."""
    d = lammps_full.read(lmp)
    lines = []
    for tid, rest in d.coeffs("Improper Coeffs"):
        data, sep, cmt = rest.partition("#")
        toks = data.split()
        if len(toks) >= 3:
            try:
                toks[1], toks[2] = str(int(float(toks[1]))), str(int(float(toks[2])))
            except ValueError:
                pass
        lines.append(f"{tid} {' '.join(toks)}" + (f"  # {cmt.strip()}" if sep else ""))
    if lines:
        d.set_lines("Improper Coeffs", lines)
    lammps_full.write(d, lmp)


def impropers_and_names(work, src_mol2, style):
    lmp = work / "final.lmp"
    replace_if_ok("17_fix_improper_centers.py", work / "fix_imp.log", [src_mol2, lmp, f"{lmp}.tmp"], lmp)
    if style == "harmonic":
        run("18_apply_harmonic_impropers.py", work / "imp_harmonic.log", [lmp])
    replace_if_ok("23_dedupe_impropers.py", work / "dedupe_imp.log", [lmp, f"{lmp}.tmp"], lmp)
    run("13_write_named_mol2.py", work / "named_mol2.log", [lmp, src_mol2, work / "final.mol2"])


def recompress(work, src_mol2, style):
    """Stitched or assembled final.lmp -> one type per atom -> chemical-environment types."""
    rc = work / "recompressed"
    rc.mkdir(parents=True, exist_ok=True)
    run("21_expand_types.py", work / "expand.log", [work / "final.lmp", rc / "whole.lmp"])
    run("06_index_merge.py", rc / "compress.log", ["whole.lmp"], cwd=rc,
        env={"OPLS_OUTDIR": str(rc), "OPLS_DIHEDRALS": "nharmonic"})
    shutil.copy(rc / "lammps" / "whole_reduced.lmp", work / "final.lmp")
    shutil.copy(rc / "FF.txt", work / "final.FF.txt")
    cvff_integers(work / "final.lmp")
    impropers_and_names(work, src_mol2, style)
    shutil.copy(work / "skeleton.data", work / "final.data")


def whole(work, src_mol2, style):
    comp, lmp = work / "whole_comp", work / "final.lmp"
    vmd(work / "vmd.log", [src_mol2, work / "final.data", comp / 'mol2' / 'whole.mol2'])
    run("11_apply_ff.py", work / "apply_ff.log", [work / "final.data", comp / "FF.txt", lmp])
    ref = comp / "lammps" / "whole_reduced.lmp"
    replace_if_ok("16_fix_masses.py", work / "fix_masses.log", [lmp, ref, f"{lmp}.tmp"], lmp)
    replace_if_ok("16b_fix_charges.py", work / "fix_charges.log", [lmp, ref, f"{lmp}.tmp"], lmp)
    impropers_and_names(work, src_mol2, style)
    run("18_export_FF_from_lmp.py", work / "export_ff.log", [lmp, work / "final.FF.txt"])


def fragmented(work, src_mol2, frags, a):
    vmd(work / "vmd.log", [src_mol2, work / "skeleton.data"])
    args = ["--reference", work / "skeleton.data", "--R", a.R, "--output", work / "final.lmp"]
    for f in frags:
        reduced, info = work / f"{f}_comp" / "lammps" / f"{f}_reduced.lmp", work / f"{f}_info.json"
        if reduced.is_file() and info.is_file():
            args += ["--frag", f"{f}={reduced}:{info}"]
        else:
            print(f"  {f}: skipping in stitch (no reduced lmp or info)")
    args += (["--best-available"] if a.best_available else []) + (["--zero-fill-missing"] if a.zero_fill_missing else [])
    if run("12_stitch_v2.py", work / "stitch.log", args, must=False) != 0:
        print(f"  STITCH FAIL — see {work / 'stitch.log'}")
        for ln in missing_lines(work / "stitch.log", ("MISSES", "  first 5 missing", "ABORT", "ERROR")):
            print(f"    {ln.strip()}")
        return 1
    recompress(work, src_mol2, a.improper_style)
    return 0


def chain(argv):
    ap = argparse.ArgumentParser(allow_abbrev=False, prog="finalize.py chain")
    ap.add_argument("named_mol2")
    ap.add_argument("ff_txt")
    ap.add_argument("out_lmp")
    ap.add_argument("--improper-style", choices=("harmonic", "cvff"), default="harmonic")
    ap.add_argument("--masses", default=None)
    a = ap.parse_args(argv)
    named, out = Path(a.named_mol2).resolve(), Path(a.out_lmp).resolve()
    ref = Path(a.masses).resolve() if a.masses else None
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    try:
        vmd(tmp / "vmd.log", [named, tmp / "skel.data", named])
        run("11_apply_ff.py", tmp / "apply.log", [tmp / "skel.data", a.ff_txt, out])
        replace_if_ok("17_fix_improper_centers.py", tmp / "fix_imp.log", [named, out, f"{out}.tmp"], out)
        if a.improper_style == "harmonic":
            run("18_apply_harmonic_impropers.py", tmp / "imp_harmonic.log", [out])
        if ref is not None and ref.is_file() and ref != out:
            replace_if_ok("16_fix_masses.py", tmp / "fix_mass.log", [out, ref, f"{out}.tmp"], out)
    except StepFailed as e:
        miss = missing_lines(e.log)
        if miss:
            print(f"ERROR: {miss[0].split()[1]} terms of {named} have no coefficients in {a.ff_txt}; "
                  f"{out} was not written:", file=sys.stderr)
            for ln in miss[1:]:
                print(f"  {ln[len('MISSING '):]}", file=sys.stderr)
        else:
            print(f"ERROR: {e}", file=sys.stderr)
        return e.code
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        Path(f"{out}.tmp").unlink(missing_ok=True)
    print(f"# round-trip OK: {named} + {a.ff_txt} → {out}")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["chain"]:
        return chain(argv[1:])
    if argv[:1] == ["export-ff"]:
        if len(argv) != 3:
            print("usage: finalize.py export-ff <final.lmp> <FF.txt>", file=sys.stderr)
            return 2
        sys.argv = ["18_export_FF_from_lmp.py"] + argv[1:]
        try:
            STEPS["18_export_FF_from_lmp.py"]()
        except SystemExit as e:
            return e.code if isinstance(e.code, int) else 1
        return 0
    ap = argparse.ArgumentParser(allow_abbrev=False, description="Build final.lmp from the LigParGen output of a work folder.")
    ap.add_argument("workdir")
    ap.add_argument("--R", type=int, default=2)
    ap.add_argument("--best-available", action="store_true")
    ap.add_argument("--zero-fill-missing", action="store_true")
    ap.add_argument("--improper-style", choices=("harmonic", "cvff"), default="harmonic")
    ap.add_argument("--assembled", action="store_true")
    a = ap.parse_args(argv)
    work = Path(a.workdir).resolve()
    if not work.is_dir():
        print(f"No such dir: {work}", file=sys.stderr)
        return 2
    if not (work / "design.json").is_file():
        print(f"No design.json in {work}", file=sys.stderr)
        return 2
    d = json.loads((work / "design.json").read_text())
    src_mol2 = d["input_mol2"]
    frags = [f["name"] for f in d["fragments"]]
    name = Path(src_mol2).stem
    print(f"=== finalize: {name} ===")
    print(f"  input_mol2: {src_mol2}")
    print(f"  fragments:  {' '.join(frags)}")
    try:
        for f in [] if a.assembled else frags:
            if not (work / f"{f}.lammps.lmp").is_file():
                print(f"  {f}: MISSING .lammps.lmp (LigParGen failed)")
                continue
            print(f"  {f}: validate + compress")
            if run("01_validate_topology.py", work / f"{f}.validate.log",
                   [work / f"{f}.mol2", work / f"{f}.lammps.lmp"], must=False):
                print("    validate WARN")
            compress_fragment(work, f, name)
        if a.assembled:
            print("  assembled path (polymer.py assemble)")
            recompress(work, src_mol2, a.improper_style)
        elif frags == ["whole"]:
            print("  whole-molecule path")
            whole(work, src_mol2, a.improper_style)
        else:
            print("  fragmented path (stitch)")
            if fragmented(work, src_mol2, frags, a):
                return 1
    except StepFailed as e:
        print(f"  FAILED: {e}")
        for ln in missing_lines(e.log):
            print(f"    {ln}")
        return e.code
    except OSError as e:
        print(f"  FAILED: {e}")
        return 1
    finally:
        (work / "final.lmp.tmp").unlink(missing_ok=True)
    print("  → final.lmp + final.mol2 + final.data ready")
    return 0


if __name__ == "__main__":
    sys.exit(main())
