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


def place_cap_h(atoms_by_id, heavy_id, removed_neighbor_id):
    """Place H at 1.09 Å along (heavy → removed_neighbor) direction."""
    h = atoms_by_id[heavy_id]
    r = atoms_by_id[removed_neighbor_id]
    dx, dy, dz = r['x'] - h['x'], r['y'] - h['y'], r['z'] - h['z']
    n = math.sqrt(dx * dx + dy * dy + dz * dz)
    if n < 1e-9:
        return (h['x'] + 1.09, h['y'], h['z'])
    return (h['x'] + 1.09 * dx / n, h['y'] + 1.09 * dy / n,
            h['z'] + 1.09 * dz / n)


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
    boundary_atoms = []
    for is_ring, (ca, cb, kept, removed) in zip(ring_cut_flags, cut_pairs):
        if is_ring:
            boundary_atoms.append((ca, cb))
            boundary_atoms.append((cb, ca))
        else:
            boundary_atoms.append((kept, removed))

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
    new_atoms = []
    for oid in kept_sorted:
        a = atoms_by_id[oid]
        el = a['type'].split('.')[0]
        if len(el) == 2 and el[1].islower():
            el = el[0].upper() + el[1].lower()
        else:
            el = el[0].upper() if el else 'X'
        sybyl = infer_sybyl(el, adj_bonds[oid])
        new_atoms.append({
            'new_id': old2new[oid], 'orig_id': oid, 'element': el,
            'sybyl': sybyl, 'x': a['x'], 'y': a['y'], 'z': a['z'],
            'charge': 0.0, 'is_cap': False,
            'dist_from_cap': dist_from_cap.get(oid, -1),
        })
    cap_ids = []
    next_id = len(kept_sorted) + 1
    for (kept, removed) in boundary_atoms:
        cx, cy, cz = place_cap_h(atoms_by_id, kept, removed)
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
    for i, (kept, _) in enumerate(boundary_atoms):
        new_bonds.append({'id': bid, 'a': old2new[kept],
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
        'cap_parent_orig_atoms': [k for (k, _) in boundary_atoms],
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
