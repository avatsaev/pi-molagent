#!/usr/bin/env python3
"""30_apply_sidecar.py — apply a dft-charges-v2 sidecar to a built polymer.

This is the entry point other skills call. Given a chain built by
polymer-builder from the SAME monomer with the SAME regio, it writes
    unit 1      <- head_terminal
    units 2..n-1 <- interior
    unit n      <- tail_terminal
into the charge column of a .mol2 (column 9) or the Atoms column 4 of a LAMMPS
atom_style full .data/.lmp.

Refuses to run on a regio or monomer-atom-count mismatch. Because the sidecar's
interior set sums to 0 and head+tail sum to 0 jointly, the result is neutral for
any chain length. The written file then goes through the charge gate
(lib/check_charges.py: whole-number totals, H/O/F signs): exit 0 = PASS,
3 = FAIL (output renamed <out>.QUARANTINE), 10 = NEED (net charge not 0).

Stdlib only.

Usage:
  30_apply_sidecar.py --sidecar M.charges.json --target chain.mol2
                      --n-units N --out patched.mol2 [--regio ht]
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "lib"))
from check_charges import gate  # noqa: E402

SECS = ("Masses", "Atoms", "Bonds", "Angles", "Dihedrals", "Impropers",
        "Velocities")


def die(msg):
    sys.stderr.write("ERROR: %s\n" % msg)
    sys.exit(1)


def parse_args(argv):
    o = {"regio": "ht"}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--sidecar", "--target", "--out", "--regio"):
            o[a[2:]] = argv[i + 1]; i += 2
        elif a == "--n-units":
            o["n_units"] = int(argv[i + 1]); i += 2
        else:
            die("unknown argument: %s" % a)
    for k in ("sidecar", "target", "out", "n_units"):
        if k not in o:
            die("--%s is required" % k.replace("_", "-"))
    return o


def unit_class(u, n):
    if u == 1:
        return "head_terminal"
    if u == n:
        return "tail_terminal"
    return "interior"


def main():
    o = parse_args(sys.argv[1:])
    doc = json.load(open(o["sidecar"]))
    n = o["n_units"]

    if doc.get("regio") != o["regio"]:
        die("regio mismatch: sidecar was derived under '%s' but the chain is "
            "'%s'. Rebuild the chain with the sidecar's regio, or recompute "
            "charges." % (doc.get("regio"), o["regio"]))
    if n < 2:
        die("--n-units must be at least 2 for a chain with two terminals")

    sets = {k: {int(a): q for a, q in doc[k].items()}
            for k in ("interior", "head_terminal", "tail_terminal")}
    n_mono = doc["monomer_atoms"]
    head, tail = doc["head"], doc["tail"]

    mono_ids = list(range(1, n_mono + 1))
    expect = {
        "interior": [i for i in mono_ids if i not in (head, tail)],
        "head_terminal": [i for i in mono_ids if i != tail],
        "tail_terminal": [i for i in mono_ids if i != head],
    }
    for k, ids in expect.items():
        if sorted(sets[k]) != ids:
            die("sidecar set '%s' has %d entries, expected %d for a %d-atom "
                "monomer" % (k, len(sets[k]), len(ids), n_mono))

    is_lmp = o["target"].lower().endswith((".data", ".lmp", ".lammps"))

    # ---- read the target's per-atom unit assignment ------------------------
    # mol2: resid column 7 == monomer index (polymer-builder writes it)
    # lmp : molecule-ID column 2
    rows = []            # (line_index, unit, position_within_unit)
    lines = open(o["target"], errors="replace").read().splitlines(True)
    sec = None
    seen = {}
    for idx, ln in enumerate(lines):
        if not is_lmp and ln.startswith("@<TRIPOS>"):
            sec = ln.strip(); continue
        if is_lmp:
            s = ln.split('#')[0].strip()
            if not s:
                continue
            w = s.split()
            if w[0] in SECS or "Coeffs" in s:
                sec = w[0] if "Coeffs" not in s else "Coeffs"
                continue
            if sec != "Atoms":
                continue
            unit = int(w[1])
        else:
            if sec != "@<TRIPOS>ATOM" or not ln.strip():
                continue
            w = ln.split()
            if len(w) < 9:
                continue
            unit = int(w[6])
        seen[unit] = seen.get(unit, 0) + 1
        rows.append((idx, unit, seen[unit] - 1))

    if not rows:
        die("no atom records found in %s" % o["target"])
    units_found = sorted(seen)
    if units_found != list(range(1, n + 1)):
        die("target has units %s, expected 1..%d" % (units_found, n))
    for u in units_found:
        want = len(expect[unit_class(u, n)])
        if seen[u] != want:
            die("unit %d has %d atoms, expected %d for class '%s' — the chain "
                "was not built from this monomer, or with a different regio"
                % (u, seen[u], want, unit_class(u, n)))

    # ---- write charges -----------------------------------------------------
    patched = 0
    total = 0.0
    for idx, unit, pos in rows:
        cls = unit_class(unit, n)
        mid = expect[cls][pos]
        q = sets[cls][mid]
        w = lines[idx].split('#')[0].split() if is_lmp else lines[idx].split()
        if is_lmp:
            w[3] = "%.6f" % q
            lines[idx] = " ".join(w) + "\n"
        else:
            w[8] = "%.6f" % q
            lines[idx] = ("%7s %-8s %9s %9s %9s %-6s %4s %-8s %10s\n"
                          % tuple(w[:9]))
        patched += 1
        total += q

    with open(o["out"], "w") as fh:
        fh.writelines(lines)

    print("patched=%d of %d atoms" % (patched, len(rows)))
    print("n_units=%d  monomer_atoms=%d  regio=%s" % (n, n_mono, doc["regio"]))
    print("total_q=%+.9f" % total)
    print("out=%s" % o["out"])
    if abs(total) > 1e-6:
        sys.stderr.write("ERROR: total charge %+.9f exceeds 1e-6; the sidecar "
                         "normalization is inconsistent\n" % total)
        return 1
    return gate(o["out"], 0, ask_h=False)


if __name__ == "__main__":
    sys.exit(main())
