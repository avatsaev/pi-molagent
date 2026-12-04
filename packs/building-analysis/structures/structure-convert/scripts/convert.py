#!/usr/bin/env python3
"""convert.py -- convert a molecular structure file to another format. Atoms keep their order
and ids; every result is read back and checked against what was meant to be written.

  convert.py <input> <output> [options]
  convert.py status <output>      finish a conversion that ran as a batch job
  convert.py formats              list the built-in formats and what each holds

Options
  --frame N          frame N of a file with several (trajectory, optimization, models); default: the last
  --template FILE    positions (and cell) from <input>, everything else from FILE (same atoms, same order)
  --bonds MODE       auto: the input's bonds, and for a .mol2/.sdf/.mol from an input without bonds,
                     bonds and orders guessed by OpenBabel; guess: OpenBabel guesses them for any
                     output; none: no bonds. Default auto
  --minimize         remove atom overlaps with OpenBabel UFF; .mol2 in and out; only positions change
  --fill-cell        a CIF with symmetry operations gives the full cell
  --padding A        vacuum on each side of a cell made for a structure without one (default 20)
  --from FMT, --to FMT   name the formats when the file names do not

Built in (standard library): mol2, sdf, mol, pdb, mmcif, cif, xyz, extxyz, gro, LAMMPS data and
dump, POSCAR (read and write); Gaussian input, output and fchk, ORCA input and output (read).
Every other format goes through OpenBabel (molagent.json ligpargen.conda_profile, conda_env):
on this machine when it finishes within 30 s, else as a batch job.

Prints KEY=value lines. Exit 0 done or submitted, 2 usage error, 3 conversion failed,
4 missing molagent.json key, 10 NEED (the user decides).
"""

import argparse
import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
import molio  # noqa: E402
from molio import elements  # noqa: E402
from molio.model import FIELD_NAMES, FIELD_ORDER, bond_key, compare, standard_cell  # noqa: E402

CLOSE = 0.9          # overlapping: non-bonded atoms closer than this, in A
BOND_CHANGE = 0.1    # a minimization that changes a bond length more than this, in A, is reported
UFF_SD = ["--minimize", "--ff", "UFF", "--sd", "--steps", "500"]     # first: steepest descent
UFF_CG = ["--minimize", "--ff", "UFF", "--steps", "2000"]            # then: conjugate gradients
DIRECT_SECONDS = 30  # OpenBabel runs here when it finishes within this; else a batch job
BONDED = {"mol2", "sdf", "mol"}
BONDED_OTHER = {"cml", "mrv", "smi", "smiles", "can", "inchi", "pdbqt", "hin", "txyz", "mmd", "mmod", "cdxml"}
NO_POSITIONS = {"smi", "smiles", "can", "inchi", "inchikey", "png", "svg", "fpt", "fps", "report", "txt"}


class Fail(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


# ---------------- reading ----------------

def read_input(path, fmt, frame, fill):
    try:
        if fmt is molio.Crystal:
            return molio.read(path, fmt, frame, fill=fill)
        return molio.read(path, fmt, frame)
    except (ValueError, IndexError, KeyError) as e:
        raise Fail(3, "cannot read %s as %s: %s" % (path, fmt.LABEL, e))


def with_template(src, template):
    """Positions, cell and image flags of src on the atoms of the template."""
    ft = molio.for_read(template)
    if ft is None:
        raise Fail(2, "the template %s is not in a built-in format" % template)
    tpl = read_input(template, ft, -1, False)
    if len(tpl.atoms) != len(src.atoms):
        raise Fail(3, "the template has %d atoms, %s has %d" % (len(tpl.atoms), "the input", len(src.atoms)))
    for k, (a, b) in enumerate(zip(src.atoms, tpl.atoms), 1):
        same = a.el == b.el or elements.DUMMY in (a.el,) or {a.el, b.el} <= {"H", "D", "T"}
        if not same:
            raise Fail(3, "atom %d is %s in the input and %s in the template" % (k, a.el, b.el))
        if "ids" in src.carries and "ids" in tpl.carries and a.id != b.id:
            raise Fail(3, "atom %d has id %s in the input and %s in the template" % (k, a.id, b.id))
    m = tpl.copy()
    for a, b in zip(m.atoms, src.atoms):
        a.x, a.y, a.z = b.x, b.y, b.z
        if "images" in src.carries:
            a.img = b.img
        elif a.img is not None:
            a.img = (0, 0, 0)
    if src.cell is not None:
        m.cell = src.cell.copy()
        m.carries.add("cell")
    m.frame, m.order_note = src.frame, src.order_note
    m.notes = [n for n in src.notes if not n.startswith("NEED_TEMPLATE")] + tpl.notes
    return m, ft


# ---------------- report ----------------

def fields(src, written, fout):
    ids_pos = [a.id for a in src.atoms] == list(range(1, len(src.atoms) + 1))
    kept, lost = ["elements", "positions"], []
    for f in FIELD_ORDER:
        if f not in src.carries:
            continue
        if f in written.carries:
            kept.append(FIELD_NAMES[f])
        elif f == "ids" and ids_pos:
            kept.append("atom ids (as positions 1..N)")
        elif f == "mols" and "residues" in written.carries and "residues" not in src.carries:
            kept.append("molecule ids (as residue numbers)")
        elif f == "residues" and "mols" in written.carries and "mols" not in src.carries:
            kept.append("residue numbers (as molecule ids)")
            lost.append("residue names")
        elif f == "ids":
            lost.append("atom ids (the output numbers atoms by position; the input ids are not 1..N)")
        else:
            lost.append(FIELD_NAMES[f])
    if "orders" in fout.CARRIES and "orders" not in src.carries | written.carries and written.bonds:
        lost.append("bond orders (none in the input; written as un)")
    return kept, lost + list(src.extra)


def report(route, fin, fout_name, src, written, changes, verdict, out, needs):
    print("ROUTE=%s" % route)
    print("FROM=%s" % (fin.NAME if fin else "openbabel"))
    print("TO=%s" % fout_name)
    print("ATOMS=%d" % len(written.atoms))
    if src.frame[1] > 1:
        print("FRAME=%d of %d" % src.frame)
    print("ORDER=%s" % (src.order_note or "kept: atom k of the output is atom k of the input"))
    kept, lost = fields(src, written, molio.BY_NAME[fout_name])
    print("KEPT=%s" % ", ".join(kept))
    if lost:
        print("LOST=%s" % ", ".join(lost))
    for c in changes:
        print("CHANGED=%s" % c)
    for n in src.notes:
        if not n.startswith("NEED_"):
            print("NOTE=%s" % n)
    ids = [a.id for a in written.atoms]
    if fout_name == "mol2" and ids != list(range(1, len(ids) + 1)):
        print("NOTE=the mol2 keeps the input's atom ids (%d to %d, not 1 to %d): OpenBabel and RDKit read its bonds "
              "only when the ids are 1 to N" % (min(ids), max(ids), len(ids)))
    if "bonds" in written.carries or written.bonds:
        print("BONDS=%d" % len(written.bonds))
    elif fout_name in BONDED:
        print("BONDS=0")
    print("VERDICT=%s" % verdict)
    print("OUT=%s" % os.path.abspath(out))
    needs = list(needs) + [n.split(": ", 1)[1] for n in src.notes if n.startswith("NEED_")]
    if needs:
        print("STATE=NEEDS_DECISION")
        print("NEED: %s Check %s. | use it | discard it" % (" ".join(n.rstrip(".") + "." for n in needs), os.path.abspath(out)))
        return 10
    print("STATE=DONE")
    return 0


# ---------------- writing, with the check ----------------

def write_checked(src, out, fout, padding, route="builtin", fin=None, needs=(), text=None, written=None, changes=None):
    """Write src as fout through a temporary file, read it back, compare, then move it to out."""
    d = os.path.dirname(os.path.abspath(out))
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, ".tmp-" + os.path.basename(out))
    try:
        if text is None:
            try:
                written, changes = molio.write(src, tmp, fout, padding)
            except ValueError as e:
                raise Fail(3, "cannot write %s: %s" % (fout.LABEL, e))
        else:
            molio.write_text(tmp, text)
        try:
            back = fout.read(molio.read_text(tmp), -1, tmp)
        except (ValueError, IndexError, KeyError) as e:
            raise Fail(3, "the written file cannot be read back (%s); nothing kept" % e)
        bad = compare(written, back, written.carries, fout.TOL)
        if bad:
            raise Fail(3, "the written file does not match what was meant (%s); nothing kept" % "; ".join(bad))
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return report(route, fin, fout.NAME, src, written, changes or [], "PASS", out, needs)


def template_text(merged, ft, template, fout, padding):
    """For a mol2 or LAMMPS data template written to its own format: the template's text with
    only the positions (and box) replaced."""
    if fout is not ft or ft not in (molio.MOL2, molio.Data):
        return None, None, None
    changes = []
    w = merged.copy()
    text = molio.read_text(template)
    if ft is molio.MOL2:
        if w.cell is not None:
            return None, None, None
        new = molio.fmt_mol2.replace_coords(text, [a.xyz for a in w.atoms])
    else:
        if w.cell is not None:
            standard_cell(w, changes, padding, need=False)
        new = molio.fmt_lammps.replace_coords(text, w.atoms, w.cell if "cell" in merged.carries else None)
    return new, w, changes


# ---------------- OpenBabel ----------------

def job_dir(out):
    return os.path.join(os.path.dirname(os.path.abspath(out)), ".%s.convert" % os.path.basename(out))


def ob_settings():
    import molagent_config as mc
    try:
        lg, sl, mode = mc.ligpargen_cfg(), mc.slurm_defaults(), mc.runner_mode()
    except RuntimeError as e:
        raise Fail(4, str(e))
    for key, val in (("ligpargen.conda_profile", lg.get("conda_profile")), ("ligpargen.conda_env", lg.get("conda_env"))):
        if not val:
            raise Fail(4, "molagent.json key %s is not set: OpenBabel needs it" % key)
    return lg, sl, mode


def ob_script(jd, lg, sl, commands, required=1, hours=0.5):
    """The job script: the first `required` commands must all succeed; the rest may fail."""
    q = shlex.quote
    lines = ["#!/bin/bash", "#SBATCH --job-name=convert", "#SBATCH --nodes=1", "#SBATCH --ntasks=1",
             "#SBATCH --mem=4gb", "#SBATCH --time=%02d:%02d:00" % (int(hours), int(hours * 60) % 60)]
    if sl.get("account"):
        lines.append("#SBATCH --account=%s" % sl["account"])
    if sl.get("default_partition"):
        lines.append("#SBATCH --partition=%s" % sl["default_partition"])
    if sl.get("qos"):
        lines.append("#SBATCH --qos=%s" % sl["qos"])
    lines += ["#SBATCH --output=%s" % os.path.join(jd, "job.log"),
              "source %s && conda activate %s || { echo 'conda activate failed'; echo 3 > %s; exit 3; }"
              % (q(lg["conda_profile"]), q(lg["conda_env"]), q(os.path.join(jd, "exit_code")))]
    main, extra = commands[:required], commands[required:]
    lines.append(" && ".join(" ".join(q(c) for c in cmd) for cmd in main))
    lines.append("echo $? > %s" % q(os.path.join(jd, "main_code")))
    for c in extra:
        lines.append(" ".join(q(x) for x in c) + " || true")
    lines.append("cp %s %s" % (q(os.path.join(jd, "main_code")), q(os.path.join(jd, "exit_code"))))
    path = os.path.join(jd, "job.sh")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(path, 0o755)
    return path


def run_openbabel(spec, commands, prefer_job=False, files=None, required=1, hours=0.5):
    """Run the OpenBabel commands here (local runner, or a quick run) or as a batch job."""
    lg, sl, mode = ob_settings()
    jd = job_dir(spec["output"])
    if os.path.isdir(jd):
        shutil.rmtree(jd)
    os.makedirs(jd)
    for path, text in (files or {}).items():
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    with open(os.path.join(jd, "job.json"), "w", encoding="utf-8") as f:
        json.dump(spec, f, indent=1)
    script = ob_script(jd, lg, sl, commands, required, hours)
    if mode == "dry-run":
        print("ROUTE=openbabel")
        print("STATE=DRY_RUN")
        print("SCRIPT=%s" % script)
        return 0
    if mode == "local" or not prefer_job:
        log = open(os.path.join(jd, "job.log"), "w")
        p = subprocess.Popen(["bash", script], stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            p.wait(timeout=None if mode == "local" else DIRECT_SECONDS)
            log.close()
            return finish(jd)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            log.close()
            for name in ("exit_code", "main_code"):
                if os.path.exists(os.path.join(jd, name)):
                    os.unlink(os.path.join(jd, name))
    r = subprocess.run([sl.get("submitter") or "sbatch", "--parsable", script], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    m = re.match(r"^(\d+)", r.stdout.strip())
    if r.returncode != 0 or not m:
        raise Fail(3, "submission failed: %s" % r.stdout.strip())
    with open(os.path.join(jd, "job_id"), "w", encoding="utf-8") as f:
        f.write(m.group(1) + "\n")
    print("ROUTE=openbabel")
    print("STATE=SUBMITTED")
    print("JOB=%s" % m.group(1))
    print("NEXT=python3 %s status %s" % (os.path.abspath(__file__), os.path.abspath(spec["output"])))
    return 0


def ob_frames(frame):
    return ["-f", str(frame), "-l", str(frame)] if frame != -1 else []


def start_openbabel(mode, args, fin, fout, src=None):
    out = os.path.abspath(args.output)
    jd = job_dir(out)
    spec = {"mode": mode, "input": os.path.abspath(args.input), "output": out, "frame": args.frame,
            "padding": args.padding, "fill": args.fill_cell, "template": args.template, "bonds": args.bonds,
            "from": fin.NAME if fin else None, "to": fout.NAME if fout else None,
            "ext": molio.ext_of(out)[0] or (args.to_fmt or "")}
    os.makedirs(os.path.dirname(out), exist_ok=True)
    fmt_out = ["-o", spec["ext"]] if args.to_fmt and not fout else []
    if mode == "minimize":
        cmds = [["obabel", spec["input"], "-O", os.path.join(jd, "steepest.mol2")] + UFF_SD,
                ["obabel", os.path.join(jd, "steepest.mol2"), "-O", os.path.join(jd, "minimized.xyz")] + UFF_CG]
        return run_openbabel(spec, cmds, prefer_job=True, required=2, hours=4)
    staged = os.path.join(jd, "input.mol2" if mode == "convert" else "input.xyz")
    files = {}
    own = mode == "guess" and src is not None and fin is molio.PDB and not args.template \
        and src.frame[1] == 1 and not molio.ext_of(spec["input"])[1]
    if src is not None:
        files[staged] = (molio.MOL2 if mode == "convert" else molio.XYZ).write(src, args.padding)[0]
    source = staged if src is not None else spec["input"]
    frames = ob_frames(args.frame) if src is None else []
    if mode == "guess":
        target = os.path.join(jd, "guess.mol2") if fout else out
        cmds = [["obabel", source] + frames + ["-O", target] + fmt_out]
        if own:
            cmds.append(["obabel", spec["input"], "-O", os.path.join(jd, "guess_own.mol2")])
    else:
        cmds = [["obabel", source] + frames + ["-O", out] + fmt_out]
        if src is None:
            cmds.append(["obabel", source] + frames + ["-oxyz", "-O", os.path.join(jd, "reference.xyz")])
    if not fout:
        cmds.append(["obabel", out, "-oxyz", "-O", os.path.join(jd, "readback.xyz")])
    return run_openbabel(spec, cmds, files=files)


def molecules_written(log):
    if not os.path.isfile(log):
        return None
    m = re.findall(r"(\d+) molecules? converted", open(log, encoding="utf-8", errors="replace").read())
    return int(m[0]) if m else None


def close_pairs(atoms, bonded):
    """Non-bonded pairs closer than CLOSE, and the closest non-bonded distance up to 2.5 A."""
    cell = 2.5
    grid = defaultdict(list)
    for k, a in enumerate(atoms):
        grid[(int(math.floor(a.x / cell)), int(math.floor(a.y / cell)), int(math.floor(a.z / cell)))].append(k)
    n, closest = 0, None
    for (gx, gy, gz), here in grid.items():
        near = [j for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
                for j in grid.get((gx + dx, gy + dy, gz + dz), [])]
        for i in here:
            for j in near:
                if j <= i or (i, j) in bonded:
                    continue
                a, b = atoms[i], atoms[j]
                d = math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2)
                if d < cell:
                    closest = d if closest is None else min(closest, d)
                    n += d < CLOSE
    return n, closest


def own_guess(path, src):
    """OpenBabel's mol2 of the input file itself, when it holds the input's atoms; else None.
    From a pdb's own CONECT records OpenBabel takes bond-order hints that a copy without them lacks."""
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return None
    try:
        g = molio.read(path, molio.MOL2)
    except (ValueError, IndexError, KeyError):
        return None
    if len(g.atoms) != len(src.atoms) or any(
            a.el != b.el and {a.el, b.el} - {"H", "D", "T"} or max(abs(a.x - b.x), abs(a.y - b.y), abs(a.z - b.z)) > 1e-3
            for a, b in zip(src.atoms, g.atoms)):
        return None
    return g


def finish(jd):
    with open(os.path.join(jd, "job.json"), encoding="utf-8") as f:
        spec = json.load(f)
    log = os.path.join(jd, "job.log")
    code = open(os.path.join(jd, "exit_code")).read().strip() if os.path.isfile(os.path.join(jd, "exit_code")) else "?"
    if code != "0":
        raise Fail(3, "OpenBabel failed (exit %s); log %s" % (code, log))
    out, mode = spec["output"], spec["mode"]
    fin = molio.BY_NAME.get(spec["from"]) if spec["from"] else None
    fout = molio.BY_NAME.get(spec["to"]) if spec["to"] else None
    count = molecules_written(log)
    if count is not None and count > 1:
        raise Fail(3, "OpenBabel read %d molecules or frames; choose one with --frame <n>; log %s" % (count, log))
    src = None
    if fin is not None:
        src = read_input(spec["input"], fin, spec["frame"], spec["fill"])
        if spec["template"]:
            src, _ = with_template(src, spec["template"])
    if mode == "minimize":
        rc = finish_minimize(spec, src, jd)
    elif mode == "guess" and fout is not None:
        guess = molio.read(os.path.join(jd, "guess.mol2"), molio.MOL2)
        own = own_guess(os.path.join(jd, "guess_own.mol2"), src)
        if own is not None and set(bond_key(own.bonds)) >= set(bond_key(src.bonds)):
            guess = own
        if len(guess.atoms) != len(src.atoms) or any(
                a.el != b.el and {a.el, b.el} - {"H", "D", "T"} or max(abs(a.x - b.x), abs(a.y - b.y), abs(a.z - b.z)) > 1e-3
                for a, b in zip(src.atoms, guess.atoms)):
            raise Fail(3, "OpenBabel changed the atoms while guessing bonds; log %s" % log)
        need = ["OpenBabel guessed the bonds and bond orders from the coordinates."]
        if "bonds" in src.carries:
            mine, theirs = bond_key(src.bonds), bond_key(guess.bonds)
            if set(mine) == set(theirs):
                src.bonds = [(i, j, theirs[(min(i, j), max(i, j))]) for i, j, _ in src.bonds]
                need = ["OpenBabel guessed the bond orders from the coordinates; its bonds are the input's."]
            else:
                pair = lambda k: "%s-%s" % tuple(src.atoms[m].id or m + 1 for m in k)
                gone, new = sorted(set(mine) - set(theirs)), sorted(set(theirs) - set(mine))
                need = ["OpenBabel guessed the bonds and bond orders from the coordinates, and its bonds replace the "
                        "input's: %d of the input's %d bonds are missing (%s) and %d are new (%s)."
                        % (len(gone), len(mine), " ".join(pair(k) for k in gone[:6]) or "none", len(new),
                           " ".join(pair(k) for k in new[:6]) or "none")]
                src.bonds = guess.bonds
        else:
            src.bonds = guess.bonds
        src.carries |= {"bonds", "orders"}
        rc = write_checked(src, out, fout, spec["padding"], route="openbabel", fin=fin, needs=need)
    else:
        rc = finish_other(spec, src, fin, fout, jd, log)
    shutil.rmtree(jd, ignore_errors=True)
    return rc


def finish_other(spec, src, fin, fout, jd, log):
    out = spec["output"]
    if not os.path.isfile(out) or os.path.getsize(out) == 0:
        if os.path.isfile(out):
            os.unlink(out)
        raise Fail(3, "OpenBabel wrote no output; log %s" % log)
    ref = src
    if ref is None:
        rp = os.path.join(jd, "reference.xyz")
        ref = molio.read(rp, molio.XYZ) if os.path.isfile(rp) and os.path.getsize(rp) else None
    back = None
    if fout is not None:
        back = read_input(out, fout, -1, False)
    else:
        bp = os.path.join(jd, "readback.xyz")
        if os.path.isfile(bp) and os.path.getsize(bp):
            back = molio.read(bp, molio.XYZ)
    verdict = "UNCHECKED"
    no_input_positions = molio.ext_of(spec["input"])[0] in NO_POSITIONS
    if ref is not None and back is not None and spec["ext"] not in NO_POSITIONS and not no_input_positions:
        bad = None
        if len(ref.atoms) != len(back.atoms):
            bad = "%d atoms in, %d out" % (len(ref.atoms), len(back.atoms))
        for k, (a, b) in enumerate(zip(ref.atoms, back.atoms), 1):
            if bad:
                break
            if a.el != b.el and {a.el, b.el} - {"H", "D", "T"}:
                bad = "atom %d is %s in, %s out" % (k, a.el, b.el)
            elif max(abs(a.x - b.x), abs(a.y - b.y), abs(a.z - b.z)) > 2e-3:
                bad = "atom %d moved" % k
        if bad:
            os.unlink(out)
            raise Fail(3, "OpenBabel's file does not keep the atoms (%s); nothing kept; log %s" % (bad, log))
        verdict = "PASS"
    need = []
    has_bonds = src is not None and "bonds" in src.carries
    if spec["ext"] in BONDED_OTHER | BONDED and src is not None and not has_bonds:
        need.append("OpenBabel guessed the bonds and bond orders from the coordinates.")
    shown = back if back is not None else (ref if ref is not None else None)
    print("ROUTE=openbabel")
    print("FROM=%s" % (fin.NAME if fin else "openbabel"))
    print("TO=%s" % (fout.NAME if fout else spec["ext"]))
    if shown is not None:
        print("ATOMS=%d" % len(shown.atoms))
    print("ORDER=%s" % ("kept: atom k of the output is atom k of the input" if verdict == "PASS"
                        else "not checked: the input has no 3D positions" if no_input_positions
                        else "not checked: this format cannot be read back"))
    if verdict == "PASS":
        print("KEPT=elements, positions")
    print("VERDICT=%s" % verdict)
    print("OUT=%s" % out)
    if need:
        print("STATE=NEEDS_DECISION")
        print("NEED: %s Check %s. | use it | discard it" % (" ".join(need), out))
        return 10
    print("STATE=DONE")
    return 0


def finish_minimize(spec, src, jd):
    out = spec["output"]
    new = molio.read(os.path.join(jd, "minimized.xyz"), molio.XYZ).atoms
    if len(new) != len(src.atoms) or any(a.el != b.el and {a.el, b.el} - {"H", "D", "T"} for a, b in zip(src.atoms, new)):
        raise Fail(3, "OpenBabel changed the atoms; log %s" % os.path.join(jd, "job.log"))
    bonded = {(min(i, j), max(i, j)) for i, j, _ in src.bonds}
    before, _ = close_pairs(src.atoms, bonded)
    after, closest = close_pairs(new, bonded)
    length = lambda at, i, j: math.sqrt((at[i].x - at[j].x) ** 2 + (at[i].y - at[j].y) ** 2 + (at[i].z - at[j].z) ** 2)
    moved = sorted(((abs(length(new, i, j) - length(src.atoms, i, j)), i, j) for i, j, _ in src.bonds), reverse=True)
    moved = [m for m in moved if m[0] > BOND_CHANGE]
    text = molio.fmt_mol2.replace_coords(molio.read_text(spec["input"]), [a.xyz for a in new])
    w = src.copy()
    for a, b in zip(w.atoms, new):
        a.x, a.y, a.z = b.x, b.y, b.z
    print("RELAX=UFF")
    print("CLOSE_PAIRS=%d (before %d, non-bonded atoms closer than %.1f A)" % (after, before, CLOSE))
    print("CLOSEST=%s" % ("%.2f A" % closest if closest is not None else "above 2.5 A"))
    print("BONDS_CHANGED=%d (length changed by more than %.1f A)" % (len(moved), BOND_CHANGE))
    for _, i, j in moved[:10]:
        print("  %s%d-%s%d %.2f -> %.2f A" % (src.atoms[i].el, src.atoms[i].id, src.atoms[j].el, src.atoms[j].id,
                                             length(src.atoms, i, j), length(new, i, j)))
    need = []
    if after or moved:
        need.append("UFF left %d overlapping pairs and changed %d bond lengths by more than %.1f A. A wrong bond "
                    "label in the input, such as 'am' between aromatic atoms, changes bond lengths."
                    % (after, len(moved), BOND_CHANGE))
    return write_checked(src, out, molio.MOL2, spec["padding"], route="openbabel", fin=molio.MOL2, needs=need,
                         text=text, written=w, changes=["positions minimized with UFF"])


def status(out):
    jd = job_dir(out)
    if not os.path.isdir(jd):
        print("STATE=DONE" if os.path.isfile(out) else "STATE=NO_SUCH_JOB")
        return 0 if os.path.isfile(out) else 2
    if not os.path.isfile(os.path.join(jd, "exit_code")):
        jid_file = os.path.join(jd, "job_id")
        jid = open(jid_file).read().strip() if os.path.isfile(jid_file) else ""
        queued = jid and subprocess.run(["squeue", "-h", "-j", jid], stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, universal_newlines=True).stdout.strip()
        if queued:
            print("STATE=RUNNING")
            print("JOB=%s" % jid)
            return 0
        raise Fail(3, "job %s ended without finishing; log %s" % (jid, os.path.join(jd, "job.log")))
    return finish(jd)


# ---------------- the formats table ----------------

def formats():
    print("%-16s %-26s %-5s %-5s %s" % ("format", "extensions", "read", "write", "holds besides elements and positions"))
    for f in molio.FORMATS:
        holds = ", ".join(FIELD_NAMES[k] for k in FIELD_ORDER if k in f.CARRIES) or "-"
        print("%-16s %-26s %-5s %-5s %s" % (f.NAME, " ".join("." + e for e in f.EXTS), "yes",
                                            "yes" if f.write else "no", holds))
    print("names: POSCAR*, CONTCAR* are poscar; data.* is data; dump.* is dump; a .gz file is read and written compressed")
    print("every other format: OpenBabel")
    return 0


# ---------------- main ----------------

def convert(args):
    inp, out = args.input, args.output
    if not os.path.isfile(inp):
        raise Fail(2, "input not found: %s" % inp)
    if os.path.abspath(inp) == os.path.abspath(out):
        raise Fail(2, "input and output are the same file")
    try:
        fin = molio.for_read(inp, args.from_fmt)
        fout = molio.for_write(out, args.to_fmt)
    except KeyError as e:
        raise Fail(2, "unknown format name %s; convert.py formats lists them" % e)
    if not molio.ext_of(out)[0] and not fout and not args.to_fmt:
        raise Fail(2, "the output needs an extension that names the format, or --to")
    if args.template and not os.path.isfile(args.template):
        raise Fail(2, "template not found: %s" % args.template)
    if args.minimize:
        if fin is not molio.MOL2 or fout is not molio.MOL2:
            raise Fail(2, "--minimize takes a .mol2 and writes a .mol2")
        read_input(inp, fin, args.frame, False)
        return start_openbabel("minimize", args, fin, fout, None)
    if fin is None:
        if args.template:
            raise Fail(2, "--template needs an input in a built-in format; convert %s to .xyz first" % inp)
        return start_openbabel("convert", args, None, fout, None)
    src = read_input(inp, fin, args.frame, args.fill_cell)
    ft = None
    if args.template:
        src, ft = with_template(src, args.template)
    lacking = [n.split(": ", 1)[1] for n in src.notes if n.startswith("NEED_TEMPLATE")]
    if lacking:
        raise Fail(2, "%s; give --template <file with the same atoms in the same order>" % lacking[0])
    if fin is molio.Data and fout is molio.Data and not args.template:
        raise Fail(2, "a LAMMPS data file is rewritten only with --template: rewriting it would drop its force field")
    if args.bonds == "none":
        src.bonds = []
        src.carries -= {"bonds", "orders"}
    guess = args.bonds == "guess" or (args.bonds == "auto" and fout is not None and fout.NAME in BONDED
                                      and "bonds" not in src.carries and len(src.atoms) > 1 and not args.template)
    if guess:
        return start_openbabel("guess", args, fin, fout, src)
    if fout is None:
        return start_openbabel("convert", args, fin, None, src)
    if ft is not None:
        text, w, changes = template_text(src, ft, args.template, fout, args.padding)
        if text is not None:
            return write_checked(src, out, fout, args.padding, fin=fin, text=text, written=w, changes=changes)
    return write_checked(src, out, fout, args.padding, fin=fin)


def main(argv):
    if argv[:1] == ["formats"]:
        return formats()
    if argv[:1] == ["status"]:
        if len(argv) != 2:
            print(__doc__.strip(), file=sys.stderr)
            return 2
        try:
            return status(argv[1])
        except Fail as e:
            print("STATE=FAILED")
            print("ERROR: %s" % e, file=sys.stderr)
            return e.code
    ap = argparse.ArgumentParser(allow_abbrev=False, add_help=True, usage=__doc__)
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--frame", type=int, default=-1)
    ap.add_argument("--template")
    ap.add_argument("--bonds", choices=("auto", "guess", "none"), default="auto")
    ap.add_argument("--minimize", action="store_true")
    ap.add_argument("--fill-cell", action="store_true")
    ap.add_argument("--padding", type=float, default=20.0)
    ap.add_argument("--from", dest="from_fmt")
    ap.add_argument("--to", dest="to_fmt")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    if args.frame == 0 or args.frame < -1:
        print("STATE=FAILED")
        print("ERROR: --frame counts from 1", file=sys.stderr)
        return 2
    try:
        return convert(args)
    except Fail as e:
        print("STATE=FAILED")
        print("ERROR: %s" % e, file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
