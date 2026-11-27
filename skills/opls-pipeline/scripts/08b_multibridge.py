#!/usr/bin/env python3
"""
08b_multibridge.py <input.mol2> <design_in.json> <design_out.json>

Second-chance fragmentation, for designs 08_auto_design.py cannot express.

08_auto_design.py builds ONE bridge per cut, and that bridge has to cover every
term crossing the cut at once. Where several ring systems meet at a single hub
atom -- a spiro centre, say -- one bridge is forced to swallow all of them and
overshoots the size cap, even though no single term needs them all: an angle
needs two of the hub's neighbours, never four.

This pass keeps the fragments that already fit and rebuilds the rest as a set of
smaller fragments, one grown around each term that nothing covers. It is only
worth running when the first design fails; it is never a substitute for it.

Coverage is decided by importing 04_preflight_cuts.py's own functions, so this
cannot disagree with the check that will judge the result.

Exit 0 with a written design, or 3 with the reason it is impossible.
"""

import argparse
import collections
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent.resolve()
sys.path.insert(0, str(HERE.parent.parent / 'structure-analyze' / 'scripts'))


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ad = _load('ad', '08_auto_design.py')
pf = _load('pf', '04_preflight_cuts.py')

def close_set(seed, adj, bonds_by_key, ring_systems, atoms, ring_bonds=frozenset()):
    """Expand until the boundary can legally be cut, then take the hydrogens.

    A bond an H cap cannot stand in for -- aromatic, amide, triple, or any bond
    inside a ring (08_auto_design.uncappable) -- must not end a fragment; the
    whole ring system comes in instead. Hydrogens on kept atoms belong to the
    fragment -- cutting a C-H would only cap it with another H.
    """
    S = set(seed)
    changed = True
    while changed:
        changed = False
        for a in list(S):
            for b in adj[a]:
                if b in S:
                    continue
                key = frozenset({a, b})
                if ad.uncappable(key, bonds_by_key[key]['order'], ring_bonds):
                    sysx = next((r for r in ring_systems if b in r), None)
                    add = (sysx - S) if sysx else {b}
                    if add:
                        S |= add
                        changed = True
    for a in list(S):
        for b in adj[a]:
            if atoms[b]['sybyl'] == 'H':
                S.add(b)
    return S


def grow(seed, adj, hops):
    S = set(seed)
    frontier = set(seed)
    for _ in range(hops):
        nxt = {b for a in frontier for b in adj[a] if b not in S}
        S |= nxt
        frontier = nxt
    return S


def to_cuts(S, adj, bonds_by_key, ring_bonds=frozenset()):
    cuts = []
    for a in sorted(S):
        for b in sorted(adj[a]):
            if b in S:
                continue
            key = frozenset({a, b})
            order = bonds_by_key[key]['order']
            if ad.uncappable(key, order, ring_bonds):
                raise RuntimeError(f'boundary {a}-{b} is {order}; set was not closed')
            cuts.append({'a': a, 'b': b, 'keep': 'A'})
    return cuts


def analyse(design, atoms_by_id, adj, bonds, R):
    """Coverage, via preflight's own code. Returns (frags, uncovered terms)."""
    frags = []
    for fd in design['fragments']:
        kept, caps = pf.process_fragment(atoms_by_id, adj, fd['cuts'])
        frags.append({'name': fd['name'], 'kept': kept, 'caps': caps,
                      'size': len(kept) + len(caps),
                      'dist': pf.compute_dist_from_caps(adj, kept, caps)})

    def covered(tup):
        return any(all(a in f['kept'] and f['dist'].get(a, float('inf')) > R
                       for a in tup) for f in frags)

    terms = []
    for b in bonds:
        terms.append(('bond', (b['a'], b['b'])))
    for a in atoms_by_id:
        nb = sorted(adj[a])
        for i in range(len(nb)):
            for j in range(i + 1, len(nb)):
                terms.append(('angle', (nb[i], a, nb[j])))
    return frags, [t for t in terms if not covered(t[1])]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input_mol2')
    ap.add_argument('design_in')
    ap.add_argument('design_out')
    ap.add_argument('--R', type=int, default=2)
    ap.add_argument('--hardcap', type=int, default=None)
    args = ap.parse_args()

    atoms, bonds = ad.parse_mol2(args.input_mol2)
    adj = ad.build_adj(atoms, bonds)
    bbk = {frozenset({b['a'], b['b']}): b for b in bonds}
    _, res = ad.run_structure(args.input_mol2)
    rings = res['ring_systems']
    ring_bonds = ad.ring_bond_keys(res.get('all_rings') or [], adj)

    design = json.load(open(args.design_in))
    cap = args.hardcap or design.get('size_hardcap') or ad.PREFLIGHT_HARDCAP

    # Keep every fragment that already fits; the oversized ones are what this
    # pass exists to replace.
    kept_frags, dropped = [], []
    for fd in design['fragments']:
        k, c = pf.process_fragment(atoms, adj, fd['cuts'])
        (kept_frags if len(k) + len(c) <= cap else dropped).append(fd)
    print(f"# kept {len(kept_frags)} fragment(s) that fit; "
          f"dropped {len(dropped)} oversized: {[d['name'] for d in dropped]}")

    work = dict(design)
    work['fragments'] = list(kept_frags)
    added = 0
    while True:
        frags, uncov = analyse(work, atoms, adj, bonds, args.R)
        if not uncov:
            break
        kind, tup = uncov[0]
        # Reach R+1 bonds beyond the term so every one of its atoms ends up
        # further than R from any cap -- which is what preflight demands. Then
        # keep growing while it still fits: a bigger fragment covers more terms,
        # and each fragment costs a LigParGen run, so the minimum viable one is
        # the expensive choice.
        best = None
        for hops in range(args.R + 1, args.R + 12):
            S = close_set(grow(set(tup), adj, hops), adj, bbk, rings, atoms, ring_bonds)
            try:
                cuts = to_cuts(S, adj, bbk, ring_bonds)
            except RuntimeError:
                break
            k, c = pf.process_fragment(atoms, adj, cuts)
            size = len(k) + len(c)
            if size > cap:
                break
            best = (cuts, size)
            if size == len(atoms):
                break
        if best is None:
            S = close_set(grow(set(tup), adj, args.R + 1), adj, bbk, rings, atoms, ring_bonds)
            k, c = pf.process_fragment(atoms, adj, to_cuts(S, adj, bbk, ring_bonds))
            print(f"# STUCK: the smallest fragment covering {kind} {tup} is "
                  f"{len(k) + len(c)} atoms, over the {cap} cap", file=sys.stderr)
            return 3
        cuts, size = best
        added += 1
        name = f'fragM{added}'
        work['fragments'].append({'name': name, 'cuts': cuts})
        print(f"#   +{name}: {size} atoms, covers {kind} {tup} "
              f"({len(uncov)} term(s) were uncovered)")
        if added > 40:
            print("# STUCK: too many fragments; giving up", file=sys.stderr)
            return 3

    # Backward elimination: the greedy adds a fragment per uncovered term, and a
    # later, larger one often subsumes an earlier one. Every fragment is a
    # LigParGen run, so drop any whose removal still leaves full coverage.
    pruned = 0
    for fd in list(work['fragments']):
        if not fd['name'].startswith('fragM'):
            continue
        trial = dict(work)
        trial['fragments'] = [f for f in work['fragments'] if f is not fd]
        if not analyse(trial, atoms, adj, bonds, args.R)[1]:
            work = trial
            pruned += 1
    if pruned:
        print(f"# pruned {pruned} redundant fragment(s)")

    work['_multibridge'] = True
    json.dump(work, open(args.design_out, 'w'), indent=2)
    print(f"# WROTE {args.design_out}: {len(work['fragments'])} fragments "
          f"({len(kept_frags)} kept + {added} new)")
    return 0


if __name__ == '__main__':
    sys.exit(main())
