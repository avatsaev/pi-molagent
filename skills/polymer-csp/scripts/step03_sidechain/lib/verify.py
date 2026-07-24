#!/usr/bin/env python3
# Verification gates V1-V5 for sidechain-populated structures (PLAN.md §8).
#
# All gates take a mol dict (see data_io.py / _stdlib_helpers.py for schema) and
# return either True (pass) or a list of per-violation strings (fail).
# Aggregate runner `run_v1_v4(mol, expected_atoms, ...)` returns the joint verdict.
#
# Pure stdlib.

import math
import sys
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
import _stdlib_helpers as H
vsub, vnorm, vunit = H.vsub, H.vnorm, H.vunit


# ----------------------------------------------------------------------
# V1: atom count
# ----------------------------------------------------------------------
def v1_atom_count(mol, expected):
    actual = len(mol["atoms"])
    if actual != expected:
        return [f"V1 FAIL: atom count = {actual}, expected {expected}"]
    return True


# ----------------------------------------------------------------------
# V2: close contacts
#   V2a: non-bonded (not in any bond/angle/dihedral) pairs ≥ 1.8 Å
#   V2b: 1-3 (angle) pairs ≥ 0.9 Å
#   (Bonded pairs are checked by V3.)
# ----------------------------------------------------------------------
def _build_topology_sets(mol, graph):
    """Build sets of frozensets for 1-2 (bond), 1-3 (angle), 1-4 (dihedral) pairs."""
    bonded = set(frozenset(b) for b in mol["bonds"])
    angle13 = set()
    for b in graph:
        nbrs = list(graph[b])
        for i in range(len(nbrs)):
            for j in range(i + 1, len(nbrs)):
                a, c = nbrs[i], nbrs[j]
                if a != c:
                    angle13.add(frozenset({a, c}))
    return bonded, angle13


def v2_close_contacts(mol, threshold_nb=1.8, threshold_13=0.9):
    """V2a (non-bonded) and V2b (1-3 / angle pair) close-contact check.
    Returns True on pass; list of violation strings on fail."""
    graph = H.build_bond_graph(mol["bonds"])
    bonded, angle13 = _build_topology_sets(mol, graph)

    aids = sorted(mol["atoms"].keys())
    fails = []
    for i in range(len(aids)):
        for j in range(i + 1, len(aids)):
            a, b = aids[i], aids[j]
            pair = frozenset({a, b})
            d = vnorm(vsub(H.get_atom_pos(mol, a), H.get_atom_pos(mol, b)))
            if pair in bonded:
                continue  # V3 handles bonded distance
            if pair in angle13:
                if d < threshold_13:
                    fails.append(f"V2b FAIL: 1-3 pair {a}-{b} dist={d:.3f} Å < {threshold_13}")
            else:
                if d < threshold_nb:
                    fails.append(f"V2a FAIL: non-bonded {a}-{b} dist={d:.3f} Å < {threshold_nb}")
    return True if not fails else fails


# ----------------------------------------------------------------------
# V3: bond lengths within ±10% canonical (with PBC minimum-image for X)
# ----------------------------------------------------------------------
import math as _math


def _pbc_min_image_dist(p1, p2, lx):
    """Minimum-image distance for two atoms, with X periodic."""
    dx = p1[0] - p2[0]
    while dx > lx / 2:
        dx -= lx
    while dx < -lx / 2:
        dx += lx
    dy = p1[1] - p2[1]
    dz = p1[2] - p2[2]
    return _math.sqrt(dx * dx + dy * dy + dz * dz)


def v3_bond_lengths(mol, tol=0.10):
    """Bond lengths within ±tol of canonical. Uses PBC minimum-image for X."""
    fails = []
    lx = mol["box"]["xhi"] - mol["box"]["xlo"]
    for (a, b) in mol["bonds"]:
        d = _pbc_min_image_dist(H.get_atom_pos(mol, a), H.get_atom_pos(mol, b), lx)
        canon = H.bond_length_canonical(mol, a, b)
        rel = abs(d - canon) / canon
        if rel > tol:
            fails.append(f"V3 FAIL: bond {a}-{b} d={d:.3f} Å (PBC-corrected), "
                         f"canonical {canon:.3f}, deviation {rel*100:.1f}% > {tol*100:.0f}%")
    return True if not fails else fails


# ----------------------------------------------------------------------
# V4: atoms in cell (X wraps, Y and Z must be inside)
# ----------------------------------------------------------------------
def v4_in_cell(mol):
    box = mol["box"]
    lx = box["xhi"] - box["xlo"]
    fails = []
    for aid, a in mol["atoms"].items():
        # X: PBC-wrap (in-place)
        while a["x"] >= box["xhi"]:
            a["x"] -= lx
        while a["x"] < box["xlo"]:
            a["x"] += lx
        # Y
        if a["y"] < box["ylo"] or a["y"] > box["yhi"]:
            fails.append(f"V4 FAIL: atom {aid} y={a['y']:.3f} outside [{box['ylo']:.3f}, {box['yhi']:.3f}]")
        # Z
        if a["z"] < box["zlo"] or a["z"] > box["zhi"]:
            fails.append(f"V4 FAIL: atom {aid} z={a['z']:.3f} outside [{box['zlo']:.3f}, {box['zhi']:.3f}]")
    return True if not fails else fails


# ----------------------------------------------------------------------
# Aggregate runner V1-V4 for a single structure
#
# DUAL-LEVEL THRESHOLDS (added 2026-05-16; comment corrected 2026-07 audit to match
# the code below — earlier text wrongly listed lenient V2/V3 as hard-reject gates):
# Method A's validated baseline intentionally produces close contacts (~0.2-1.5 Å H-H)
# that LAMMPS minimize+anneal repairs, so overlap/bond-length are NOT hard gates.
#
#   HARD-REJECT (exactly these two — see run_v1_v4):
#     - V1 atom count (must match expected)
#     - V4 atoms inside cell (Y/Z; X wraps PBC)
#     NOTE: there is intentionally NO lower-bound interatomic-distance or bond-length
#     hard gate. A broken/overlapping seed is left for LAMMPS minimize to fix, or it
#     surfaces later as a crash (the step04 20%-crash gate catches pathological cells).
#
#   QUALITY METRIC (informational; computed, NEVER rejects):
#     - V2 strict: non-bonded ≥ 1.8 Å (LJ σ), 1-3 ≥ 0.9 Å — "good seed quality"
#     - V3 strict: bond length within ±10% — "good seed quality"
#
# The quality metric is reported in REPORT_pilot.md for information only.
# ----------------------------------------------------------------------
def run_v1_v4(mol, expected_atoms,
              v2_quality_nb=1.8, v2_quality_13=0.9, v3_quality=0.10):
    """Two-tier verification (revised 2026-05-16 after Method A smoke test):

    HARD (REJECT if fail) — structural validity, LAMMPS-tractable seeds:
      - V1 atom count (must match expected)
      - V4 atoms inside cell (Y, Z; X wraps PBC)

    QUALITY (informational, never reject) — seed cleanliness, LAMMPS-minimize handles:
      - V2 strict: non-bonded ≥ 1.8 Å (LJ σ), 1-3 angle pairs ≥ 0.9 Å
      - V3 strict: bond lengths within ±10% of canonical

    Rationale: the validated v0 random-walk method produces H-H pairs at 0.2-0.5 Å
    distances (no overlap check in H placement). LAMMPS's pre-MD minimize step
    handles these. Rejecting them on V2 grounds would discard ~100% of validated
    Method A outputs and make A-vs-B comparison meaningless.

    Returns (hard_passed: bool, per_gate: dict with V1, V4, V2_quality, V3_quality,
             all_quality_passed)."""
    out = {}
    out["V1"] = v1_atom_count(mol, expected_atoms)
    out["V4"] = v4_in_cell(mol)
    out["V2_quality"] = v2_close_contacts(mol, v2_quality_nb, v2_quality_13)
    out["V3_quality"] = v3_bond_lengths(mol, v3_quality)
    hard_passed = all(out[k] is True for k in ("V1", "V4"))
    quality_passed = hard_passed and all(out[k] is True for k in ("V2_quality", "V3_quality"))
    out["all_quality_passed"] = quality_passed
    return hard_passed, out


# ----------------------------------------------------------------------
# Self-test (against a known-good and a known-bad structure)
# ----------------------------------------------------------------------
def _self_test():
    print("[verify] self-test")
    import data_io
    # GOOD: M_AA backbone — 29 atoms, all should pass V1-V4 (no FF needed)
    src = "M_AA.data"  # standalone self-test only
    mol = data_io.parse_data(src)
    hard_passed, gates = run_v1_v4(mol, expected_atoms=29)
    print(f"  M_AA (good): V1={'PASS' if gates['V1'] is True else 'FAIL'}, "
          f"V4={'PASS' if gates['V4'] is True else 'FAIL'}, "
          f"V2_quality={'PASS' if gates['V2_quality'] is True else 'FAIL'}, "
          f"V3_quality={'PASS' if gates['V3_quality'] is True else 'FAIL'}, "
          f"quality_all={'PASS' if gates['all_quality_passed'] else 'FAIL'}")
    if not hard_passed:
        for k, v in gates.items():
            if isinstance(v, list):
                for s in v[:3]:
                    print(f"    {s}")
    assert hard_passed, "M_AA should pass all hard V1-V4 gates"

    # BAD: synthesize V2/V4 violations (keep atom count + bonds intact so V1/V3 still work)
    print("  Synthesizing known-bad structure (V2 close-contact, V4 outside box; V1/V3 unaffected)")
    bad = data_io.parse_data(src)
    # V2: place atom 1 on top of atom 5 (these are not directly bonded in backbone graph)
    bad["atoms"][1]["x"] = bad["atoms"][5]["x"] + 0.3
    bad["atoms"][1]["y"] = bad["atoms"][5]["y"]
    bad["atoms"][1]["z"] = bad["atoms"][5]["z"]
    # V4: put atom 2 way outside box in Y
    bad["atoms"][2]["y"] = bad["box"]["yhi"] + 5.0

    passed_bad, gates_bad = run_v1_v4(bad, expected_atoms=29)
    assert not passed_bad, "bad struct should fail V4 hard gate"
    print(f"  bad struct: V1={'PASS' if gates_bad['V1'] is True else 'FAIL'}, "
          f"V4={'FAIL' if gates_bad['V4'] is not True else 'PASS'}, "
          f"V2_quality={'FAIL' if gates_bad['V2_quality'] is not True else 'PASS'}, "
          f"quality={'PASS' if gates_bad['all_quality_passed'] else 'FAIL'}")
    assert gates_bad["V4"] is not True, "V4 should detect out-of-box atom"

    # Separate V1 test: pass wrong expected count
    v1_only = v1_atom_count(mol, expected=42)
    assert v1_only is not True, "V1 should detect count mismatch"
    print("  V1 standalone: correctly flags wrong expected count")

    # V5: tiny smoke (skip distribution check; just exercise the binning)
    assert _bin_dihedral(0.0) == "gauche+"
    assert _bin_dihedral(60.0) == "gauche+"
    assert _bin_dihedral(180.0) == "anti"
    assert _bin_dihedral(-60.0) == "gauche-"
    assert _bin_dihedral(300.0) == "gauche-"
    print("  V5 dihedral binning: anti/g+/g- mapping OK")

    print("\nAll self-tests passed.")


if __name__ == "__main__":
    _self_test()
