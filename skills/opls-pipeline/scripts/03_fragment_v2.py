#!/usr/bin/env python3
"""
03_fragment_v2.py — produce a "fragment view" of a molecule: most of the
original molecule, with one small region lopped off and capped with H.

Mental model: a fragment is a VIEW of the whole molecule, not a small piece.
Each fragment retains ~most of the original atoms; a small tail or region
is removed at a chosen cut bond, and the boundary is capped with H.

The trusted zone of a fragment = atoms > R bonds from ANY cap H in that
fragment. For each original atom, at least one fragment must have it in
its trusted zone (ensured externally by picking complementary cut locations).

Usage:
  03_fragment_v2.py <input.mol2> <output_dir> \
      --cut a b [--cut c d ...] \
      --keep-side A|B [--keep-side A|B ...] \
      --name <fragment_name>

  For each --cut bond, --keep-side chooses which side of the bond to KEEP.
  Multiple cuts supported (all applied to the same fragment).

Outputs:
  <output_dir>/<name>.mol2         — fragment mol2 with proper SYBYL types
  <output_dir>/<name>_info.json    — atom ID → (kept?, cap?, dist_from_cap),
                                     cap H atom IDs, original cut bonds
"""
import sys
import os
import json
import argparse
import math
from collections import defaultdict, deque


def parse_mol2(path):
    lines = open(path).readlines()
    atoms = []
    bonds = []
    sec = None
    for l in lines:
        s = l.rstrip('\n')
        t = s.strip()
        if t.startswith('@<TRIPOS>'):
            sec = t[len('@<TRIPOS>'):].strip()
            continue
        if sec == 'ATOM' and t:
            p = t.split()
            if len(p) < 6:
                continue
            atoms.append({
                'id': int(p[0]),
                'name': p[1],
                'x': float(p[2]), 'y': float(p[3]), 'z': float(p[4]),
                'type': p[5],
                'subid': int(p[6]) if len(p) > 6 else 1,
                'subname': p[7] if len(p) > 7 else 'RES',
                'charge': float(p[8]) if len(p) > 8 else 0.0,
            })
        elif sec == 'BOND' and t:
            p = t.split()
            if len(p) >= 4:
                bonds.append({'id': int(p[0]), 'a': int(p[1]),
                              'b': int(p[2]), 'order': p[3]})
    return atoms, bonds


def build_adj(atoms, bonds):
    adj = {a['id']: set() for a in atoms}
    for bd in bonds:
        adj[bd['a']].add(bd['b'])
        adj[bd['b']].add(bd['a'])
    return adj


def bfs_side(adj, start, removed_bonds):
    """BFS from start, not crossing any bond in removed_bonds.
    removed_bonds is a set of frozenset({a,b})."""
    visited = {start}
    q = deque([start])
    while q:
        u = q.popleft()
        for v in adj[u]:
            if frozenset({u, v}) in removed_bonds:
                continue
            if v not in visited:
                visited.add(v)
                q.append(v)
    return visited


def caps_for_order(order):
    """How many cap H a severed bond of this order needs.

    LEGAL_ORDERS in 08_auto_design.py is {'1', '2'}, so cutting a DOUBLE bond is
    legal by design. Severing it strips two valences from the kept atom, so it
    needs two cap hydrogens. Capping it with one leaves a trivalent carbon;
    RDKit reads that as a carbocation, LigParGen parameterizes the whole
    fragment as +1, and the stitched force field then fails its charge-sum
    check. Seen on a PTB7-Th 10-mer: bridge fragJ1 came out SUM_Q=+1.0000 from a
    single three-coordinate C, and the run was quarantined at SUM_Q=+0.7522.

    'ar' and 'am' never reach here -- bridge_to_cuts rejects them outright.
    """
    if order == '2':
        return 2
    if order == '3':
        return 3
    return 1


def _unit(v):
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if n < 1e-9:
        return None
    return (v[0] / n, v[1] / n, v[2] / n)


def _perp(v):
    """Some unit vector perpendicular to v, chosen deterministically."""
    ax = min(range(3), key=lambda i: abs(v[i]))
    e = [0.0, 0.0, 0.0]
    e[ax] = 1.0
    c = (v[1] * e[2] - v[2] * e[1],
         v[2] * e[0] - v[0] * e[2],
         v[0] * e[1] - v[1] * e[0])
    return _unit(c) or (1.0, 0.0, 0.0)


def _spread_dirs(seed, fixed, n, iters=400, step=0.05):
    """n unit directions, seeded from `seed`, pushed apart from each other and
    from the `fixed` directions (the atom's remaining bonds) by simple mutual
    repulsion. Deterministic: fixed seeding, fixed iteration count, no random.

    n == 2 with exactly two remaining bonds is the case that actually occurs --
    a carbon that loses a double bond keeps two other bonds and needs two H --
    and there the answer is exact tetrahedral geometry, so it is constructed
    directly rather than relaxed. Pure repulsion converges to an H-C-H angle
    near 87 degrees here, which is poor geometry to hand to BOSS.
    """
    if n == 2 and len(fixed) == 2:
        b = _unit((-(fixed[0][0] + fixed[1][0]),
                   -(fixed[0][1] + fixed[1][1]),
                   -(fixed[0][2] + fixed[1][2])))
        p = _unit((fixed[0][1] * fixed[1][2] - fixed[0][2] * fixed[1][1],
                   fixed[0][2] * fixed[1][0] - fixed[0][0] * fixed[1][2],
                   fixed[0][0] * fixed[1][1] - fixed[0][1] * fixed[1][0]))
        if b is not None and p is not None:
            half = math.radians(109.47 / 2.0)
            c, s = math.cos(half), math.sin(half)
            out = []
            for sign in (1.0, -1.0):
                d = _unit((b[0] * c + sign * p[0] * s,
                           b[1] * c + sign * p[1] * s,
                           b[2] * c + sign * p[2] * s))
                out.append(d or b)
            # Keep the slot order tied to the removed-neighbour direction so the
            # result does not depend on the sign convention of the cross product.
            if (out[1][0] * seed[0] + out[1][1] * seed[1]
                    + out[1][2] * seed[2]) > (out[0][0] * seed[0]
                                              + out[0][1] * seed[1]
                                              + out[0][2] * seed[2]):
                out.reverse()
            return out
    p = _perp(seed)
    dirs = []
    for k in range(n):
        ang = (k - (n - 1) / 2.0) * 0.6
        c, s = math.cos(ang), math.sin(ang)
        d = _unit((seed[0] * c + p[0] * s,
                   seed[1] * c + p[1] * s,
                   seed[2] * c + p[2] * s))
        dirs.append(d or seed)
    for _ in range(iters):
        nxt = []
        for i in range(n):
            fx = fy = fz = 0.0
            others = [dirs[j] for j in range(n) if j != i] + list(fixed)
            for o in others:
                dx = dirs[i][0] - o[0]
                dy = dirs[i][1] - o[1]
                dz = dirs[i][2] - o[2]
                d2 = dx * dx + dy * dy + dz * dz
                if d2 < 1e-6:
                    dx, dy, dz = p
                    d2 = 1.0
                w = 1.0 / max(d2, 1e-6)
                fx += dx * w
                fy += dy * w
                fz += dz * w
            nxt.append(_unit((dirs[i][0] + step * fx,
                              dirs[i][1] + step * fy,
                              dirs[i][2] + step * fz)) or dirs[i])
        dirs = nxt
    return dirs


def place_cap_h(atoms_by_id, heavy_id, removed_neighbor_id,
                existing_dirs=(), slot=0, ncap=1):
    """Place a cap H at 1.09 Å from the heavy atom.

    ncap == 1 is the original behaviour, unchanged and byte-for-byte: straight
    along (heavy → removed_neighbor). Single-bond cuts are unaffected.

    ncap > 1 means a severed double/triple bond needs that many hydrogens on the
    same heavy atom. Placing them all along the same vector would stack them at
    identical coordinates, which is a fused pair and fails LigParGen for a
    different reason, so the directions are spread instead.
    """
    h = atoms_by_id[heavy_id]
    r = atoms_by_id[removed_neighbor_id]
    d = _unit((r['x'] - h['x'], r['y'] - h['y'], r['z'] - h['z']))
    if d is None:
        return (h['x'] + 1.09, h['y'], h['z'])
    if ncap <= 1:
        return (h['x'] + 1.09 * d[0], h['y'] + 1.09 * d[1],
                h['z'] + 1.09 * d[2])
    u = _spread_dirs(d, list(existing_dirs), ncap)[slot]
    return (h['x'] + 1.09 * u[0], h['y'] + 1.09 * u[1],
            h['z'] + 1.09 * u[2])


def infer_sybyl(element, adj_bonds):
    """Return a safe SYBYL type. Keep existing mol2's type if it's already
    standard; otherwise infer from element + bond orders."""
    if element == 'H':
        return 'H'
    if element in ('F', 'Cl', 'Br', 'I'):
        return element
    orders = {bd['order'] for bd in adj_bonds}
    if 'ar' in orders:
        return f"{element}.ar"
    if '2' in orders or '3' in orders:
        return f"{element}.2"
    return f"{element}.3"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input_mol2')
    ap.add_argument('output_dir')
    ap.add_argument('--cut', nargs=2, action='append', type=int, required=True,
                    metavar=('A', 'B'), help='Cut bond A-B (repeatable)')
    ap.add_argument('--keep-side', action='append', required=True,
                    choices=['A', 'B'], help='Which side of each cut to keep')
    ap.add_argument('--name', required=True, help='Fragment name (used in output)')
    ap.add_argument('--bfs-reorder', action='store_true',
                    help='(opt-in) BFS-reorder atoms before writing mol2. Experimental; '
                    'can conflict with LigParGen internal CoM-BFS reorder on polymer '
                    'trimers. Default: off (raw original-id order, like old validated '
                    'PM6 trimer fragments).')
    args = ap.parse_args()

    if len(args.cut) != len(args.keep_side):
        sys.exit("ERROR: --cut and --keep-side count must match")

    os.makedirs(args.output_dir, exist_ok=True)
    atoms, bonds = parse_mol2(args.input_mol2)
    atoms_by_id = {a['id']: a for a in atoms}
    adj = build_adj(atoms, bonds)

    # Per-atom bond list (for SYBYL inference)
    adj_bonds = defaultdict(list)
    for bd in bonds:
        adj_bonds[bd['a']].append(bd)
        adj_bonds[bd['b']].append(bd)

    # Validate cuts
    cut_pairs = []  # list of (A, B, kept_atom, removed_atom)
    for (ca, cb), keep in zip(args.cut, args.keep_side):
        if cb not in adj[ca]:
            sys.exit(f"ERROR: atoms {ca}-{cb} are not bonded")
        kept = ca if keep == 'A' else cb
        removed = cb if keep == 'A' else ca
        cut_pairs.append((ca, cb, kept, removed))

    # BFS from KEPT side, forbidding traversal across ANY cut
    removed_bonds = {frozenset({ca, cb}) for (ca, cb, _, _) in cut_pairs}

    # Detect ring cuts: after removing cut bond, both endpoints are still
    # connected via alternate path → it's a ring cut, both atoms stay.
    ring_cut_flags = []  # True/False per cut
    for (ca, cb, kept, removed) in cut_pairs:
        reach_from_ca = bfs_side(adj, ca, removed_bonds)
        ring = cb in reach_from_ca
        ring_cut_flags.append(ring)

    if any(ring_cut_flags):
        # Ring cut present: fragment contains ALL atoms (both endpoints of
        # every ring cut are kept). Cap both endpoints of each ring cut.
        kept_atoms = bfs_side(adj, cut_pairs[0][2], removed_bonds)
        # Expand if not-ring cuts present that would exclude atoms
        for is_ring, (ca, cb, kept, removed) in zip(ring_cut_flags, cut_pairs):
            if is_ring:
                kept_atoms.add(ca)
                kept_atoms.add(cb)
    else:
        # Linear cut: keep one side only
        seed = cut_pairs[0][2]
        kept_atoms = bfs_side(adj, seed, removed_bonds)
        for (ca, cb, kept, removed) in cut_pairs:
            if kept not in kept_atoms:
                sys.exit(f"ERROR: inconsistent keep-side across cuts")

    # Identify boundary atoms (kept-atom, removed-neighbor-id).
    # For linear cuts: one boundary per cut (the kept side atom).
    # For ring cuts: TWO boundaries (both endpoints need cap H).
    # One entry per cap H, so everything downstream that pairs boundary_atoms
    # with cap_ids one-to-one keeps working. A double-bond cut contributes two
    # entries for the same (kept, removed) pair, distinguished by slot.
    order_by_key = {frozenset({bd['a'], bd['b']}): bd['order'] for bd in bonds}
    boundary_atoms = []
    for is_ring, (ca, cb, kept, removed) in zip(ring_cut_flags, cut_pairs):
        ncap = caps_for_order(order_by_key[frozenset({ca, cb})])
        if is_ring:
            for slot in range(ncap):
                boundary_atoms.append((ca, cb, slot, ncap))
            for slot in range(ncap):
                boundary_atoms.append((cb, ca, slot, ncap))
        else:
            for slot in range(ncap):
                boundary_atoms.append((kept, removed, slot, ncap))

    # Distance from any cap: BFS in the fragment's atom graph only
    def bfs_distances_from(seeds, graph_nodes):
        """BFS within fragment subgraph starting from seeds; returns dict node→distance."""
        dist = {}
        q = deque()
        for s in seeds:
            dist[s] = 0
            q.append(s)
        while q:
            u = q.popleft()
            for v in adj[u]:
                if v not in graph_nodes:
                    continue
                if v in dist:
                    continue
                dist[v] = dist[u] + 1
                q.append(v)
        return dist

    # Distance from each boundary atom (from the cap's perspective)
    # The cap H "sits" at the boundary atom position (effectively), so
    # dist_from_cap[atom] = BFS distance from nearest boundary atom.
    boundary_seeds = [b[0] for b in boundary_atoms]
    dist_from_cap = bfs_distances_from(boundary_seeds, kept_atoms)

    # Assign new fragment atom IDs: atoms first (by original id order),
    # then cap H's at the end.
    kept_sorted = sorted(kept_atoms)
    old2new = {oid: i + 1 for i, oid in enumerate(kept_sorted)}

    # SYBYL must describe the atom as it ends up in the FRAGMENT, not as it was
    # in the parent. The severed bond is gone and cap H's replace it, so type
    # from the surviving bonds plus one order-'1' bond per cap. For a
    # single-bond cut this is the same multiset of orders as before and the type
    # is unchanged; for a double-bond cut the atom correctly stops being sp2.
    n_caps_on = defaultdict(int)
    for b in boundary_atoms:
        n_caps_on[b[0]] += 1
    frag_bonds_of = defaultdict(list)
    for bd in bonds:
        if bd['a'] not in kept_atoms or bd['b'] not in kept_atoms:
            continue
        if frozenset({bd['a'], bd['b']}) in removed_bonds:
            continue
        frag_bonds_of[bd['a']].append(bd)
        frag_bonds_of[bd['b']].append(bd)

    new_atoms = []
    for oid in kept_sorted:
        a = atoms_by_id[oid]
        el = a['type'].split('.')[0]
        if len(el) == 2 and el[1].islower():
            el = el[0].upper() + el[1].lower()
        else:
            el = el[0].upper() if el else 'X'
        sybyl = infer_sybyl(el, frag_bonds_of[oid]
                            + [{'order': '1'}] * n_caps_on[oid])
        new_atoms.append({
            'new_id': old2new[oid], 'orig_id': oid, 'element': el,
            'sybyl': sybyl, 'x': a['x'], 'y': a['y'], 'z': a['z'],
            'charge': 0.0, 'is_cap': False,
            'dist_from_cap': dist_from_cap.get(oid, -1),
        })
    cap_ids = []
    next_id = len(kept_sorted) + 1
    for (kept, removed, slot, ncap) in boundary_atoms:
        existing = []
        if ncap > 1:
            for v in sorted(adj[kept]):
                if v not in kept_atoms:
                    continue
                if frozenset({kept, v}) in removed_bonds:
                    continue
                uv = _unit((atoms_by_id[v]['x'] - atoms_by_id[kept]['x'],
                            atoms_by_id[v]['y'] - atoms_by_id[kept]['y'],
                            atoms_by_id[v]['z'] - atoms_by_id[kept]['z']))
                if uv is not None:
                    existing.append(uv)
        cx, cy, cz = place_cap_h(atoms_by_id, kept, removed,
                                 existing_dirs=existing, slot=slot, ncap=ncap)
        new_atoms.append({
            'new_id': next_id, 'orig_id': None, 'element': 'H',
            'sybyl': 'H', 'x': cx, 'y': cy, 'z': cz, 'charge': 0.0,
            'is_cap': True, 'cap_for_parent_orig_id': kept,
            'cap_for_removed_orig_id': removed,
            'dist_from_cap': 0,
        })
        cap_ids.append(next_id)
        next_id += 1

    # Bonds: include all original bonds where BOTH endpoints are kept and
    # the bond is NOT a cut. Then add cap H bonds (parent_new_id — cap_new_id).
    new_bonds = []
    bid = 1
    for bd in bonds:
        if bd['a'] not in kept_atoms or bd['b'] not in kept_atoms:
            continue
        if frozenset({bd['a'], bd['b']}) in removed_bonds:
            continue
        new_bonds.append({'id': bid, 'a': old2new[bd['a']],
                          'b': old2new[bd['b']], 'order': bd['order']})
        bid += 1
    for i, bnd in enumerate(boundary_atoms):
        new_bonds.append({'id': bid, 'a': old2new[bnd[0]],
                          'b': cap_ids[i], 'order': '1'})
        bid += 1

    # Optional BFS reorder (--bfs-reorder). Default OFF to preserve original
    # sorted-by-orig-id order — that's what the validated PM6 trimer
    # fragments used and it cleanly survives LigParGen's internal reorder.
    if args.bfs_reorder:
        frag_adj = {na['new_id']: set() for na in new_atoms}
        for nb in new_bonds:
            frag_adj[nb['a']].add(nb['b'])
            frag_adj[nb['b']].add(nb['a'])
        atom_by_nid = {na['new_id']: na for na in new_atoms}
        heavy_ids = [na['new_id'] for na in new_atoms if na['element'] != 'H']
        h_ids = [na['new_id'] for na in new_atoms if na['element'] == 'H']

        # BFS over heavies only.
        heavy_set = set(heavy_ids)
        start = min(heavy_ids) if heavy_ids else min(frag_adj.keys())
        seen = {start}
        heavy_order = [start]
        q = deque([start])
        while q:
            u = q.popleft()
            for v in sorted(frag_adj[u]):
                if v in heavy_set and v not in seen:
                    seen.add(v)
                    heavy_order.append(v)
                    q.append(v)
        # Disconnected heavies (shouldn't happen for a good fragment)
        for hid in heavy_ids:
            if hid not in seen:
                heavy_order.append(hid)

        # H atoms: sort by (parent-new-position, original id) so each H is right
        # after its heavy parent in the final order — guarantees each H appears
        # as the bond-larger index.
        heavy_pos = {h: i for i, h in enumerate(heavy_order)}
        def hkey(h):
            # Find this H's heavy neighbor
            nbrs = [n for n in frag_adj[h] if n in heavy_set]
            if not nbrs:
                return (10**9, h)
            return (heavy_pos[nbrs[0]], h)
        h_order = sorted(h_ids, key=hkey)
        order = heavy_order + h_order
        reindex = {old_new: i + 1 for i, old_new in enumerate(order)}
        for na in new_atoms:
            na['new_id'] = reindex[na['new_id']]
        for nb in new_bonds:
            nb['a'] = reindex[nb['a']]
            nb['b'] = reindex[nb['b']]
        new_atoms.sort(key=lambda x: x['new_id'])
        cap_ids = [reindex[c] for c in cap_ids]

    # Write fragment mol2
    out_mol2 = os.path.join(args.output_dir, args.name + '.mol2')
    with open(out_mol2, 'w') as f:
        f.write('@<TRIPOS>MOLECULE\n')
        f.write(f'{args.name}\n')
        f.write(f'{len(new_atoms)} {len(new_bonds)} 0 0 0\n')
        f.write('SMALL\nUSER_CHARGES\n\n')
        f.write('@<TRIPOS>ATOM\n')
        for na in new_atoms:
            comment = (f" # orig_id={na['orig_id']}" if na['orig_id'] is not None
                       else " # cap_H")
            f.write(f"{na['new_id']:6d} {na['element']:<6s} "
                    f"{na['x']:12.4f} {na['y']:12.4f} {na['z']:12.4f} "
                    f"{na['sybyl']:<8s} 1 RES {na['charge']:10.4f}{comment}\n")
        f.write('@<TRIPOS>BOND\n')
        for nb in new_bonds:
            f.write(f"{nb['id']:6d} {nb['a']:6d} {nb['b']:6d} {nb['order']}\n")

    # Write info.json
    info = {
        'input_mol2': os.path.abspath(args.input_mol2),
        'name': args.name,
        'cuts': [{'a': ca, 'b': cb, 'kept': kept, 'removed': removed}
                 for (ca, cb, kept, removed) in cut_pairs],
        'kept_orig_atoms': sorted(kept_atoms),
        'cap_parent_orig_atoms': [b[0] for b in boundary_atoms],
        'atom_map': {int(na['new_id']): (na['orig_id'], na['is_cap'],
                                         na['dist_from_cap'])
                     for na in new_atoms},
        'cap_new_ids': cap_ids,
        'n_atoms': len(new_atoms),
        'n_bonds': len(new_bonds),
        'n_kept_heavy_plus_H': len(kept_atoms),
        'n_cap_H': len(cap_ids),
    }
    out_info = os.path.join(args.output_dir, args.name + '_info.json')
    with open(out_info, 'w') as f:
        json.dump(info, f, indent=2)

    print(f"# 03_fragment_v2.py")
    print(f"INPUT={args.input_mol2}")
    print(f"NAME={args.name}")
    print(f"CUTS={[(ca, cb, kept) for (ca, cb, kept, _) in cut_pairs]}")
    print(f"N_KEPT_ORIG_ATOMS={len(kept_atoms)}")
    print(f"N_CAP_H={len(cap_ids)}")
    print(f"FRAGMENT_TOTAL_ATOMS={len(new_atoms)}")
    print(f"FRAGMENT_TOTAL_BONDS={len(new_bonds)}")
    print(f"OUTPUT_MOL2={out_mol2}")
    print(f"OUTPUT_INFO={out_info}")


if __name__ == '__main__':
    main()
