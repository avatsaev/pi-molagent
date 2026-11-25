#!/usr/bin/env python3
"""20_split_units.py — turn one oligomer Gaussian log into three monomer-indexed
CM5 charge sets (interior, head-terminal, tail-terminal) plus a JSON sidecar.

Reuses dft-charges/scripts/02_extract_cm5.py unchanged for the CM5 extraction;
this script only does the per-unit split, the monomer-index mapping and the
normalization.

Mapping logic, taken from polymer-builder/scripts/build_polymer.py:
  - it iterates the monomer atoms in file order for every copy, assigning
    sequential ids, and afterwards deletes the junction hydrogens:
        exit-H of copies 0..n-2  and  entry-H of copies 1..n-1
  - with --regio ht every flips[k] is False, so entry_H == head_H and
    exit_H == tail_H for every copy. Therefore:
        unit 1      keeps HEAD-H, loses TAIL-H          -> N-1 atoms
        units 2..n-1 lose both                          -> N-2 atoms
        unit n      keeps TAIL-H, loses HEAD-H          -> N-1 atoms
  - within a unit the surviving atoms stay in monomer file order, so zipping the
    unit's atoms against the surviving monomer ids in order is exact. Every pair
    is element-checked; a single mismatch aborts.

Normalization (dft-charges-v2 Defaults):
  interior  -> sum exactly 0
  head+tail -> sum exactly 0 JOINTLY, by shifting every atom of both sets by the
               same per-atom amount, so the genuine head/tail difference survives.
  Consequence: a chain of head + k*interior + tail is neutral for any k.

The site ids are --head-id / --tail-id, not --head / --tail: guard G4 blocks any
command carrying --head/--tail without --n-monomers, and this script builds
nothing. Only build_polymer.py uses the guarded spelling.

Stdlib only.

Usage:
  20_split_units.py --oligomer O.mol2 --log O.log --monomer M.mol2
                    --head-id ID --tail-id ID --n-units N [--regio ht]
                    [--level TEXT] --out M.charges.json
                    [--write-monomer-mol2 M.mol2]
"""

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
EXTRACT = os.path.normpath(
    os.path.join(HERE, "..", "..", "dft-charges", "scripts", "02_extract_cm5.py"))


def die(msg):
    sys.stderr.write("ERROR: %s\n" % msg)
    sys.exit(1)


def read_mol2(path, want_resid=False):
    """Return list of dicts in file order: id, element, resid, raw line index."""
    out, sec = [], None
    for ln in open(path, errors="replace"):
        if ln.startswith("@<TRIPOS>"):
            sec = ln.strip()
            continue
        if sec == "@<TRIPOS>ATOM" and ln.strip():
            w = ln.split()
            rec = {"id": int(w[0]), "element": w[5].split(".")[0]}
            if want_resid:
                if len(w) < 7:
                    die("%s atom line has no resid column: %s" % (path, ln.strip()))
                rec["resid"] = int(w[6])
            out.append(rec)
    if not out:
        die("no atoms parsed from %s" % path)
    return out


def read_charges(path):
    """dft-charges .charges format: '<aid> <elem> <q>' per line, aid 1-based."""
    rows = []
    for ln in open(path, errors="replace"):
        w = ln.split()
        if len(w) >= 3:
            rows.append((int(w[0]), w[1], float(w[2])))
    rows.sort(key=lambda r: r[0])
    return rows


def parse_args(argv):
    o = {"regio": "ht", "level": "", "write_monomer_mol2": None}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--oligomer", "--log", "--monomer", "--out", "--regio",
                 "--level", "--write-monomer-mol2"):
            o[a[2:].replace("-", "_")] = argv[i + 1]; i += 2
        elif a in ("--head-id", "--tail-id", "--n-units"):
            o[a[2:].replace("-", "_")] = int(argv[i + 1]); i += 2
        else:
            die("unknown argument: %s" % a)
    for k in ("oligomer", "log", "monomer", "out", "head_id", "tail_id", "n_units"):
        if k not in o or o[k] is None:
            die("--%s is required" % k.replace("_", "-"))
    return o


def main():
    o = parse_args(sys.argv[1:])
    n = o["n_units"]
    head, tail = o["head_id"], o["tail_id"]

    if o["regio"] != "ht":
        die("regio '%s' is not supported; only 'ht' keeps the terminal sets "
            "well defined (see SKILL.md Limits)" % o["regio"])
    if n < 3 or n % 2 == 0:
        die("--n-units must be odd and at least 3 (got %d)" % n)

    monomer = read_mol2(o["monomer"])
    n_mono = len(monomer)
    mono_ids = [a["id"] for a in monomer]
    mono_el = {a["id"]: a["element"] for a in monomer}
    for nm, v in (("head-id", head), ("tail-id", tail)):
        if v not in mono_el:
            die("--%s=%d is not an atom of %s" % (nm, v, o["monomer"]))

    # ---- CM5 charges, via the dft-charges extractor, unchanged -------------
    if not os.path.exists(EXTRACT):
        die("cannot find the CM5 extractor at %s" % EXTRACT)
    tmp = tempfile.mkdtemp()
    qfile = os.path.join(tmp, "q")
    r = subprocess.run([sys.executable, EXTRACT, o["log"], qfile],
                       capture_output=True, text=True)
    sys.stderr.write(r.stderr)
    if r.returncode != 0:
        die("02_extract_cm5.py failed on %s" % o["log"])
    charges = read_charges(qfile)

    # ---- oligomer atoms, in Gaussian input order --------------------------
    oli = read_mol2(o["oligomer"], want_resid=True)
    if len(oli) != len(charges):
        die("oligomer has %d atoms but the log gave %d CM5 rows"
            % (len(oli), len(charges)))
    for k, (a, c) in enumerate(zip(oli, charges), start=1):
        if a["element"] != c[1]:
            die("element mismatch at position %d: oligomer %s, log %s "
                "(the log is not this oligomer)" % (k, a["element"], c[1]))
    q_by_pos = [c[2] for c in charges]

    # ---- group by resid ----------------------------------------------------
    units = {}
    for a, q in zip(oli, q_by_pos):
        units.setdefault(a["resid"], []).append((a["element"], q))
    if sorted(units) != list(range(1, n + 1)):
        die("oligomer resid values are %s, expected 1..%d"
            % (sorted(units), n))

    # ---- expected surviving monomer ids per unit class ---------------------
    ids_interior = [i for i in mono_ids if i not in (head, tail)]
    ids_head = [i for i in mono_ids if i != tail]   # unit 1 keeps HEAD-H
    ids_tail = [i for i in mono_ids if i != head]   # unit n keeps TAIL-H

    def extract(unit_index, expected_ids, label):
        rows = units[unit_index]
        if len(rows) != len(expected_ids):
            die("unit %d (%s) has %d atoms but %d were expected — the oligomer "
                "was not built with --regio ht, or HEAD/TAIL are wrong"
                % (unit_index, label, len(rows), len(expected_ids)))
        out = {}
        for (el, q), mid in zip(rows, expected_ids):
            if el != mono_el[mid]:
                die("unit %d (%s): element mismatch, oligomer %s vs monomer "
                    "atom %d %s" % (unit_index, label, el, mid, mono_el[mid]))
            out[mid] = q
        return out

    middle = (n + 1) // 2
    interior = extract(middle, ids_interior, "interior")
    head_set = extract(1, ids_head, "head-terminal")
    tail_set = extract(n, ids_tail, "tail-terminal")

    # every other interior unit must also have N-2 atoms
    for u in range(2, n):
        if len(units[u]) != n_mono - 2:
            die("interior unit %d has %d atoms, expected %d"
                % (u, len(units[u]), n_mono - 2))

    # ---- normalization -----------------------------------------------------
    def shift(d, per_atom):
        return {k: round(v - per_atom, 6) for k, v in d.items()}

    s_int = sum(interior.values())
    interior = shift(interior, s_int / len(interior))
    # residual from rounding, put back on the largest-magnitude atom
    resid_int = sum(interior.values())
    if abs(resid_int) > 0:
        k = max(interior, key=lambda x: abs(interior[x]))
        interior[k] = round(interior[k] - resid_int, 6)

    s_joint = sum(head_set.values()) + sum(tail_set.values())
    per = s_joint / (len(head_set) + len(tail_set))
    head_set, tail_set = shift(head_set, per), shift(tail_set, per)
    resid_joint = sum(head_set.values()) + sum(tail_set.values())
    if abs(resid_joint) > 0:
        k = max(head_set, key=lambda x: abs(head_set[x]))
        head_set[k] = round(head_set[k] - resid_joint, 6)

    # ---- sidecar -----------------------------------------------------------
    doc = {
        "monomer_mol2": os.path.basename(o["monomer"]),
        "monomer_atoms": n_mono,
        "head": head, "tail": tail,
        "regio": o["regio"], "tacticity": "iso",
        "oligomer_n": n, "oligomer_atoms": len(oli),
        "middle_unit": middle,
        "level": o["level"] or "unrecorded",
        "source_log": o["log"],
        "charge_model": "Hirshfeld-CM5",
        "normalization": "interior sum 0; head+tail sum 0 jointly",
        "interior": {str(k): interior[k] for k in sorted(interior)},
        "head_terminal": {str(k): head_set[k] for k in sorted(head_set)},
        "tail_terminal": {str(k): tail_set[k] for k in sorted(tail_set)},
    }
    with open(o["out"], "w") as fh:
        json.dump(doc, fh, indent=2, sort_keys=False)
        fh.write("\n")

    # ---- optionally fill the monomer mol2 charge column -------------------
    wrote_mol2 = None
    if o["write_monomer_mol2"]:
        target = o["write_monomer_mol2"]
        col = dict(interior)
        col[head] = head_set[head]    # cap H values come from their own set
        col[tail] = tail_set[tail]
        out_lines, sec = [], None
        for ln in open(o["monomer"], errors="replace"):
            if ln.startswith("@<TRIPOS>"):
                sec = ln.strip(); out_lines.append(ln); continue
            if sec == "@<TRIPOS>ATOM" and ln.strip():
                w = ln.split()
                if len(w) >= 9:
                    w[8] = "%.6f" % col[int(w[0])]
                    out_lines.append("%7s %-8s %9s %9s %9s %-6s %4s %-8s %10s\n"
                                     % tuple(w[:9]))
                    continue
            out_lines.append(ln)
        with open(target, "w") as fh:
            fh.writelines(out_lines)
        wrote_mol2 = (target, sum(col.values()))

    # ---- report ------------------------------------------------------------
    print("monomer_atoms=%d  oligomer_n=%d  oligomer_atoms=%d  middle_unit=%d"
          % (n_mono, n, len(oli), middle))
    print("interior_atoms=%d  head_atoms=%d  tail_atoms=%d"
          % (len(interior), len(head_set), len(tail_set)))
    print("expected       =%d               =%d            =%d"
          % (n_mono - 2, n_mono - 1, n_mono - 1))
    print("sum_interior=%+.9f" % sum(interior.values()))
    print("sum_head=%+.9f  sum_tail=%+.9f  sum_head_plus_tail=%+.9f"
          % (sum(head_set.values()), sum(tail_set.values()),
             sum(head_set.values()) + sum(tail_set.values())))
    print("sidecar=%s" % o["out"])
    if wrote_mol2:
        print("monomer_mol2=%s  column9_sum=%+.6f  "
              "(interior set, plus cap-H values from the terminal sets)"
              % (wrote_mol2[0], wrote_mol2[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
