#!/usr/bin/env python3
"""finalize.py <workdir> [--R N] [--best-available] [--zero-fill-missing]
                         [--improper-style cvff|harmonic-converted|harmonic-optimized] [--assembled]
finalize.py chain <named.mol2> <FF.txt> <out.lmp> [--improper-style cvff|harmonic-converted|harmonic-optimized]
                  [--masses <ref.lmp>] [--basis <bundle>]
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
then on every route the improper option (cvff, the default; harmonic-converted; harmonic-optimized), one type
per distinct improper, the named mol2 and FF.txt:
  cvff                every improper whose four atoms LigParGen has: LigParGen's order and K, d, n, taken from the
                      LigParGen output that gave the route its coefficients (the molecule's file, a fragment's, a
                      stand-in's, or a bundle's basis); the others: VMD's order with the centre moved first
  harmonic-converted  cvff's atoms and order, K_h = K n^2/2, chi0 = 180 with the centre on the hinge, else 0
  harmonic-optimized  VMD's order with the centre exchanged with position 1, K = 136.4 with an O, else 86.6, chi0 = 0
final.lmp names the option in a comment line after its title and the LAMMPS style after "Improper Coeffs".

chain: a structure whose atoms are named with chemical-environment types (a chain built from a
stored polymer force field) gets the coefficients of <FF.txt>: VMD builds the topology, the
coefficients are applied, the improper option applied (LigParGen's impropers of the basis come from
<bundle>/ligpargen_impropers.json: by the place of each atom in the unit blocks of <bundle>/roles.json, by the atom
names of <bundle>/basis.mol2 around a junction; cvff and harmonic-converted need them), and the masses taken from
<ref.lmp> (LigParGen's atomic weights) when it is given.

export-ff: the name-keyed FF.txt of a final.lmp, as the whole route writes final.FF.txt.

A term without coefficients stops every route, naming its atoms: nothing is written as zero.
Only --zero-fill-missing, given by the user, lets the stitch write zeros (listed in
final.lmp.MISSES.txt, which verification fails).

Every step writes its log into <workdir>. Exit 0 when final.lmp is written; the exit code of
the step that failed otherwise (1 for a failed stitch, 3 for terms without coefficients or an improper
harmonic-converted cannot convert); 2 on a usage error, also for --improper-style harmonic, which names two options.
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
from ff_steps import (STEPS, lammps_full, IMPROPER_OPTIONS, IMPROPER_OLD, improper_header,  # noqa: E402
                      imp_centres_find_center, imp_centres_nearest_within)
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


def refuse_old_harmonic(argv):
    """The option value harmonic stops with one ERROR line (exit 2): it names two options."""
    for k, a in enumerate(argv):
        if a == "--improper-style=harmonic" or (a == "--improper-style" and argv[k + 1:k + 2] == ["harmonic"]):
            print(f"ERROR: {IMPROPER_OLD}", file=sys.stderr)
            sys.exit(2)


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


def source_whole(raw_lmp, final_lmp, out_json):
    """The whole route's LigParGen impropers in final.lmp's atom ids: LigParGen's own file of the molecule, its
    atoms mapped by lpg_atom_map."""
    raw, fin = lammps_full.read(raw_lmp), lammps_full.read(final_lmp)
    m, how = lpg_atom_map(raw, fin)
    coef = {int(t): r.partition("#")[0].split() for t, r in raw.coeffs("Improper Coeffs")}
    imps, unmapped = [], 0
    for _, t, ids, _ in raw.rows("Impropers"):
        if all(i in m for i in ids):
            imps.append([[m[i] for i in ids], coef[int(t)]])
        else:
            unmapped += 1
    Path(out_json).write_text(json.dumps({"source": f"LigParGen's own file of the molecule, atoms by {how}",
                                          "impropers": imps, "unmapped": unmapped, "by_rule": 0}) + "\n")
    return out_json


def basis_position(roles, n_atoms):
    """{chain atom id: basis atom id} by the unit blocks of a chain built from the bundle (polymer.py names_for): the
    first and the last unit's atoms to the basis's first and last unit, an interior unit's to the basis's second."""
    u, nb = roles["unit_atoms"], roles["n_basis"]
    n = (n_atoms - 2) // u
    out = {}
    for k in range(n_atoms):
        if k < u + 1:
            f = k
        elif k >= (n - 1) * u + 1:
            f = k - (n - 1) * u + (nb - 1) * u
        else:
            f = (k - u - 1) % u + u + 1
        out[k + 1] = f + 1
    return out


def source_basis(bundle, chain_lmp, chain_mol2, out_json):
    """LigParGen's impropers of a chain from a bundle: the basis's (<bundle>/ligpargen_impropers.json, in the atom
    ids of <bundle>/basis.mol2). An improper of <chain_lmp> whose four atoms, taken to the basis by the unit blocks
    (basis_position), are a LigParGen improper of the basis takes its order and K, d, n (by position). Any other
    (around a junction) takes those of the basis's LigParGen improper whose centre and three neighbours have the same
    names (<chain_mol2>'s; by name): on every place the neighbour of that name, of two the lower atom id (counted
    when that decides which atoms are on the hinge); basis impropers of the same names in different orders: the most
    frequent, a tie the first (counted)."""
    from collections import Counter
    from molio.mol2_rows import rows as mol2_rows

    def names_bonds(mol2):
        A, B = mol2_rows(mol2)
        adj = {}
        for b in B:
            adj.setdefault(b["a"], set()).add(b["b"])
            adj.setdefault(b["b"], set()).add(b["a"])
        return {a["id"]: a["name"] for a in A}, adj

    bnm, badj = names_bonds(Path(bundle) / "basis.mol2")
    patterns, exact = {}, {}
    for ids, coef in json.loads((Path(bundle) / "ligpargen_impropers.json").read_text())["impropers"]:
        exact[frozenset(ids)] = (ids, coef)
        c = imp_centres_find_center(ids, badj)
        if c is None:
            continue
        key = (bnm[c], tuple(sorted(bnm[x] for x in ids if x != c)))
        patterns.setdefault(key, []).append((ids.index(c), tuple(bnm[x] for x in ids), tuple(coef)))
    cnm, _ = names_bonds(chain_mol2)
    cd = lammps_full.read(chain_lmp)
    cadj = {}
    for _, _, (a, b), _ in cd.rows("Bonds"):
        cadj.setdefault(a, set()).add(b)
        cadj.setdefault(b, set()).add(a)
    roles = Path(bundle) / "roles.json"
    pos = basis_position(json.loads(roles.read_text()), len(cd.atoms)) if roles.is_file() else {}
    imps, by_rule, disagree, none, by_pos = [], 0, 0, 0, 0
    for _, _, ids, _ in cd.rows("Impropers"):
        mapped = [pos.get(x) for x in ids]
        hit = exact.get(frozenset(mapped)) if None not in mapped and len(set(mapped)) == 4 else None
        if hit is not None:
            back = dict(zip(mapped, ids))
            imps.append([[back[x] for x in hit[0]], list(hit[1])])
            by_pos += 1
            continue
        c = imp_centres_find_center(ids, cadj)
        key = None if c is None else (cnm[c], tuple(sorted(cnm[x] for x in ids if x != c)))
        if key not in patterns:
            none += 1
            continue
        count = Counter(patterns[key])
        disagree += len(count) > 1
        top = max(count.values())
        pc, names, coef = next(p for p in patterns[key] if count[p] == top)
        order, free = [None] * 4, sorted(x for x in ids if x != c)
        order[pc] = c
        for pos in [k for k in (1, 2, 0, 3) if k != pc]:
            cand = [x for x in free if cnm[x] == names[pos]]
            order[pos] = cand[0]
            free.remove(cand[0])
        on = [x for x in order[1:3] if x != c]
        off = [x for x in (order[0], order[3]) if x != c]
        by_rule += any(cnm[x] == cnm[y] for x in on for y in off)
        imps.append([order, list(coef)])
    Path(out_json).write_text(json.dumps({
        "source": f"the bundle's basis: {by_pos} by position in the unit blocks, {len(imps) - by_pos} by atom names",
        "impropers": imps, "by_rule": by_rule, "rule": "two neighbours of the same name: the lower atom id",
        "basis_orders_differ": disagree, "no_basis_improper": none}) + "\n")
    return out_json


def zero_k_notes(lmp, source_json):
    """harmonic-optimized: NOTE lines naming every improper of <lmp> whose four atoms LigParGen gives K = 0
    (<source_json>), with its names, LigParGen's K and the K written; none when there is none."""
    if not source_json or not Path(source_json).is_file():
        return []
    k_of = {frozenset(o): float(c[0]) for o, c in json.loads(Path(source_json).read_text())["impropers"]}
    d = lammps_full.read(lmp)
    names = {int(t): rest.split("#", 1)[1].split()[0] for t, rest in d.coeffs("Pair Coeffs")
             if "#" in rest and rest.split("#", 1)[1].split()}
    name = {a.id: names.get(int(a.type), f"T{a.type}") for a in d.atoms}
    coef = {t: rest.partition("#")[0].split() for t, rest in d.coeffs("Improper Coeffs")}
    rows = d.rows("Impropers")
    hits = [(ids, coef[t][0]) for _, t, ids, _ in rows if k_of.get(frozenset(ids)) == 0.0]
    if not hits:
        return []
    out = [f"NOTE: harmonic-optimized puts K = 86.6 or 136.4 on every improper: {len(hits)} of {len(rows)} have "
           f"K = 0 in LigParGen's output and are held flat (chi0 = 0) here:"]
    out += [f"NOTE:   {'-'.join(map(str, ids))} ({'-'.join(name[a] for a in ids)}): LigParGen K 0, written K {k}"
            for ids, k in hits]
    return out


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


def impropers_and_names(work, src_mol2, style, source):
    """The improper option on work/final.lmp (its impropers VMD's, their coefficients by name from FF.txt); <source>
    (final.lmp.lpg_impropers.json) holds LigParGen's impropers in final.lmp's atom ids: cvff and harmonic-converted
    take their order and coefficients from it; harmonic-optimized names those with K = 0 (imp_notes.log)."""
    lmp = work / "final.lmp"
    if style == "harmonic-optimized":
        replace_if_ok("17_fix_improper_centers.py", work / "fix_imp.log", [src_mol2, lmp, f"{lmp}.tmp"], lmp)
        run("18_apply_harmonic_impropers.py", work / "imp_harmonic.log", [lmp])
        replace_if_ok("23_dedupe_impropers.py", work / "dedupe_imp.log", [lmp, f"{lmp}.tmp"], lmp)
        notes = zero_k_notes(lmp, source)
        (work / "imp_notes.log").write_text("".join(n + "\n" for n in notes))
        for n in notes:
            print(f"  {n}")
    else:
        run("17_ligpargen_impropers.py", work / "fix_imp.log",
            [src_mol2, lmp, f"{lmp}.tmp", "--source", source, "--option", style])
        Path(f"{lmp}.tmp").replace(lmp)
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
    shutil.copy(rc / "FF.txt", work / "final.FF.txt")
    cvff_integers(work / "final.lmp")
    impropers_and_names(work, src_mol2, style, work / "final.lmp.lpg_impropers.json")
    shutil.copy(work / "skeleton.data", work / "final.data")


def whole(work, src_mol2, style):
    comp, lmp = work / "whole_comp", work / "final.lmp"
    vmd(work / "vmd.log", [src_mol2, work / "final.data", comp / 'mol2' / 'whole.mol2'])
    run("11_apply_ff.py", work / "apply_ff.log", [work / "final.data", comp / "FF.txt", lmp])
    ref = comp / "lammps" / "whole_reduced.lmp"
    replace_if_ok("16_fix_masses.py", work / "fix_masses.log", [lmp, ref, f"{lmp}.tmp"], lmp)
    replace_if_ok("16b_fix_charges.py", work / "fix_charges.log", [lmp, ref, f"{lmp}.tmp"], lmp)
    source = source_whole(work / "whole.lammps.lmp", lmp, work / "final.lmp.lpg_impropers.json")
    impropers_and_names(work, src_mol2, style, source)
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
    ap.add_argument("--basis", default=None,
                    help="the bundle: its basis.mol2 and ligpargen_impropers.json (LigParGen's impropers of the basis)")
    refuse_old_harmonic(argv)
    a = ap.parse_args(argv)
    named, out = Path(a.named_mol2).resolve(), Path(a.out_lmp).resolve()
    ref = Path(a.masses).resolve() if a.masses else None
    bundle = Path(a.basis).resolve() if a.basis else None
    has_lpg = bundle is not None and (bundle / "ligpargen_impropers.json").is_file() and (bundle / "basis.mol2").is_file()
    if a.improper_style != "harmonic-optimized" and not has_lpg:
        print(f"ERROR: --improper-style {a.improper_style} takes LigParGen's improper order from the basis the "
              f"bundle was made from: give --basis <bundle> with basis.mol2 and ligpargen_impropers.json",
              file=sys.stderr)
        return 2
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    try:
        vmd(tmp / "vmd.log", [named, tmp / "skel.data", named])
        run("11_apply_ff.py", tmp / "apply.log", [tmp / "skel.data", a.ff_txt, out])
        src = source_basis(bundle, out, named, tmp / "lpg_impropers.json") if has_lpg else None
        if a.improper_style == "harmonic-optimized":
            replace_if_ok("17_fix_improper_centers.py", tmp / "fix_imp.log", [named, out, f"{out}.tmp"], out)
            run("18_apply_harmonic_impropers.py", tmp / "imp_harmonic.log", [out])
            print((tmp / "fix_imp.log").read_text().strip())
            for n in zero_k_notes(out, src):
                print(n)
        else:
            run("17_ligpargen_impropers.py", tmp / "fix_imp.log",
                [named, out, f"{out}.tmp", "--source", src, "--option", a.improper_style])
            Path(f"{out}.tmp").replace(out)
            print((tmp / "fix_imp.log").read_text().strip())
        if ref is not None and ref.is_file() and ref != out:
            replace_if_ok("16_fix_masses.py", tmp / "fix_mass.log", [out, ref, f"{out}.tmp"], out)
        record_option(out, a.improper_style)
    except StepFailed as e:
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
    refuse_old_harmonic(argv)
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
