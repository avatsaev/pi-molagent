#!/usr/bin/env python3
"""
bench_whole_vs_fragmented.py — compare two LAMMPS data files
instance-by-instance. Exit 0 if match, report mismatches per section.
"""
import sys
import os
import argparse

_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _here)
_mod = {}
exec(open(os.path.join(_here, '12_stitch_v2.py')).read()
     .replace("if __name__ == '__main__':", "if False:"), _mod)
parse_lmp_full = _mod['parse_lmp_full']
canon_bond = _mod['canon_bond']
canon_angle = _mod['canon_angle']
canon_dih = _mod['canon_dih']
canon_imp = _mod['canon_imp']


def approx_equal(a, b, tol=1e-6):
    if a is None or b is None:
        return a == b
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        try:
            if abs(float(x) - float(y)) > tol:
                return False
        except (ValueError, TypeError):
            if x != y:
                return False
    return True


def build_instance_coef_map(lmp, kind):
    """For each instance, return (canonical_atom_ids_tuple) → coef_tuple."""
    coeffs_key = {'bond': 'bond_coeffs', 'angle': 'angle_coeffs',
                  'dihedral': 'dihedral_coeffs', 'improper': 'improper_coeffs'}
    inst_key = {'bond': 'bonds', 'angle': 'angles',
                'dihedral': 'dihedrals', 'improper': 'impropers'}
    canon_fn = {'bond': canon_bond, 'angle': canon_angle,
                'dihedral': canon_dih, 'improper': canon_imp}
    out = {}
    for row in lmp[inst_key[kind]]:
        tid = row[0]
        atoms = row[1:]
        coef = lmp[coeffs_key[kind]].get(tid)
        out[canon_fn[kind](atoms)] = coef
    return out


def build_atom_coef_map(lmp):
    """atom_id → (mass, pair_coef_tuple)."""
    out = {}
    for aid, a in lmp['atoms'].items():
        tid = a['type']
        mass = lmp['masses'].get(tid)
        pair = lmp['pair_coeffs'].get(tid)
        out[aid] = (mass, pair)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--whole', required=True)
    ap.add_argument('--fragmented', required=True)
    ap.add_argument('--tolerance', type=float, default=1e-6)
    ap.add_argument('--detailed', action='store_true')
    args = ap.parse_args()

    W = parse_lmp_full(args.whole)
    F = parse_lmp_full(args.fragmented)

    print(f"WHOLE: atoms={len(W['atoms'])} bonds={len(W['bonds'])} "
          f"angles={len(W['angles'])} dih={len(W['dihedrals'])} "
          f"imp={len(W['impropers'])}")
    print(f"FRAG : atoms={len(F['atoms'])} bonds={len(F['bonds'])} "
          f"angles={len(F['angles'])} dih={len(F['dihedrals'])} "
          f"imp={len(F['impropers'])}")

    # Counts first
    counts_ok = True
    for key in ['atoms', 'bonds', 'angles', 'dihedrals', 'impropers']:
        if len(W[key]) != len(F[key]):
            print(f"COUNT_MISMATCH: {key} whole={len(W[key])} frag={len(F[key])}")
            counts_ok = False

    # Atom-instance comparison
    wa = build_atom_coef_map(W)
    fa = build_atom_coef_map(F)
    atom_mismatch = 0
    for aid in wa:
        if aid not in fa:
            atom_mismatch += 1
            continue
        (wmass, wpair) = wa[aid]
        (fmass, fpair) = fa[aid]
        if not (approx_equal((wmass,), (fmass,), args.tolerance) and
                approx_equal(wpair, fpair, args.tolerance)):
            atom_mismatch += 1
            if args.detailed and atom_mismatch <= 3:
                print(f"  atom {aid}: whole=(m={wmass},p={wpair}) "
                      f"vs frag=(m={fmass},p={fpair})")
    print(f"ATOM_MISMATCH: {atom_mismatch}/{len(wa)}")

    # Bond/Angle/Dihedral/Improper instance comparison
    results = {'atoms': atom_mismatch}
    for kind in ['bond', 'angle', 'dihedral', 'improper']:
        w_inst = build_instance_coef_map(W, kind)
        f_inst = build_instance_coef_map(F, kind)
        mismatch = 0
        only_w = 0
        only_f = 0
        for k in w_inst:
            if k not in f_inst:
                only_w += 1
                continue
            if not approx_equal(w_inst[k], f_inst[k], args.tolerance):
                mismatch += 1
                if args.detailed and mismatch <= 3:
                    print(f"  {kind} {k}: whole={w_inst[k]} frag={f_inst[k]}")
        for k in f_inst:
            if k not in w_inst:
                only_f += 1
        print(f"{kind.upper()}_MISMATCH: {mismatch}/{len(w_inst)}  "
              f"only_whole={only_w}  only_frag={only_f}")
        results[kind] = mismatch + only_w + only_f

    total = sum(results.values())
    print(f"TOTAL_INSTANCE_MISMATCHES={total}")
    sys.exit(0 if total == 0 and counts_ok else 1)


if __name__ == '__main__':
    main()
