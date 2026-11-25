#!/usr/bin/env python3
"""Python-native LAMMPS data merge.

Usage:
    python3 merge.py <A.data> <B.data> -o merged.data \
        [--overlap-cutoff 3.0] [--box Lx,Ly,Lz] [--no-wrap] [--no-autoswap] [--net-charge Q]

The merged file goes through the charge gate (lib/check_charges.py): every molecule and the whole system must add
up to a whole number, the system to --net-charge (default 0; set it only after the user confirmed), and H/O/F
charges must have their physical sign. Exit 0 = PASS, 3 = FAIL (output renamed <output>.QUARANTINE),
10 = NEED (the system carries a whole-number charge other than --net-charge: ask the user).

A is "polymer-like" (preserved, low IDs); B is "solvent-like" (overlapping mols deleted).
Auto-detect: input with more atoms-per-molecule becomes A unless --no-autoswap.
"""
import argparse, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from io_lammps_ext import read, write
from merge_core import merge
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "lib"))
from check_charges import gate

def atoms_per_mol(d):
    mols = set(a["mol"] for a in d["atoms"])
    return len(d["atoms"]) / max(1, len(mols))

def main():
    ap = argparse.ArgumentParser()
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
    # Velocities are always dropped: atom IDs are renumbered during canonicalize,
    # but velocities_raw is keyed by original IDs. Re-equilibrate post-merge.
    args = ap.parse_args()

    A = read(args.input_a)
    B = read(args.input_b)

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
        L = [float(x) for x in args.box.split(",")]
        box_lo = [0.0]*3; box_hi = L

    qA_in = sum(a["q"] for a in A["atoms"])
    qB_in = sum(a["q"] for a in B["atoms"])

    merged, stats = merge(A, B, overlap_cutoff=args.overlap_cutoff,
                          box_lo=box_lo, box_hi=box_hi, wrap=not args.no_wrap)
    print(f"  wrap moved A: {stats['moved_A']} atoms | B: {stats['moved_B']} atoms")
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
    print(f"    B input:        {qB_in:+.6f} e  ({stats['N_A']+stats['N_B_kept']-stats['N_A']+0} → kept {stats['N_B_kept']})")
    print(f"    B kept:         {qB_kept:+.6f} e")
    print(f"    B deleted:      {qB_deleted:+.6f} e  ({stats['B_mols_deleted']} overlapping mols removed)")
    print(f"    Merged total:   {qM:+.6f} e")
    if abs(qB_deleted) > 1e-3:
        print(f"    !! WARNING: deleted B carries net charge {qB_deleted:+.4f} e — merged system "
              f"may not be neutral. Re-neutralize before MD if needed.")

    write(merged, args.output)
    print(f"  wrote {args.output}")
    return gate(args.output, args.net_charge)

if __name__ == "__main__":
    sys.exit(main())
