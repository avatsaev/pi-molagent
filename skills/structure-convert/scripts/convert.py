#!/usr/bin/env python3
"""convert.py -- convert a molecular structure file to another format.

  convert.py <input> <output>    convert; the extensions name the formats
  convert.py status <output>     state of a conversion that runs as a job

Built in (instant, standard library): .mol2 or LAMMPS .data/.lmp to .mol2, .xyz,
.pdb, .data or .lmp. Every other pair goes through OpenBabel in a batch job.
Atoms keep their order. Each result is read back and checked against the input.

Prints KEY=value lines. Exit 0 done or submitted, 2 usage error, 3 conversion
failed, 4 missing molagent.json key, 10 NEED (the user confirms guessed bonds).
Stdlib only.
"""

import os
import re
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(PKG, "lib"))
sys.path.insert(0, os.path.join(PKG, "skills", "wrap-unwrap", "scripts"))
import io_mol2  # noqa: E402
import io_pdb  # noqa: E402
import io_xyz  # noqa: E402

ELEMENT_MASS = {
    "H": 1.008, "C": 12.011, "N": 14.007, "O": 15.999, "F": 18.998,
    "P": 30.974, "S": 32.067, "Cl": 35.453, "Br": 79.904, "I": 126.904,
    "Si": 28.086, "B": 10.811,
}
READ = {"mol2", "data", "lmp"}
WRITE = {"mol2", "xyz", "pdb", "data", "lmp"}
WITH_BOND_ORDERS = {"mol2", "ml2", "sdf", "sd", "mol", "mdl", "cml", "mrv"}
TOL = {"mol2": 1e-3, "xyz": 1e-6, "pdb": 1e-3, "data": 1e-3, "lmp": 1e-3}


class Fail(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def ext_of(path):
    return os.path.splitext(path)[1].lower().lstrip(".")


def element_of(label):
    """Element from a SYBYL type (C.ar), an atom name (Cl1) or a symbol."""
    s = (label or "").split(".")[0]
    if s[:2].capitalize() in ELEMENT_MASS:
        return s[:2].capitalize()
    return s[:1].upper() or "X"


# ---------------- readers: one schema for every format ----------------
# {"title": str, "atoms": [{"id", "name", "el", "type", "x", "y", "z", "resid", "resname", "q"}],
#  "bonds": [(id_a, id_b, order)]}

def read_mol2(path):
    d = io_mol2.read_mol2(path)
    head = [ln for ln in d["raw_sections"].get("MOLECULE", []) if ln.strip()]
    atoms = [{"id": a["id"], "name": a["name"], "el": element_of(a["type"]), "type": a["type"],
              "x": a["x"], "y": a["y"], "z": a["z"], "resid": a["subst_id"],
              "resname": a["subst_name"], "q": a["q"]} for a in d["atoms"]]
    ids = [a["id"] for a in d["atoms"]]
    bonds = [(ids[b["i"]], ids[b["j"]], b["type"]) for b in d["bonds"]]
    return {"title": head[0].strip() if head else "molecule", "atoms": atoms, "bonds": bonds}


def section(lines, name):
    """Rows of a LAMMPS data section, comments kept, until the next header."""
    out, inside = [], False
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        if s.split("#")[0].strip() == name:
            inside = True
            continue
        if inside:
            if s[0].isalpha():
                break
            out.append(s)
    return out


def read_data(path):
    lines = open(path, encoding="utf-8").read().split("\n")
    elem = {}
    for s in section(lines, "Masses"):
        body, _, comment = s.partition("#")
        p = body.split()
        el = element_of(comment.split()[0]) if comment.split() else None
        if el not in ELEMENT_MASS:
            el = next((e for e, m in ELEMENT_MASS.items() if abs(float(p[1]) - m) < 0.1), "X")
        elem[int(p[0])] = el
    atoms = []
    for s in section(lines, "Atoms"):
        p = s.split("#")[0].split()
        el = elem.get(int(p[2]), "X")
        atoms.append({"id": int(p[0]), "name": el, "el": el, "type": el, "resid": int(p[1]),
                      "resname": "MOL", "q": float(p[3]),
                      "x": float(p[4]), "y": float(p[5]), "z": float(p[6])})
    bonds = [(int(p[2]), int(p[3]), "un") for p in (s.split("#")[0].split() for s in section(lines, "Bonds"))]
    return {"title": lines[0].strip() or "molecule", "atoms": atoms, "bonds": bonds}


def read_xyz(path):
    d = io_xyz.read_xyz(path)
    atoms = [{"id": i + 1, "el": element_of(e), "x": c[0], "y": c[1], "z": c[2]}
             for i, (e, c) in enumerate(zip(d["elements"], d["coords"]))]
    return {"title": d["comment"], "atoms": atoms, "bonds": []}


def read_pdb(path):
    d = io_pdb.read_pdb(path)
    ids = [a["serial"] for a in d["atoms"]]
    atoms = [{"id": a["serial"], "el": element_of(a["element"]), "x": a["x"], "y": a["y"], "z": a["z"]}
             for a in d["atoms"]]
    return {"title": "molecule", "atoms": atoms, "bonds": [(ids[i], ids[j], "un") for i, j in d["bonds"]]}


READERS = {"mol2": read_mol2, "data": read_data, "lmp": read_data, "xyz": read_xyz, "pdb": read_pdb}


# ---------------- writers ----------------

def write_mol2(m, path):
    with open(path, "w", encoding="utf-8") as f:
        f.write("@<TRIPOS>MOLECULE\n%s\n %d %d 0 0 0\nSMALL\nUSER_CHARGES\n\n@<TRIPOS>ATOM\n"
                % (m["title"], len(m["atoms"]), len(m["bonds"])))
        for a in m["atoms"]:
            f.write("%6d %-6s %10.4f %10.4f %10.4f %-8s %3d %-4s %10.4f\n" % (
                a["id"], a["name"], a["x"], a["y"], a["z"], a["type"], a["resid"], a["resname"], a["q"]))
        f.write("@<TRIPOS>BOND\n")
        for k, (i, j, order) in enumerate(m["bonds"], 1):
            f.write(" %6d %6d %6d %s\n" % (k, i, j, order))


def write_xyz(m, path):
    io_xyz.write_xyz({"elements": [a["el"] for a in m["atoms"]], "comment": m["title"],
                      "coords": [[a["x"], a["y"], a["z"]] for a in m["atoms"]]}, path)


def write_pdb(m, path):
    atoms = [{"serial": a["id"], "name": a["name"] if len(a["name"]) <= 4 else a["el"],
              "resname": a["resname"], "chain": "A", "resseq": a["resid"], "element": a["el"]}
             for a in m["atoms"]]
    idx = {a["id"]: k for k, a in enumerate(m["atoms"])}
    io_pdb.write_pdb({"atoms": atoms, "serial_to_idx": idx, "bonds": [(idx[i], idx[j]) for i, j, _ in m["bonds"]],
                      "coords": [[a["x"], a["y"], a["z"]] for a in m["atoms"]]}, path)


def write_data(m, path, padding=20.0):
    """LAMMPS atom_style full, atoms and bonds only: one atom type per element,
    one bond type per element pair, box = atoms + padding on each side."""
    els = list(dict.fromkeys(a["el"] for a in m["atoms"]))
    tid = {e: k for k, e in enumerate(els, 1)}
    el_of = {a["id"]: a["el"] for a in m["atoms"]}
    pairs = list(dict.fromkeys(tuple(sorted((tid[el_of[i]], tid[el_of[j]]))) for i, j, _ in m["bonds"]))
    bid = {p: k for k, p in enumerate(pairs, 1)}
    with open(path, "w", encoding="utf-8") as f:
        f.write("LAMMPS data file  (%s)\n\n %d atoms\n %d bonds\n\n %d atom types\n %d bond types\n\n"
                % (m["title"], len(m["atoms"]), len(m["bonds"]), len(els), len(pairs)))
        for ax, lo, hi in (("x", "xlo", "xhi"), ("y", "ylo", "yhi"), ("z", "zlo", "zhi")):
            v = [a[ax] for a in m["atoms"]]
            f.write(" %.6f %.6f %s %s\n" % (min(v) - padding, max(v) + padding, lo, hi))
        f.write("\nMasses\n\n")
        for e in els:
            f.write(" %d %.4f # %s\n" % (tid[e], ELEMENT_MASS.get(e, 12.0), e))
        f.write("\nAtoms # full\n\n")
        for a in m["atoms"]:
            f.write(" %d %d %d %.4f %.4f %.4f %.4f\n" % (a["id"], a["resid"], tid[a["el"]], a["q"], a["x"], a["y"], a["z"]))
        f.write("\nBonds\n\n")
        for k, (i, j, _) in enumerate(m["bonds"], 1):
            f.write(" %d %d %d %d\n" % (k, bid[tuple(sorted((tid[el_of[i]], tid[el_of[j]])))], i, j))


WRITERS = {"mol2": write_mol2, "xyz": write_xyz, "pdb": write_pdb, "data": write_data, "lmp": write_data}


# ---------------- check: the output against the input ----------------

def compare(src, dst, fmt):
    """Atoms (count, order, element, position) and, where both carry them, bonds."""
    a, b = src["atoms"], dst["atoms"]
    if len(a) != len(b):
        return "atom count %d in, %d out" % (len(a), len(b))
    for x, y in zip(a, b):
        if x["el"] != y["el"]:
            return "atom %d is %s in, %s out" % (x["id"], x["el"], y["el"])
        if max(abs(x[k] - y[k]) for k in "xyz") > TOL.get(fmt, 1e-3):
            return "atom %d moved" % x["id"]
    if src["bonds"] and dst["bonds"] is not None and fmt != "xyz":
        key = lambda bonds: sorted(tuple(sorted((i, j))) for i, j, _ in bonds)
        if key(src["bonds"]) != key(dst["bonds"]):
            return "bonds differ: %d in, %d out" % (len(src["bonds"]), len(dst["bonds"]))
    return None


def builtin(inp, out, fi, fo):
    src = READERS[fi](inp)
    if any(a["el"] == "X" for a in src["atoms"]):
        raise Fail(3, "an atom type has no element: give each Masses line a '# <element>' comment")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    WRITERS[fo](src, out)
    bad = compare(src, READERS[fo](out), fo)
    if bad:
        os.unlink(out)
        raise Fail(3, "the written file does not match the input (%s); nothing kept" % bad)
    print("ROUTE=builtin")
    print("ATOMS=%d BONDS=%d" % (len(src["atoms"]), 0 if fo == "xyz" else len(src["bonds"])))
    if fi in ("data", "lmp") and fo == "mol2":
        print("BOND_ORDERS=unknown")
    print("VERDICT=PASS")
    print("STATE=DONE")
    print("OUT=%s" % os.path.abspath(out))
    return 0


# ---------------- OpenBabel, as a batch job ----------------

def job_dir(out):
    return os.path.join(os.path.dirname(os.path.abspath(out)), ".%s.convert" % os.path.basename(out))


def submit(inp, out):
    import molagent_config as mc
    try:
        lg, sl = mc.ligpargen_cfg(), mc.slurm_defaults()
    except RuntimeError as e:
        raise Fail(4, str(e))
    for key, val in (("ligpargen.conda_profile", lg.get("conda_profile")), ("ligpargen.conda_env", lg.get("conda_env")),
                     ("runner.slurm.account", sl["account"])):
        if not val:
            raise Fail(4, "molagent.json key %s is not set: OpenBabel conversions need it" % key)
    jd = job_dir(out)
    os.makedirs(jd, exist_ok=True)
    q = shlex.quote
    lines = ["#!/bin/bash", "#SBATCH --job-name=convert", "#SBATCH --nodes=1", "#SBATCH --ntasks=1",
             "#SBATCH --mem=2gb", "#SBATCH --time=00:15:00",
             "#SBATCH --account=%s" % sl["account"], "#SBATCH --partition=%s" % sl["default_partition"]]
    if sl["qos"]:
        lines.append("#SBATCH --qos=%s" % sl["qos"])
    lines += ["#SBATCH --output=%s" % os.path.join(jd, "job.log"),
              "source %s && conda activate %s || { echo 'conda activate failed'; echo 3 > %s; exit 3; }"
              % (q(lg["conda_profile"]), q(lg["conda_env"]), q(os.path.join(jd, "exit_code"))),
              "obabel %s -O %s" % (q(os.path.abspath(inp)), q(os.path.abspath(out))),
              "echo $? > %s" % q(os.path.join(jd, "exit_code"))]
    script = os.path.join(jd, "job.sh")
    with open(script, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    with open(os.path.join(jd, "input"), "w", encoding="utf-8") as f:
        f.write(os.path.abspath(inp) + "\n")
    r = subprocess.run([sl["submitter"], "--parsable", script], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    m = re.match(r"^(\d+)", r.stdout.strip())
    if r.returncode != 0 or not m:
        raise Fail(3, "submission failed: %s" % r.stdout.strip())
    with open(os.path.join(jd, "job_id"), "w", encoding="utf-8") as f:
        f.write(m.group(1) + "\n")
    print("ROUTE=openbabel")
    print("STATE=SUBMITTED")
    print("JOB=%s" % m.group(1))
    print("NEXT=python3 %s status %s" % (os.path.abspath(__file__), os.path.abspath(out)))
    return 0


def status(out):
    jd = job_dir(out)
    if not os.path.isdir(jd):
        print("STATE=DONE" if os.path.isfile(out) else "STATE=NO_SUCH_JOB")
        return 0 if os.path.isfile(out) else 2
    read = lambda name: open(os.path.join(jd, name), encoding="utf-8").read().strip()
    log = os.path.join(jd, "job.log")
    if not os.path.isfile(os.path.join(jd, "exit_code")):
        jid = read("job_id")
        queued = subprocess.run(["squeue", "-h", "-j", jid], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, universal_newlines=True).stdout.strip()
        if queued:
            print("STATE=RUNNING")
            print("JOB=%s" % jid)
            return 0
        raise Fail(3, "job %s ended without finishing; log %s" % (jid, log))
    if read("exit_code") != "0" or not os.path.isfile(out) or os.path.getsize(out) == 0:
        raise Fail(3, "OpenBabel failed; log %s" % log)
    inp = read("input")
    fi, fo = ext_of(inp), ext_of(out)
    count = re.search(r"(\d+) molecules? converted", open(log, encoding="utf-8", errors="replace").read())
    if count and count.group(1) != "1":
        raise Fail(3, "OpenBabel wrote %s molecules; one is expected; log %s" % (count.group(1), log))
    if fi in READERS and fo in READERS:
        bad = compare(READERS[fi](inp), READERS[fo](out), fo)
        if bad:
            raise Fail(3, "the written file does not match the input (%s); log %s" % (bad, log))
    for name in ("job.sh", "job.log", "exit_code", "job_id", "input"):
        os.unlink(os.path.join(jd, name))
    os.rmdir(jd)
    print("ROUTE=openbabel")
    print("VERDICT=PASS" if fi in READERS and fo in READERS else "VERDICT=UNCHECKED")
    print("OUT=%s" % os.path.abspath(out))
    if fo in WITH_BOND_ORDERS and fi not in WITH_BOND_ORDERS:
        print("STATE=NEEDS_DECISION")
        print("NEED: OpenBabel guessed the bond orders of %s from the coordinates, and the bonds "
              "too where %s lists none. Check them in a viewer. | use it | discard it"
              % (os.path.abspath(out), os.path.basename(inp)))
        return 10
    print("STATE=DONE")
    return 0


def main(argv):
    if len(argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        if argv[0] == "status":
            return status(argv[1])
        inp, out = argv
        fi, fo = ext_of(inp), ext_of(out)
        if not os.path.isfile(inp):
            raise Fail(2, "input not found: %s" % inp)
        if not fi or not fo:
            raise Fail(2, "both files need an extension that names the format")
        if os.path.abspath(inp) == os.path.abspath(out):
            raise Fail(2, "input and output are the same file")
        if fi in READ and fo in WRITE:
            return builtin(inp, out, fi, fo)
        if fo in ("data", "lmp"):
            raise Fail(2, "convert to .mol2 first, then convert that .mol2 to .%s" % fo)
        return submit(inp, out)
    except Fail as e:
        print("STATE=FAILED")
        print("ERROR: %s" % e, file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
