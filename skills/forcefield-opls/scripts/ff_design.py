"""ff_design.py -- the steps plan.py runs to design the fragments: sanitize the mol2,
design the cuts and bridges, check them (preflight), the multi-bridge second chance, and carve a
fragment. One function each.

STEPS maps the file name each step had as a script of its own to its main(); plan.py runs them
by that name, with the command line the script took.
"""

import argparse
import collections
import json
import math
import os
import sys
from collections import defaultdict
from collections import defaultdict, deque
from pathlib import Path

HERE = Path(__file__).parent.resolve()
# OPLS_RING_CUTS=allow: a bond inside a ring may be a cut (both ends capped with H). Unset: never.
RING_CUTS = os.environ.get("OPLS_RING_CUTS") == "allow"
sys.path.insert(0, str(HERE.parent.parent / 'structure-analyze' / 'scripts'))
import auto_detect  # noqa: E402


# ============================================================================
# 00_sanitize_sybyl.py: 00_sanitize_sybyl.py — pre-process a Tripos mol2 to fix SYBYL atom-type
# ============================================================================

def sanitize_parse_mol2(path):
    text = open(path, 'rb').read().decode('utf-8', errors='replace')
    # Normalize CRLF -> LF
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    lines = text.split('\n')

    atoms = {}        # id -> (line_index, fields list, raw_line)
    bonds = []        # (id, a, b, order)
    sect = None
    for i, l in enumerate(lines):
        s = l.strip()
        if s.startswith('@<TRIPOS>'):
            sect = s[len('@<TRIPOS>'):].strip()
            continue
        if not s:
            continue
        if sect == 'ATOM':
            p = l.split()
            if len(p) < 6 or not p[0].isdigit():
                continue
            atoms[int(p[0])] = (i, p, l)
        elif sect == 'BOND':
            p = l.split()
            if len(p) < 4 or not p[0].isdigit():
                continue
            try:
                bonds.append((int(p[0]), int(p[1]), int(p[2]), p[3]))
            except ValueError:
                continue
    return lines, atoms, bonds

def sanitize_sanitize(in_path, out_path):
    lines, atoms, bonds = sanitize_parse_mol2(in_path)

    # Build adjacency for O atoms typed O.co2
    nbrs = defaultdict(list)  # atom_id -> [(other_id, bond_order_str)]
    for _, a, b, order in bonds:
        nbrs[a].append((b, order))
        nbrs[b].append((a, order))

    changes = []  # (atom_id, old_type, new_type, reason)

    for aid, (li, fields, raw) in atoms.items():
        sybyl = fields[5]
        if sybyl != 'O.co2':
            continue
        attached = nbrs.get(aid, [])
        if len(attached) == 1:
            (_, ord_) = attached[0]
            if ord_ in ('2', 'ar'):
                new_type = 'O.2'
                reason = 'single-bond-order-2 → carbonyl'
            else:
                new_type = 'O.2'  # safest for terminal O
                reason = 'single neighbor → assume carbonyl'
            changes.append((aid, sybyl, new_type, reason))
        elif len(attached) == 2 and all(o == '1' for _, o in attached):
            new_type = 'O.3'
            reason = 'two single bonds → sp3 ester linker'
            changes.append((aid, sybyl, new_type, reason))
        elif len(attached) == 2:
            # mixed orders → leave it; let downstream surface the issue
            sys.stderr.write(f"WARN: O.co2 atom {aid} has mixed bond orders {[o for _,o in attached]}; not patching\n")
        else:
            sys.stderr.write(f"WARN: O.co2 atom {aid} has {len(attached)} neighbors; not patching\n")

    # Apply changes
    for aid, _, new_type, _ in changes:
        li, fields, raw = atoms[aid]
        # Replace 6th column (index 5) preserving the rest of the line as-is
        # (column-aligned mol2 writers vary; safest is whitespace-tokenize then
        # rejoin with single spaces).  But to minimize visual diff, do a
        # targeted replace of the SYBYL token only.
        old_token = fields[5]
        # Only replace the first occurrence of " O.co2 " in this line (atoms
        # never have " O.co2 " in their name field for standard MS output)
        # using whitespace-padded match.
        new_line = raw.replace(' ' + old_token + ' ', ' ' + new_type + ' ', 1)
        if new_line == raw:
            # fallback: token rebuild
            fields[5] = new_type
            new_line = ' '.join(fields)
        lines[li] = new_line

    # Emit
    out = '\n'.join(lines)
    if not out.endswith('\n'):
        out += '\n'
    open(out_path, 'w').write(out)

    if changes:
        sys.stderr.write(f"sanitize: {len(changes)} O.co2 atom(s) remapped:\n")
        for aid, old, new, reason in changes:
            sys.stderr.write(f"  atom {aid}: {old} -> {new}  ({reason})\n")
    else:
        sys.stderr.write("sanitize: no changes needed (no O.co2 atoms found)\n")

def sanitize_main():
    if len(sys.argv) != 3:
        sys.stderr.write("usage: 00_sanitize_sybyl.py <input.mol2> <output.mol2>\n")
        sys.exit(2)
    sanitize_sanitize(sys.argv[1], sys.argv[2])


# ============================================================================
# 08_auto_design.py: 08_auto_design.py — automatic fragmentation design generator.
# ============================================================================

design_FORBIDDEN_ORDERS = {'3', 'am'}

design_LEGAL_ORDERS = {'1', '2'}   # ar NOT legal as cut

design_BRIDGE_HARDCAP = 150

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
design_FRAG_HARDCAP = int(os.environ.get("OPLS_FRAG_HARDCAP", 170))

design_BRIDGE_MERGE_LIMIT = 130   # below 140 (PM6's two-bridge union heavy-atom count)

design_PREFLIGHT_HARDCAP = 175    # written to design.json

# Whole-molecule LigParGen is attempted first for any molecule at or below this
# atom count; larger molecules go straight to fragmentation. BOSS hard-caps
# around 200 input atoms, so the whole attempt has a real chance up to here.
# If the whole attempt fails at run time (BOSS silent death / truncated output),
# 09_run_pipeline.sh re-runs this designer with --force-fragment to fall back.
design_WHOLE_ATTEMPT_MAX = 200

def design_parse_mol2(path):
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

def design_build_adj(atoms, bonds):
    adj = {aid: set() for aid in atoms}
    for bd in bonds:
        adj[bd['a']].add(bd['b'])
        adj[bd['b']].add(bd['a'])
    return adj

def design_bfs_dist(adj, source, blocked_bonds=None):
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

def design_run_structure(path):
    """Return the dict from auto_detect.detect_all(), with the mol2 bond
    orders merged so we can look up bond legality."""
    # mol2 → auto_detect data dict (bypass VMD, as in describe_molecule.py)
    from describe_molecule import mol2_to_data_dict
    data = mol2_to_data_dict(path)
    result = auto_detect.detect_all(data)
    return data, result

def design_rank_alkyl_cuts(result, adj, bonds_by_key, R, R_ring_adj):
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
        if bonds_by_key[key]['order'] not in design_LEGAL_ORDERS:
            continue
        candidates.append({
            'tier': 1, 'u': u, 'v': v, 'arm_idx': idx, 'k': k, 'N': N,
            'bridge_needed': False,
        })
    return candidates

def design_rank_backbone_cuts(result, bonds_by_key):
    """Each backbone bond is a T3 candidate. Bridges required."""
    candidates = []
    for a, b in result['backbone_bonds']:
        key = frozenset({a, b})
        if key not in bonds_by_key:
            continue
        if bonds_by_key[key]['order'] not in design_LEGAL_ORDERS:
            continue
        candidates.append({
            'tier': 3, 'u': a, 'v': b,
            'bridge_needed': True,
        })
    return candidates

def design_ring_bond_keys(adj):
    """Every bond that lies inside a ring of any size, as frozenset keys (none when ring cuts are
    allowed, so no designer step protects them): a bond
    whose two atoms stay connected when it is removed (the test of
    04_preflight_cuts.py). Decided from the topology alone, so a ring written in
    Kekule form, or larger than the rings structure-analyze finds, counts too.
    """
    keys = set()
    if RING_CUTS:
        return keys
    for a in adj:
        for b in adj[a]:
            if a < b and len(adj[a]) > 1 and len(adj[b]) > 1 and design_connected_without(adj, a, b):
                keys.add(frozenset({a, b}))
    return keys

def design_connected_without(adj, a, b):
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

def design_uncappable(key, order, ring_bonds):
    """True when a bond must not become a cut: an H cap cannot stand in for it.

    Aromatic, amide and triple bonds by label, plus any bond inside a ring
    whatever its label.
    """
    return order in ('ar', 'am', '3') or key in ring_bonds

def design_grow_bridge(u, v, adj, bonds_by_key, ring_systems, radius=8,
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
                if design_uncappable(key, order, ring_bonds):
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
        if len(bridge) > design_BRIDGE_HARDCAP:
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
                if design_uncappable(key, order, ring_bonds):
                    if b in atom_to_sys:
                        add = ring_systems[atom_to_sys[b]] - bridge
                    else:
                        add = {b}
                    if add:
                        bridge |= add
                        changed = True
    return bridge

def design_bridge_to_cuts(bridge_atoms, adj, bonds_by_key, ring_bonds=frozenset()):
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
            if order not in design_LEGAL_ORDERS:
                raise RuntimeError(
                    f'Bridge boundary bond {a}-{b} order={order!r} not in {design_LEGAL_ORDERS}.'
                )
            cuts.append({'a': a, 'b': b, 'keep': 'A'})
    return cuts

def design_derive_keep_fragments(atoms, adj, cuts, bonds_by_key):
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

def design_estimate_frag_size(comp_atoms, cuts, adj):
    """Approximate fragment atom count = kept atoms + one cap H per cut."""
    return len(comp_atoms) + len(cuts)

def design_design_whole(input_mol2, atoms):
    return {
        'input_mol2': os.path.abspath(input_mol2),
        'R': 2,
        'size_target': [100, 150],
        # For a whole-molecule design the single 'fragment' IS the molecule, so
        # its size cap is the whole-attempt ceiling (BOSS's real limit), not the
        # per-fragment PREFLIGHT_HARDCAP used for carved fragments. If BOSS still
        # fails at run time, 09_run_pipeline.sh falls back to fragmentation.
        'size_hardcap': design_WHOLE_ATTEMPT_MAX,
        'fragments': [
            {'name': 'whole', 'cuts': []}
        ],
    }

def design_design_fragmented(input_mol2, atoms, adj, bonds_by_key, result,
                      R=2, R_ring_adj=3, bridge_radius=8):
    # Bonds no H cap can stand in for. Computed from topology, not bond labels,
    # so a Kekule-written aromatic ring is protected exactly like an 'ar' one.
    ring_bonds = design_ring_bond_keys(adj)

    # 1. Collect candidates
    alkyl = design_rank_alkyl_cuts(result, adj, bonds_by_key, R, R_ring_adj)
    backbone = design_rank_backbone_cuts(result, bonds_by_key)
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
        frags = design_derive_keep_fragments(atoms, adj, cuts, bonds_by_key)
        return [design_estimate_frag_size(comp, lcuts, adj) for comp, lcuts in frags]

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
        baseline = oversize(frag_sizes(chosen_cuts)) if chosen_cuts\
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
    while current_max() > design_FRAG_HARDCAP:
        best = pick_best()[0] or pick_best_oversize(design_FRAG_HARDCAP)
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
    if current_max() > design_FRAG_HARDCAP:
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
        if best_combo is not None and best_combo_max <= design_FRAG_HARDCAP:
            chosen_cuts = best_combo
            print(f'# greedy stuck; combinatorial fallback chose {len(best_combo)} cuts '
                  f'→ max={best_combo_max}')
        else:
            raise RuntimeError(
                f'Could not reduce all fragments to <= {design_FRAG_HARDCAP} atoms. '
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
        batoms = design_grow_bridge(c['u'], c['v'], adj, bonds_by_key,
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
                    if len(union) > design_BRIDGE_MERGE_LIMIT:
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
        if len(b['atoms']) > design_FRAG_HARDCAP:
            raise RuntimeError(
                f'Bridge at centers {b["centers"]} has {len(b["atoms"])} '
                f'atoms > {design_FRAG_HARDCAP}. Reduce bridge_radius or pick farther-apart cuts.'
            )

    # 4. Build fragment list.
    # 4a. Keep fragments.
    frag_list = []
    keeps = design_derive_keep_fragments(atoms, adj, chosen_cuts, bonds_by_key)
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
            '_atom_count': design_estimate_frag_size(comp, lcuts, adj),
        })

    # 4b. Bridge fragments (one per merged bridge group).
    for bi, b in enumerate(raw_bridges, start=1):
        bcuts = design_bridge_to_cuts(b['atoms'], adj, bonds_by_key, ring_bonds)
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
        'size_hardcap': design_PREFLIGHT_HARDCAP,
        'fragments': frag_list,
        '_chosen_cuts': [{'u': c['u'], 'v': c['v'], 'tier': c['tier'],
                          'bridge_needed': c['bridge_needed']} for c in chosen_cuts],
    }

def design_main():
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

    atoms_dict, bonds = design_parse_mol2(args.input_mol2)
    atoms = set(atoms_dict.keys())
    adj = design_build_adj(atoms_dict, bonds)
    bonds_by_key = {frozenset({b['a'], b['b']}): b for b in bonds}

    n_atoms = len(atoms)
    print(f"# 08_auto_design.py")
    print(f"INPUT={args.input_mol2}")
    print(f"N_ATOMS={n_atoms}  N_BONDS={len(bonds)}")

    if n_atoms <= design_WHOLE_ATTEMPT_MAX and not args.force_fragment:
        design = design_design_whole(args.input_mol2, atoms)
        print(f"DECISION: whole-molecule LigParGen (atoms <= {design_WHOLE_ATTEMPT_MAX})")
    else:
        _, result = design_run_structure(args.input_mol2)
        print(f"RING_SYSTEMS: {[len(s) for s in result['ring_systems']]}")
        print(f"BACKBONE_BONDS: {len(result['backbone_bonds'])}")
        print(f"SIDECHAIN_ARMS: {[len(a) for a in result['sidechain_arms']]}")
        design = design_design_fragmented(args.input_mol2, atoms, adj, bonds_by_key,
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


# ============================================================================
# 04_preflight_cuts.py: 04_preflight_cuts.py — graph-only validator for a fragment cut design.
# ============================================================================

def preflight_parse_mol2(path):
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

def preflight_build_adj(atoms, bonds):
    adj = {a['id']: set() for a in atoms}
    for bd in bonds:
        adj[bd['a']].add(bd['b'])
        adj[bd['b']].add(bd['a'])
    return adj

def preflight_bfs_distances(adj, source, exclude_bonds):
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

def preflight_bfs_reachable(adj, source, exclude_bonds):
    return set(preflight_bfs_distances(adj, source, exclude_bonds).keys())

def preflight_inside_ring(adj, a, b):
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

def preflight_process_fragment(atoms_by_id, adj, frag_cuts):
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
        reach = preflight_bfs_reachable(adj, c['a'], removed_bonds)
        ring_flags.append(c['b'] in reach)

    # Decide kept atoms: if no ring cuts, keep the side of first cut's keep.
    # If ring cuts present, kept_atoms = all connected after removing cut bonds
    # from the first cut's keep side.
    seed = frag_cuts[0]['a'] if frag_cuts[0]['keep'] == 'A' else frag_cuts[0]['b']
    kept = preflight_bfs_reachable(adj, seed, removed_bonds)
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

def preflight_compute_dist_from_caps(adj, kept_atoms, caps):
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

def preflight_main():
    ap = argparse.ArgumentParser()
    ap.add_argument('design_json')
    ap.add_argument('--verbose', action='store_true')
    args = ap.parse_args()

    design = json.load(open(args.design_json))
    R = design['R']
    hardcap = design.get('size_hardcap', 200)
    target_lo, target_hi = design.get('size_target', [100, 150])

    atoms, bonds = preflight_parse_mol2(design['input_mol2'])
    atoms_by_id = {a['id']: a for a in atoms}
    adj = preflight_build_adj(atoms, bonds)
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
            if preflight_inside_ring(adj, c['a'], c['b']):
                if not RING_CUTS:
                    errors.append(f"[{fd['name']}] cut {c['a']}-{c['b']} lies inside a ring "
                                  f"(an H cap would open it)")
                    continue
                print(f"RING_CUT: [{fd['name']}] {c['a']}-{c['b']}")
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
        kept, caps = preflight_process_fragment(atoms_by_id, adj, fcuts)
        # Fragment size in atoms: kept + cap_H count
        size = len(kept) + len(caps)
        dist_map = preflight_compute_dist_from_caps(adj, kept, caps)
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
                    dist_full = preflight_bfs_distances(adj, ci, set())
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


# ============================================================================
# 03_fragment_v2.py: 03_fragment_v2.py — produce a "fragment view" of a molecule: most of the
# ============================================================================

def fragment_parse_mol2(path):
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

def fragment_build_adj(atoms, bonds):
    adj = {a['id']: set() for a in atoms}
    for bd in bonds:
        adj[bd['a']].add(bd['b'])
        adj[bd['b']].add(bd['a'])
    return adj

def fragment_bfs_side(adj, start, removed_bonds):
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

def fragment_caps_for_order(order):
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

def fragment__unit(v):
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if n < 1e-9:
        return None
    return (v[0] / n, v[1] / n, v[2] / n)

def fragment__perp(v):
    """Some unit vector perpendicular to v, chosen deterministically."""
    ax = min(range(3), key=lambda i: abs(v[i]))
    e = [0.0, 0.0, 0.0]
    e[ax] = 1.0
    c = (v[1] * e[2] - v[2] * e[1],
         v[2] * e[0] - v[0] * e[2],
         v[0] * e[1] - v[1] * e[0])
    return fragment__unit(c) or (1.0, 0.0, 0.0)

def fragment__spread_dirs(seed, fixed, n, iters=400, step=0.05):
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
        b = fragment__unit((-(fixed[0][0] + fixed[1][0]),
                   -(fixed[0][1] + fixed[1][1]),
                   -(fixed[0][2] + fixed[1][2])))
        p = fragment__unit((fixed[0][1] * fixed[1][2] - fixed[0][2] * fixed[1][1],
                   fixed[0][2] * fixed[1][0] - fixed[0][0] * fixed[1][2],
                   fixed[0][0] * fixed[1][1] - fixed[0][1] * fixed[1][0]))
        if b is not None and p is not None:
            half = math.radians(109.47 / 2.0)
            c, s = math.cos(half), math.sin(half)
            out = []
            for sign in (1.0, -1.0):
                d = fragment__unit((b[0] * c + sign * p[0] * s,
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
    p = fragment__perp(seed)
    dirs = []
    for k in range(n):
        ang = (k - (n - 1) / 2.0) * 0.6
        c, s = math.cos(ang), math.sin(ang)
        d = fragment__unit((seed[0] * c + p[0] * s,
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
            nxt.append(fragment__unit((dirs[i][0] + step * fx,
                              dirs[i][1] + step * fy,
                              dirs[i][2] + step * fz)) or dirs[i])
        dirs = nxt
    return dirs

def fragment_place_cap_h(atoms_by_id, heavy_id, removed_neighbor_id,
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
    d = fragment__unit((r['x'] - h['x'], r['y'] - h['y'], r['z'] - h['z']))
    if d is None:
        return (h['x'] + 1.09, h['y'], h['z'])
    if ncap <= 1:
        return (h['x'] + 1.09 * d[0], h['y'] + 1.09 * d[1],
                h['z'] + 1.09 * d[2])
    u = fragment__spread_dirs(d, list(existing_dirs), ncap)[slot]
    return (h['x'] + 1.09 * u[0], h['y'] + 1.09 * u[1],
            h['z'] + 1.09 * u[2])

def fragment_infer_sybyl(element, adj_bonds):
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

def fragment_main():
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
    atoms, bonds = fragment_parse_mol2(args.input_mol2)
    atoms_by_id = {a['id']: a for a in atoms}
    adj = fragment_build_adj(atoms, bonds)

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
        reach_from_ca = fragment_bfs_side(adj, ca, removed_bonds)
        ring = cb in reach_from_ca
        ring_cut_flags.append(ring)

    if any(ring_cut_flags):
        # Ring cut present: fragment contains ALL atoms (both endpoints of
        # every ring cut are kept). Cap both endpoints of each ring cut.
        kept_atoms = fragment_bfs_side(adj, cut_pairs[0][2], removed_bonds)
        # Expand if not-ring cuts present that would exclude atoms
        for is_ring, (ca, cb, kept, removed) in zip(ring_cut_flags, cut_pairs):
            if is_ring:
                kept_atoms.add(ca)
                kept_atoms.add(cb)
    else:
        # Linear cut: keep one side only
        seed = cut_pairs[0][2]
        kept_atoms = fragment_bfs_side(adj, seed, removed_bonds)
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
        ncap = fragment_caps_for_order(order_by_key[frozenset({ca, cb})])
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
        sybyl = fragment_infer_sybyl(el, frag_bonds_of[oid]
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
                uv = fragment__unit((atoms_by_id[v]['x'] - atoms_by_id[kept]['x'],
                            atoms_by_id[v]['y'] - atoms_by_id[kept]['y'],
                            atoms_by_id[v]['z'] - atoms_by_id[kept]['z']))
                if uv is not None:
                    existing.append(uv)
        cx, cy, cz = fragment_place_cap_h(atoms_by_id, kept, removed,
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


# ============================================================================
# 08b_multibridge.py: 08b_multibridge.py <input.mol2> <design_in.json> <design_out.json>
# ============================================================================

def multibridge_close_set(seed, adj, bonds_by_key, ring_systems, atoms, ring_bonds=frozenset()):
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
                if design_uncappable(key, bonds_by_key[key]['order'], ring_bonds):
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

def multibridge_grow(seed, adj, hops):
    S = set(seed)
    frontier = set(seed)
    for _ in range(hops):
        nxt = {b for a in frontier for b in adj[a] if b not in S}
        S |= nxt
        frontier = nxt
    return S

def multibridge_to_cuts(S, adj, bonds_by_key, ring_bonds=frozenset()):
    cuts = []
    for a in sorted(S):
        for b in sorted(adj[a]):
            if b in S:
                continue
            key = frozenset({a, b})
            order = bonds_by_key[key]['order']
            if design_uncappable(key, order, ring_bonds):
                raise RuntimeError(f'boundary {a}-{b} is {order}; set was not closed')
            cuts.append({'a': a, 'b': b, 'keep': 'A'})
    return cuts

def multibridge_analyse(design, atoms_by_id, adj, bonds, R):
    """Coverage, via preflight's own code. Returns (frags, uncovered terms)."""
    frags = []
    for fd in design['fragments']:
        kept, caps = preflight_process_fragment(atoms_by_id, adj, fd['cuts'])
        frags.append({'name': fd['name'], 'kept': kept, 'caps': caps,
                      'size': len(kept) + len(caps),
                      'dist': preflight_compute_dist_from_caps(adj, kept, caps)})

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

def multibridge_main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input_mol2')
    ap.add_argument('design_in')
    ap.add_argument('design_out')
    ap.add_argument('--R', type=int, default=2)
    ap.add_argument('--hardcap', type=int, default=None)
    args = ap.parse_args()

    atoms, bonds = design_parse_mol2(args.input_mol2)
    adj = design_build_adj(atoms, bonds)
    bbk = {frozenset({b['a'], b['b']}): b for b in bonds}
    _, res = design_run_structure(args.input_mol2)
    rings = res['ring_systems']
    ring_bonds = design_ring_bond_keys(adj)

    design = json.load(open(args.design_in))
    cap = args.hardcap or design.get('size_hardcap') or design_PREFLIGHT_HARDCAP

    # Keep every fragment that already fits; the oversized ones are what this
    # pass exists to replace.
    kept_frags, dropped = [], []
    for fd in design['fragments']:
        k, c = preflight_process_fragment(atoms, adj, fd['cuts'])
        (kept_frags if len(k) + len(c) <= cap else dropped).append(fd)
    print(f"# kept {len(kept_frags)} fragment(s) that fit; "
          f"dropped {len(dropped)} oversized: {[d['name'] for d in dropped]}")

    work = dict(design)
    work['fragments'] = list(kept_frags)
    added = 0
    while True:
        frags, uncov = multibridge_analyse(work, atoms, adj, bonds, args.R)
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
            S = multibridge_close_set(multibridge_grow(set(tup), adj, hops), adj, bbk, rings, atoms, ring_bonds)
            try:
                cuts = multibridge_to_cuts(S, adj, bbk, ring_bonds)
            except RuntimeError:
                break
            k, c = preflight_process_fragment(atoms, adj, cuts)
            size = len(k) + len(c)
            if size > cap:
                break
            best = (cuts, size)
            if size == len(atoms):
                break
        if best is None:
            S = multibridge_close_set(multibridge_grow(set(tup), adj, args.R + 1), adj, bbk, rings, atoms, ring_bonds)
            k, c = preflight_process_fragment(atoms, adj, multibridge_to_cuts(S, adj, bbk, ring_bonds))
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
        if not multibridge_analyse(trial, atoms, adj, bonds, args.R)[1]:
            work = trial
            pruned += 1
    if pruned:
        print(f"# pruned {pruned} redundant fragment(s)")

    work['_multibridge'] = True
    json.dump(work, open(args.design_out, 'w'), indent=2)
    print(f"# WROTE {args.design_out}: {len(work['fragments'])} fragments "
          f"({len(kept_frags)} kept + {added} new)")
    return 0


STEPS = {
    "00_sanitize_sybyl.py": sanitize_main,
    "08_auto_design.py": design_main,
    "04_preflight_cuts.py": preflight_main,
    "03_fragment_v2.py": fragment_main,
    "08b_multibridge.py": multibridge_main,
}


if __name__ == "__main__":
    # python3 ff_design.py <step file name> <the step's arguments>
    if len(sys.argv) < 2 or sys.argv[1] not in STEPS:
        sys.stderr.write("usage: ff_design.py {%s} <arguments>\n" % ",".join(STEPS))
        sys.exit(2)
    step = sys.argv.pop(1)
    sys.argv[0] = step
    sys.exit(STEPS[step]())
