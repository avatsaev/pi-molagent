#!/usr/bin/env python3
"""polymer.py -- the polymer routes of forcefield-opls.

  polymer.py design   <target.mol2> <design.json> [--units] [--ends A,B]
  polymer.py assemble <design.json> <skeleton.data> <standin_root> <out.lmp>
  polymer.py write    <outdir>
  polymer.py use      <outdir> <bundle>

Stand-ins (design, assemble): OPLS-AA terms for a molecule too large for LigParGen, copied from
small whole-molecule stand-ins.
OPLS-AA types and bonded terms depend only on an atom's surroundings. A term of
the target is therefore copied from any smaller molecule in which every atom of
the term has the same surroundings out to K bonds (equal environment hashes).
A stand-in is a piece of the target: one repeat unit, two neighbouring ones, or
a window of up to WINDOW_BLOCKS connected ring-system blocks (only for terms no
unit piece can supply); each side chain is
kept or cut to CH3 after its first sp3 carbon, every cut capped with H. One
stand-in serves every place with the same surroundings: all interior units, and
identical side chains at equivalent sites.

design    Chooses stand-ins until every atom, bond, angle, dihedral and improper
          class of the target occurs in one of them. Topology only, stdlib.
          Exit 0: design.json written. Exit 3: classes left unmatched (listed).
assemble  Copies every term of the target from the stand-in whose atoms match
          it to the largest radius, then writes the data file in the format of
          12_stitch_v2.py. Each stand-in is <standin_root>/<name>/whole.mol2
          (its carved structure) plus final.lmp (its force field, impropers in
          LigParGen's cvff form). Exit 2 on any unmatched term (nothing written,
          <out>.MISSES.txt lists them).

Environment: OPLS_STANDIN_CAP (largest stand-in, atoms incl. caps; 175),
OPLS_STANDIN_HEAVY (largest stand-in, heavy atoms; 106),
OPLS_STANDIN_ORBITALS (largest stand-in, 4 per heavy atom + 1 per H; 490),
OPLS_STANDIN_K (matching radius in bonds; 3).

Stored force fields (write, use): A homopolymer has three atom environments: the first unit, an interior unit, and
the last unit. Everything past that is repetition, which is why parameters stop
changing once one unit has neighbours on both sides -- measured on a real monomer
at N = 1, 2, 3 and 5, all giving identical parameter sets.

So a short basis oligomer is parameterized once and its coefficients are reused
for any chain length of the same monomer. The bundle lives beside the monomer:

    ps_monomer.mol  ->  ps_monomer.oplsff/<key>/

Reuse is only allowed on an exact key match. Reusing the wrong bundle would
produce a force field that is wrong but runs, so every uncertainty resolves to
"parameterize again", never to "use these numbers".
"""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict, deque
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'structure-convert' / 'scripts'))
from molio.mol2_rows import rows as mol2_rows  # noqa: E402


CAP = int(os.environ.get("OPLS_STANDIN_CAP", 175))


# BOSS (LigParGen's engine) returns empty output when its AM1 step is too large. A
# stand-in stays within what has run: at most 106 heavy atoms and 490 valence
# orbitals (4 per heavy atom, 1 per H). A 113-heavy-atom, 508-orbital piece failed.
HEAVY = int(os.environ.get("OPLS_STANDIN_HEAVY", 106))


ORBITALS = int(os.environ.get("OPLS_STANDIN_ORBITALS", 490))


K = int(os.environ.get("OPLS_STANDIN_K", 3))


KMAX = K + 5                 # deepest radius tried when choosing a source


MAX_REAL_IN_PAIR = 2         # real side chains allowed in a piece spanning two units


WINDOW_BLOCKS = 5            # ring-system blocks in the largest window piece


KINDS = ("atom", "bond", "angle", "dihedral", "improper")


CUTTABLE = {"1"}             # stand-in cuts are single, non-ring bonds only


STITCH = HERE / "12_stitch_v2.py"


class Mol:
    """Atoms, bonds and residue ids of a Tripos mol2."""

    def __init__(self, path):
        self.path = str(path)
        self.el, self.xyz, self.res, self.bond_order = {}, {}, {}, {}
        self.nbr = defaultdict(list)
        atoms, bonds = mol2_rows(path)
        for r in atoms:
            i, t = r["id"], r["type"].split(".")[0]
            self.el[i] = t[0].upper() + (t[1].lower() if len(t) > 1 and t[1].isalpha() else "")
            self.xyz[i] = (r["x"], r["y"], r["z"])
            self.res[i] = r["resid"] if r["resid"] is not None else 1
        for r in bonds:
            a, b = r["a"], r["b"]
            self.bond_order[frozenset((a, b))] = r["order"]
            self.nbr[a].append(b)
            self.nbr[b].append(a)
        self.ids = sorted(self.el)
        for a in self.ids:
            self.nbr[a].sort()
        self.bridges = find_bridges(self.ids, self.nbr)
        self.ring = ring_sizes(self.ids, self.nbr, self.bridges)
        self.conj = {a for a in self.ids if any(
            self.bond_order[frozenset((a, b))] in ("2", "3", "ar", "am") for b in self.nbr[a])}

    def label0(self, a):
        return f"{self.el[a]}{self.ring[a]}{'c' if a in self.conj else ''}"

    def blabel(self, a, b):
        """Bond label invariant to the Kekule form: a ring bond between two
        conjugated atoms is 'A' whichever of 1/2 the file wrote."""
        if frozenset((a, b)) not in self.bridges and a in self.conj and b in self.conj:
            return "A"
        return self.bond_order[frozenset((a, b))]

    def graph(self):
        lab = {a: self.label0(a) for a in self.ids}
        nb = {a: [(b, self.blabel(a, b)) for b in self.nbr[a]] for a in self.ids}
        return lab, nb


def find_bridges(ids, nbr):
    """Non-ring bonds (iterative Tarjan)."""
    disc, low, out, t = {}, {}, set(), 0
    for s in ids:
        if s in disc:
            continue
        disc[s] = low[s] = t
        t += 1
        stack = [(s, None, iter(nbr[s]))]
        while stack:
            v, parent, it = stack[-1]
            for w in it:
                if w == parent:
                    continue
                if w in disc:
                    low[v] = min(low[v], disc[w])
                else:
                    disc[w] = low[w] = t
                    t += 1
                    stack.append((w, v, iter(nbr[w])))
                    break
            else:
                stack.pop()
                if parent is not None:
                    low[parent] = min(low[parent], low[v])
                    if low[v] > disc[parent]:
                        out.add(frozenset((parent, v)))
    return out


def ring_sizes(ids, nbr, bridges, maxlen=14):
    """Smallest ring through each atom; 0 for atoms in no ring."""
    rs = {}
    for a in ids:
        best = 0
        for b in nbr[a]:
            if frozenset((a, b)) in bridges:
                continue
            dist, q, found = {b: 1}, deque([b]), 0
            while q and not found:
                x = q.popleft()
                if dist[x] >= maxlen:
                    break
                for y in nbr[x]:
                    if frozenset((x, y)) in bridges or (x == b and y == a):
                        continue
                    if y == a:
                        found = dist[x] + 1
                        break
                    if y not in dist:
                        dist[y] = dist[x] + 1
                        q.append(y)
            if found and (not best or found < best):
                best = found
        rs[a] = best
    return rs


def env_hashes(nodes, lab, nb, rmax):
    """h[r][atom]: Weisfeiler-Lehman label of the atom's surroundings to r bonds."""
    h = [dict(lab)]
    for _ in range(rmax):
        prev = h[-1]
        h.append({a: hashlib.blake2b(
            (prev[a] + "(" + ",".join(sorted(bl + prev[b] for b, bl in nb[a])) + ")").encode(),
            digest_size=8).hexdigest() for a in nodes})
    return h


def enumerate_instances(nodes, nb):
    nbr = {a: sorted(b for b, _ in nb[a]) for a in nodes}
    bonds = [(a, b) for a in nodes for b in nbr[a] if a < b]
    out = {"atom": [(a,) for a in nodes], "bond": bonds,
           "angle": [(a, b, c) for b in nodes for a, c in combinations(nbr[b], 2)],
           "dihedral": [(a, b, c, d) for b, c in bonds for a in nbr[b] if a != c
                        for d in nbr[c] if d not in (b, a)],
           "improper": [(b,) + tuple(nbr[b]) for b in nodes if len(nbr[b]) == 3]}
    return out


def class_key(kind, t, h):
    """Environment class of an instance; impropers carry their centre first."""
    if kind == "atom":
        return (kind, h[t[0]])
    if kind == "bond":
        return (kind,) + tuple(sorted((h[t[0]], h[t[1]])))
    if kind == "angle":
        x, y = sorted((h[t[0]], h[t[2]]))
        return (kind, x, h[t[1]], y)
    if kind == "dihedral":
        f = tuple(h[x] for x in t)
        return (kind,) + min(f, f[::-1])
    return (kind, h[t[0]]) + tuple(sorted(h[x] for x in t[1:]))


def side_chains(m, anchors):
    """Side chains that can be cut to CH3, and the core atom owning every
    side-group atom (side groups are the trees left after pruning to the
    ring systems and the backbone ends)."""
    deg = {a: len(m.nbr[a]) for a in m.ids}
    pruned, q = set(), deque(a for a in m.ids if a not in anchors and deg[a] <= 1)
    while q:
        a = q.popleft()
        if a in pruned:
            continue
        pruned.add(a)
        for b in m.nbr[a]:
            if b not in pruned:
                deg[b] -= 1
                if deg[b] <= 1 and b not in anchors:
                    q.append(b)
    chains, owner = [], {}
    for c in m.ids:
        if c in pruned:
            continue
        for r in m.nbr[c]:
            if r not in pruned:
                continue
            group, st = {r}, [r]
            while st:
                x = st.pop()
                for y in m.nbr[x]:
                    if y in pruned and y not in group:
                        group.add(y)
                        st.append(y)
            owner.update(dict.fromkeys(group, c))
            cuts, removed = stub_cuts(m, c, r, group)
            if cuts:
                chains.append({"core": c, "root": r, "cuts": cuts, "removed": removed,
                               "unit": m.res[c], "heavy": sum(m.el[x] != "H" for x in group)})
    return chains, owner


def blocks(m, owner):
    """Core atoms grouped into blocks: one ring system each, linker atoms joined
    to the nearest one, blocks merged across any bond that cannot be cut."""
    core = [a for a in m.ids if a not in owner]
    blk, q = {}, deque()
    for a in core:
        if m.ring[a] and a not in blk:
            blk[a] = a
            st = [a]
            while st:
                x = st.pop()
                for y in m.nbr[x]:
                    if y not in blk and m.ring[y] and frozenset((x, y)) not in m.bridges:
                        blk[y] = a
                        st.append(y)
    q.extend(a for a in core if a in blk)
    while q:
        x = q.popleft()
        for y in m.nbr[x]:
            if y not in owner and y not in blk:
                blk[y] = blk[x]
                q.append(y)
    parent = {b: b for b in set(blk.values())}

    def find(b):
        while parent[b] != b:
            parent[b] = parent[parent[b]]
            b = parent[b]
        return b
    for a in blk:
        for b in m.nbr[a]:
            if b in blk and blk[a] != blk[b] and (
                    m.bond_order[frozenset((a, b))] not in CUTTABLE or frozenset((a, b)) not in m.bridges):
                parent[find(blk[a])] = find(blk[b])
    blk = {a: find(b) for a, b in blk.items()}
    adj = defaultdict(set)
    for a in blk:
        for b in m.nbr[a]:
            if b in blk and blk[a] != blk[b]:
                adj[blk[a]].add(blk[b])
    return blk, adj


def windows(adj, seeds, wmax):
    """Connected sets of up to wmax blocks that contain a seed block."""
    found, frontier = set(), {frozenset([b]) for b in seeds}
    for _ in range(wmax - 1):
        nxt = {s | {n} for s in frontier for b in s for n in adj[b] if n not in s}
        found |= frontier
        frontier = nxt - found
    return found | frontier


def stub_cuts(m, c, r, group):
    """Cut each branch after its first sp3 carbon where at least two heavy atoms follow."""
    def sp3c(x):
        return m.el[x] == "C" and len(m.nbr[x]) == 4 and all(
            m.bond_order[frozenset((x, y))] == "1" for y in m.nbr[x])

    def beyond(x, y):
        seen, st = {y}, [y]
        while st:
            u = st.pop()
            for v in m.nbr[u]:
                if v != x and v in group and v not in seen:
                    seen.add(v)
                    st.append(v)
        return seen

    parent, q, cuts, removed = {r: c}, deque([r]), [], set()
    while q:
        x = q.popleft()
        for y in m.nbr[x]:
            if y == parent[x] or y not in group:
                continue
            if sp3c(x):
                if m.el[y] == "H":
                    continue
                part = beyond(x, y)
                if sum(m.el[v] != "H" for v in part) >= 2 and m.bond_order[frozenset((x, y))] in CUTTABLE:
                    cuts.append((x, y))
                    removed |= part
                continue
            parent[y] = x
            q.append(y)
    return cuts, removed


class Candidate:
    def __init__(self, m, inside, real, chains, lab, nb):
        cuts = [(a, b) for a in sorted(inside) for b in m.nbr[a] if b not in inside]
        removed = set()
        for ch in chains:
            if ch["core"] in inside and id(ch) not in real:
                cuts += ch["cuts"]
                removed |= ch["removed"]
        self.units, self.cuts = tuple(sorted({m.res[a] for a in inside})), cuts
        self.real = [ch for ch in chains if id(ch) in real]
        self.kept = inside - removed
        self.ok = all(m.bond_order[frozenset(c)] in CUTTABLE and frozenset(c) in m.bridges for c in cuts)
        self.size = len(self.kept) + len(cuts)
        self.heavy = sum(m.el[a] != "H" for a in self.kept)
        self.orbitals = 4 * self.heavy + (self.size - self.heavy)
        self.keys = set()
        self._m, self._lab, self._nb = m, lab, nb

    def classes(self, k):
        """Environment classes of every instance of this stand-in, caps included."""
        m, cut = self._m, {frozenset(c) for c in self.cuts}
        lab = {a: self._lab[a] for a in self.kept}
        nb = {a: [(b, bl) for b, bl in self._nb[a] if b in self.kept and frozenset((a, b)) not in cut]
              for a in self.kept}
        cap = max(m.ids) + 1
        for a, _ in self.cuts:
            lab[cap], nb[cap] = "H0", [(a, "1")]
            nb[a].append((cap, "1"))
            cap += 1
        nodes = sorted(lab)
        h = env_hashes(nodes, lab, nb, k)[k]
        inst = enumerate_instances(nodes, nb)
        return {class_key(kind, t, h) for kind in KINDS for t in inst[kind]}


def design(target, out, ends, use_units):
    m = Mol(target)
    if not use_units:
        m.res = {a: 1 for a in m.ids}
    anchors = {a for a in m.ids if m.ring[a]} | set(ends)
    chains, owner = side_chains(m, anchors)
    units = sorted(set(m.res.values()))
    n = len(units)
    lab, nb = m.graph()
    h = env_hashes(m.ids, lab, nb, K)[K]
    inst = enumerate_instances(m.ids, nb)
    needed = {class_key(kind, t, h) for kind in KINDS for t in inst[kind]}
    where = {}
    for kind in KINDS:
        for t in inst[kind]:
            where.setdefault(class_key(kind, t, h), (kind, t))

    def pieces(regions):
        out = []
        for inside in dict.fromkeys(regions):
            # no piece of a region has fewer heavy atoms than its piece with every side chain cut
            if Candidate(m, inside, set(), chains, lab, nb).heavy > HEAVY:
                continue
            mine = [ch for ch in chains if ch["core"] in inside]
            limit = len(mine) if len({m.res[x] for x in inside}) == 1 else min(len(mine), MAX_REAL_IN_PAIR)
            for r in range(limit + 1):
                for sub in combinations(mine, r):
                    c = Candidate(m, inside, {id(ch) for ch in sub}, chains, lab, nb)
                    if c.ok and c.size <= CAP and c.heavy <= HEAVY and c.orbitals <= ORBITALS:
                        c.keys = c.classes(K) & needed
                        out.append(c)
        return out

    def cover(cands, uncovered):
        while uncovered and cands:
            best = max(cands, key=lambda c: (len(c.keys & uncovered), -c.size))
            if not best.keys & uncovered:
                break
            chosen.append(best)
            uncovered -= best.keys
        return uncovered

    # whole units and neighbouring pairs at the chain ends and in the middle; windows of
    # ring-system blocks only for classes those cannot supply (their CM1A-LBCC charges
    # transfer worse: a 7-mer of PM6 from windows summed to -0.62 e, from units to +0.09 e)
    pos = sorted({units[p - 1] for p in (1, 2, (n + 1) // 2, n - 1, n) if 1 <= p <= n})
    regions = [frozenset(x for x in m.ids if m.res[x] == u) for u in pos]
    regions += [frozenset(x for x in m.ids if m.res[x] in (u, units[units.index(u) + 1]))
                for u in pos if u != units[-1]]
    chosen = []
    cands = pieces(regions)
    uncovered = cover(cands, set(needed))
    if uncovered:
        blk, adj = blocks(m, owner)
        seeds = {b for x, b in blk.items() if m.res[x] in pos}
        wins = []
        for w in windows(adj, seeds, WINDOW_BLOCKS):
            core = {x for x, b in blk.items() if b in w}
            wins.append(frozenset(core | {q for q, c in owner.items() if c in core}))
        cands += pieces(wins)
        uncovered = cover(cands, uncovered)
    for c in list(chosen):
        rest = set().union(*[o.keys for o in chosen if o is not c])
        if (needed - uncovered) <= rest:
            chosen.remove(c)

    report = {"target": str(Path(target).resolve()), "atoms": len(m.ids), "units": n,
              "side_chains": len(chains), "K": K, "cap": CAP, "orbitals": ORBITALS,
              "classes": len(needed),
              "unmatched": len(uncovered), "candidates": len(cands)}
    if uncovered:
        by_kind = Counter(k[0] for k in uncovered)
        report["unmatched_by_kind"] = dict(by_kind)
        report["unmatched_examples"] = [
            {"kind": where[k][0], "atoms": [f"{m.el[a]}{a}" for a in where[k][1]]}
            for k in sorted(uncovered)[:12]]
        Path(out).write_text(json.dumps(report, indent=2) + "\n")
        print(f"UNMATCHED={len(uncovered)} of {len(needed)} classes "
              f"({', '.join(f'{v} {k}' for k, v in by_kind.items())})")
        for e in report["unmatched_examples"]:
            print(f"  {e['kind']}: {' '.join(e['atoms'])}")
        return 3

    standins = []
    for i, c in enumerate(chosen, 1):
        standins.append({
            "name": f"S{i}", "units": list(c.units), "atoms": c.size, "orbitals": c.orbitals,
            "cuts": len(c.cuts),
            "real_chains": [f"{m.el[ch['core']]}{ch['core']}" for ch in c.real],
            "classes": len(c.keys)})
    report.update({"input_mol2": report["target"], "R": 2, "size_hardcap": CAP,
                   "route": "standin", "standins": standins,
                   "fragments": [{"name": f"S{i}", "cuts": [{"a": a, "b": b, "keep": "A"}
                                                            for a, b in c.cuts]}
                                 for i, c in enumerate(chosen, 1)]})
    Path(out).write_text(json.dumps(report, indent=2) + "\n")
    print(f"STANDINS={len(chosen)}  classes={len(needed)}  candidates={len(cands)}  K={K}  cap={CAP}")
    for s in standins:
        print(f"  {s['name']}: units {s['units']}, {s['atoms']} atoms, {s['cuts']} cuts, "
              f"real side chains on {', '.join(s['real_chains']) or 'none'}")
    return 0


def load_stitch():
    spec = importlib.util.spec_from_file_location("stitch_v2", STITCH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def centre_first(t, bonded):
    for c in t:
        if all(frozenset((c, x)) in bonded for x in t if x != c):
            return (c,) + tuple(x for x in t if x != c)
    return None


def lmp_instances(lmp, kind):
    rows = {"bond": lmp["bonds"], "angle": lmp["angles"], "dihedral": lmp["dihedrals"],
            "improper": lmp["impropers"]}[kind]
    coeffs = lmp[f"{kind}_coeffs"]
    return [(tuple(r[1:]), coeffs.get(r[0])) for r in rows]


def assemble(design_json, skeleton, root, out):
    st = load_stitch()
    d = json.loads(Path(design_json).read_text())
    T = Mol(d["input_mol2"])
    lab, nb = T.graph()
    hT = env_hashes(T.ids, lab, nb, KMAX)
    ref = st.parse_lmp_full(skeleton)
    if sorted(ref["atoms"]) != T.ids:
        sys.exit(f"ERROR: {skeleton} has {len(ref['atoms'])} atoms, the target {len(T.ids)}")
    bondedT = {frozenset((r[1], r[2])) for r in ref["bonds"]}

    table = [defaultdict(list) for _ in range(KMAX + 1)]
    orders = [defaultdict(list) for _ in range(KMAX + 1)]   # per hit of an improper: its atoms' hashes in its order
    frags = []
    for s in d["standins"]:
        sd = Path(root) / s["name"]
        M, lmp = Mol(sd / "whole.mol2"), st.parse_lmp_full(sd / "final.lmp")
        if sorted(lmp["atoms"]) != M.ids or any(
                max(abs(p - q) for p, q in zip(M.xyz[i], (a["x"], a["y"], a["z"]))) > 0.01
                for i, a in lmp["atoms"].items()):
            sys.exit(f"ERROR: {sd}/final.lmp does not follow the atom order of whole.mol2")
        frags.append({"lmp": lmp})
        lab_s, nb_s = M.graph()
        hS = env_hashes(M.ids, lab_s, nb_s, KMAX)
        bondedS = set(M.bond_order)
        items = [("atom", (i,), (lmp["masses"][a["type"]], lmp["pair_coeffs"][a["type"]], a["q"]), None)
                 for i, a in lmp["atoms"].items()]
        for kind in KINDS[1:]:
            for t, coef in lmp_instances(lmp, kind):
                own = t
                if kind == "improper":
                    t = centre_first(t, bondedS)
                if t is not None and coef is not None:
                    items.append((kind, t, coef, own))
        for r in range(K, KMAX + 1):
            for kind, t, payload, own in items:
                table[r][class_key(kind, t, hS[r])].append((s["name"], payload))
                if kind == "improper":
                    orders[r][class_key(kind, t, hS[r])].append((own.index(t[0]), tuple(hS[r][x] for x in own)))

    canon = {"bond": st.canon_bond, "angle": st.canon_angle, "dihedral": st.canon_dih,
             "improper": st.canon_imp}
    asm = {"atom_instances": {}, "charges": {}, "bond_instances": {}, "angle_instances": {},
           "dihedral_instances": {}, "improper_instances": {}}
    missing = {k: [] for k in KINDS}
    depth = {k: Counter() for k in KINDS}
    source = {k: Counter() for k in KINDS}
    disagree = Counter()
    picked = {}   # the radius and the hit of the last pick

    def pick(kind, t):
        for r in range(KMAX, K - 1, -1):
            hits = table[r].get(class_key(kind, t, hT[r]))
            if hits:
                # atoms vote on type (mass, LJ); their charge is the mean over that type's hits
                vote = (lambda p: repr(p[:2])) if kind == "atom" else repr
                votes = Counter(vote(p) for _, p in hits)
                if len(votes) > 1:
                    disagree[kind] += 1
                top = votes.most_common(1)[0][0]
                same = [(n_, p) for n_, p in hits if vote(p) == top]
                name, payload = same[0]
                if kind == "atom":
                    payload = payload[:2] + (sum(p[2] for _, p in same) / len(same),)
                depth[kind][r] += 1
                source[kind][name] += 1
                picked.update(r=r, hit=next(k for k, h in enumerate(hits) if vote(h[1]) == top))
                return payload
        return None

    by_rule = 0

    def improper_order(q):
        """The target improper <q> (centre first) in the order of the stand-in instance it was taken from: the centre
        at that instance's centre place, every other place the neighbour with the same environment hash at the
        matched radius (the hinge places first), of several the lower atom id."""
        nonlocal by_rule
        r = picked["r"]
        pc, hashes = orders[r][class_key("improper", q, hT[r])][picked["hit"]]
        order, free = [None] * 4, sorted(q[1:])
        order[pc] = q[0]
        for pos in [k for k in (1, 2, 0, 3) if k != pc]:
            cand = [x for x in free if hT[r][x] == hashes[pos]]
            order[pos] = cand[0]
            free.remove(cand[0])
        on = [x for x in order[1:3] if x != q[0]]
        off = [x for x in (order[0], order[3]) if x != q[0]]
        by_rule += any(hT[r][x] == hT[r][y] for x in on for y in off)
        return order

    for a in T.ids:
        p = pick("atom", (a,))
        if p is None:
            missing["atom"].append(a)
            continue
        asm["atom_instances"][a] = (p[0], p[1])
        asm["charges"][a] = p[2]
    for kind, rows in (("bond", ref["bonds"]), ("angle", ref["angles"]),
                       ("dihedral", ref["dihedrals"]), ("improper", ref["impropers"])):
        for r in rows:
            t = tuple(r[1:])
            q = centre_first(t, bondedT) if kind == "improper" else t
            p = pick(kind, q) if q is not None else None
            if p is None:
                missing[kind].append(t)
                continue
            asm[f"{kind}_instances"][canon[kind](t)] = p
            if kind == "improper":
                asm.setdefault("improper_orders", {})[canon[kind](t)] = (improper_order(q), p)

    n_miss = sum(len(v) for v in missing.values())
    rep = {"target_atoms": len(T.ids), "K": K, "standins": [s["name"] for s in d["standins"]],
           "missing": {k: len(v) for k, v in missing.items()},
           "disagreements": dict(disagree),
           "match_radius": {k: dict(sorted(v.items())) for k, v in depth.items()},
           "sources": {k: dict(v) for k, v in source.items()}}
    Path(str(out) + ".report.json").write_text(json.dumps(rep, indent=2) + "\n")
    for kind in KINDS:
        n_all = sum(depth[kind].values())
        rmin = min(depth[kind]) if depth[kind] else "-"
        print(f"  {kind:9s} {n_all:6d} matched (min radius {rmin}), {len(missing[kind])} missing, "
              f"{disagree.get(kind, 0)} with differing sources")
    if n_miss:
        with open(str(out) + ".MISSES.txt", "w") as f:
            f.write(f"R=standin K={K}\n")
            for kind, lst in missing.items():
                f.write(f"{kind} misses ({len(lst)}):\n")
                for x in lst[:100]:
                    f.write(f"  {x}\n")
        print(f"ABORT: {n_miss} unmatched instances; see {out}.MISSES.txt", file=sys.stderr)
        for kind, lst in missing.items():
            for x in lst[:5]:
                print(f"  {kind} " + "-".join(f"{T.el[a]}{a}" for a in ((x,) if kind == "atom" else x)),
                      file=sys.stderr)
        return 2
    st.compress_and_write(ref, asm, str(out), fragments=frags)
    st.write_improper_orders(asm, str(out), "the stand-in instance each improper was taken from, by environment hash",
                             {"by_rule": by_rule, "rule": "two neighbours with the same environment hash: the lower "
                                                          "atom id"})
    print(f"OUTPUT={out}")
    return 0


# ── stored force fields ───────────────────────────────────────────────────────

SCHEMA = 2


# The scripts whose output the stored coefficients are. If any of them changes,
# stored numbers may no longer match freshly computed ones, so every bundle stops
# matching and is rebuilt. One rebuild after a pipeline edit; never a silent mix.
PIPELINE_FILES = [
    "forcefield-opls/scripts/06_index_merge.py",
    "forcefield-opls/scripts/12_stitch_v2.py",
    "forcefield-opls/scripts/ff_steps.py",
    "forcefield-opls/scripts/finalize.py",
    "polymer-builder/scripts/build_polymer.py",
    "forcefield-opls/scripts/polymer.py",
]


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def parse_mol2(path):
    """Return (atoms, bonds). atoms: [(id, sybyl)] in file order."""
    A, B = mol2_rows(path)
    return [(a["id"], a["type"]) for a in A], [(b["a"], b["b"], b["order"]) for b in B]


def fingerprint(mol2):
    """Topology hash of a monomer.

    Elements in file order plus every bond, so it ignores whitespace, atom names,
    comments, charges and coordinates -- a re-export of the same molecule still
    matches. It is deliberately sensitive to atom ORDER, because HEAD and TAIL
    are atom indices: reorder the file and index 106 is a different atom.
    """
    atoms, bonds = parse_mol2(mol2)
    els = ",".join(s.split(".")[0] for _, s in atoms)
    bs = ";".join(f"{min(a,b)}-{max(a,b)}:{o}" for a, b, o in sorted(
        (min(a, b), max(a, b), o) for a, b, o in bonds))
    return _sha(f"atoms:{els}|bonds:{bs}")


def pipeline_signature(skills_root):
    parts = []
    for rel in PIPELINE_FILES:
        p = Path(skills_root) / rel
        parts.append(f"{rel}:{_sha(p.read_text()) if p.is_file() else 'absent'}")
    return _sha("|".join(parts))[:16]


def make_key(monomer_mol2, head, tail, regio, improper_style, charge_model,
             skills_root):
    """Everything that must match for stored coefficients to still apply."""
    return {
        "monomer": fingerprint(monomer_mol2),
        "head": int(head), "tail": int(tail),
        "regio": regio,
        "improper_style": improper_style,
        "charge_model": charge_model,
        "pipeline": pipeline_signature(skills_root),
    }


def key_id(key):
    return _sha(json.dumps(key, sort_keys=True))[:12]


def store_dir(monomer_path):
    """Beside the monomer, named after it. Found from any output directory, and
    the monomer file itself is never touched."""
    p = Path(monomer_path)
    return p.with_name(p.stem + ".oplsff")


def find(monomer_path, key):
    """Return (bundle_dir, None) on an exact match, else (None, differences).

    differences is a list of "field: stored -> requested" for the closest stored
    bundle, so a mismatch can be explained rather than just reported.
    """
    store = store_dir(monomer_path)
    exact = store / key_id(key)
    if (exact / "manifest.json").is_file():
        return exact, None
    if not store.is_dir():
        return None, []
    diffs = []
    for d in sorted(store.iterdir()):
        man = d / "manifest.json"
        if not man.is_file():
            continue
        try:
            stored = json.loads(man.read_text()).get("key", {})
        except (json.JSONDecodeError, OSError):
            continue
        delta = [f"{k}: {stored.get(k)} -> {v}"
                 for k, v in key.items() if stored.get(k) != v]
        if not diffs or len(delta) < len(diffs):
            diffs = delta
    return None, diffs


def unit_layout(monomer_atoms, n_units):
    """Atom layout of a built N-mer: (atoms of an interior unit, atoms of the chain).

    build_polymer.py writes one block per unit, each in the monomer's atom order. A unit
    loses the hydrogen of each junction it takes part in; the first unit keeps the
    terminal H of the chain start and the last unit that of the chain end, each where
    the monomer has it. So the first and the last block have M-1 atoms and every block
    between them M-2: (M-2)*N + 2 in all.
    """
    unit = monomer_atoms - 2
    return unit, unit * n_units + 2


def roles_from_basis(named_mol2, monomer_atoms, n_basis):
    """Chem-env names for the first unit, an interior unit, and the last unit.

    Verified that a 3-mer and a 5-mer of the same monomer carry byte-identical
    names for the first unit, for every interior unit, and for the last unit --
    so this is an index mapping, not a matching problem.
    """
    atoms = _named_atoms(named_mol2)
    names = [n for n, _ in atoms]
    qs = [q for _, q in atoms]
    unit, total = unit_layout(monomer_atoms, n_basis)
    if len(names) != total:
        raise ValueError(f"basis has {len(names)} atoms, expected {total} "
                         f"for a {n_basis}-mer of a {monomer_atoms}-atom monomer")
    if n_basis < 3:
        raise ValueError("a basis needs at least 3 units to contain an interior one")
    # Charges travel with the names. FF.txt carries coefficients only, so without
    # them the chain would keep whatever charges the builder copied from the
    # monomer -- on a 40-mer that came to -2.11 e against a basis of +0.09.
    # They are stored per position rather than per name because atoms sharing a
    # chemical environment do not share a charge: one name here covers 29
    # distinct values.
    # The blocks of unit_layout: the first unit, the second (interior), the last.
    end, last = unit + 1, (n_basis - 1) * unit + 1
    return {
        "unit_atoms": unit,
        "monomer_atoms": monomer_atoms,
        "n_basis": n_basis,
        "first": names[:end],
        "interior": names[end:end + unit],
        "last": names[last:],
        "q_first": qs[:end],
        "q_interior": qs[end:end + unit],
        "q_last": qs[last:],
    }


def _blocks_ok(roles, keys):
    """The role lists have the block sizes of unit_layout: M-1, M-2, M-1."""
    u = roles["unit_atoms"]
    return [len(roles[k]) for k in keys] == [u + 1, u, u + 1]


def names_for(roles, n_units):
    """Names for every atom of an n_units-mer, in build order."""
    if n_units < 2:
        raise ValueError("chain length must be at least 2 to use a bundle")
    if not _blocks_ok(roles, ("first", "interior", "last")):
        raise ValueError("the stored roles do not follow the unit blocks of the chain; parameterize the "
                         "basis again (plan with --fresh-bundle)")
    return (roles["first"]
            + roles["interior"] * (n_units - 2)
            + roles["last"])


def charges_for(roles, n_units):
    """Charges for every atom of an n_units-mer, in the same order as names_for."""
    if "q_interior" not in roles:
        raise ValueError("this bundle predates charge storage; rebuild it")
    if n_units < 2:
        raise ValueError("chain length must be at least 2 to use a bundle")
    if not _blocks_ok(roles, ("q_first", "q_interior", "q_last")):
        raise ValueError("the stored roles do not follow the unit blocks of the chain; parameterize the "
                         "basis again (plan with --fresh-bundle)")
    return (roles["q_first"]
            + roles["q_interior"] * (n_units - 2)
            + roles["q_last"])


def _named_atoms(mol2):
    """[(atom_name, charge)] in file order. final.mol2 carries the chem-env name
    in the atom-name column and the atom's own charge in the last column."""
    return [(a["name"], a["charge"]) for a in mol2_rows(mol2)[0] if a["charge"] is not None]


def apply_names(src_mol2, names, out_mol2, charges=None):
    """Write src_mol2 with its atom-name column replaced by `names`, and its
    charge column by `charges` when given.

    Nothing else changes: coordinates, Sybyl types, bonds and every other section
    are copied through untouched.
    """
    lines = Path(src_mol2).read_text(errors="replace").splitlines(keepends=True)
    out, mode, i = [], None, 0
    for line in lines:
        t = line.strip()
        if t.startswith("@<TRIPOS>ATOM"):
            mode = "a"; out.append(line); continue
        if t.startswith("@<TRIPOS>"):
            mode = None; out.append(line); continue
        f = t.split()
        if mode == "a" and len(f) >= 6 and f[0].isdigit():
            if i >= len(names):
                raise ValueError("more atoms in the structure than names to assign")
            new = re.sub(r"^(\s*\S+\s+)(\S+)", r"\g<1>" + names[i], line, count=1)
            if charges is not None:
                new = re.sub(r"(\S+)(\s*)$", f"{charges[i]:.4f}\\g<2>", new, count=1)
            out.append(new)
            i += 1
            continue
        out.append(line)
    if i != len(names):
        raise ValueError(f"assigned {i} names to a structure of {len(names)} atoms")
    Path(out_mol2).write_text("".join(out))


def cmd_write(argv):
    if len(argv) != 1:
        print("usage: polymer.py write <outdir>", file=sys.stderr)
        return 2
    out = Path(argv[0]).resolve()
    plan = json.loads((out / ".job" / "plan.json").read_text())
    info = plan.get("bundle") or {}
    if info.get("route") != "build":
        print("nothing to store: this run did not build a basis")
        return 0

    work = Path(plan["workdir"])
    named, ff = work / "final.mol2", work / "final.FF.txt"
    for f in (named, ff):
        if not f.is_file():
            print(f"refusing to store a bundle: {f} is missing", file=sys.stderr)
            return 3

    monomer_atoms = plan["input"]["atoms"]
    nb = info["basis_n"]
    try:
        roles = roles_from_basis(named, monomer_atoms, nb)
    except ValueError as e:
        print(f"refusing to store a bundle: {e}", file=sys.stderr)
        return 3

    bdir = Path(info["store"]) / info["id"]
    bdir.mkdir(parents=True, exist_ok=True)
    shutil.copy(ff, bdir / "FF.txt")
    shutil.copy(named, bdir / "basis.mol2")
    # VMD writes isotope-rounded masses, so rebuilding from FF.txt alone leaves
    # carbon at 12.000. The basis .lmp carries LigParGen's atomic weights and is
    # the reference that corrects them.
    basis_lmp = work / "final.lmp"
    if basis_lmp.is_file():
        shutil.copy(basis_lmp, bdir / "basis.lmp")
    # LigParGen's impropers of the basis (its order and K, d, n, in basis.mol2's atom ids): a chain takes its improper
    # order from them by atom names
    lpg = work / "final.lmp.lpg_impropers.json"
    if lpg.is_file():
        shutil.copy(lpg, bdir / "ligpargen_impropers.json")
    (bdir / "roles.json").write_text(json.dumps(roles, indent=2) + "\n")

    poly = plan["polymer"]
    manifest = {
        "schema": SCHEMA,
        "key": info["key"],
        "built": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "monomer": plan["input"]["path"],
        "monomer_atoms": monomer_atoms,
        "basis_n": nb,
        "basis_atoms": plan["structure"]["atoms"],
        "head": poly["head"], "tail": poly["tail"], "regio": poly["regio"],
        "improper_style": plan["improper_style"],
        "charge_model": plan["charge_model"],
        # Geometry is recorded but is NOT part of the key: bonded parameters do
        # not depend on the conformer. CM1A charges do, slightly, so the values
        # the basis was built at are kept visible.
        "geometry": {"tacticity": poly["tacticity"],
                     "junction_dihedral": poly["junction_dihedral"],
                     "seed": poly["seed"]},
    }
    (bdir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

    (bdir / "README.md").write_text(f"""# Stored OPLS force field

For **{Path(manifest['monomer']).name}**, HEAD={manifest['head']},
TAIL={manifest['tail']}, regio={manifest['regio']}.

Built {manifest['built']} from a {nb}-mer basis of {manifest['basis_atoms']} atoms,
with the improper option `{manifest['improper_style']}` and {manifest['charge_model']}
charges.

## What this is for

A homopolymer has three atom environments: the first unit, an interior unit and
the last unit. Everything beyond that repeats, so these coefficients describe any
chain length of this monomer. `forcefield-opls` finds this directory
automatically and uses it instead of running LigParGen again.

## When it is used

Only on an exact match of monomer topology, HEAD, TAIL, regio, improper style,
charge model, and the pipeline that produced it. Anything else and a new bundle
is built beside this one; nothing here is overwritten.

## Geometry

The basis was built at tacticity {manifest['geometry']['tacticity']}, junction
dihedral {manifest['geometry']['junction_dihedral']}, seed {manifest['geometry']['seed']}.
Bonded terms do not depend on that. CM1A charges are computed on the geometry, so
they come from this conformer; pass `--fresh-bundle` to reparameterize if that
matters for your work.

## Files

- `FF.txt` — the coefficients, keyed by chemical-environment name
- `basis.lmp` — the basis's final.lmp, with LigParGen's atomic weights
- `ligpargen_impropers.json` — LigParGen's impropers of the basis (order and K, d, n), from which a chain takes
  its improper order
- `basis.mol2` — the basis oligomer, named
- `roles.json` — atom names for the first, interior and last unit
- `manifest.json` — the identity this bundle is valid for
""")
    print(f"BUNDLE={bdir}")
    print(f"  {nb}-mer basis, {manifest['basis_atoms']} atoms, "
          f"unit={roles['unit_atoms']} atoms")
    return 0


def cmd_use(argv):
    if len(argv) != 2:
        print("usage: polymer.py use <outdir> <bundle>", file=sys.stderr)
        return 2
    out, bdir = Path(argv[0]).resolve(), Path(argv[1]).resolve()
    plan = json.loads((out / ".job" / "plan.json").read_text())
    work = Path(plan["workdir"])
    work.mkdir(parents=True, exist_ok=True)

    roles = json.loads((bdir / "roles.json").read_text())
    target = Path(plan["target"]["path"])
    n = plan["target"]["n_monomers"]

    try:
        names = names_for(roles, n)
        charges = charges_for(roles, n)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 3
    named = work / "final.mol2"
    apply_names(target, names, named, charges)
    print(f"  named {len(names)} atoms of the {n}-mer from a "
          f"{roles['n_basis']}-mer basis, total charge "
          f"{sum(charges):+.4f}")

    shutil.copy(bdir / "FF.txt", work / "final.FF.txt")

    ref = bdir / "basis.lmp"
    style = "cvff" if plan["improper_style"] == "none" else plan["improper_style"]
    cmd = ["python3", str(HERE / "finalize.py"), "chain", str(named), str(work / "final.FF.txt"),
           str(work / "final.lmp"), "--improper-style", style]
    if ref.is_file():
        cmd += ["--masses", str(ref)]
    cmd += ["--basis", str(bdir)]   # LigParGen's impropers of the basis this bundle was made from
    r = subprocess.run(cmd, capture_output=True, text=True)
    (out / "logs" / "round_trip.log").write_text((r.stdout or "") + (r.stderr or ""))
    for ln in (r.stdout or "").splitlines():
        if ln.startswith("NOTE"):
            print(ln)
    if r.returncode != 0 or not (work / "final.lmp").is_file():
        for ln in (r.stderr or "").splitlines():
            if ln.startswith(("ERROR", "  ")):
                print(ln, file=sys.stderr)
        print("applying the stored coefficients failed — see logs/round_trip.log",
              file=sys.stderr)
        return 3

    # The deliverable is now the target chain, not the basis that was
    # parameterized. The verification gate compares final.lmp's atom count
    # against plan["structure"], so that has to describe the target.
    atoms = parse_mol2(named)[0]
    # LigParGen never saw this chain -- it produced the basis. The whole-route
    # cross-check would otherwise compare the chain against the basis's file and
    # report every extra unit as a difference.
    plan["from_bundle"] = True
    plan["structure"] = {
        "path": str(named),
        "atoms": len(atoms),
        "heavy": sum(1 for _, s in atoms if s.split(".")[0].upper() != "H"),
        "formula": plan.get("structure", {}).get("formula", ""),
        "is_input": False,
    }
    (out / ".job" / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    print(f"  wrote {work / 'final.lmp'}  ({len(atoms)} atoms)")
    return 0

def standin_main(argv):
    ap = argparse.ArgumentParser(allow_abbrev=False, prog="polymer.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("design", allow_abbrev=False)
    p.add_argument("target")
    p.add_argument("out")
    p.add_argument("--ends", default="", help="atom ids that anchor the backbone ends")
    p.add_argument("--units", action="store_true", help="residue ids are repeat units")
    p = sub.add_parser("assemble", allow_abbrev=False)
    p.add_argument("design")
    p.add_argument("skeleton")
    p.add_argument("root")
    p.add_argument("out")
    a = ap.parse_args(argv)
    if a.cmd == "design":
        ends = [int(x) for x in a.ends.split(",") if x.strip()]
        return design(a.target, a.out, ends, a.units)
    return assemble(a.design, a.skeleton, a.root, a.out)


def main(argv):
    if argv[:1] in (["design"], ["assemble"]):
        return standin_main(argv)
    if argv[:1] == ["write"]:
        return cmd_write(argv[1:])
    if argv[:1] == ["use"]:
        return cmd_use(argv[1:])
    print("usage: polymer.py design|assemble|write|use ...", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
