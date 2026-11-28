#!/usr/bin/env python3
"""
08_auto_design.py — automatic fragmentation design generator.

Reads a mol2, runs structure-analyze's detect_all() in-process, picks cut
bonds, auto-generates bridge fragments where needed, and emits a design
JSON that 04_preflight_cuts.py accepts directly.

Algorithm (see README.md Section 5 and team-planner verdict):

  1. atoms <= 200  →  whole-molecule design (single fragment, no cuts).
  2. atoms >  200  →  greedy cut selection:
       T1: alkyl sp3-sp3 deep in sidechain  →  0 bridges.
           Requires arm length >= 5 heavy atoms; cut at floor(N/2).
       T3: backbone inter-ring-system single bond  →  1 bridge per cut.
       Forbidden bonds: aromatic / amide / triple / in-ring (ring closure).
  3. For each cut, decide if a bridge is needed:
       need_bridge = (min graph-dist from either endpoint to a ring atom) <= 3.
  4. Grow each bridge by BFS radius N=8. If the bridge boundary hits an
     aromatic/amide/triple bond, extend through the full ring system.
  5. Emit design JSON. Run 04_preflight_cuts.py; if PASS, done.

Usage:
    08_auto_design.py <input.mol2> <output_design.json> [--R 2] [--radius 8]
"""
import sys
import os
import json
import argparse
from collections import defaultdict, deque
from pathlib import Path

HERE = Path(__file__).parent.resolve()
STRUCTURE_SKILL = HERE.parent.parent / 'structure-analyze' / 'scripts'
sys.path.insert(0, str(STRUCTURE_SKILL))
import auto_detect  # noqa: E402


FORBIDDEN_ORDERS = {'3', 'am'}
LEGAL_ORDERS = {'1', '2'}   # ar NOT legal as cut
BRIDGE_HARDCAP = 150
# Bridge fragments near ~190 atoms hit BOSS silent death (observed: a 184-atom
# bridge failed silently), hence the hardcap above.
#
# Three thresholds are kept separate — do not collapse them into one:
#   FRAG_HARDCAP    — cut-selection gate; max keep-fragment size in atoms+caps.
#                      If exceeded, design fails. Ceiling for the design.
#   BRIDGE_MERGE_LIMIT — merge-prevention; if union of two overlapping bridges
#                      exceeds this, keep disjoint. Lower → smaller bridges.
#   PREFLIGHT_HARDCAP  — written to design.json; preflight's bound on mol2 atoms
#                      (kept+caps). Empirically must stay <= ~180 to avoid BOSS
#                      silent death (184-atom LigParGen input = 181 mol2 + 3 dummy).
# Overridable so a molecule that would fit the whole route can still be forced
# down the fragmented one -- the whole-vs-fragmented regression test needs the
# same molecule through both paths, and --force-fragment alone only skips the
# whole attempt: it leaves this gate at 170, so a smaller molecule yields one
# fragment with zero cuts and the stitcher has nothing to stitch.
FRAG_HARDCAP = int(os.environ.get("OPLS_FRAG_HARDCAP", 170))
BRIDGE_MERGE_LIMIT = 130   # below 140 (PM6's two-bridge union heavy-atom count)
PREFLIGHT_HARDCAP = 175    # written to design.json
# Whole-molecule LigParGen is attempted first for any molecule at or below this
# atom count; larger molecules go straight to fragmentation. BOSS hard-caps
# around 200 input atoms, so the whole attempt has a real chance up to here.
# If the whole attempt fails at run time (BOSS silent death / truncated output),
# 09_run_pipeline.sh re-runs this designer with --force-fragment to fall back.
WHOLE_ATTEMPT_MAX = 200


# ============================================================
# mol2 parser (atoms + bonds with orders)
# ============================================================

def parse_mol2(path):
    atoms = {}
    bonds = []
    sec = None
    for line in open(path):
        s = line.strip()
        if s.startswith('@<TRIPOS>'):
            sec = s[len('@<TRIPOS>'):].strip()
            continue
        if not s:
            continue
        if sec == 'ATOM':
            p = s.split()
            if len(p) >= 6 and p[0].isdigit():
                atoms[int(p[0])] = {
                    'id': int(p[0]), 'name': p[1], 'sybyl': p[5],
                    'x': float(p[2]), 'y': float(p[3]), 'z': float(p[4]),
                }
        elif sec == 'BOND':
            p = s.split()
            if len(p) >= 4 and p[0].isdigit():
                bonds.append({'id': int(p[0]), 'a': int(p[1]), 'b': int(p[2]),
                              'order': p[3]})
    return atoms, bonds


def build_adj(atoms, bonds):
    adj = {aid: set() for aid in atoms}
    for bd in bonds:
        adj[bd['a']].add(bd['b'])
        adj[bd['b']].add(bd['a'])
    return adj


def bfs_dist(adj, source, blocked_bonds=None):
    blocked = blocked_bonds or set()
    d = {source: 0}
    q = deque([source])
    while q:
        u = q.popleft()
        for v in adj[u]:
            if frozenset({u, v}) in blocked:
                continue
            if v not in d:
                d[v] = d[u] + 1
                q.append(v)
    return d


# ============================================================
# Structural analysis via structure-analyze
# ============================================================

def run_structure(path):
    """Return the dict from auto_detect.detect_all(), with the mol2 bond
    orders merged so we can look up bond legality."""
    # mol2 → auto_detect data dict (bypass VMD, as in describe_molecule.py)
    sys.path.insert(0, str(HERE.parent.parent / 'structure-analyze' / 'scripts'))
    from describe_molecule import mol2_to_data_dict
    data = mol2_to_data_dict(path)
    result = auto_detect.detect_all(data)
    return data, result


# ============================================================
# Cut candidate ranking
# ============================================================

def rank_alkyl_cuts(result, adj, bonds_by_key, R, R_ring_adj):
    """
    For each sidechain arm, propose the deepest legal cut.

    arm = ordered list [a0, a1, ..., aN-1] of heavy atoms, junction → terminus.
    Cut bond is (a_{k-1}, a_k) for some k in 1..N-1.

    Constraints (from planner):
      - junction trusted: k + 1 > R_ring_adj      → k >= R_ring_adj
      - right piece trusted: N - k > R            → k <= N - R - 1
    Prefer k = floor(N/2) when both constraints satisfied; else the
    deepest k that satisfies both (larger k → farther from ring).

    Returns list of (u, v, tier=1, arm_idx, k).
    """
    candidates = []
    arms = result['sidechain_arms']
    for idx, arm in enumerate(arms):
        N = len(arm)
        # junction atom is the ring-side neighbor of arm[0]; distance-from-ring
        # is encoded: arm[0] is 1 bond from junction, etc.
        # Cut position k ∈ [1, N-1]; cut bond is (arm[k-1], arm[k]).
        k_min = R_ring_adj      # k >= R_ring_adj (so ring atoms trusted)
        k_max = N - R - 1       # k <= N - R - 1 (so arm tip trusted)
        if k_min > k_max:
            continue            # arm too short
        k_pref = N // 2
        k = max(k_min, min(k_max, k_pref))
        u, v = arm[k - 1], arm[k]
        key = frozenset({u, v})
        if key not in bonds_by_key:
            continue
        if bonds_by_key[key]['order'] not in LEGAL_ORDERS:
            continue
        candidates.append({
            'tier': 1, 'u': u, 'v': v, 'arm_idx': idx, 'k': k, 'N': N,
            'bridge_needed': False,
        })
    return candidates


def rank_backbone_cuts(result, bonds_by_key):
    """Each backbone bond is a T3 candidate. Bridges required."""
    candidates = []
    for a, b in result['backbone_bonds']:
        key = frozenset({a, b})
        if key not in bonds_by_key:
            continue
        if bonds_by_key[key]['order'] not in LEGAL_ORDERS:
            continue
        candidates.append({
            'tier': 3, 'u': a, 'v': b,
            'bridge_needed': True,
        })
    return candidates


# ============================================================
# Bridge growth
# ============================================================

def ring_bond_keys(adj):
    """Every bond that lies inside a ring of any size, as frozenset keys: a bond
    whose two atoms stay connected when it is removed (the test of
    04_preflight_cuts.py). Decided from the topology alone, so a ring written in
    Kekule form, or larger than the rings structure-analyze finds, counts too.
    """
    keys = set()
    for a in adj:
        for b in adj[a]:
            if a < b and len(adj[a]) > 1 and len(adj[b]) > 1 and connected_without(adj, a, b):
                keys.add(frozenset({a, b}))
    return keys


def connected_without(adj, a, b):
    """True when a reaches b without using the bond a-b."""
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


def uncappable(key, order, ring_bonds):
    """True when a bond must not become a cut: an H cap cannot stand in for it.

    Aromatic, amide and triple bonds by label, plus any bond inside a ring
    whatever its label.
    """
    return order in ('ar', 'am', '3') or key in ring_bonds


def grow_bridge(u, v, adj, bonds_by_key, ring_systems, radius=8,
                ring_bonds=frozenset()):
    """
    BFS outward from {u, v} up to `radius` bonds. If the bridge boundary
    would terminate at a bond that cannot be capped -- aromatic, amide, triple,
    or any ring bond -- pull the whole ring-system into the bridge instead.
    """
    # Map atom → index of its ring system (or None)
    atom_to_sys = {}
    for i, s in enumerate(ring_systems):
        for a in s:
            atom_to_sys[a] = i

    bridge = {u, v}
    frontier = {u, v}
    for step in range(radius):
        new_frontier = set()
        for a in frontier:
            for b in adj[a]:
                if b in bridge:
                    continue
                key = frozenset({a, b})
                order = bonds_by_key[key]['order']
                if uncappable(key, order, ring_bonds):
                    # Can't terminate bridge here.
                    # Swallow the whole ring-system of b (or amide neighborhood).
                    if b in atom_to_sys:
                        sys_idx = atom_to_sys[b]
                        new_frontier |= (ring_systems[sys_idx] - bridge)
                    else:
                        new_frontier.add(b)
                else:
                    new_frontier.add(b)
        bridge |= new_frontier
        frontier = new_frontier
        if len(bridge) > BRIDGE_HARDCAP:
            break

    # Final boundary pass: if any boundary bond is still aromatic/amide/triple,
    # extend through that ring system.
    #
    # This runs to completion regardless of size. It used to stop once the bridge
    # reached BRIDGE_HARDCAP, which meant a bridge that overshot during BFS was
    # handed to bridge_to_cuts still open; that raises RuntimeError and kills the
    # whole design for this cut, even when closing it would have produced a valid
    # bridge that preflight could then judge on size. Size is preflight's call --
    # closure is not optional, because an aromatic ring cannot be capped.
    changed = True
    while changed:
        changed = False
        for a in list(bridge):
            for b in adj[a]:
                if b in bridge:
                    continue
                key = frozenset({a, b})
                order = bonds_by_key[key]['order']
                if uncappable(key, order, ring_bonds):
                    if b in atom_to_sys:
                        add = ring_systems[atom_to_sys[b]] - bridge
                    else:
                        add = {b}
                    if add:
                        bridge |= add
                        changed = True
    return bridge


def bridge_to_cuts(bridge_atoms, adj, bonds_by_key, ring_bonds=frozenset()):
    """Given a bridge atom-set, return the cut list that carves it out of the
    parent molecule. Every bond with one endpoint inside bridge and one outside
    becomes a cut with keep='A' on the inside atom.

    Fails loudly if any boundary bond is aromatic/amide/triple — grow_bridge
    should have expanded through any such bond. Hitting one here means the
    bridge hit BRIDGE_HARDCAP before closing cleanly; the cut is illegal and
    the design must be rejected rather than silently shipped to LigParGen.
    """
    cuts = []
    for a in sorted(bridge_atoms):
        for b in sorted(adj[a]):
            if b in bridge_atoms:
                continue
            order = bonds_by_key[frozenset({a, b})]['order']
            if order in ('ar', 'am', '3'):
                raise RuntimeError(
                    f'Bridge boundary hit illegal bond {a}-{b} (order={order}). '
                    f'grow_bridge could not close cleanly within BRIDGE_HARDCAP. '
                    f'Either enlarge the hardcap or pick a different cut.'
                )
            if frozenset({a, b}) in ring_bonds:
                raise RuntimeError(
                    f'Bridge boundary hit ring bond {a}-{b} (order={order}). '
                    f'A ring cannot be capped with H -- grow_bridge should have '
                    f'swallowed the whole ring system. Enlarge the hardcap or '
                    f'pick a different cut.'
                )
            if order not in LEGAL_ORDERS:
                raise RuntimeError(
                    f'Bridge boundary bond {a}-{b} order={order!r} not in {LEGAL_ORDERS}.'
                )
            cuts.append({'a': a, 'b': b, 'keep': 'A'})
    return cuts


# ============================================================
# Keep-fragment derivation from cut set
# ============================================================

def derive_keep_fragments(atoms, adj, cuts, bonds_by_key):
    """Remove the cut bonds; each connected component becomes a keep-fragment.
    Returns a list of (atom_set, local_cut_list) where local_cut_list uses
    keep='A' if component contains 'a', else 'B'."""
    removed = {frozenset({c['u'], c['v']}) for c in cuts}
    # BFS to find components
    seen = set()
    components = []
    for start in sorted(atoms):
        if start in seen:
            continue
        comp = set()
        q = deque([start])
        while q:
            u = q.popleft()
            if u in comp:
                continue
            comp.add(u)
            for v in adj[u]:
                if frozenset({u, v}) in removed:
                    continue
                if v not in comp:
                    q.append(v)
        seen |= comp
        components.append(comp)

    frag_descriptions = []
    for comp in components:
        local_cuts = []
        for c in cuts:
            if c['u'] in comp:
                local_cuts.append({'a': c['u'], 'b': c['v'], 'keep': 'A'})
            elif c['v'] in comp:
                local_cuts.append({'a': c['u'], 'b': c['v'], 'keep': 'B'})
        frag_descriptions.append((comp, local_cuts))
    return frag_descriptions


def estimate_frag_size(comp_atoms, cuts, adj):
    """Approximate fragment atom count = kept atoms + one cap H per cut."""
    return len(comp_atoms) + len(cuts)


# ============================================================
# Top-level design
# ============================================================

def design_whole(input_mol2, atoms):
    return {
        'input_mol2': os.path.abspath(input_mol2),
        'R': 2,
        'size_target': [100, 150],
        # For a whole-molecule design the single 'fragment' IS the molecule, so
        # its size cap is the whole-attempt ceiling (BOSS's real limit), not the
        # per-fragment PREFLIGHT_HARDCAP used for carved fragments. If BOSS still
        # fails at run time, 09_run_pipeline.sh falls back to fragmentation.
        'size_hardcap': WHOLE_ATTEMPT_MAX,
        'fragments': [
            {'name': 'whole', 'cuts': []}
        ],
    }


def design_fragmented(input_mol2, atoms, adj, bonds_by_key, result,
                      R=2, R_ring_adj=3, bridge_radius=8):
    # Bonds no H cap can stand in for. Computed from topology, not bond labels,
    # so a Kekule-written aromatic ring is protected exactly like an 'ar' one.
    ring_bonds = ring_bond_keys(adj)

    # 1. Collect candidates
    alkyl = rank_alkyl_cuts(result, adj, bonds_by_key, R, R_ring_adj)
    backbone = rank_backbone_cuts(result, bonds_by_key)
    # Never offer a ring bond as a cut, whatever its label says.
    alkyl = [c for c in alkyl
             if frozenset({c['u'], c['v']}) not in ring_bonds]
    backbone = [c for c in backbone
                if frozenset({c['u'], c['v']}) not in ring_bonds]

    # 2. Greedy selection: keep adding cuts (alkyl preferred, then backbone)
    # while max-fragment-size > SIZE_TARGET_HI. This drives toward symmetric,
    # well-balanced designs (e.g. BO with 2 alkyl cuts on opposite-side arms,
    # IEICO-4F with 2 symmetric backbone cuts).
    # 180 leaves comfortable margin under the 200 hardcap AND matches the
    # validated BO design (2 alkyl cuts, main=178 atoms).
    target_hi = 180
    chosen_cuts = []

    def frag_sizes(cuts):
        frags = derive_keep_fragments(atoms, adj, cuts, bonds_by_key)
        return [estimate_frag_size(comp, lcuts, adj) for comp, lcuts in frags]

    def current_max():
        return max(frag_sizes(chosen_cuts)) if chosen_cuts else len(atoms)

    # Unified candidate pool: pick the cut that most reduces max-frag each
    # iteration. Alkyl tier is tiebreak only (avoids unnecessary bridges).
    pool = list(alkyl) + list(backbone)

    def pick_best():
        """Return (cand, new_max) that most reduces max-frag. Ties broken by
        tier (alkyl=1 preferred) then by longer sidechain arm (alkyl) /
        deterministic (u,v) ordering (backbone)."""
        baseline = current_max()
        best = None
        best_key = None   # (new_max_ascending, tier_ascending, -arm_length, u, v)
        for c in pool:
            if c in chosen_cuts:
                continue
            sizes = frag_sizes(chosen_cuts + [c])
            m = max(sizes)
            if m >= baseline:
                continue
            key = (m, c['tier'], -c.get('N', 0), c['u'], c['v'])
            if best_key is None or key < best_key:
                best_key = key
                best = c
        return best, (best_key[0] if best_key else baseline)

    def pick_best_oversize(threshold=None):
        """Rank by TOTAL oversize instead of the single largest fragment.

        pick_best() requires every cut to lower the maximum immediately. On a
        symmetric chain that stops after one cut: a 40-mer splits into two equal
        halves, and cutting either half leaves the other at the same maximum, so
        no candidate qualifies and the search ends with fragments twice the cap.

        Summing how far every fragment exceeds the target instead lets a cut that
        fixes one half be accepted while the other is still large, and the next
        iteration deals with that one. Same candidate pool, same tie-breaks.
        """
        t = target_hi if threshold is None else threshold

        def oversize(sizes):
            return sum(max(0, x - t) for x in sizes)
        baseline = oversize(frag_sizes(chosen_cuts)) if chosen_cuts \
            else oversize([len(atoms)])
        best = None
        best_key = None
        for c in pool:
            if c in chosen_cuts:
                continue
            sizes = frag_sizes(chosen_cuts + [c])
            o = oversize(sizes)
            if o >= baseline:
                continue
            key = (o, max(sizes), c['tier'], -c.get('N', 0), c['u'], c['v'])
            if best_key is None or key < best_key:
                best_key = key
                best = c
        return best

    while current_max() > target_hi:
        best, new_max = pick_best()
        if best is None:
            # Nothing lowers the maximum on its own. Fall back to reducing total
            # oversize, which keeps making progress on a chain of equal pieces.
            best = pick_best_oversize()
            if best is None:
                break
        chosen_cuts.append(best)
        continue

    # target_hi is 180, deliberately above FRAG_HARDCAP (170) because it matches
    # a validated design whose main fragment is 178. That is fine when the cap is
    # checked separately -- but the loop above stops as soon as it reaches 180,
    # so a chain can exit at 178 and be rejected. Keep cutting while anything is
    # still over the cap, aiming the oversize pass at the cap rather than at 180.
    while current_max() > FRAG_HARDCAP:
        best = pick_best()[0] or pick_best_oversize(FRAG_HARDCAP)
        if best is None:
            break
        chosen_cuts.append(best)

    if not chosen_cuts and len(pool) == 0:
        raise RuntimeError('No legal cuts found: no candidate bond (side-chain or backbone, single or '
                           'double, outside every ring). Unfragmentable.')

    # Fallback: greedy can get stuck in a local minimum (e.g. symmetric polymer
    # trimer where one central cut beats zero cuts but no further SINGLE cut
    # improves — combining 2 different cuts does). Try exhaustive 2-cut to
    # 4-cut combinations from the full pool.
    if current_max() > FRAG_HARDCAP:
        from itertools import combinations
        from math import comb
        # Bound the exhaustive search. It is C(pool, K) with the fragment sizes
        # recomputed for every combination, and the pool is the alkyl candidates
        # plus the backbone ones. On a 40-mer of polystyrene the pool is 2927,
        # so C(pool, 4) is 3e12 -- an hour of CPU that cannot finish, and that
        # could not have helped anyway, since a chain that long needs far more
        # than four cuts. Greedy has already done the work that matters.
        MAX_COMBOS = 200_000
        # Prefer backbone cuts (tier 3) for inter-monomer cleavage.
        best_combo = None
        best_combo_max = current_max()
        for K in (2, 3, 4):
            if len(pool) < K:
                continue
            if comb(len(pool), K) > MAX_COMBOS:
                print(f"# skipping exhaustive {K}-cut search: "
                      f"C({len(pool)},{K}) = {comb(len(pool), K):,} > {MAX_COMBOS:,}")
                continue
            found_target = False
            for combo in combinations(pool, K):
                sizes = frag_sizes(list(combo))
                m = max(sizes)
                if m < best_combo_max:
                    best_combo_max = m
                    best_combo = list(combo)
                    if m <= target_hi:
                        found_target = True
                        break
            if found_target:
                break
        if best_combo is not None and best_combo_max <= FRAG_HARDCAP:
            chosen_cuts = best_combo
            print(f'# greedy stuck; combinatorial fallback chose {len(best_combo)} cuts '
                  f'→ max={best_combo_max}')
        else:
            raise RuntimeError(
                f'Could not reduce all fragments to <= {FRAG_HARDCAP} atoms. '
                f'Sizes after greedy: {frag_sizes(chosen_cuts)}. '
                f'Best combinatorial max: {best_combo_max}.')

    # Every cut gets a bridge (empirically required for complete coverage —
    # validated on Y6 2-frag, BO, PM6 trimer).
    for c in chosen_cuts:
        c['bridge_needed'] = True

    # 3. Grow a bridge atom-set per cut, then merge any that overlap.
    # Overlap → one merged bridge covers the span; avoids double-parameterizing
    # shared atoms (which could produce conflicting types downstream).
    raw_bridges = []
    for c in chosen_cuts:
        batoms = grow_bridge(c['u'], c['v'], adj, bonds_by_key,
                             result['ring_systems'], radius=bridge_radius,
                             ring_bonds=ring_bonds)
        raw_bridges.append({'atoms': set(batoms), 'centers': [[c['u'], c['v']]]})

    # Merge overlapping bridges, BUT only if the merged set stays ≤ BRIDGE_MERGE_LIMIT.
    # For polymer trimers with 2 inter-monomer cuts, the 2 bridges share a few
    # atoms in the middle monomer but their union would exceed BOSS silent-death;
    # keep them disjoint (validated PM6 design used 2 separate bridges).
    merged = True
    while merged:
        merged = False
        for i in range(len(raw_bridges)):
            for j in range(i + 1, len(raw_bridges)):
                if raw_bridges[i]['atoms'] & raw_bridges[j]['atoms']:
                    union = raw_bridges[i]['atoms'] | raw_bridges[j]['atoms']
                    if len(union) > BRIDGE_MERGE_LIMIT:
                        continue   # keep disjoint; overlap is acceptable
                    raw_bridges[i]['atoms'] = union
                    raw_bridges[i]['centers'].extend(raw_bridges[j]['centers'])
                    del raw_bridges[j]
                    merged = True
                    break
            if merged:
                break

    # Final hardcap check (single bridge could still exceed if one cut grabbed
    # a huge ring system).
    for b in raw_bridges:
        if len(b['atoms']) > FRAG_HARDCAP:
            raise RuntimeError(
                f'Bridge at centers {b["centers"]} has {len(b["atoms"])} '
                f'atoms > {FRAG_HARDCAP}. Reduce bridge_radius or pick farther-apart cuts.'
            )

    # 4. Build fragment list.
    # 4a. Keep fragments.
    frag_list = []
    keeps = derive_keep_fragments(atoms, adj, chosen_cuts, bonds_by_key)
    # Sanity: every cut must be incident to at least one keep-fragment.
    incident = {frozenset({c['u'], c['v']}): False for c in chosen_cuts}
    for comp, _ in keeps:
        for c in chosen_cuts:
            if c['u'] in comp or c['v'] in comp:
                incident[frozenset({c['u'], c['v']})] = True
    orphan = [k for k, v in incident.items() if not v]
    if orphan:
        raise RuntimeError(f'Cut bonds not incident to any keep-fragment: {orphan}')

    for i, (comp, lcuts) in enumerate(keeps):
        frag_list.append({
            'name': f'fragK{i+1}',
            'cuts': lcuts,
            '_atom_count': estimate_frag_size(comp, lcuts, adj),
        })

    # 4b. Bridge fragments (one per merged bridge group).
    for bi, b in enumerate(raw_bridges, start=1):
        bcuts = bridge_to_cuts(b['atoms'], adj, bonds_by_key, ring_bonds)
        frag_list.append({
            'name': f'fragJ{bi}',
            'cuts': bcuts,
            '_atom_count': len(b['atoms']) + len(bcuts),
            '_bridge_centers': b['centers'],
            '_bridge_size': len(b['atoms']),
        })

    return {
        'input_mol2': os.path.abspath(input_mol2),
        'R': R,
        'size_target': [100, 150],
        'size_hardcap': PREFLIGHT_HARDCAP,
        'fragments': frag_list,
        '_chosen_cuts': [{'u': c['u'], 'v': c['v'], 'tier': c['tier'],
                          'bridge_needed': c['bridge_needed']} for c in chosen_cuts],
    }


# ============================================================
# Main
# ============================================================

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input_mol2')
    ap.add_argument('output_json')
    ap.add_argument('--R', type=int, default=2)
    ap.add_argument('--R-ring-adj', type=int, default=3)
    ap.add_argument('--radius', type=int, default=8,
                    help='bridge growth radius in bonds')
    ap.add_argument('--force-fragment', action='store_true',
                    help='skip the whole-molecule attempt and force '
                         'fragmentation (used by 09_run_pipeline.sh fallback '
                         'after a failed whole attempt)')
    args = ap.parse_args()

    atoms_dict, bonds = parse_mol2(args.input_mol2)
    atoms = set(atoms_dict.keys())
    adj = build_adj(atoms_dict, bonds)
    bonds_by_key = {frozenset({b['a'], b['b']}): b for b in bonds}

    n_atoms = len(atoms)
    print(f"# 08_auto_design.py")
    print(f"INPUT={args.input_mol2}")
    print(f"N_ATOMS={n_atoms}  N_BONDS={len(bonds)}")

    if n_atoms <= WHOLE_ATTEMPT_MAX and not args.force_fragment:
        design = design_whole(args.input_mol2, atoms)
        print(f"DECISION: whole-molecule LigParGen (atoms <= {WHOLE_ATTEMPT_MAX})")
    else:
        _, result = run_structure(args.input_mol2)
        print(f"RING_SYSTEMS: {[len(s) for s in result['ring_systems']]}")
        print(f"BACKBONE_BONDS: {len(result['backbone_bonds'])}")
        print(f"SIDECHAIN_ARMS: {[len(a) for a in result['sidechain_arms']]}")
        design = design_fragmented(args.input_mol2, atoms, adj, bonds_by_key,
                                   result, R=args.R, R_ring_adj=args.R_ring_adj,
                                   bridge_radius=args.radius)
        print(f"DECISION: fragment + bridge")
        print(f"CHOSEN_CUTS: {design.get('_chosen_cuts', [])}")
        for f in design['fragments']:
            print(f"  {f['name']}: size={f.get('_atom_count')}  ncuts={len(f['cuts'])}")

    # Strip internal fields before writing
    clean_frags = []
    for f in design['fragments']:
        clean_frags.append({'name': f['name'], 'cuts': f['cuts']})
    design_out = {k: v for k, v in design.items() if not k.startswith('_')}
    design_out['fragments'] = clean_frags

    with open(args.output_json, 'w') as fh:
        json.dump(design_out, fh, indent=2)
    print(f"WROTE: {args.output_json}")


if __name__ == '__main__':
    main()
