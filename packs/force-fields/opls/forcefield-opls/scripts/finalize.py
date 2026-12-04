#!/usr/bin/env python3
"""finalize.py <workdir> [--R N] [--best-available] [--zero-fill-missing]
                         [--improper-style cvff|harmonic] [--assembled]
finalize.py chain <named.mol2> <FF.txt> <out.lmp> [--improper-style cvff|harmonic] [--masses <ref.lmp>]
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
then on every route the impropers of the mol2 VMD read, one type per distinct improper, the named mol2 and FF.txt.
The impropers are LigParGen's: one on each C and N with three neighbours, its atoms in the order LigParGen's own
rule gives (ff_steps.ligpargen_improper_lines), its K by the four atom names from FF.txt; VMD's impropers on other
centres are left out and counted. The improper option:
  cvff       K [1 + d cos(n phi)], d = -1, n = 2 (improper_style cvff), the default
  harmonic   K_h (chi - 180)^2 with K_h = 2 K (improper_style harmonic)
final.lmp names the option in a comment line after its title and the LAMMPS style after "Improper Coeffs".

chain: a structure whose atoms are named with chemical-environment types (a chain built from a
stored polymer force field) gets the coefficients of <FF.txt>: VMD builds the topology, the
coefficients are applied, the impropers written as above, and the masses taken from <ref.lmp>
(LigParGen's atomic weights) when it is given.

export-ff: the name-keyed FF.txt of a final.lmp, as the whole route writes final.FF.txt.

A term without coefficients stops every route, naming its atoms: nothing is written as zero.
Only --zero-fill-missing, given by the user, lets the stitch write zeros (listed in
final.lmp.MISSES.txt, which verification fails).

Every step writes its log into <workdir>. Exit 0 when final.lmp is written; the exit code of
the step that failed otherwise (1 for a failed stitch; 3 for terms without coefficients, for C and N centres of
LigParGen's rule other than VMD's, and for a K d n harmonic cannot convert); 2 on a usage error.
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
from ff_steps import (STEPS, lammps_full, IMPROPER_OPTIONS, improper_header,  # noqa: E402
                      imp_centres_nearest_within)
OPTIONS = tuple(IMPROPER_OPTIONS)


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


def xyz_map(src, dst, tol=0.01):
    """{src atom id: dst atom id} of the dst atom nearest each src atom within tol A (3-decimal cells and their 26
    neighbours, as step 17 maps atoms); an atom without one, or two on one dst atom, is left out."""
    norm = lambda v: 0.0 if abs(v) < 5e-4 else v
    cells = {}
    for i, (x, y, z) in dst.items():
        cells[(round(norm(x), 3), round(norm(y), 3), round(norm(z), 3))] = i
    out = {}
    for i, (x, y, z) in src.items():
        p = (norm(x), norm(y), norm(z))
        hit = imp_centres_nearest_within(tuple(round(v, 3) for v in p), p, cells, dst, tol)
        if hit is not None:
            out[i] = hit
    taken = {}
    for i, j in out.items():
        taken.setdefault(j, []).append(i)
    return {i: j for i, j in out.items() if len(taken[j]) == 1}


def lpg_atom_map(raw, fin):
    """(LigParGen's atom id -> final.lmp's atom id, how): by coordinates (xyz_map) and the same mass; when that does
    not cover every atom (LigParGen's geometry moved, as with BOSS optimization), by atom id, LigParGen keeping its
    input's atom order, when both files hold the same atoms with the same masses."""
    mass = lambda d: {int(t): float(r.partition("#")[0].split()[0]) for t, r in d.coeffs("Masses")}
    mr, mf = mass(raw), mass(fin)
    ma = {a.id: mr.get(int(a.type)) for a in raw.atoms}
    mb = {a.id: mf.get(int(a.type)) for a in fin.atoms}
    same = lambda i, j: ma.get(i) is not None and mb.get(j) is not None and abs(ma[i] - mb[j]) < 0.01
    m = xyz_map({a.id: (a.x, a.y, a.z) for a in raw.atoms}, {a.id: (a.x, a.y, a.z) for a in fin.atoms})
    m = {i: j for i, j in m.items() if same(i, j)}
    if len(m) < len(ma) and set(ma) == set(mb) and all(same(i, i) for i in ma):
        return {i: i for i in ma}, "atom ids"
    return m, "coordinates"


def record_option(lmp, option):
    """final.lmp names its improper option: the LAMMPS style after "Improper Coeffs" (read_data checks it against
    improper_style) and a comment line after the title with the option and its label. The last write of final.lmp."""
    d = lammps_full.read(lmp)
    if not d.rows("Impropers"):
        return
    d.sections["Improper Coeffs"] = (IMPROPER_OPTIONS[option][0], d.lines("Improper Coeffs"))
    lammps_full.write(d, lmp)
    lines = Path(lmp).read_text().split("\n")
    Path(lmp).write_text("\n".join(lines[:1] + [improper_header(option)] + lines[1:]))


def impropers_and_names(work, src_mol2, style):
    """The impropers of <src_mol2> by LigParGen's rule on work/final.lmp (VMD's, their K by name from FF.txt), the
    option <style>, one type per distinct improper, the option recorded, the named mol2."""
    lmp = work / "final.lmp"
    run("17_ligpargen_impropers.py", work / "fix_imp.log", [src_mol2, lmp, f"{lmp}.tmp", "--option", style])
    Path(f"{lmp}.tmp").replace(lmp)
    print("  " + (work / "fix_imp.log").read_text().strip().splitlines()[-1])
    replace_if_ok("23_dedupe_impropers.py", work / "dedupe_imp.log", [lmp, f"{lmp}.tmp", "--bonded-centre"], lmp)
    record_option(lmp, style)
    run("13_write_named_mol2.py", work / "named_mol2.log", [lmp, src_mol2, work / "final.mol2"])


def recompress(work, src_mol2, style):
    """Stitched or assembled final.lmp -> one type per atom -> chemical-environment types."""
    rc = work / "recompressed"
    rc.mkdir(parents=True, exist_ok=True)
    run("21_expand_types.py", work / "expand.log", [work / "final.lmp", rc / "whole.lmp"])
    run("06_index_merge.py", rc / "compress.log", ["whole.lmp"], cwd=rc,
        env={"OPLS_OUTDIR": str(rc), "OPLS_DIHEDRALS": "nharmonic"})
    shutil.copy(rc / "lammps" / "whole_reduced.lmp", work / "final.lmp")
    cvff_integers(work / "final.lmp")
    impropers_and_names(work, src_mol2, style)
    run("18_export_FF_from_lmp.py", work / "export_ff.log", [work / "final.lmp", work / "final.FF.txt"])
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
    ap.add_argument("--improper-style", choices=OPTIONS, default="cvff")
    ap.add_argument("--masses", default=None)
    a = ap.parse_args(argv)
    named, out = Path(a.named_mol2).resolve(), Path(a.out_lmp).resolve()
    ref = Path(a.masses).resolve() if a.masses else None
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    try:
        vmd(tmp / "vmd.log", [named, tmp / "skel.data", named])
        run("11_apply_ff.py", tmp / "apply.log", [tmp / "skel.data", a.ff_txt, out])
        run("17_ligpargen_impropers.py", tmp / "fix_imp.log",
            [named, out, f"{out}.tmp", "--option", a.improper_style])
        Path(f"{out}.tmp").replace(out)
        print((tmp / "fix_imp.log").read_text().strip())
        replace_if_ok("23_dedupe_impropers.py", tmp / "dedupe_imp.log", [out, f"{out}.tmp", "--bonded-centre"], out)
        if ref is not None and ref.is_file() and ref != out:
            replace_if_ok("16_fix_masses.py", tmp / "fix_mass.log", [out, ref, f"{out}.tmp"], out)
        record_option(out, a.improper_style)
    except StepFailed as e:
        out.unlink(missing_ok=True)
        miss = missing_lines(e.log)
        err = missing_lines(e.log, ("ERROR",))
        if err:
            for ln in err:
                print(ln, file=sys.stderr)
        elif miss:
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
    ap.add_argument("--improper-style", choices=OPTIONS, default="cvff")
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
        for ln in missing_lines(e.log, ("MISSING", "ERROR")):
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
