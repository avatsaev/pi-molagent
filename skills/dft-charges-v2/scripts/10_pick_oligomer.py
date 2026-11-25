#!/usr/bin/env python3
"""10_pick_oligomer.py — choose the oligomer length for a charge calculation.

Rule (dft-charges-v2 Defaults):
  n must be ODD so a true middle unit exists.
  Pick the largest odd n whose predicted oligomer atom count is <= MAX_ATOMS,
  preferring the n whose count lands inside [PREF_LO, PREF_HI]. Never below 3.

Predicted count: building an n-mer with build_polymer.py removes one exit-H from
copies 0..n-2 and one entry-H from copies 1..n-1, i.e. 2*(n-1) atoms:

    oligomer_atoms(n) = n * monomer_atoms - 2 * (n - 1)

This is a prediction. The authoritative count is the built oligomer; the caller
compares them and stops on disagreement.

Stdlib only. Prints KEY=VALUE lines; writes nothing.

The site ids are taken as --head-id / --tail-id, NOT --head / --tail: this
script builds nothing, and the G4 guard rightly blocks any command carrying
--head/--tail without --n-monomers. They are used only to check that the ids
exist in the file and to report their elements; the sizing rule itself depends
only on the monomer atom count. The real --head/--tail belong to
build_polymer.py, where G4 must keep firing.

Usage:
    10_pick_oligomer.py <monomer.mol2> --head-id <id> --tail-id <id>
        [--max-atoms 250] [--pref 150 200] [--n-units N]
"""

import sys

MAX_ATOMS = 250
PREF_LO, PREF_HI = 150, 200
MIN_N = 3


def read_mol2_atoms(path):
    """Return [(id, element)] in file order."""
    out, sec = [], None
    for ln in open(path, errors="replace"):
        if ln.startswith("@<TRIPOS>"):
            sec = ln.strip()
            continue
        if sec == "@<TRIPOS>ATOM" and ln.strip():
            w = ln.split()
            out.append((int(w[0]), w[5].split(".")[0]))
    return out


def predict(n, n_mono):
    return n * n_mono - 2 * (n - 1)


def choose(n_mono, max_atoms, pref_lo, pref_hi):
    """Largest odd n within budget, preferring a total inside the window."""
    feasible = []
    n = MIN_N
    while True:
        tot = predict(n, n_mono)
        if tot > max_atoms:
            break
        feasible.append((n, tot))
        n += 2
        if n > 999:
            break

    if not feasible:
        return MIN_N, predict(MIN_N, n_mono), "too_big"

    in_window = [(n, t) for n, t in feasible if pref_lo <= t <= pref_hi]
    if in_window:
        # largest n that still lands inside the preferred window
        n, tot = in_window[-1]
        return n, tot, "ok"

    # nothing lands in the window: take the largest feasible n
    n, tot = feasible[-1]
    return n, tot, ("too_small" if tot < pref_lo else "ok")


def main():
    args = sys.argv[1:]
    if not args:
        sys.stderr.write(__doc__)
        return 2

    path = args[0]
    head = tail = None
    max_atoms, pref_lo, pref_hi = MAX_ATOMS, PREF_LO, PREF_HI
    forced_n = None

    i = 1
    while i < len(args):
        a = args[i]
        if a == "--head-id":
            head = int(args[i + 1]); i += 2
        elif a == "--tail-id":
            tail = int(args[i + 1]); i += 2
        elif a == "--max-atoms":
            max_atoms = int(args[i + 1]); i += 2
        elif a == "--pref":
            pref_lo = int(args[i + 1]); pref_hi = int(args[i + 2]); i += 3
        elif a == "--n-units":
            forced_n = int(args[i + 1]); i += 2
        else:
            sys.stderr.write("unknown argument: %s\n" % a)
            return 2

    atoms = read_mol2_atoms(path)
    n_mono = len(atoms)
    if n_mono == 0:
        sys.stderr.write("ERROR: no atoms parsed from %s\n" % path)
        return 1

    ids = {a for a, _ in atoms}
    el = dict(atoms)
    for name, v in (("--head-id", head), ("--tail-id", tail)):
        if v is None:
            sys.stderr.write("ERROR: %s is required and must come from the user\n" % name)
            return 1
        if v not in ids:
            sys.stderr.write("ERROR: %s=%d is not an atom ID in %s (1..%d)\n"
                             % (name, v, path, n_mono))
            return 1
    if head == tail:
        sys.stderr.write("ERROR: --head-id and --tail-id must differ\n")
        return 1

    if forced_n is not None:
        if forced_n % 2 == 0:
            sys.stderr.write("ERROR: --n-units must be odd so a middle unit exists\n")
            return 1
        n, tot = forced_n, predict(forced_n, n_mono)
        verdict = "ok" if tot <= max_atoms else "too_big"
        source = "forced"
    else:
        n, tot, verdict = choose(n_mono, max_atoms, pref_lo, pref_hi)
        source = "rule"

    print("MONOMER_ATOMS=%d" % n_mono)
    print("HEAD=%d HEAD_ELEMENT=%s" % (head, el[head]))
    print("TAIL=%d TAIL_ELEMENT=%s" % (tail, el[tail]))
    print("N_UNITS=%d" % n)
    print("N_UNITS_SOURCE=%s" % source)
    print("MIDDLE_UNIT=%d" % ((n + 1) // 2))
    print("OLIGOMER_ATOMS=%d" % tot)
    print("INTERIOR_SET_ATOMS=%d" % (n_mono - 2))
    print("HEAD_SET_ATOMS=%d" % (n_mono - 1))
    print("TAIL_SET_ATOMS=%d" % (n_mono - 1))
    print("BUDGET_MAX=%d PREFERRED=%d-%d" % (max_atoms, pref_lo, pref_hi))
    print("VERDICT=%s" % verdict)
    if verdict == "too_big":
        print("NOTE=even a trimer exceeds the budget; ask the user about truncating sidechains")
    elif verdict == "too_small":
        print("NOTE=largest odd n still below the preferred window; cheap but valid")
    return 0


if __name__ == "__main__":
    sys.exit(main())
