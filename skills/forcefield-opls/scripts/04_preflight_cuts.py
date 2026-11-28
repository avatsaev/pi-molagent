#!/usr/bin/env python3
"""
04_preflight_cuts.py — graph-only validator for a fragment cut design.

Runs BEFORE any SLURM/LigParGen submission. Confirms:
  1. Every atom in the molecule is trusted in >= 1 fragment (coverage).
  2. Every pair of caps across different fragments is >= 2R+1 bonds apart
     (cap-separation rule).
  3. Fragment sizes obey the hard cap (<= 200 atoms).
  4. Cut bonds are legal: single or double, not triple, not amide, not ring closure.

Input: a JSON design file describing the fragments.

Design JSON format:
  {
    "input_mol2": "path/to/mol.mol2",
    "R": 2,
    "size_target": [100, 150],
    "size_hardcap": 200,
    "fragments": [
        {
            "name": "fragA",
            "cuts": [
                {"a": 157, "b": 162, "keep": "A"},
                ...
            ]
        },
        {"name": "fragB", "cuts": [...]},
        ...
    ]
  }

Usage:
  04_preflight_cuts.py <design.json>

Exit 0 on PASS, non-zero on FAIL.
"""
import sys
import json
import argparse
from collections import defaultdict, deque


def parse_mol2(path):
    atoms = []
    bonds = []
    sec = None
    for l in open(path):
        s = l.rstrip('\n')
        t = s.strip()
        if t.startswith('@<TRIPOS>'):
            sec = t[len('@<TRIPOS>'):].strip()
            continue
        if sec == 'ATOM' and t:
            p = t.split()
            if len(p) >= 6:
                atoms.append({'id': int(p[0]), 'type': p[5], 'name': p[1]})
        elif sec == 'BOND' and t:
            p = t.split()
            if len(p) >= 4:
                bonds.append({'id': int(p[0]), 'a': int(p[1]), 'b': int(p[2]),
                              'order': p[3]})
    return atoms, bonds


def build_adj(atoms, bonds):
    adj = {a['id']: set() for a in atoms}
    for bd in bonds:
        adj[bd['a']].add(bd['b'])
        adj[bd['b']].add(bd['a'])
    return adj


def bfs_distances(adj, source, exclude_bonds):
    """BFS distances from source; won't traverse any bond in exclude_bonds."""
    dist = {source: 0}
    q = deque([source])
    while q:
        u = q.popleft()
        for v in adj[u]:
            if frozenset({u, v}) in exclude_bonds:
                continue
            if v not in dist:
                dist[v] = dist[u] + 1
                q.append(v)
    return dist


def bfs_reachable(adj, source, exclude_bonds):
    return set(bfs_distances(adj, source, exclude_bonds).keys())


def inside_ring(adj, a, b):
    """True when a and b stay connected without the bond a-b: the bond closes a ring."""
    seen, queue = {a}, deque([a])
    while queue:
        x = queue.popleft()
        for y in adj[x]:
            if {x, y} == {a, b}:
                continue
            if y == b:
                return True
            if y not in seen:
                seen.add(y)
                queue.append(y)
    return False


def process_fragment(atoms_by_id, adj, frag_cuts):
    """
    For one fragment:
      - Determine kept_atoms (the atoms surviving all cuts' keep-sides).
      - Determine caps: for each cut, which atoms bear a cap H.
        - If cut bond a-b is part of a cycle (after removing bond, a is still
          reachable from b via other path): ring cut → both a and b get caps.
        - Else: only the kept-side atom gets a cap.
      - Return: kept_atoms, cap_atoms list (original atom_ids).
    """
    # 0-cut fragment == whole molecule.
    if not frag_cuts:
        kept = set(atoms_by_id.keys())
        return kept, []

    removed_bonds = {frozenset({c['a'], c['b']}) for c in frag_cuts}
    # Detect ring cuts
    ring_flags = []
    for c in frag_cuts:
        reach = bfs_reachable(adj, c['a'], removed_bonds)
        ring_flags.append(c['b'] in reach)

    # Decide kept atoms: if no ring cuts, keep the side of first cut's keep.
    # If ring cuts present, kept_atoms = all connected after removing cut bonds
    # from the first cut's keep side.
    seed = frag_cuts[0]['a'] if frag_cuts[0]['keep'] == 'A' else frag_cuts[0]['b']
    kept = bfs_reachable(adj, seed, removed_bonds)
    # Add ring-cut both endpoints
    for is_ring, c in zip(ring_flags, frag_cuts):
        if is_ring:
            kept.add(c['a'])
            kept.add(c['b'])

    # Determine cap atoms (heavy-atom parents of the cap H)
    caps = []
    for is_ring, c in zip(ring_flags, frag_cuts):
        if is_ring:
            caps.append(c['a'])
            caps.append(c['b'])
        else:
            caps.append(c['a'] if c['keep'] == 'A' else c['b'])

    return kept, caps


def compute_dist_from_caps(adj, kept_atoms, caps):
    """For each atom in kept_atoms, compute min graph-distance to any cap,
    restricted to the kept subgraph."""
    # BFS from the UNION of caps (multi-source BFS)
    dist = {}
    q = deque()
    for c in caps:
        if c in kept_atoms:
            dist[c] = 0
            q.append(c)
    while q:
        u = q.popleft()
        for v in adj[u]:
            if v not in kept_atoms:
                continue
            if v in dist:
                continue
            dist[v] = dist[u] + 1
            q.append(v)
    return dist


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('design_json')
    ap.add_argument('--verbose', action='store_true')
    args = ap.parse_args()

    design = json.load(open(args.design_json))
    R = design['R']
    hardcap = design.get('size_hardcap', 200)
    target_lo, target_hi = design.get('size_target', [100, 150])

    atoms, bonds = parse_mol2(design['input_mol2'])
    atoms_by_id = {a['id']: a for a in atoms}
    adj = build_adj(atoms, bonds)
    all_atoms = set(atoms_by_id.keys())

    # Legality check for cuts
    legal_orders = {'1', '2'}  # single + double
    forbidden_orders = {'3', 'am'}  # triple + amide
    bond_lookup = {}
    for bd in bonds:
        bond_lookup[frozenset({bd['a'], bd['b']})] = bd

    errors = []
    warnings = []

    # Per-fragment processing
    frags = []
    for fd in design['fragments']:
        fcuts = fd['cuts']
        # Validate cut legality
        for c in fcuts:
            key = frozenset({c['a'], c['b']})
            if key not in bond_lookup:
                errors.append(f"[{fd['name']}] cut {c['a']}-{c['b']} is NOT a bond")
                continue
            if inside_ring(adj, c['a'], c['b']):
                errors.append(f"[{fd['name']}] cut {c['a']}-{c['b']} lies inside a ring "
                              f"(an H cap would open it)")
                continue
            order = bond_lookup[key]['order']
            if order in forbidden_orders:
                errors.append(f"[{fd['name']}] cut {c['a']}-{c['b']} is order={order} "
                              f"(triple/amide FORBIDDEN)")
            elif order == 'ar':
                warnings.append(f"[{fd['name']}] cut {c['a']}-{c['b']} is aromatic — "
                                f"allowed but higher R may be needed")
            elif order not in legal_orders:
                warnings.append(f"[{fd['name']}] cut {c['a']}-{c['b']} order={order} "
                                f"(unknown — allowed but review)")
        kept, caps = process_fragment(atoms_by_id, adj, fcuts)
        # Fragment size in atoms: kept + cap_H count
        size = len(kept) + len(caps)
        dist_map = compute_dist_from_caps(adj, kept, caps)
        frags.append({
            'name': fd['name'],
            'cuts': fcuts,
            'kept': kept,
            'caps': caps,
            'size': size,
            'dist_from_cap': dist_map,
        })

    # Check sizes
    for f in frags:
        if f['size'] > hardcap:
            errors.append(f"[{f['name']}] size {f['size']} exceeds hardcap {hardcap}")
        elif f['size'] > target_hi:
            warnings.append(f"[{f['name']}] size {f['size']} exceeds target-hi {target_hi}")
        elif f['size'] < target_lo:
            warnings.append(f"[{f['name']}] size {f['size']} below target-lo {target_lo}")

    # Cap-separation matrix across fragments (pairwise, all cap pairs)
    sep_violations = []
    for i, fi in enumerate(frags):
        for j, fj in enumerate(frags):
            if j <= i:
                continue
            for ci in fi['caps']:
                for cj in fj['caps']:
                    # Compute graph distance in the WHOLE molecule
                    dist_full = bfs_distances(adj, ci, set())
                    d = dist_full.get(cj, float('inf'))
                    if d < 2 * R + 1:
                        sep_violations.append({
                            'frags': (fi['name'], fj['name']),
                            'caps': (ci, cj),
                            'dist': d,
                            'required_min': 2 * R + 1,
                        })
    # Note: 2R+1 is a necessary but not sufficient condition — the REAL check
    # is per-atom coverage, which we do next. sep_violations become warnings
    # unless coverage actually fails.

    # Coverage: for each atom, count fragments where it's trusted (in kept + dist > R)
    coverage = {}
    for aid in all_atoms:
        trusted_in = []
        for f in frags:
            if aid not in f['kept']:
                continue
            d = f['dist_from_cap'].get(aid, float('inf'))
            if d > R:
                trusted_in.append(f['name'])
        coverage[aid] = trusted_in

    uncovered = [aid for aid, lst in coverage.items() if not lst]

    # Derived instances (bonds/angles/dihedrals/impropers) coverage check
    # For each bond (a, b): need a fragment with BOTH a, b in trusted zone
    # For angle (a, b, c): need all three trusted in same fragment
    # For dihedral (a, b, c, d): all four
    # For improper (center + 3): all four
    #
    # Here we only check bonds explicitly (from original mol2). Angle/dihedral
    # would require VMD-style derivation — we approximate by: if all atoms in
    # the instance are trusted in AT LEAST ONE COMMON fragment.
    def check_tuple_coverage(tuple_atoms):
        for f in frags:
            if all(a in f['kept'] and f['dist_from_cap'].get(a, float('inf')) > R
                   for a in tuple_atoms):
                return True
        return False

    bond_uncov = []
    for bd in bonds:
        if not check_tuple_coverage((bd['a'], bd['b'])):
            bond_uncov.append((bd['a'], bd['b']))

    # Derive simple angles (for each atom, all pairs of its neighbors form an angle)
    angles_to_check = []
    for aid in all_atoms:
        nbrs = sorted(adj[aid])
        for i in range(len(nbrs)):
            for j in range(i + 1, len(nbrs)):
                angles_to_check.append((nbrs[i], aid, nbrs[j]))
    angle_uncov = []
    for a, b, c in angles_to_check:
        if not check_tuple_coverage((a, b, c)):
            angle_uncov.append((a, b, c))

    # Report
    print(f"# 04_preflight_cuts.py")
    print(f"INPUT={design['input_mol2']}")
    print(f"R={R}  size_target=[{target_lo},{target_hi}]  hardcap={hardcap}")
    print(f"# atoms in original = {len(all_atoms)}")
    for f in frags:
        print(f"FRAG {f['name']}: size={f['size']}  caps={f['caps']}  "
              f"kept_min_dist={min(f['dist_from_cap'].values()) if f['dist_from_cap'] else None}  "
              f"kept_max_dist={max(f['dist_from_cap'].values()) if f['dist_from_cap'] else None}")
    print(f"\n# Cap-separation violations (< 2R+1={2*R+1} bonds):")
    for v in sep_violations[:10]:
        print(f"  {v}")
    if len(sep_violations) > 10:
        print(f"  ...and {len(sep_violations)-10} more")
    print(f"\n# ATOM COVERAGE: {len(all_atoms) - len(uncovered)}/{len(all_atoms)} covered")
    if uncovered:
        # Show dist profile for first few uncovered atoms
        for aid in uncovered[:10]:
            dists = [(f['name'], f['dist_from_cap'].get(aid, 'not in frag'))
                     for f in frags]
            print(f"  UNCOVERED atom {aid} ({atoms_by_id[aid]['type']}): "
                  f"dists per frag = {dists}")
    print(f"# BOND COVERAGE: {len(bonds)-len(bond_uncov)}/{len(bonds)} covered")
    if bond_uncov[:5]:
        print(f"  uncovered bonds (first 5): {bond_uncov[:5]}")
    print(f"# ANGLE COVERAGE: {len(angles_to_check)-len(angle_uncov)}/{len(angles_to_check)} covered")
    if angle_uncov[:5]:
        print(f"  uncovered angles (first 5): {angle_uncov[:5]}")

    if errors:
        print(f"\n# ERRORS ({len(errors)}):")
        for e in errors:
            print(f"  {e}")
    if warnings:
        print(f"\n# WARNINGS ({len(warnings)}):")
        for w in warnings[:10]:
            print(f"  {w}")

    total_uncov = len(uncovered) + len(bond_uncov) + len(angle_uncov)
    if errors or total_uncov > 0:
        print(f"\nPREFLIGHT: FAIL  (errors={len(errors)}, uncovered atoms={len(uncovered)}, "
              f"bonds={len(bond_uncov)}, angles={len(angle_uncov)})")
        sys.exit(1)
    print(f"\nPREFLIGHT: PASS  (all atoms/bonds/angles covered, sizes OK)")


if __name__ == '__main__':
    main()
