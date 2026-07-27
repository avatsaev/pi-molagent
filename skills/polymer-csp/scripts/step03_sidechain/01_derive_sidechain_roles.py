#!/usr/bin/env python3
"""01_derive_sidechain_roles.py — derive universal sidechain config.

Reads:
  <workdir>/input/polymer.mol2
  <workdir>/02_backbone/backbone_roles.json
  <workdir>/02_backbone/summary.csv   (cell list)

Writes:
  <workdir>/03_sidechain/sidechain_roles.json

Hard-error gates:
  - len(junction_atoms) must == 1 (v1: single junction only)
  - len(junction_sidechain_neighbors[junction]) must == 2 (v1: 2 arms)
  - arms must be linear (no branching) — bfs_arm raises if branched
  - all atoms must be in {C, H, N, O, S}

For pro_e_oeg, asserts the derived ARM1/ARM2 byte-match the validated lists
in the legacy script.
"""
import json
import os
import sys
from collections import defaultdict

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
from lib.arm_bfs import bfs_arm
from lib.cell_label_parser import parse_label

if len(sys.argv) < 2:
    print("Usage: 01_derive_sidechain_roles.py <workdir>", file=sys.stderr); sys.exit(1)
WORKDIR = os.path.realpath(sys.argv[1])
OUT_DIR = os.path.join(WORKDIR, "03_sidechain")
os.makedirs(OUT_DIR, exist_ok=True)

# ---------- inputs ----------
MOL2 = os.path.join(WORKDIR, "input", "polymer.mol2")
ROLES_BB = json.load(open(os.path.join(WORKDIR, "02_backbone", "backbone_roles.json")))

POLYMER = ROLES_BB["polymer_name"]
K = ROLES_BB["K"]
JUNCTIONS = ROLES_BB["junction_atoms"]
JUNCTION_NEIGHBORS = {int(k): v for k, v in ROLES_BB["junction_sidechain_neighbors"].items()}
BACKBONE_HEAVY = set(ROLES_BB["backbone_heavy_atoms"])
BACKBONE_H = set(ROLES_BB["backbone_h_atoms"])
TERMINAL_H = set(ROLES_BB["terminal_h_atoms"])


# Universal: any number of junctions, any number of arms per junction, branched arms.
# No single-junction / 2-arm / linear-only gate — we derive whatever the structure has.
if not JUNCTIONS:
    print("ERROR: no sidechain junctions found on the backbone.", file=sys.stderr); sys.exit(1)


# ---------- parse mol2 ----------
def parse_mol2(path):
    atoms, bonds = {}, []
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
                atoms[int(p[0])] = {
                    "name": p[1], "x": float(p[2]), "y": float(p[3]), "z": float(p[4]),
                    "sybyl": p[5], "element": p[5].split(".")[0],
                }
            elif section == "bond":
                p = s.split()
                bonds.append((int(p[1]), int(p[2])))
    return atoms, bonds


atoms, bonds = parse_mol2(MOL2)
adj = defaultdict(set)
for a, b in bonds:
    adj[a].add(b); adj[b].add(a)


# ---------- gate 2: elements ----------
ALLOWED = {"C", "H", "N", "O", "S"}
bad = [aid for aid, a in atoms.items() if a["element"] not in ALLOWED]
if bad:
    print(f"ERROR: atoms with unsupported elements: {bad[:5]} (expected only "
          f"{ALLOWED}).", file=sys.stderr); sys.exit(1)


# ---------- derive sidechains: every junction, every arm (as a BFS tree) ----------
# SIDECHAINS = [{"junction": j, "arms": [{"heavy_old": [...], "parent_old": {aid: parent}}]}]
# Junctions sorted by ID; arms sorted by root ID -> fully deterministic ordering, which
# is what preserves byte-identity for the single-junction (pro_e_oeg) case.
SIDECHAINS = []
all_arm_heavy = []       # flat list of every arm heavy atom (for N_ATOMS_PER_CHAIN)
for j in sorted(JUNCTIONS):
    arms = []
    for root in sorted(JUNCTION_NEIGHBORS[j]):
        order, parent = bfs_arm(root, adj, atoms, BACKBONE_HEAVY, TERMINAL_H, j)
        arms.append({"heavy_old": order,
                     "parent_old": {str(a): p for a, p in parent.items()}})
        all_arm_heavy.extend(order)
    SIDECHAINS.append({"junction": j, "arms": arms})


# ---------- fail loud on unsupported sidechain topologies ----------
# (Method A places ACYCLIC, junction-independent trees. Catch the two topologies it
#  cannot handle up front, with a clear message, instead of a downstream V1/V3 mystery.)
# (alpha) an atom reachable from >1 junction (bridging / macrocycle spanning junctions):
if len(all_arm_heavy) != len(set(all_arm_heavy)):
    from collections import Counter
    dup = [a for a, c in Counter(all_arm_heavy).items() if c > 1]
    print(f"ERROR: sidechain atom(s) {dup[:5]} are reachable from more than one junction "
          f"(bridging sidechain). Unsupported — sidechains must be independent trees.",
          file=sys.stderr); sys.exit(1)
# (gamma) a cyclic sidechain arm (a tree of N atoms has N-1 internal bonds; more = a ring):
for sc in SIDECHAINS:
    for arm in sc["arms"]:
        aset = set(arm["heavy_old"])
        internal = sum(1 for a, b in bonds if a in aset and b in aset)
        if internal > len(aset) - 1:
            print(f"ERROR: a sidechain arm at junction {sc['junction']} contains a ring "
                  f"({internal} internal bonds among {len(aset)} atoms). Cyclic sidechains "
                  f"(aromatic/macrocyclic) are unsupported — Method A places acyclic (tree) "
                  f"sidechains only.", file=sys.stderr); sys.exit(1)


# ---------- regression: pro_e_oeg byte-equal (single junction, 2 linear arms) ----------
PRO_E_OEG_ARM1 = [16, 18, 19, 20, 63, 64, 65, 66, 67, 68, 69, 70]
PRO_E_OEG_ARM2 = [17, 23, 24, 27, 28, 29, 30, 31, 32, 33, 34, 35]
if POLYMER == "pro_e_oeg":
    arms0 = SIDECHAINS[0]["arms"]
    a1 = arms0[0]["heavy_old"]; a2 = arms0[1]["heavy_old"]
    if len(SIDECHAINS) != 1 or a1 != PRO_E_OEG_ARM1 or a2 != PRO_E_OEG_ARM2:
        print(f"REGRESSION FAIL: derived arms {a1}, {a2} != validated lists",
              file=sys.stderr); sys.exit(1)
    print("  pro_e_oeg regression: ARM1 + ARM2 match validated lists")


# ---------- cell list from step02 summary ----------
SUMMARY = os.path.join(WORKDIR, "02_backbone", "summary.csv")
cells = []
with open(SUMMARY) as fh:
    next(fh)  # header
    for line in fh:
        if not line.strip(): continue
        parts = line.strip().split(",")
        label = parts[0]
        natoms_bb = int(parts[1])
        cfg = parse_label(label)
        cells.append({"label": label, "natoms_backbone": natoms_bb, **cfg})


# ---------- derive N_ATOMS_PER_CHAIN (with sidechains) ----------
# = total heavy + ring H + (junction arms) + junction H caps (junction-H caps are
# REMOVED when sidechains are included since real sidechain atoms replace them)
n_arm_heavy = len(all_arm_heavy)
# Arm hydrogens: any H whose unique heavy neighbor is in any arm
arm_atoms_set = set(all_arm_heavy)
n_arm_h = 0
for h_id, a in atoms.items():
    if a["element"] != "H": continue
    if h_id in TERMINAL_H: continue
    nbrs = list(adj[h_id])
    if len(nbrs) == 1 and nbrs[0] in arm_atoms_set:
        n_arm_h += 1
N_ATOMS_PER_CHAIN = len(BACKBONE_HEAVY) + len(BACKBONE_H) + n_arm_heavy + n_arm_h
# pro_e_oeg cross-check: BACKBONE_HEAVY=19, BACKBONE_H=8, ARM=24, arm_H=34 → 85
print(f"  N_ATOMS_PER_CHAIN derivation: heavy={len(BACKBONE_HEAVY)} bb_h={len(BACKBONE_H)} "
      f"arm_heavy={n_arm_heavy} arm_h={n_arm_h} -> {N_ATOMS_PER_CHAIN}")


# ---------- output ----------
n_arms_total = sum(len(sc["arms"]) for sc in SIDECHAINS)
sidechain_roles = {
    "polymer_name": POLYMER,
    "K": K,
    "sidechains": SIDECHAINS,
    "n_atoms_per_chain": N_ATOMS_PER_CHAIN,
    "cells": cells,
    "_audit": {
        "junction_source": "junction_atoms from backbone_roles.json (any count)",
        "arm_source": "BFS tree from each junction_sidechain_neighbor (junctions sorted by ID, "
                      "arms sorted by root ID); parent_old maps each arm atom to its bond toward "
                      "the junction (root's parent = junction). Branched arms supported.",
        "n_atoms_per_chain_source": "backbone_heavy + backbone_h + all arm_heavy + all arm_h",
    },
}

with open(os.path.join(OUT_DIR, "sidechain_roles.json"), "w") as fh:
    json.dump(sidechain_roles, fh, indent=2)

print(f"  polymer={POLYMER}  junctions={sorted(JUNCTIONS)}  arms_total={n_arms_total}")
for sc in SIDECHAINS:
    for k, arm in enumerate(sc["arms"]):
        print(f"    junction {sc['junction']} arm{k+1}: {len(arm['heavy_old'])} heavy")
print(f"  N_ATOMS_PER_CHAIN: {N_ATOMS_PER_CHAIN}   cells: {len(cells)}")
print(f"  wrote {OUT_DIR}/sidechain_roles.json")
