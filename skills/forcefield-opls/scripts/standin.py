#!/usr/bin/env python3
"""
standin.py -- OPLS-AA terms for a molecule too large for LigParGen, copied from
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

  standin.py design   <target.mol2> <design.json> [--units] [--ends A,B]
  standin.py assemble <design.json> <skeleton.data> <standin_root> <out.lmp>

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
"""
import argparse
import hashlib
import importlib.util
import json
import os
import sys
from collections import Counter, defaultdict, deque
from itertools import combinations
from pathlib import Path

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
HERE = Path(__file__).resolve().parent
STITCH = HERE.parent.parent / "opls-pipeline" / "scripts" / "12_stitch_v2.py"


# ---------------------------------------------------------------- structure

class Mol:
    """Atoms, bonds and residue ids of a Tripos mol2."""

    def __init__(self, path):
        self.path = str(path)
        self.el, self.xyz, self.res, self.bond_order = {}, {}, {}, {}
        self.nbr = defaultdict(list)
        sec = None
        for line in open(path, errors="replace"):
            s = line.strip()
            if s.startswith("@<TRIPOS>"):
                sec = s[9:]
                continue
            f = s.split()
            if sec == "ATOM" and len(f) >= 6 and f[0].isdigit():
                i = int(f[0])
                t = f[5].split(".")[0]
                self.el[i] = t[0].upper() + (t[1].lower() if len(t) > 1 and t[1].isalpha() else "")
                self.xyz[i] = tuple(float(v) for v in f[2:5])
                self.res[i] = int(f[6]) if len(f) > 6 and f[6].lstrip("-").isdigit() else 1
            elif sec == "BOND" and len(f) >= 4 and f[0].isdigit():
                a, b = int(f[1]), int(f[2])
                self.bond_order[frozenset((a, b))] = f[3]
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


# ---------------------------------------------------------------- design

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


# ---------------------------------------------------------------- assemble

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
        items = [("atom", (i,), (lmp["masses"][a["type"]], lmp["pair_coeffs"][a["type"]], a["q"]))
                 for i, a in lmp["atoms"].items()]
        for kind in KINDS[1:]:
            for t, coef in lmp_instances(lmp, kind):
                if kind == "improper":
                    t = centre_first(t, bondedS)
                if t is not None and coef is not None:
                    items.append((kind, t, coef))
        for r in range(K, KMAX + 1):
            for kind, t, payload in items:
                table[r][class_key(kind, t, hS[r])].append((s["name"], payload))

    canon = {"bond": st.canon_bond, "angle": st.canon_angle, "dihedral": st.canon_dih,
             "improper": st.canon_imp}
    asm = {"atom_instances": {}, "charges": {}, "bond_instances": {}, "angle_instances": {},
           "dihedral_instances": {}, "improper_instances": {}}
    missing = {k: [] for k in KINDS}
    depth = {k: Counter() for k in KINDS}
    source = {k: Counter() for k in KINDS}
    disagree = Counter()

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
                return payload
        return None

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
        return 2
    st.compress_and_write(ref, asm, str(out), fragments=frags)
    print(f"OUTPUT={out}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("design")
    p.add_argument("target")
    p.add_argument("out")
    p.add_argument("--ends", default="", help="atom ids that anchor the backbone ends")
    p.add_argument("--units", action="store_true", help="residue ids are repeat units")
    p = sub.add_parser("assemble")
    p.add_argument("design")
    p.add_argument("skeleton")
    p.add_argument("root")
    p.add_argument("out")
    a = ap.parse_args()
    if a.cmd == "design":
        ends = [int(x) for x in a.ends.split(",") if x.strip()]
        return design(a.target, a.out, ends, a.units)
    return assemble(a.design, a.skeleton, a.root, a.out)


if __name__ == "__main__":
    sys.exit(main())
