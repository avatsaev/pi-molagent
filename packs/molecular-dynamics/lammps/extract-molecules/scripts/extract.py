#!/usr/bin/env python3
"""Extract molecules from a LAMMPS atom_style full data file, read and written with structure-convert's
molio.lammps_full.

Usage:
    python3 extract.py list <input.data>
    python3 extract.py <input.data> -m M1,M2,... -o <output.data> [--keep-original-ids] [--net-charge Q]
                       [--min-h-charge X]
    python3 extract.py check <input.data> <output.data> -m M1,M2,... --lammps-input <in.lmp> --dir <check_dir>

list: each run of consecutive molecule ids with the same atom count and formula (count, atoms each, formula,
charge), then the atom total against the header, image flags, a Velocities section and a tilted box.

extract (the default command):
    - The chosen atoms are renumbered molecule by molecule: the first molecule of -m becomes atoms 1..N1,
      the second N1+1..N1+N2, in the order of -m; inside a molecule, in the order of the input atom ids.
      Molecule ids become 1..K in the order of -m. Each id once in -m.
    - Bonds, angles, dihedrals and impropers whose atoms are all chosen are kept, renumbered from 1, their
      atom ids remapped; Velocities of the chosen atoms are kept, their ids remapped.
    - Every other line of the input is kept as read: title, type counts, box and tilt, Type Labels, Masses
      and every Coeffs section; atom comments kept; image flags as read (0 0 0 for an input without).
    - Charges, positions and box are the input's numbers exactly.
    --keep-original-ids: atoms, molecules and terms keep their input ids (only the filter runs).
    --net-charge Q: the whole-number charge the selection is meant to carry (default 0; only after the user
    confirmed it). --min-h-charge X: the lowest H charge the user confirmed as intended.
    The output goes through the charge gate (lib/check_charges.py). Exit 0 = PASS, 3 = FAIL (output renamed
    <output>.QUARANTINE), 10 = NEED (ask the user each NEED question, then re-run with the option it names).

check: LAMMPS's own extraction against the output. In <check_dir>, in.lammps.lmp reads <input> and deletes
every molecule not in -m (delete_atoms, with their bonded terms); in.output.lmp reads <output>. Both take the
units, atom_style, boundary, style, pair_modify, special_bonds and kspace lines of <in.lmp>, and run 0. The
two run in one batch job (runner.mode slurm) or in the shell (local), with binaries.lammps and
binaries.lammps_module. Prints each energy term of both and ENERGY CHECK: MATCH (exit 0), when each term
agrees within 1e-6 of its size, or ENERGY CHECK: DIFFER (exit 1); exit 3 when LAMMPS gave no energy, 4 when
binaries.lammps is not set.
"""
import argparse
import os
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
sys.path.insert(0, str(skill_dir("structure-convert") / "scripts"))
from check_charges import gate  # noqa: E402
from molio import elements, lammps_full  # noqa: E402

TOPOLOGY = ("Bonds", "Angles", "Dihedrals", "Impropers")
TERMS = ("pe", "ebond", "eangle", "edihed", "eimp", "evdwl", "ecoul", "elong")


def mol_ids(text, ap):
    try:
        ids = [int(x.strip()) for x in text.split(",")]
    except ValueError:
        ap.error(f"-m takes molecule ids, comma-separated: {text}")
    if len(set(ids)) != len(ids):
        ap.error(f"-m lists a molecule id more than once: {text}")
    return ids


# ---------------------------------------------------------------- list

def formula(counts):
    """Hill order: C, H, then the others alphabetically."""
    first = ["C", "H"] if "C" in counts else []
    keys = first + sorted(k for k in counts if k not in first)
    return "".join(f"{k}{counts[k] if counts[k] > 1 else ''}" for k in keys if k in counts)


def list_main(argv):
    if len(argv) != 1:
        print("usage: extract.py list <input.data>", file=sys.stderr)
        return 2
    d = lammps_full.read(argv[0])
    el = {}
    for t, rest in d.coeffs("Masses"):
        try:
            el[t] = elements.from_mass(float(rest.split("#")[0].split()[0]))[0] or "X"
        except (ValueError, IndexError):
            el[t] = "X"
    mols = {}
    for a in d.atoms:
        m = mols.setdefault(a.mol, [Counter(), 0.0, 0])
        m[0][el.get(a.type, "X")] += 1
        m[1] += a.q
        m[2] += 1
    run = None
    for mid in sorted(mols) + [None]:
        key = None if mid is None else (mols[mid][2], formula(mols[mid][0]))
        if run and key == run["key"] and mid == run["last"] + 1:
            run["last"] = mid
            run["q"].append(mols[mid][1])
            continue
        if run:
            lo, hi = (round(v, 4) + 0.0 for v in (min(run["q"]), max(run["q"])))     # + 0.0: no -0.0000
            q = f"{lo:+.4f} e each" if lo == hi else f"{lo:+.4f} to {hi:+.4f} e"
            n = run["last"] - run["first"] + 1
            print(f"mols {run['first']}-{run['last']}: {n} x {run['key'][0]} atoms, {run['key'][1]}, {q}")
        run = None if mid is None else {"key": key, "first": mid, "last": mid, "q": [mols[mid][1]]}
    flags = sum(a.img is not None for a in d.atoms)
    img = ("image flags" if flags == len(d.atoms) else "no image flags" if not flags
           else f"image flags on {flags} of {len(d.atoms)} atoms")
    print(f"atoms {len(d.atoms)} of {d.header.get('atoms', 0)} in the header, {img}"
          + (", Velocities section" if d.lines("Velocities") else ", no Velocities section")
          + (", tilted box" if d.is_triclinic() else ""))
    return 0


# ---------------------------------------------------------------- extract

def extract(d, select, keep_original_ids=False):
    """A DataFile with the molecules of `select` only."""
    sel = set(select)
    by_mol = {}
    for a in d.atoms:
        if a.mol in sel:
            by_mol.setdefault(a.mol, []).append(a)
    if not by_mol:
        raise ValueError(f"no atoms found with mol_id in {select}")
    out = lammps_full.DataFile()
    out.title = d.title or "extracted"
    out.header = {k: v for k, v in d.header.items() if k.endswith(" types")}
    out.box = dict(d.box)
    out.atoms_comment = d.atoms_comment
    for name in d.order:
        if name not in ("Atoms", "Velocities") + TOPOLOGY:
            out.sections[name] = d.sections[name]
            out.order.append(name)
    remap = {}
    for k, old_mol in enumerate(select, 1):
        if old_mol not in by_mol:
            raise ValueError(f"selected mol_id {old_mol} has no atoms")
        for a in sorted(by_mol[old_mol], key=lambda a: a.id):
            new_id = a.id if keep_original_ids else len(remap) + 1
            remap[a.id] = new_id
            out.atoms.append(lammps_full.Atom(new_id, a.mol if keep_original_ids else k, a.type, a.q, a.x, a.y, a.z,
                                              a.img if a.img is not None else (0, 0, 0), a.comment))
    for name in TOPOLOGY:
        kept = [(rid, t, ids, c) for rid, t, ids, c in d.rows(name) if all(i in remap for i in ids)]
        rows = [(rid if keep_original_ids else n, t, [remap[i] for i in ids], c)
                for n, (rid, t, ids, c) in enumerate(kept, 1)]
        if rows:
            out.set_rows(name, rows)
            out.sections[name] = (d.sections[name][0], out.sections[name][1])
    vel = []
    for ln in d.lines("Velocities"):
        p = ln.split()
        if p and int(p[0]) in remap:
            vel.append(" ".join([str(remap[int(p[0])])] + p[1:]))
    if vel:
        out.sections["Velocities"] = (d.sections["Velocities"][0], vel)
        out.order.append("Velocities")
    return out


def extract_main(argv):
    ap = argparse.ArgumentParser(allow_abbrev=False, prog="extract.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", help="input LAMMPS data file")
    ap.add_argument("-m", "--mols", required=True, help="comma-separated mol IDs to extract (e.g. 2,3,6,7,10)")
    ap.add_argument("-o", "--output", required=True, help="output LAMMPS data file")
    ap.add_argument("--keep-original-ids", action="store_true",
                    help="preserve original atom/mol IDs (default: renumber molecule by molecule 1..N)")
    ap.add_argument("--net-charge", type=int, default=0,
                    help="whole-number charge the selection is meant to carry (default 0; only after the user "
                         "confirmed it)")
    ap.add_argument("--min-h-charge", type=float, default=None,
                    help="the lowest H charge the user confirmed as intended (only after the NEED question that names it)")
    args = ap.parse_args(argv)
    select = mol_ids(args.mols, ap)
    if os.path.exists(args.output) and os.path.exists(args.input) and os.path.samefile(args.input, args.output):
        ap.error(f"-o names the input file: {args.output}")
    out = extract(lammps_full.read(args.input), select, keep_original_ids=args.keep_original_ids)
    lammps_full.write(out, args.output)
    n = {name: len(out.rows(name)) for name in TOPOLOGY}
    print(f"EXTRACT done: {args.input} -> {args.output}")
    print(f"  selected mols: {select} ({len(select)} mols)")
    print(f"  atoms: {len(out.atoms)}  bonds: {n['Bonds']}  angles: {n['Angles']}  dihedrals: {n['Dihedrals']}  "
          f"impropers: {n['Impropers']}")
    if args.keep_original_ids:
        ids = sorted(a.id for a in out.atoms)
        print(f"  atom id range: [{ids[0]}, {ids[-1]}]  mol ids: {sorted(set(a.mol for a in out.atoms))}")
    else:
        print(f"  renumbered: atoms 1..{len(out.atoms)}, mols 1..{len(select)}")
    return gate(args.output, args.net_charge, min_h_charge=args.min_h_charge)


# ---------------------------------------------------------------- check

SETUP = ("units", "atom_style", "boundary", "dimension", "newton", "pair_style", "pair_modify", "bond_style",
         "angle_style", "dihedral_style", "improper_style", "special_bonds", "dielectric")
AFTER_READ = ("kspace_style", "kspace_modify")


def ranges(ids):
    """LAMMPS group ids: runs of consecutive ids as a:b."""
    s, out, i = sorted(ids), [], 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and s[j + 1] == s[j] + 1:
            j += 1
        out.append(str(s[i]) if i == j else f"{s[i]}:{s[j]}")
        i = j + 1
    return " ".join(out)


def energies(log):
    """The thermo values of run 0, by term; None when the log has none."""
    text = Path(log).read_text(errors="replace") if Path(log).is_file() else ""
    m = re.search(r"^\s*Step\s+PotEng\s+E_bond.*\n\s*0\s+(.+)$", text, re.M)
    return dict(zip(TERMS, (float(v) for v in m.group(1).split()))) if m else None


def check_main(argv):
    ap = argparse.ArgumentParser(allow_abbrev=False, prog="extract.py check")
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("-m", "--mols", required=True)
    ap.add_argument("--lammps-input", required=True, help="the LAMMPS input of the production run")
    ap.add_argument("--dir", required=True, help="an empty folder for the check's files")
    args = ap.parse_args(argv)
    select = mol_ids(args.mols, ap)
    import molagent_config as mc
    import molagent_runner as mr
    b = mc.config().get("binaries") or {}
    lmp = b.get("lammps") or b.get("lammps_fallback")
    if not lmp:
        print("ERROR: set binaries.lammps in molagent.json")
        return 4
    setup, after = [], []
    for ln in Path(args.lammps_input).read_text().split("\n"):
        w = ln.split("#")[0].split()
        if w and w[0] in SETUP:
            setup.append(" ".join(w))
        elif w and w[0] in AFTER_READ:
            after.append(" ".join(w))
    tail = after + ["thermo_style custom step " + " ".join(TERMS), "thermo_modify format float %.12g", "run 0"]
    cd = Path(args.dir).resolve()
    cd.mkdir(parents=True, exist_ok=True)
    (cd / "in.lammps.lmp").write_text("\n".join(
        setup + [f"read_data {Path(args.input).resolve()}", f"group keep molecule {ranges(select)}",
                 "group drop subtract all keep", "delete_atoms group drop bond yes"] + tail) + "\n")
    (cd / "in.output.lmp").write_text("\n".join(setup + [f"read_data {Path(args.output).resolve()}"] + tail) + "\n")
    job = ["#!/bin/bash"]
    if mc.runner_mode() == "slurm":
        sl = mc.slurm_defaults()
        job += ["#SBATCH --job-name=extract-check", "#SBATCH --nodes=1", "#SBATCH --ntasks=1",
                "#SBATCH --time=00:30:00", f"#SBATCH --output={cd / 'job.out'}"]
        job += [f"#SBATCH --{o}={sl[k]}" for k, o in (("account", "account"), ("default_partition", "partition"),
                                                       ("qos", "qos")) if sl.get(k)]
    job += [f"cd {cd}"] + ([f"module load {b['lammps_module']}"] if b.get("lammps_module") else [])
    job += [f"{lmp} -in in.{t}.lmp -log log.{t}.lammps > screen.{t}.txt 2>&1" for t in ("lammps", "output")]
    (cd / "job.sh").write_text("\n".join(job) + "\n")
    try:
        if mc.runner_mode() == "slurm":
            mr.submit_slurm(cd / "job.sh", ["--wait"])
        else:
            mr.run_local(["bash", str(cd / "job.sh")], cwd=cd)
    except Exception as e:      # a failed job still leaves its logs to read
        print(f"  job: {type(e).__name__}: {e}")
    e1, e2 = energies(cd / "log.lammps.lammps"), energies(cd / "log.output.lammps")
    if e1 is None or e2 is None:
        t = "lammps" if e1 is None else "output"
        print(f"ERROR: LAMMPS gave no energy; see {cd / f'log.{t}.lammps'} and {cd / f'screen.{t}.txt'}")
        return 3
    same = True
    for t in TERMS:
        ok = abs(e1[t] - e2[t]) <= 1e-6 * max(1.0, abs(e1[t]))
        same &= ok
        print(f"  {t:7s} LAMMPS {e1[t]:.12g}  output {e2[t]:.12g}  {'ok' if ok else 'DIFFER'}")
    print(f"ENERGY CHECK: {'MATCH' if same else 'DIFFER'}")
    return 0 if same else 1


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["list"]:
        return list_main(argv[1:])
    if argv[:1] == ["check"]:
        return check_main(argv[1:])
    return extract_main(argv)


if __name__ == "__main__":
    sys.exit(main())
