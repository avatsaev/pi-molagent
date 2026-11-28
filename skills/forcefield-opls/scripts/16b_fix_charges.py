#!/usr/bin/env python3
"""16b_fix_charges.py — copy CM1A-LBCC charges from a reference LAMMPS data
file (typically LigParGen's `whole_reduced.lmp`) into the target LAMMPS
data file (the whole-path's `final.lmp`), matched by xyz coordinates.

Why this script exists
----------------------
The whole route of forcefield-opls runs VMD on the original input mol2 to
build topology (so guessimpropers picks correct central atoms). VMD
inherits per-atom charges from the input mol2's USER_CHARGES column. If
the user supplied a raw mol2 with all charges = 0, the output `final.lmp`
silently ends up with zero charges — even though LigParGen *did* compute
CM1A-LBCC charges and saved them to `whole_comp/lammps/whole_reduced.lmp`.
This script transfers those LigParGen charges into `final.lmp`.

Matching strategy
-----------------
xyz coordinate match. Whole-path final.lmp coordinates are inherited from
the original mol2 (typically 4 decimal places of precision); LigParGen's
whole_reduced.lmp coordinates are written by VMD with 3 decimal places
(after a topotools-internal pass). We try multiple tolerances:
  - exact match at 4 decimals
  - 3-decimal match (handles VMD's writelammpsdata rounding)
  - 2-decimal match (last-ditch — would only matter for re-orientation)

The chem-env atom-name comments are also cross-checked: if a target atom
matches a reference atom by xyz, their chem-env names must agree (they
should, since the rename in 15_vmd_whole_typed.sh uses the compressor's
own naming). Mismatches are reported as warnings.

Usage:
    16b_fix_charges.py <target.lmp> <reference.lmp> <output.lmp>
"""
import sys
import re


def parse_pair_names(path):
    """Pair Coeffs: type_id -> chem-env name."""
    out = {}
    in_p = False
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            bare = s.split('#', 1)[0].strip()
            if bare == 'Pair Coeffs':
                in_p = True
                continue
            if in_p:
                if not s:
                    if out:
                        break
                    continue
                if s and s[0].isalpha() and 'Coeff' not in bare:
                    break
                m = re.match(r'(\d+)\s+\S+(?:\s+\S+)?\s*#\s*(\S+)', s)
                if m:
                    out[int(m.group(1))] = m.group(2)
    return out


def parse_atoms(path):
    """Atoms section -> list of dicts with id, mol, type, q, x, y, z, comment."""
    out = []
    in_a = False
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            bare = s.split('#', 1)[0].strip()
            if bare == 'Atoms' or bare.startswith('Atoms'):
                in_a = True
                continue
            if in_a:
                if not s:
                    if out:
                        break
                    continue
                if not s.split()[0].isdigit():
                    if out:
                        break
                    continue
                cleaned = s.split('#', 1)
                data = cleaned[0].split()
                if len(data) < 7:
                    continue
                comment = ('#' + cleaned[1]) if len(cleaned) > 1 else ''
                out.append({
                    'id': int(data[0]),
                    'mol': data[1],
                    'type': int(data[2]),
                    'q': float(data[3]),
                    'x': float(data[4]),
                    'y': float(data[5]),
                    'z': float(data[6]),
                    'comment': comment.rstrip('\n'),
                    'raw_x': data[4],
                    'raw_y': data[5],
                    'raw_z': data[6],
                })
    return out


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(2)
    target_path, ref_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]

    target_atoms = parse_atoms(target_path)
    ref_atoms = parse_atoms(ref_path)

    target_pair = parse_pair_names(target_path)
    ref_pair = parse_pair_names(ref_path)

    if not target_atoms:
        print(f"ERROR: no atoms parsed from target {target_path}")
        sys.exit(1)
    if not ref_atoms:
        print(f"ERROR: no atoms parsed from reference {ref_path}")
        sys.exit(1)
    if len(target_atoms) != len(ref_atoms):
        print(f"WARN: atom count mismatch — target={len(target_atoms)} "
              f"ref={len(ref_atoms)}")

    # Build xyz -> charge maps at 4-, 3-, 2-decimal tolerances.
    def keyed(a, dp):
        return (round(a['x'], dp), round(a['y'], dp), round(a['z'], dp))

    # Safety: detect collisions (multiple ref atoms at same xyz key) so that
    # silent last-write-wins doesn't mask a wrong charge assignment. We still
    # build the map (for the no-collision case), but warn if collisions
    # exist at the tightest workable tolerance.
    def build_map(atoms, dp):
        out = {}
        coll = set()
        for a in atoms:
            k = keyed(a, dp)
            if k in out and out[k]['id'] != a['id']:
                coll.add(k)
            out[k] = a
        return out, coll

    ref_4, coll_4 = build_map(ref_atoms, 4)
    ref_3, coll_3 = build_map(ref_atoms, 3)
    ref_2, coll_2 = build_map(ref_atoms, 2)
    if coll_4:
        print(f"# WARN: {len(coll_4)} reference atoms collide at 4dp xyz")
    if coll_3 and not coll_4:
        # If 3dp collides but 4dp doesn't, we still prefer 4dp matches first
        # (the loop below tries 4dp before 3dp), so this is just informational.
        print(f"# INFO: {len(coll_3)} reference atoms collide at 3dp xyz; "
              f"4dp tier is unique — no issue if all targets match at 4dp")

    matched_4 = matched_3 = matched_2 = 0
    fail = []
    target_charges = {}
    name_mismatches = []

    for a in target_atoms:
        ref = ref_4.get(keyed(a, 4))
        match_dp = 4
        if ref is None:
            ref = ref_3.get(keyed(a, 3))
            match_dp = 3
        if ref is None:
            ref = ref_2.get(keyed(a, 2))
            match_dp = 2
        if ref is None:
            fail.append(a['id'])
            target_charges[a['id']] = a['q']
            continue
        if match_dp == 4:
            matched_4 += 1
        elif match_dp == 3:
            matched_3 += 1
        else:
            matched_2 += 1
        target_charges[a['id']] = ref['q']
        # Cross-check chem-env name agreement.
        tn = target_pair.get(a['type'])
        rn = ref_pair.get(ref['type'])
        if tn and rn and tn != rn:
            name_mismatches.append((a['id'], tn, rn))

    matched = matched_4 + matched_3 + matched_2
    print(f"# 16b_fix_charges: target={len(target_atoms)} ref={len(ref_atoms)}")
    print(f"# matched: 4dp={matched_4} 3dp={matched_3} 2dp={matched_2} "
          f"total={matched}/{len(target_atoms)}")
    if fail:
        print(f"# WARN: {len(fail)} atoms had NO xyz match — kept original "
              f"charge. Showing first 5 ids: {fail[:5]}")
    if name_mismatches:
        print(f"# WARN: {len(name_mismatches)} chem-env name mismatches "
              f"(first 5):")
        for mm in name_mismatches[:5]:
            print(f"  - aid={mm[0]} target='{mm[1]}' ref='{mm[2]}'")

    # Net-charge sanity check.
    sum_old = sum(a['q'] for a in target_atoms)
    sum_new = sum(target_charges[a['id']] for a in target_atoms)
    print(f"# net charge: target_old={sum_old:.6f}  → new={sum_new:.6f}")

    # Rewrite Atoms section with new charges (keep id/mol/type/xyz/comment
    # exactly as in target — only charge column changes).
    with open(target_path) as fh:
        lines = fh.readlines()
    out = []
    in_a = False
    for line in lines:
        s = line.strip()
        bare = s.split('#', 1)[0].strip()
        if bare == 'Atoms' or bare.startswith('Atoms'):
            in_a = True
            out.append(line)
            continue
        if in_a:
            if not s:
                out.append(line)
                # Don't break here — we need to copy any trailing lines too.
                # The "in atoms" boolean stops once we see a non-atom data line.
                continue
            toks = s.split()
            if not toks or not toks[0].isdigit():
                in_a = False
                out.append(line)
                continue
            cleaned = s.split('#', 1)
            data = cleaned[0].split()
            comment = ('  #' + cleaned[1]) if len(cleaned) > 1 else ''
            comment = comment.rstrip('\n')
            aid = int(data[0])
            mol = data[1]
            tid = data[2]
            x, y, z = data[4], data[5], data[6]
            new_q = target_charges.get(aid, float(data[3]))
            out.append(
                f" {aid} {mol} {tid} {new_q:.6f} {x} {y} {z}{comment}\n")
        else:
            out.append(line)
    with open(out_path, 'w') as fh:
        fh.writelines(out)
    print(f"# wrote {out_path}")


if __name__ == '__main__':
    main()
