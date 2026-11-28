#!/usr/bin/env python3
"""03_map_atoms.py — Weisfeiler-Lehman atom-graph isomorphism between a cached
Gaussian .com (geometry + connectivity) and our final.mol2.

Stdlib only (login-node safe per RULE #0).

Algorithm:
  1. Parse element + adjacency from .com (geom + connectivity, half-list, symmetrized).
  2. Parse element + adjacency from .mol2 (ATOM + BOND).
  3. Element-histogram check (necessary; cheap).
  4. WL canonical labeling on a single combined graph (so labels are comparable).
  5. Group atoms by canonical label; bucket sizes must agree on both sides.
  6. Map atoms within each bucket (sorted-id order; chemically-equivalent atoms
     in symmetric buckets get equivalent charges from DFT, so any permutation
     within a bucket yields correct charges).
  7. Post-mapping H-count-per-heavy-atom check — rejects tautomer mismatches.

Usage:
    03_map_atoms.py <cached.com> <our.mol2> <output.map>

Output rows:  <cached_atom_id> <our_atom_id>
"""

import sys
from collections import defaultdict, Counter


def parse_com(path):
    """Parse element + adjacency from a Gaussian .com (gas-phase, geom=connectivity)."""
    with open(path) as fh:
        lines = fh.read().split("\n")

    # Locate charge/multiplicity line (first non-blank, non-%, non-# line with 2 ints).
    geom_start = None
    for i, line in enumerate(lines):
        s = line.strip()
        if not s or s.startswith("%") or s.startswith("#"):
            continue
        toks = s.split()
        if len(toks) == 2:
            try:
                int(toks[0]); int(toks[1])
                geom_start = i + 1
                break
            except ValueError:
                pass
    if geom_start is None:
        raise ValueError(f"could not find charge/multiplicity line in {path}")

    # Geometry: lines until blank.
    elements = {}
    aid = 1
    j = geom_start
    while j < len(lines):
        s = lines[j].strip()
        if not s:
            break
        toks = s.split()
        if len(toks) >= 4:
            elements[aid] = toks[0]
            aid += 1
        j += 1

    # Connectivity: half-list (forward edges only), symmetrize.
    adj = defaultdict(set)
    j += 1
    while j < len(lines):
        s = lines[j].strip()
        if s:
            toks = s.split()
            try:
                atom_i = int(toks[0])
                k = 1
                while k + 1 < len(toks):
                    atom_j = int(toks[k])
                    adj[atom_i].add(atom_j)
                    adj[atom_j].add(atom_i)
                    k += 2
            except (ValueError, IndexError):
                pass
        j += 1

    for a in elements:
        adj.setdefault(a, set())
    return elements, dict(adj)


def parse_mol2(path):
    """Parse element (from atom_type col 6, e.g. 'C.2' -> 'C') + adjacency from mol2."""
    elements = {}
    adj = defaultdict(set)
    section = None
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if s.startswith("@<TRIPOS>ATOM"):
                section = "ATOM"; continue
            if s.startswith("@<TRIPOS>BOND"):
                section = "BOND"; continue
            if s.startswith("@<TRIPOS>"):
                section = None; continue
            if not s:
                continue
            toks = s.split()
            if section == "ATOM" and len(toks) >= 6 and toks[0].isdigit():
                aid = int(toks[0])
                atype = toks[5]
                elements[aid] = atype.split(".")[0]
            elif section == "BOND" and len(toks) >= 4 and toks[0].isdigit():
                a1 = int(toks[1]); a2 = int(toks[2])
                adj[a1].add(a2); adj[a2].add(a1)
    for a in elements:
        adj.setdefault(a, set())
    return elements, dict(adj)


def wl_labels(elements, adj, max_rounds=30):
    """WL canonical labeling. Initial label = element, then refine by neighbor labels."""
    label = {a: elements[a] for a in elements}
    for _ in range(max_rounds):
        new_t = {a: (label[a], tuple(sorted(label[u] for u in adj[a])))
                 for a in elements}
        unique = sorted(set(new_t.values()))
        canon = {t: i for i, t in enumerate(unique)}
        new_lbl = {a: canon[new_t[a]] for a in elements}
        if new_lbl == label:
            break
        label = new_lbl
    return label


def map_atoms(cached_elem, cached_adj, our_elem, our_adj):
    """Combine into one graph, WL-label, match by buckets."""
    cached_offset = 0
    our_offset = max(cached_elem.keys()) + 100

    combined_elem = {}
    combined_adj = defaultdict(set)
    for a, e in cached_elem.items():
        combined_elem[a] = e
        combined_adj[a].update(cached_adj[a])
    for a, e in our_elem.items():
        b = a + our_offset
        combined_elem[b] = e
        combined_adj[b].update(u + our_offset for u in our_adj[a])

    labels = wl_labels(combined_elem, dict(combined_adj))

    cached_lbl = {a: labels[a] for a in cached_elem}
    our_lbl = {a: labels[a + our_offset] for a in our_elem}

    cb = defaultdict(list); ob = defaultdict(list)
    for a, l in cached_lbl.items(): cb[l].append(a)
    for a, l in our_lbl.items():    ob[l].append(a)

    cs = {l: len(v) for l, v in cb.items()}
    os = {l: len(v) for l, v in ob.items()}
    if cs != os:
        diff_lines = []
        for l in set(cs) | set(os):
            if cs.get(l, 0) != os.get(l, 0):
                diff_lines.append(f"  label={l}: cached={cs.get(l, 0)}, ours={os.get(l, 0)}")
        raise ValueError("WL bucket sizes differ — graphs not isomorphic\n" + "\n".join(diff_lines))

    mapping = {}
    ambiguous = 0
    for label in cb:
        ca = sorted(cb[label]); oa = sorted(ob[label])
        if len(ca) > 1:
            ambiguous += 1
        for c, o in zip(ca, oa):
            mapping[c] = o
    return mapping, ambiguous


def h_count_check(mapping, cached_elem, cached_adj, our_elem, our_adj):
    mismatches = []
    for c_id, o_id in mapping.items():
        if cached_elem[c_id] == "H":
            continue
        ch = sum(1 for u in cached_adj[c_id] if cached_elem[u] == "H")
        oh = sum(1 for u in our_adj[o_id]   if our_elem[u]   == "H")
        if ch != oh:
            mismatches.append((c_id, o_id, cached_elem[c_id], ch, oh))
    return mismatches


def main():
    if len(sys.argv) != 4:
        sys.stderr.write("Usage: 03_map_atoms.py <cached.com> <our.mol2> <output.map>\n")
        sys.exit(2)
    cached_com, our_mol2, out_map = sys.argv[1:]

    cached_elem, cached_adj = parse_com(cached_com)
    our_elem, our_adj = parse_mol2(our_mol2)

    if len(cached_elem) != len(our_elem):
        sys.stderr.write(f"ERROR: atom count mismatch: cached {len(cached_elem)}, ours {len(our_elem)}\n")
        sys.exit(1)
    if Counter(cached_elem.values()) != Counter(our_elem.values()):
        sys.stderr.write("ERROR: element histogram mismatch\n")
        sys.stderr.write(f"  cached: {dict(Counter(cached_elem.values()))}\n")
        sys.stderr.write(f"  ours:   {dict(Counter(our_elem.values()))}\n")
        sys.exit(1)

    try:
        mapping, ambiguous = map_atoms(cached_elem, cached_adj, our_elem, our_adj)
    except ValueError as e:
        sys.stderr.write(f"ERROR: {e}\n")
        sys.exit(1)

    # Defense-in-depth: element identity for every (cached_id -> our_id) pair.
    # WL guarantees this by construction (initial label = element), but an
    # explicit assertion catches any future bug in the mapping logic.
    elem_mismatch = [(c, o, cached_elem[c], our_elem[o])
                     for c, o in mapping.items()
                     if cached_elem[c] != our_elem[o]]
    if elem_mismatch:
        sys.stderr.write("ERROR: element-symbol mismatch on mapped pairs:\n")
        for c, o, ce, oe in elem_mismatch[:10]:
            sys.stderr.write(f"  cached_atom_{c} ({ce}) <-> our_atom_{o} ({oe})\n")
        sys.exit(1)

    mismatches = h_count_check(mapping, cached_elem, cached_adj, our_elem, our_adj)
    if mismatches:
        sys.stderr.write("ERROR: H-count-per-heavy-atom mismatch (tautomer or graph difference):\n")
        for c_id, o_id, elem, ch, oh in mismatches[:10]:
            sys.stderr.write(f"  cached_atom_{c_id} ({elem}, {ch}H) <-> our_atom_{o_id} ({oh}H)\n")
        sys.exit(1)

    with open(out_map, "w") as fh:
        for c_id in sorted(mapping):
            fh.write(f"{c_id} {mapping[c_id]}\n")

    sys.stderr.write(
        f"# 03_map_atoms: {len(mapping)} atoms mapped (all elements match per-pair); "
        f"{ambiguous} symmetric (multi-atom) buckets -> {out_map}\n"
    )


if __name__ == "__main__":
    main()
