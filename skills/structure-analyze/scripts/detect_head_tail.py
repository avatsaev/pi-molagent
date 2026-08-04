#!/usr/bin/env python3
"""
detect_head_tail.py — identify polymerization sites on a monomer.

A "head" or "tail" atom is an aromatic C with:
- exactly 1 hydrogen substituent
- exactly 2 aromatic-ring neighbors
- positioned at a molecular terminus (maximizes graph distance from its pair)

For a symmetric monomer, head and tail are equivalent; for asymmetric ones,
graph topology selects the most terminal pair.

Usage:
    detect_head_tail.py <input.mol2>
Prints head atom_id, tail atom_id, plus pair-distance diagnostic.

For use by downstream polymer-builder / fragmentation / trimer-builder tools.
"""
import sys
import argparse
from collections import defaultdict, deque


def parse_mol2(path):
    atoms = {}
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
                atoms[int(p[0])] = {
                    'name': p[1], 'type': p[5],
                    'x': float(p[2]), 'y': float(p[3]), 'z': float(p[4]),
                }
        elif sec == 'BOND' and t:
            p = t.split()
            if len(p) >= 4:
                bonds.append({'a': int(p[1]), 'b': int(p[2]), 'order': p[3]})
    return atoms, bonds


def element_of(atom):
    """Element from SYBYL type (C.ar→C, N.am→N) or first letter of name."""
    base = atom['type'].split('.')[0]
    if base in ('H', 'C', 'N', 'O', 'F', 'P', 'S'):
        return base
    if base == 'Cl':
        return 'Cl'
    # Fallback: first letter of atom name
    nm = atom['name']
    return nm[0] if nm and nm[0].isalpha() else 'X'


def bfs_dist(adj, s):
    d = {s: 0}
    q = deque([s])
    while q:
        u = q.popleft()
        for v in adj[u]:
            if v not in d:
                d[v] = d[u] + 1
                q.append(v)
    return d


def find_candidates(atoms, bonds):
    """Aromatic C with exactly 1 H substituent and 2 conjugated ring-neighbors."""
    # Atoms participating in an aromatic or double bond.
    ar_atoms = set()
    for bd in bonds:
        if bd['order'] in ('ar', 'Ar', '2'):
            ar_atoms.add(bd['a']); ar_atoms.add(bd['b'])

    adj = defaultdict(set)
    for bd in bonds:
        adj[bd['a']].add(bd['b']); adj[bd['b']].add(bd['a'])

    # Ring heteroatoms must count as conjugated neighbours even though they
    # never carry an aromatic or double bond.
    #
    # In a Kekule-style mol2 -- which is what most builders emit -- a thiophene
    # is written C=C-S-C=C with the two C-S bonds as plain single bonds. The
    # sulfur therefore never enters ar_atoms, so requiring every non-H
    # neighbour to be in ar_atoms rejected EVERY alpha-carbon of EVERY
    # thiophene: each one is bonded to that sulfur. Only beta-carbons survived.
    #
    # For conjugated polymers the alpha position IS the polymerization site, so
    # the detector could not return a correct head/tail for the entire molecule
    # class this toolchain exists to handle. It silently returned beta-carbons
    # and side-group carbons instead, which build without error.
    #
    # A heteroatom bridging two conjugated atoms is part of the conjugated ring
    # regardless of how its bonds are written.
    hetero_ring = set()
    for aid, a in atoms.items():
        if element_of(a) in ('S', 'N', 'O', 'Se'):
            conj_nbrs = [n for n in adj[aid] if n in ar_atoms]
            if len(conj_nbrs) >= 2:
                hetero_ring.add(aid)
    conjugated = ar_atoms | hetero_ring

    cands = []
    for aid, a in atoms.items():
        if element_of(a) != 'C':
            continue
        if aid not in ar_atoms:
            continue
        nbr_ids = list(adj[aid])
        h_nbrs = [n for n in nbr_ids if element_of(atoms[n]) == 'H']
        non_h = [n for n in nbr_ids if element_of(atoms[n]) != 'H']
        # Conjugated C with 1 H + exactly 2 non-H neighbours, all conjugated
        if len(h_nbrs) == 1 and len(non_h) == 2:
            if all(n in conjugated for n in non_h):
                cands.append(aid)
    return cands, adj


def pick_head_tail(cands, adj, atoms):
    """Among candidates, pick the pair at maximum pairwise graph distance."""
    if len(cands) < 2:
        return None, None, 0
    best = (cands[0], cands[1], 0)
    for i, a in enumerate(cands):
        d = bfs_dist(adj, a)
        for b in cands[i + 1:]:
            if d.get(b, 0) > best[2]:
                best = (a, b, d[b])
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input_mol2')
    ap.add_argument('--json', action='store_true',
                    help='emit machine-readable JSON')
    args = ap.parse_args()

    atoms, bonds = parse_mol2(args.input_mol2)
    cands, adj = find_candidates(atoms, bonds)

    head, tail, d = pick_head_tail(cands, adj, atoms)

    if args.json:
        import json
        out = {
            'input': args.input_mol2,
            'n_atoms': len(atoms),
            'candidates': cands,
            'head_atom': head,
            'tail_atom': tail,
            'head_tail_graph_distance': d,
        }
        print(json.dumps(out, indent=2))
        return

    print(f"# detect_head_tail.py")
    print(f"INPUT={args.input_mol2}")
    print(f"N_ATOMS={len(atoms)}")
    print(f"N_CANDIDATES={len(cands)}  (aromatic C with 1 H substituent and 2 aromatic ring-neighbors)")
    print(f"HEAD_ATOM={head}  TAIL_ATOM={tail}")
    if head and tail:
        print(f"HEAD_TAIL_GRAPH_DIST={d}")
        print(f"HEAD: atom {head} ({atoms[head]['name']}) at ({atoms[head]['x']:.2f}, {atoms[head]['y']:.2f}, {atoms[head]['z']:.2f})")
        print(f"TAIL: atom {tail} ({atoms[tail]['name']}) at ({atoms[tail]['x']:.2f}, {atoms[tail]['y']:.2f}, {atoms[tail]['z']:.2f})")
    else:
        print("# NO HEAD/TAIL PAIR FOUND — molecule is not a polymerizable monomer")


if __name__ == '__main__':
    main()
