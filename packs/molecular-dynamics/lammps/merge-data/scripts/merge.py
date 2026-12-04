#!/usr/bin/env python3
"""Python-native LAMMPS data merge.

Usage:
    python3 merge.py <A.data> <B.data> -o merged.data \
        [--overlap-cutoff 3.0] [--box Lx,Ly,Lz] [--no-wrap] [--no-autoswap] [--net-charge Q]

The merged file goes through the charge gate (lib/check_charges.py): every molecule and the whole system must add
up to a whole number, the system to --net-charge (default 0; set it only after the user confirmed), and H/O/F
charges must have their physical sign. Exit 0 = PASS, 3 = FAIL (output renamed <output>.QUARANTINE),
10 = NEED (the system carries a whole-number charge other than --net-charge, or some H are negative: ask the user;
on yes re-run with the option the NEED names, --net-charge Q or --min-h-charge X).
Two atoms of the merged structure closer than 0.5 A stop the run before writing (exit 1), unless the same two
atoms are that close in their input already (a WARN line).

A is "polymer-like" (preserved, low IDs); B is "solvent-like" (overlapping mols deleted).
Auto-detect: input with more atoms-per-molecule becomes A unless --no-autoswap.
"""
import argparse, math, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from io_lammps_ext import read, write
from merge_core import merge, close_pairs, CONTACT
import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
from check_charges import gate

VALUES = {"cvff": "3 values", "harmonic": "2 values"}   # the number of coefficients of an improper style


def improper_styles_differ(sa, sb):
    """True when two files' impropers (io_lammps_ext.improper_style: (style, "named" or "counted"), None without
    impropers) are for different improper styles: two named styles that differ, two counts that differ, or a named
    cvff or harmonic whose number of values the other file's lines do not have."""
    if not sa or not sb:
        return False
    if sa[1] == sb[1]:
        return sa[0] != sb[0]
    named, counted = (sa, sb) if sa[1] == "named" else (sb, sa)
    return named[0] in VALUES and VALUES[named[0]] != counted[0]


def atoms_per_mol(d):
    mols = set(a["mol"] for a in d["atoms"])
    return len(d["atoms"]) / max(1, len(mols))

def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("input_a"); ap.add_argument("input_b")
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--overlap-cutoff", type=float, default=3.0)
    ap.add_argument("--box", help="Lx,Ly,Lz override")
    ap.add_argument("--no-wrap", action="store_true")
    ap.add_argument("--no-autoswap", action="store_true",
                    help="keep positional A,B order (default: swap if B has bigger molecules)")
    ap.add_argument("--net-charge", type=int, default=0,
                    help="whole-number charge the merged system is meant to carry (default 0; only after the user "
                         "confirmed it)")
    ap.add_argument("--min-h-charge", type=float, default=None,
                    help="the lowest H charge the user confirmed as intended (only after the NEED question that names it)")
    # Velocities are always dropped: atom IDs are renumbered during canonicalize,
    # but velocities_raw is keyed by original IDs. Re-equilibrate post-merge.
    args = ap.parse_args()
    if not (args.overlap_cutoff > 0 and math.isfinite(args.overlap_cutoff)):
        ap.error("--overlap-cutoff must be greater than 0")
    if args.box:
        try:
            box_L = [float(x) for x in args.box.split(",")]
        except ValueError:
            box_L = []
        if len(box_L) != 3 or not all(x > 0 and math.isfinite(x) for x in box_L):
            ap.error("--box takes three positive lengths: Lx,Ly,Lz")

    A = read(args.input_a)
    B = read(args.input_b)
    if improper_styles_differ(A.get("improper_style"), B.get("improper_style")):
        raise ValueError(f"the impropers of {args.input_a} ({A['improper_style'][0]}) and {args.input_b} "
                         f"({B['improper_style'][0]}) are for different improper styles, and one LAMMPS run takes one "
                         f"improper_style: give two files of the same improper style")

    apm_a = atoms_per_mol(A); apm_b = atoms_per_mol(B)
    swapped = False
    ratio = max(apm_a, apm_b) / max(1.0, min(apm_a, apm_b))
    if not args.no_autoswap and apm_b > apm_a:
        A, B = B, A
        swapped = True
    if not args.no_autoswap and ratio < 1.5:
        print(f"  WARN: atoms/mol ratio is {ratio:.2f} (close) — auto-swap may be non-deterministic; "
              f"consider --no-autoswap to fix A,B positionally")
    print(f"  A = {os.path.basename(args.input_b if swapped else args.input_a)} "
          f"(N={len(A['atoms'])}, mols={len(set(a['mol'] for a in A['atoms']))}, "
          f"atoms/mol={atoms_per_mol(A):.1f})")
    print(f"  B = {os.path.basename(args.input_a if swapped else args.input_b)} "
          f"(N={len(B['atoms'])}, mols={len(set(a['mol'] for a in B['atoms']))}, "
          f"atoms/mol={atoms_per_mol(B):.1f})")

    box_lo = box_hi = None
    if args.box:
        box_lo = [0.0]*3; box_hi = box_L

    qA_in = sum(a["q"] for a in A["atoms"])
    qB_in = sum(a["q"] for a in B["atoms"])
    nB_in = len(B["atoms"])
    # positions and box lengths as read, to tell the close pairs an input already holds
    xyz0 = [[(a["x"], a["y"], a["z"]) for a in X["atoms"]] for X in (A, B)]
    L0 = [[X["box_hi"][d] - X["box_lo"][d] for d in range(3)] for X in (A, B)]

    merged, stats = merge(A, B, overlap_cutoff=args.overlap_cutoff,
                          box_lo=box_lo, box_hi=box_hi, wrap=not args.no_wrap)
    # the style an input names after "Improper Coeffs" goes on to the merged file
    merged["improper_style"] = next((X["improper_style"] for X in (A, B)
                                     if X.get("improper_style") and X["improper_style"][1] == "named"), None)
    print(f"  wrap moved A: {stats['moved_A']} atoms | B: {stats['moved_B']} atoms")
    for tag, c in stats["contacts"].items():
        if c and c[2]:
            print(f"  WARN: {c[0]} of {c[1]} contacts under {CONTACT} A between molecules of {tag} across its box walls "
                  f"are not kept in the longer merged box")
        elif c and c[0]:
            print(f"  WARN: {c[3]} of {c[1]} contacts under {CONTACT} A between molecules of {tag} pass through the walls "
                  f"of its own periodic box; {c[0]} of them are not kept in the longer merged box")
    print(f"  B mols deleted: {stats['B_mols_deleted']}")
    print(f"  merged: N={merged['n_atoms']} ({stats['N_A']} A + {stats['N_B_kept']} B kept)")
    print(f"          types: atom={merged['n_atom_types']} bond={merged['n_bond_types']} "
          f"angle={merged['n_angle_types']} dihed={merged['n_dihedral_types']} imp={merged['n_improper_types']}")

    qM = sum(a["q"] for a in merged["atoms"])
    qA_kept = sum(a["q"] for a in merged["atoms"][:stats["N_A"]])
    qB_kept = sum(a["q"] for a in merged["atoms"][stats["N_A"]:])
    qB_deleted = qB_in - qB_kept
    print(f"  CHARGE SUMMARY:")
    print(f"    A input:        {qA_in:+.6f} e  ({len(A['atoms'])} atoms)")
    print(f"    B input:        {qB_in:+.6f} e  ({nB_in} → kept {stats['N_B_kept']})")
    print(f"    B kept:         {qB_kept:+.6f} e")
    print(f"    B deleted:      {qB_deleted:+.6f} e  ({stats['B_mols_deleted']} overlapping mols removed)")
    print(f"    Merged total:   {qM:+.6f} e")
    if abs(qB_deleted) > 1e-3:
        print(f"    !! WARNING: deleted B carries net charge {qB_deleted:+.4f} e — merged system "
              f"may not be neutral. Re-neutralize before MD if needed.")

    nA, kept = stats["N_A"], stats["B_kept_index"]
    src = lambda k: (0, k) if k < nA else (1, kept[k - nA])
    side = lambda k: "A" if k < nA else "B"
    def dist_as_read(x, i, j):
        p, q, L = xyz0[x][i], xyz0[x][j], L0[x]
        return math.sqrt(sum(((q[d] - p[d]) - L[d] * round((q[d] - p[d]) / L[d])) ** 2 for d in range(3)))
    new, n_read = [], 0
    for d, i, j in close_pairs([[a["x"], a["y"], a["z"]] for a in merged["atoms"]],
                               merged["box_lo"], merged["box_hi"], 0.5):
        (xi, ii), (xj, jj) = src(i), src(j)
        if xi == xj and dist_as_read(xi, ii, jj) < 0.5:
            n_read += 1
        else:
            new.append((d, i, j))
    if n_read:
        print(f"  WARN: {n_read} atom pair(s) closer than 0.5 A, as in the input already")
    if new:
        kinds = []
        for label, pick in (("two atoms of A", ("A", "A")), ("an atom of A and one of B", ("A", "B")),
                            ("two atoms of B", ("B", "B"))):
            these = [(d, i, j) for d, i, j in new if (side(i), side(j)) == pick]
            if these:
                d, i, j = these[0]
                kinds.append(f"{label}: {len(these)} (atoms {i + 1} and {j + 1} at {d:.3f} A)")
        raise ValueError(f"{len(new)} atom pair(s) closer than 0.5 A in the merged structure, nothing written; "
                         + "; ".join(kinds))
    if not args.no_wrap:
        # each bond as long as in its input, minimum image in each box: a molecule bonded to its own image through
        # the walls of a box shorter than the merged box has a bond that no placement in the merged box keeps
        Lm = [merged["box_hi"][d] - merged["box_lo"][d] for d in range(3)]
        xyz = [(a["x"], a["y"], a["z"]) for a in merged["atoms"]]
        cut = []
        for b in merged["bonds"]:
            i, j = b["i"] - 1, b["j"] - 1
            (x, ii), (_, jj) = src(i), src(j)
            d0 = dist_as_read(x, ii, jj)
            d1 = math.sqrt(sum(((xyz[j][d] - xyz[i][d]) - Lm[d] * round((xyz[j][d] - xyz[i][d]) / Lm[d])) ** 2
                               for d in range(3)))
            if abs(d1 - d0) > 1e-6:
                cut.append((b["id"], x, d0, d1))
        if cut:
            k, x, d0, d1 = cut[0]
            raise ValueError(f"{len(cut)} bond(s) change length in the merged box, nothing written; "
                             f"bond {k} of {'AB'[x]}: {d0:.3f} A in its own box {','.join(repr(v) for v in L0[x])}, "
                             f"{d1:.3f} A in the merged box: a molecule bonded to its own periodic image through "
                             f"the walls of a box shorter than the merged box")
    write(merged, args.output)
    print(f"  wrote {args.output}")
    return gate(args.output, args.net_charge, min_h_charge=args.min_h_charge)

if __name__ == "__main__":
    sys.exit(main())
