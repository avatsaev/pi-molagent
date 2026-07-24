#!/usr/bin/env python3
# Pure-stdlib helpers for sidechain generation (no numpy). bond_length_canonical is
# used by the step03 quality gate (verify.py V3).
#
# Data structure convention (used by Method A):
#   mol = {
#       "atoms": {aid: {"name": str, "type_id": int, "x": float, "y": float, "z": float, "charge": float}},
#       "bonds": [(a, b), ...],                  # 2-tuples
#       "masses": {type_id: mass_float},
#       "box": {"xlo": float, "xhi": float, "ylo": float, "yhi": float, "zlo": float, "zhi": float},
#   }
#
# Reuses vector helpers from backbone_get_test/backbone_gen.py via import path.

import math
import random
import sys
import os

# Make backbone_gen.py importable
_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKBONE = os.path.join(_HERE, "..", "backbone_get_test")
if _BACKBONE not in sys.path:
    sys.path.insert(0, _BACKBONE)
import backbone_gen as bg
vsub, vadd, vscl, vdot, vcross, vnorm, vunit = bg.vsub, bg.vadd, bg.vscl, bg.vdot, bg.vcross, bg.vnorm, bg.vunit
rot_axis_matrix = bg.rot_axis_matrix
matvec = bg.matvec
dihedral = bg.dihedral


# ----------------------------------------------------------------------
# Bond graph and atom-position helpers
# ----------------------------------------------------------------------
def build_bond_graph(bonds):
    """Build adjacency dict from list of (a, b) 2-tuples."""
    g = {}
    for (a, b) in bonds:
        g.setdefault(a, set()).add(b)
        g.setdefault(b, set()).add(a)
    return g


def get_atom_pos(mol, aid):
    """Return [x, y, z] list for atom aid in mol (mol['atoms'][aid])."""
    a = mol["atoms"][aid]
    return [a["x"], a["y"], a["z"]]


def set_atom_pos(mol, aid, pos):
    """Set position of atom aid to [x, y, z] list."""
    a = mol["atoms"][aid]
    a["x"], a["y"], a["z"] = float(pos[0]), float(pos[1]), float(pos[2])


def is_hydrogen_by_mass(mol, aid):
    """True if atom's type has mass < 2.0 amu."""
    tid = mol["atoms"][aid].get("type_id", -1)
    return mol["masses"].get(tid, 12.0) < 2.0


# ----------------------------------------------------------------------
# Ring detection — port from sidechain_pack.py:336-364
# ----------------------------------------------------------------------
def find_rings(graph, max_size=7):
    """Find all unique simple rings up to max_size atoms. Returns list of sets."""
    rings = []
    seen = set()
    nodes = sorted(graph.keys())
    for start in nodes:
        stack = [(start, [start])]
        while stack:
            current, path = stack.pop()
            if len(path) > max_size + 1:
                continue
            for neighbor in sorted(graph[current]):
                if neighbor == start and len(path) >= 3:
                    ring = frozenset(path)
                    if ring not in seen and len(ring) <= max_size:
                        seen.add(ring)
                        rings.append(set(ring))
                elif neighbor not in path and neighbor > start:
                    stack.append((neighbor, path + [neighbor]))
    return rings


def get_ring_bonds(rings, graph):
    """Return set of frozenset({a, b}) for bonds within any ring."""
    ring_bonds = set()
    for ring in rings:
        for a in ring:
            for b in graph[a]:
                if b in ring:
                    ring_bonds.add(frozenset({a, b}))
    return ring_bonds


# ----------------------------------------------------------------------
# Bond length lookup — canonical by mass-pair (C-C, C-O, C-H)
# ----------------------------------------------------------------------
BL_CC = 1.52
BL_CO = 1.43
BL_CH = 1.09
BL_CS = 1.74     # thiophene C-S (NEW — pro_e_oeg backbone contains S)


def bond_length_canonical(mol, a, b):
    """Canonical bond length based on atom masses. Handles C/O/H/S for pro_e_oeg.
    Generic v2 must extend to N/F/P."""
    m_a = mol["masses"].get(mol["atoms"][a].get("type_id", -1), 12.0)
    m_b = mol["masses"].get(mol["atoms"][b].get("type_id", -1), 12.0)
    if m_a < 2 or m_b < 2:
        return BL_CH
    # sulfur: 31 < mass < 34 (32.06)
    if (31.0 < m_a < 34.0) or (31.0 < m_b < 34.0):
        return BL_CS
    # oxygen: 15 < mass < 17 (15.999)
    if (15.0 < m_a < 17.0) or (15.0 < m_b < 17.0):
        return BL_CO
    return BL_CC


# ----------------------------------------------------------------------
# Self-test (run via `python3 _stdlib_helpers.py`)
# ----------------------------------------------------------------------
def _self_test():
    print("[_stdlib_helpers] self-test")
    # 1. build_bond_graph
    g = build_bond_graph([(1, 2), (2, 3), (3, 1)])
    assert g[1] == {2, 3} and g[2] == {1, 3} and g[3] == {1, 2}
    print("  build_bond_graph OK")

    # 2. find_rings
    rings = find_rings(g, max_size=4)
    assert len(rings) == 1 and rings[0] == {1, 2, 3}
    print("  find_rings: 3-cycle OK")

    rings = find_rings(build_bond_graph([(1,2),(2,3),(3,4),(4,5),(5,1),(2,6),(6,7),(7,8),(8,3)]))
    assert any(r == {1,2,3,4,5} for r in rings) and any(r == {2,3,8,7,6} for r in rings)
    print(f"  find_rings: fused 5-mems OK ({len(rings)} rings)")

    # 3. get_ring_bonds
    rb = get_ring_bonds([{1, 2, 3}], g)
    assert rb == {frozenset({1, 2}), frozenset({2, 3}), frozenset({1, 3})}
    print("  get_ring_bonds OK")

    # 4. bond_length_canonical
    mol = {"atoms": {1: {"type_id": 1}, 2: {"type_id": 2}, 3: {"type_id": 3}},
           "masses": {1: 12.011, 2: 15.999, 3: 1.008}}
    assert abs(bond_length_canonical(mol, 1, 1) - BL_CC) < 1e-9
    assert abs(bond_length_canonical(mol, 1, 2) - BL_CO) < 1e-9
    assert abs(bond_length_canonical(mol, 1, 3) - BL_CH) < 1e-9
    print("  bond_length_canonical: CC/CO/CH OK")

    print("\nAll self-tests passed.")


if __name__ == "__main__":
    _self_test()
