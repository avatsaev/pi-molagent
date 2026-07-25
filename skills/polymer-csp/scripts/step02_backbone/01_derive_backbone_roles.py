#!/usr/bin/env python3
"""
01_derive_backbone_roles.py — auto-derive atom roles from monomer mol2.

Reads:
  <workdir>/input/{polymer.mol2, config.json}
  <workdir>/01_ff_generation/structure_analyze/report.json  (patched: emits
        ring_systems + aromatic_rings as atom-ID lists)

Writes:
  <workdir>/02_backbone/backbone_roles.json   (input to 02_backbone_gen.py)

Hard-error gates:
  - K = len(ring_systems) must be in {1, 2, 3}
  - report.json must include `ring_systems` and `aromatic_rings` as atom lists
    (i.e. patched structure-analyze; counts-only form rejected)
  - Each ring system must contain at least one aromatic ring
  - For K>=2: exactly one inter-ring bond between consecutive ring systems

Pure stdlib, login-node safe.
"""
import json
import os
import sys
from collections import defaultdict, deque

if len(sys.argv) < 2:
    print("Usage: 01_derive_backbone_roles.py <workdir>", file=sys.stderr); sys.exit(1)
WORKDIR = os.path.realpath(sys.argv[1])
OUT_DIR = os.path.join(WORKDIR, "02_backbone")
os.makedirs(OUT_DIR, exist_ok=True)


# ---------- inputs ----------
CONFIG = json.load(open(os.path.join(WORKDIR, "input", "config.json")))
HEAD_H = int(CONFIG["head_atom_id"])
TAIL_H = int(CONFIG["tail_atom_id"])
POLY_NAME = CONFIG.get("polymer_name", "polymer")

MOL2 = os.path.join(WORKDIR, "input", "polymer.mol2")
REPORT = os.path.join(WORKDIR, "01_ff_generation", "structure_analyze", "report.json")
report = json.load(open(REPORT))["structure"]

# Input-contract gate
if not isinstance(report.get("ring_systems", None), list) \
   or not (len(report["ring_systems"]) == 0 or isinstance(report["ring_systems"][0], list)):
    print("ERROR: report.json's ring_systems field is not a list of atom-ID lists. "
          "The structure-analyze step must emit ring_systems as a list of atom-ID "
          "lists (one list per fused ring system).", file=sys.stderr)
    sys.exit(1)
if "aromatic_rings" not in report or (report["aromatic_rings"] and not isinstance(report["aromatic_rings"][0], list)):
    print("ERROR: report.json missing `aromatic_rings` as atom lists.", file=sys.stderr)
    sys.exit(1)


# ---------- mol2 parsing ----------
def parse_mol2(path):
    atoms = {}     # id -> {name, x, y, z, sybyl, element}
    bonds = []
    section = None
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if s.startswith("@<TRIPOS>ATOM"): section = "atom"; continue
            if s.startswith("@<TRIPOS>BOND"): section = "bond"; continue
            if s.startswith("@<TRIPOS>"): section = None; continue
            if not s: continue
            if section == "atom":
                p = s.split()
                aid = int(p[0])
                atoms[aid] = {
                    "name": p[1],
                    "x": float(p[2]), "y": float(p[3]), "z": float(p[4]),
                    "sybyl": p[5],
                    "element": p[5].split(".")[0],
                }
            elif section == "bond":
                p = s.split()
                bonds.append((int(p[1]), int(p[2])))
    return atoms, bonds


atoms, bonds = parse_mol2(MOL2)
N = len(atoms)

# Bond adjacency
adj = defaultdict(set)
for a, b in bonds:
    adj[a].add(b); adj[b].add(a)

# ---------- K detection ----------
ring_systems_raw = [set(r) for r in report["ring_systems"]]
aromatic_rings_raw = [set(r) for r in report["aromatic_rings"]]
K = len(ring_systems_raw)

# Backbone cell count grows as 2^(K-1) monomer + 2^(2K) dimer. K>=7 exceeds the
# ~10000-job budget even at minimal (1 seed x 1 protocol) sampling, so cap at K=6.
N_CELLS_EST = 2 ** (K - 1) + 2 ** (2 * K)
if K < 1 or K > 6:
    print(f"ERROR: K={K} ring systems -> {N_CELLS_EST} backbone cells. Supported K=1..6 "
          f"(K>=7 exceeds the job budget even at minimal sampling).\n"
          f"Hint: did you pass a monomer mol2 (one repeat unit)? A trimer/long-chain "
          f"input will inflate K. atoms={N}.", file=sys.stderr)
    sys.exit(1)

if N > 500:
    print(f"ERROR: monomer mol2 has {N} atoms — looks like a trimer or longer. "
          f"Pass a single repeat-unit (one monomer).", file=sys.stderr)
    sys.exit(1)


# ---------- anchors ----------
def heavy_neighbor(h_id):
    nbrs = [n for n in adj[h_id] if atoms[n]["element"] != "H"]
    if len(nbrs) != 1:
        print(f"ERROR: terminal H atom {h_id} has {len(nbrs)} heavy neighbors (expected 1).",
              file=sys.stderr); sys.exit(1)
    return nbrs[0]


HEAD_ANCHOR = heavy_neighbor(HEAD_H)
TAIL_ANCHOR = heavy_neighbor(TAIL_H)


# ---------- order ring_systems head -> tail ----------
def system_of(atom_id, systems):
    for i, s in enumerate(systems):
        if atom_id in s:
            return i
    return None


head_sys = system_of(HEAD_ANCHOR, ring_systems_raw)
tail_sys = system_of(TAIL_ANCHOR, ring_systems_raw)
if head_sys is None or tail_sys is None:
    print("ERROR: head or tail anchor not in any ring system.", file=sys.stderr); sys.exit(1)

# General ordering (any K): the backbone ring systems form a simple path in the
# ring-system adjacency graph (systems joined by an inter-ring bond). head_sys and
# tail_sys must be its two endpoints; we walk head -> tail. This reproduces the old
# hardcoded K=1 ([head]), K=2 ([head,tail]), K=3 ([head,middle,tail]) exactly.
sys_adj = {i: set() for i in range(K)}
for (a, b) in bonds:
    sa, sb = system_of(a, ring_systems_raw), system_of(b, ring_systems_raw)
    if sa is not None and sb is not None and sa != sb:
        sys_adj[sa].add(sb); sys_adj[sb].add(sa)

if K == 1:
    if head_sys != tail_sys:
        print("ERROR: K=1 but head and tail anchors are in different systems.", file=sys.stderr); sys.exit(1)
    order = [head_sys]
else:
    if head_sys == tail_sys:
        print("ERROR: K>1 but head and tail anchors are in the same ring system.", file=sys.stderr); sys.exit(1)
    order = [head_sys]
    prev, cur = None, head_sys
    while cur != tail_sys:
        nxts = [n for n in sys_adj[cur] if n != prev]
        if len(nxts) != 1:
            print(f"ERROR: backbone ring systems do not form a simple path (system {cur} "
                  f"has {len(nxts)} onward neighbors). Branched/cyclic or sidechain-ring "
                  f"backbones are unsupported.", file=sys.stderr); sys.exit(1)
        prev, cur = cur, nxts[0]
        order.append(cur)
    if len(order) != K or set(order) != set(range(K)):
        print(f"ERROR: backbone path from head to tail covers {len(order)} of {K} ring "
              f"systems. Head/Tail may not be the backbone ends, or a ring system is off "
              f"the backbone (e.g. a sidechain ring).", file=sys.stderr); sys.exit(1)
ring_systems = [ring_systems_raw[i] for i in order]


# ---------- aromatic ring per system ----------
aromatic_in_system = []
for i, s in enumerate(ring_systems):
    aros = [a for a in aromatic_rings_raw if a.issubset(s)]
    if not aros:
        print(f"ERROR: ring system #{i} has no aromatic ring. Non-conjugated polymers "
              f"unsupported.", file=sys.stderr); sys.exit(1)
    # If multiple, pick the one with the highest atom-ID-sum (heuristic — usually
    # the central aromatic ring nearest to inter-system bonds has lower IDs in
    # pro-style polymers; for safety, prefer the one with most atoms shared with
    # any inter-ring bond. Simpler: pick the smallest aromatic ring (most
    # canonical thiophene/pyrrole).)
    aros.sort(key=lambda r: (len(r), sorted(r)))
    aromatic_in_system.append(aros[0])


# ---------- inter-ring bonds (K-1 of them) ----------
def bonds_between(sys_a, sys_b):
    return [(a, b) for (a, b) in bonds
            if (a in sys_a and b in sys_b) or (b in sys_a and a in sys_b)]


inter_ring_bonds = []
for i in range(K - 1):
    bb = bonds_between(ring_systems[i], ring_systems[i + 1])
    if len(bb) != 1:
        print(f"ERROR: expected exactly 1 inter-ring bond between system {i} and {i+1}, "
              f"got {len(bb)}.", file=sys.stderr); sys.exit(1)
    # Orient bond as (A_in_sys_i, B_in_sys_{i+1})
    a, b = bb[0]
    if a in ring_systems[i]:
        inter_ring_bonds.append((a, b))
    else:
        inter_ring_bonds.append((b, a))


# ---------- dihedral quartets ----------
# Rule R1: n_a, n_b = lowest aromatic CARBON neighbor (element=='C') of A/B
# inside the aromatic ring of that system. Skip heteroatoms (S, N, O).
def aromatic_carbon_neighbor(atom_id, aromatic_set):
    cands = [n for n in adj[atom_id]
             if n in aromatic_set and atoms[n]["element"] == "C" and n != atom_id]
    if not cands:
        print(f"ERROR: atom {atom_id} has no aromatic-C neighbor in aromatic ring.",
              file=sys.stderr); sys.exit(1)
    return min(cands)


dihedral_quartets = []
if K == 1:
    # PBC dihedral: head_anchor and tail_anchor connected via PBC bond.
    # Quartet: (n_head, HEAD_ANCHOR, TAIL_ANCHOR, n_tail) — but rotation logic
    # in K=1 doesn't actually use this quartet for atom-rotation (PBC dihedral
    # is implicit). Recorded for completeness / sanity check.
    aro = aromatic_in_system[0]
    n_head = aromatic_carbon_neighbor(HEAD_ANCHOR, aro)
    n_tail = aromatic_carbon_neighbor(TAIL_ANCHOR, aro)
    dihedral_quartets.append((n_head, HEAD_ANCHOR, TAIL_ANCHOR, n_tail))
else:
    for k, (A, B) in enumerate(inter_ring_bonds):
        n_a = aromatic_carbon_neighbor(A, aromatic_in_system[k])
        n_b = aromatic_carbon_neighbor(B, aromatic_in_system[k + 1])
        dihedral_quartets.append((n_a, A, B, n_b))


# ---------- backbone atom sets ----------
backbone_heavy = set()
for s in ring_systems:
    backbone_heavy |= s

terminal_h = {HEAD_H, TAIL_H}

backbone_h = set()
for h_id, a in atoms.items():
    if a["element"] != "H":
        continue
    if h_id in terminal_h:
        continue
    nbrs = list(adj[h_id])
    if len(nbrs) == 1 and nbrs[0] in backbone_heavy:
        backbone_h.add(h_id)


# ---------- junction atoms (sidechain attachment) ----------
junction_atoms = []
junction_sidechain_neighbors = {}
for atom_id in sorted(backbone_heavy):
    off_nbrs = [n for n in adj[atom_id]
                if atoms[n]["element"] != "H"
                and n not in backbone_heavy
                and n not in terminal_h]
    if off_nbrs:
        junction_atoms.append(atom_id)
        junction_sidechain_neighbors[str(atom_id)] = sorted(off_nbrs)


# ---------- tail-side rotation subsets (for K>=2) ----------
# For each inter_ring_bond (A, B), atoms reachable from B in
# (bond-graph minus (A,B)) intersected with (backbone_heavy ∪ backbone_h).
def tail_side_subset(A, B):
    visited = {A, B}
    q = deque([B])
    reach = {B}
    while q:
        u = q.popleft()
        for v in adj[u]:
            if v == A and u == B:
                continue  # skip the bond we're rotating around
            if v in visited:
                continue
            visited.add(v); reach.add(v); q.append(v)
    # Restrict to backbone_heavy + backbone_h (drops sidechain + terminal H)
    keep = backbone_heavy | backbone_h
    return sorted(reach & keep)


tail_side_subsets = []
for A, B in inter_ring_bonds:
    tail_side_subsets.append(tail_side_subset(A, B))


# ---------- ring plane atoms: 3 lowest aromatic-CARBON IDs in system #0,
# EXCLUDING the head_anchor (entanglement with anchor position would couple the
# plane-rotation gauge with the X-axis alignment).
head_aro = aromatic_in_system[0]
head_aro_carbons = sorted(a for a in head_aro
                          if atoms[a]["element"] == "C" and a != HEAD_ANCHOR)
if len(head_aro_carbons) < 3:
    print(f"ERROR: head aromatic ring has <3 carbons after excluding head_anchor "
          f"({head_aro_carbons}).", file=sys.stderr); sys.exit(1)
ring_plane_atoms = head_aro_carbons[:3]


# ---------- write backbone_roles.json ----------
constants = {
    "pbc_bond_length": 1.55,
    "pi_stack_z": 3.80,
    "monomer_lz": 4.5,
    "dimer_lz": 9.0,
    "ch_bond_length": 1.09,
    "ly_buffer": 4.0,
}

roles = {
    "polymer_name": POLY_NAME,
    "n_atoms_input": N,
    "K": K,
    "ring_systems": [sorted(s) for s in ring_systems],
    "aromatic_rings_in_each_system": [sorted(a) for a in aromatic_in_system],
    "inter_ring_bonds": [list(b) for b in inter_ring_bonds],
    "dihedral_quartets": [list(q) for q in dihedral_quartets],
    "tail_side_subsets": tail_side_subsets,
    "ring_plane_atoms": ring_plane_atoms,
    "head_anchor": HEAD_ANCHOR,
    "tail_anchor": TAIL_ANCHOR,
    "terminal_h_atoms": sorted(terminal_h),
    "junction_atoms": junction_atoms,
    "junction_sidechain_neighbors": junction_sidechain_neighbors,
    "backbone_heavy_atoms": sorted(backbone_heavy),
    "backbone_h_atoms": sorted(backbone_h),
    "constants": constants,
    "_audit": {
        "K_source": f"len(ring_systems) from structure_analyze report = {K}",
        "head_anchor_source": f"heavy neighbor of config.head_atom_id={HEAD_H}",
        "tail_anchor_source": f"heavy neighbor of config.tail_atom_id={TAIL_H}",
        "dihedral_quartet_rule": "R1: lowest aromatic-CARBON neighbor of each bond atom (skip heteroatoms)",
        "ring_plane_rule": "3 lowest-ID aromatic CARBONS in head ring system",
        "tail_side_rule": "graph-reachable from B not crossing (A,B), intersected with backbone heavy+H",
    },
}

with open(os.path.join(OUT_DIR, "backbone_roles.json"), "w") as fh:
    json.dump(roles, fh, indent=2)

# Print summary
print(f"  polymer: {POLY_NAME}  K={K}  N={N}")
print(f"  head_anchor={HEAD_ANCHOR}  tail_anchor={TAIL_ANCHOR}")
print(f"  ring_systems sizes: {[len(s) for s in ring_systems]}")
print(f"  aromatic rings sizes: {[len(a) for a in aromatic_in_system]}")
print(f"  inter_ring_bonds: {inter_ring_bonds}")
print(f"  dihedral_quartets: {dihedral_quartets}")
print(f"  ring_plane_atoms: {ring_plane_atoms}")
print(f"  junction_atoms: {junction_atoms}")
print(f"  backbone heavy: {len(backbone_heavy)}, H: {len(backbone_h)}")
print(f"  wrote {OUT_DIR}/backbone_roles.json")
