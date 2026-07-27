#!/usr/bin/env python3
# Method A — validated random-walk sidechain placement (pure-stdlib port).
#
# Port of Ready_to_use/scripts/generate_conformations.py:place_side_chain
# (lines 73-151), using stdlib instead of numpy, integrated with the
# crystal_v2 backbone-cell pipeline.
#
# For each of the 5 pilot backbone cells in ../backbone_get_test/, builds the
# cell with sidechains at initial DFT positions, then randomizes the sidechain
# atoms via biased random walk per the validated algorithm.

import json
import math
import os
import random
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_PARENT = os.path.dirname(_HERE)
sys.path.insert(0, _PARENT)
sys.path.insert(0, os.path.join(_PARENT, "..", "backbone_get_test"))

import _stdlib_helpers as H
import data_io
import verify
import backbone_gen as bg

# ----------------------------------------------------------------------
# CONFIG — pro_e_oeg specific, locked per PLAN.md §3
# ----------------------------------------------------------------------
# Sidechain structure, injected by the step03 driver from sidechain_roles.json:
#   SIDECHAINS = [{"junction": j, "arms": [{"heavy_old": [...], "parent_old": {aid: parent}}]}]
# Default below is the pro_e_oeg single-junction / 2-linear-arm case (standalone only).
def _linear_parents(junction, heavy):
    pm = {str(heavy[0]): junction}
    for i in range(1, len(heavy)):
        pm[str(heavy[i])] = heavy[i - 1]
    return pm

_ARM1_DEF = [16, 18, 19, 20, 63, 64, 65, 66, 67, 68, 69, 70]
_ARM2_DEF = [17, 23, 24, 27, 28, 29, 30, 31, 32, 33, 34, 35]
SIDECHAINS = [{"junction": 11, "arms": [
    {"heavy_old": _ARM1_DEF, "parent_old": _linear_parents(11, _ARM1_DEF)},
    {"heavy_old": _ARM2_DEF, "parent_old": _linear_parents(11, _ARM2_DEF)},
]}]

# 5 pilot backbone cells (matches PLAN.md §3)
PILOT_CELLS = [
    # (label, n_mer, d1, d2, f2, off, expected_atom_count)
    ("M_AA",            1, 0.0, 0.0,   False, 0,  85),   # backbone-only had 29; full = 85
    ("M_AB",            1, 180.0, 0.0, False, 0,  85),
    ("D_AA_AAF_off0",   2, 0.0, 0.0,   True,  0,  170),  # full dimer = 2 × 85 = 170
    ("D_AA_AB_off1",    2, 0.0, 180.0, False, 1,  170),
    ("D_AB_ABF_off0",   2, 180.0, 180.0, True,  0,  170),
]

# Method A constants (from validated Ready_to_use/scripts/generate_conformations.py)
MIN_RING_DIST = 2.0     # Å, hard ring-avoidance
BOND_LENGTH_CC = 1.52
BOND_LENGTH_CO = 1.43
BOND_LENGTH_CH = 1.09
PHI_LO = 0.2           # rad
PHI_HI = 1.2           # rad
N_RETRY_PER_ATOM = 100
SEED_BASE = 42


# ----------------------------------------------------------------------
# Pure-stdlib port of place_side_chain (Ready_to_use/.../generate_conformations.py:73-151)
# ----------------------------------------------------------------------
def get_bond_length(name_a, name_b):
    """Canonical bond length by atom NAME (since we know the type names)."""
    elem_a = name_a.split("_")[-1][0] if "_" in name_a else name_a[0]
    elem_b = name_b.split("_")[-1][0] if "_" in name_b else name_b[0]
    if elem_a == "H" or elem_b == "H":
        return BOND_LENGTH_CH
    if elem_a == "O" or elem_b == "O":
        return BOND_LENGTH_CO
    return BOND_LENGTH_CC


def place_side_chain_stdlib(mol, graph, chain_heavy, junction_id, rng, ring_coords,
                            z_half, direction_y, spread_x, parent_map):
    """Pure-stdlib port of place_side_chain (generate_conformations.py:73-151).

    chain_heavy: heavy atom NEW-IDs in BFS order (parents before children).
    parent_map:  {arm_atom_id: its bonded parent id}; the root's parent = junction_id.
    Each atom is placed relative to its ACTUAL parent (tree-aware), so BRANCHED arms
    work. For a linear arm parent_map[chain_heavy[i]] == chain_heavy[i-1], so this is
    byte-identical to the old place-off-previous behaviour.
    direction_y: +1 or -1 (Y side bias).  spread_x: per-conformer X-offset for diversity.

    Modifies mol in place; returns list of (aid, fallback_reason or None).
    """
    fallbacks = []

    for aid in chain_heavy:
        prev_aid = parent_map[aid]
        prev_pos = H.get_atom_pos(mol, prev_aid)
        bl = get_bond_length(mol["atoms"][prev_aid]["name"], mol["atoms"][aid]["name"])

        chosen = None
        for attempt in range(N_RETRY_PER_ATOM):
            theta = rng.uniform(0, 2 * math.pi)
            phi = rng.uniform(PHI_LO, PHI_HI)

            dx = bl * math.sin(phi) * math.cos(theta)
            dy = bl * math.sin(phi) * math.sin(theta) * direction_y
            dz = bl * math.cos(phi) * rng.choice([-1, 1])

            # Y bias enforcement (port: line 101-102)
            if dy * direction_y < 0:
                dy = -dy
            dx += spread_x * 0.1

            new_pos = [prev_pos[0] + dx, prev_pos[1] + abs(dy) * direction_y, prev_pos[2] + dz]

            # Z window: |z| ≤ z_half - 0.3, with snap-back
            if abs(new_pos[2]) > z_half - 0.3:
                new_pos[2] = math.copysign((z_half - 0.5) * rng.uniform(0.3, 0.9), new_pos[2])
                vec = [new_pos[0] - prev_pos[0], new_pos[1] - prev_pos[1], new_pos[2] - prev_pos[2]]
                n = math.sqrt(sum(v * v for v in vec))
                if n > 1e-9:
                    vec = [v / n * bl for v in vec]
                    new_pos = [prev_pos[0] + vec[0], prev_pos[1] + vec[1], prev_pos[2] + vec[2]]

            if abs(new_pos[2]) > z_half:
                continue

            # Ring avoidance (≥ MIN_RING_DIST = 2.0 Å)
            too_close = False
            for rc in ring_coords:
                d = math.sqrt(sum((new_pos[i] - rc[i]) ** 2 for i in range(3)))
                if d < MIN_RING_DIST:
                    too_close = True
                    break
            if too_close:
                continue

            chosen = new_pos
            break

        if chosen is None:
            # Fallback: best-effort with last attempt's position
            chosen = new_pos
            fallbacks.append((aid, "retry_exhausted"))

        H.set_atom_pos(mol, aid, chosen)

        # H placement on this heavy atom (port: line 137-151) — random direction with Z clamp
        h_neighbors = [n for n in graph.get(aid, set())
                       if H.is_hydrogen_by_mass(mol, n)
                       and n not in chain_heavy and n != junction_id]
        for h_aid in h_neighbors:
            h_theta = rng.uniform(0, 2 * math.pi)
            h_phi = rng.uniform(0.5, 2.5)
            h_dx = BOND_LENGTH_CH * math.sin(h_phi) * math.cos(h_theta)
            h_dy = BOND_LENGTH_CH * math.sin(h_phi) * math.sin(h_theta)
            h_dz = BOND_LENGTH_CH * math.cos(h_phi)
            h_pos = [chosen[0] + h_dx, chosen[1] + h_dy, chosen[2] + h_dz]
            if abs(h_pos[2]) > z_half:
                h_pos[2] = math.copysign(z_half - 0.2, h_pos[2])
            H.set_atom_pos(mol, h_aid, h_pos)

    return fallbacks


# ----------------------------------------------------------------------
# Cell builder: get a cell with sidechains in initial positions
# ----------------------------------------------------------------------
def build_cell_with_sidechains(cell_cfg):
    """Use backbone_gen with include_sidechains=True to build a cell.
    Returns (mol_dict, expected_atom_count)."""
    label, n_mer, d1, d2, f2, off, expected = cell_cfg
    if n_mer == 1:
        atoms_list, bonds, lx, ly, lz = bg.build_monomer_cell(d1, include_sidechains=True)
    elif n_mer == 2:
        atoms_list, bonds, lx, ly, lz = bg.build_dimer_cell(d1, d2, f2, off, include_sidechains=True)
    else:
        raise ValueError(f"n_mer must be 1 or 2, got {n_mer}")

    # Convert backbone_gen's atom list → mol dict
    # Need masses dict — derive from atom names → element
    elem_mass = {"C": 12.011, "H": 1.008, "S": 32.06, "O": 15.999, "N": 14.007}
    # Build type_id by unique atom name (matches backbone_gen.write_lmp logic)
    type_names = []
    for a in atoms_list:
        if a["name"] not in type_names:
            type_names.append(a["name"])
    name_to_type = {n: i + 1 for i, n in enumerate(type_names)}
    masses = {}
    for n, tid in name_to_type.items():
        elem = bg.elem_of(n)
        masses[tid] = elem_mass.get(elem, 12.0)

    atoms_dict = {}
    # Build default SYBYL type per element (used when source doesn't provide one,
    # e.g. junction H caps — VMD's mol2 parser requires valid SYBYL types).
    default_sybyl = {"C": "C.3", "H": "H", "O": "O.3", "S": "S.3", "N": "N.3"}
    for a in atoms_list:
        sybyl = a.get("type", "")
        # If type is empty / not a valid SYBYL marker (no "." and not "H"), fall back to default
        if not sybyl or (sybyl != "H" and "." not in sybyl):
            sybyl = default_sybyl.get(bg.elem_of(a["name"]), "C.3")
        atoms_dict[a["id"]] = {
            "name": a["name"],
            "type_id": name_to_type[a["name"]],
            "sybyl_type": sybyl,                        # SYBYL atom type for mol2 column
            "charge": a.get("charge", 0.0),
            "x": a["x"], "y": a["y"], "z": a["z"],
            "old_id": a.get("old_id", None),
        }

    mol = {
        "atoms": atoms_dict,
        "bonds": bonds,
        "masses": masses,
        "box": {"xlo": 0.0, "xhi": lx, "ylo": -ly / 2, "yhi": ly / 2, "zlo": -lz / 2, "zhi": lz / 2},
    }
    # Re-center Z based on BACKBONE atoms only (so backbone fits cleanly in Z box).
    # Y is re-fit AFTER sidechain randomization (matching validated v0 pattern).
    backbone_old_ids = bg.BACKBONE_HEAVY | bg.BACKBONE_H
    backbone_zs = [a["z"] for aid, a in mol["atoms"].items() if a.get("old_id") in backbone_old_ids]
    if backbone_zs:
        cz = (max(backbone_zs) + min(backbone_zs)) / 2
        for aid in mol["atoms"]:
            mol["atoms"][aid]["z"] -= cz
    return mol, expected


Y_PADDING = 1.5


def autofit_y_box(mol):
    """After sidechain randomization, re-center and re-size Y box to fit all atoms
    + 1.5 Å padding each side. Matches validated v0 generate_conformations.py:178-189."""
    all_y = [a["y"] for a in mol["atoms"].values()]
    y_cen = (max(all_y) + min(all_y)) / 2
    for aid in mol["atoms"]:
        mol["atoms"][aid]["y"] -= y_cen
    ly = max(all_y) - min(all_y) + 2 * Y_PADDING
    mol["box"]["ylo"] = -ly / 2
    mol["box"]["yhi"] = ly / 2


# ----------------------------------------------------------------------
# Map ARM1/ARM2 old-IDs (mol2 numbering) to NEW-IDs in the built cell
# ----------------------------------------------------------------------
def map_old_to_new(mol, old_ids):
    """For each old mol2 ID, find its new ID in mol['atoms']."""
    out = []
    for aid, a in mol["atoms"].items():
        if a.get("old_id") in old_ids:
            out.append((a["old_id"], aid))
    out.sort(key=lambda x: old_ids.index(x[0]))
    return [new for (_, new) in out]


def get_ring_coords(mol):
    """Get ring atom coordinates (for avoidance). Rings are in the backbone."""
    graph = H.build_bond_graph(mol["bonds"])
    rings = H.find_rings(graph, max_size=7)
    ring_ids = set()
    for r in rings:
        ring_ids.update(r)
    return [H.get_atom_pos(mol, aid) for aid in ring_ids]


# ----------------------------------------------------------------------
# Generate one conformer
# ----------------------------------------------------------------------
def generate_one_conformer(cell_cfg, struct_id, cell_idx):
    """Build cell, randomize sidechains, return mol + fallback log."""
    seed = SEED_BASE + cell_idx * 10000 + struct_id
    rng = random.Random(seed)

    mol, expected = build_cell_with_sidechains(cell_cfg)
    graph = H.build_bond_graph(mol["bonds"])
    z_half = (mol["box"]["zhi"] - mol["box"]["zlo"]) / 2.0
    ring_coords = get_ring_coords(mol)

    label = cell_cfg[0]
    n_mer = cell_cfg[1]

    # Flatten every sidechain into an ordered arm list (junctions sorted, then arms).
    # This fixed ordering is what preserves byte-identity for the single-junction case.
    flat_arms = [(sc["junction"], arm) for sc in SIDECHAINS for arm in sc["arms"]]

    # One spread_x per arm, drawn up front in arm order (pro_e_oeg: 2 draws == the old
    # spread_x_1, spread_x_2). direction_y is the validated constant.
    spread_x = [rng.uniform(-2, 2) for _ in flat_arms]
    direction_y = 1

    fallbacks_all = []
    n_atoms_per_chain = globals().get("N_ATOMS_PER_CHAIN", 85)
    chain_offsets = [0] if n_mer == 1 else [0, n_atoms_per_chain]

    for chain_idx, offset in enumerate(chain_offsets):
        # old_id -> new_id within THIS chain (each chain is one monomer; old_ids unique)
        old2new = {a["old_id"]: aid for aid, a in mol["atoms"].items()
                   if offset < aid <= offset + n_atoms_per_chain and a.get("old_id") is not None}
        avoid = list(ring_coords)   # each arm avoids rings + all arms already placed
        for arm_idx, (junction_old, arm) in enumerate(flat_arms):
            junction_new = old2new.get(junction_old)
            arm_ids = [old2new[o] for o in arm["heavy_old"] if o in old2new]
            if junction_new is None or len(arm_ids) != len(arm["heavy_old"]):
                raise RuntimeError(f"chain {chain_idx}: missing junction/arm atoms in {label}")
            # parent map in NEW-ids (each arm atom's parent toward the junction; root->junction)
            parent_new = {}
            for o in arm["heavy_old"]:
                po = arm["parent_old"][str(o)]
                parent_new[old2new[o]] = junction_new if po == junction_old else old2new[po]
            fb = place_side_chain_stdlib(mol, graph, arm_ids, junction_new, rng, avoid,
                                          z_half, direction_y, spread_x[arm_idx], parent_new)
            fallbacks_all.extend([(f"chain{chain_idx}_arm{arm_idx+1}", *f) for f in fb])
            avoid = avoid + [H.get_atom_pos(mol, a) for a in arm_ids]

    # Auto-fit Y box to all atoms (per validated v0)
    autofit_y_box(mol)
    return mol, fallbacks_all


# ----------------------------------------------------------------------
# Smoke test: 5 conformers on M_AA, verify gates, write outputs
# ----------------------------------------------------------------------
def smoke_test_m_aa(n_conf=5):
    print(f"[Method A] Smoke test: M_AA × {n_conf} conformers")
    cell_cfg = PILOT_CELLS[0]   # M_AA
    out_data = os.path.join(_HERE, "out_data", "M_AA")
    out_mol2 = os.path.join(_HERE, "out_mol2", "M_AA")
    out_logs = os.path.join(_HERE, "logs")
    os.makedirs(out_data, exist_ok=True)
    os.makedirs(out_mol2, exist_ok=True)
    os.makedirs(out_logs, exist_ok=True)

    summary_rows = []
    log_path = os.path.join(out_logs, "M_AA_smoke.jsonl")
    log_lines = []

    t0 = time.time()
    for sid in range(1, n_conf + 1):
        t_start = time.time()
        mol, fallbacks = generate_one_conformer(cell_cfg, struct_id=sid, cell_idx=0)
        hard_passed, gates = verify.run_v1_v4(mol, expected_atoms=cell_cfg[6])
        elapsed_ms = (time.time() - t_start) * 1000

        record = {
            "struct_id": sid,
            "cell": "M_AA",
            "submethod": "A",
            "n_atoms": len(mol["atoms"]),
            "expected_atoms": cell_cfg[6],
            "fallback_count": len(fallbacks),
            "fallbacks": [list(fb) for fb in fallbacks],
            "v1_pass": gates["V1"] is True,
            "v4_pass": gates["V4"] is True,
            "hard_pass": hard_passed,
            "v2_quality_pass": gates["V2_quality"] is True,
            "v3_quality_pass": gates["V3_quality"] is True,
            "all_quality_pass": gates["all_quality_passed"],
            "v2_quality_violations": (gates["V2_quality"] if gates["V2_quality"] is not True else [])[:3],
            "v3_quality_violations": (gates["V3_quality"] if gates["V3_quality"] is not True else [])[:3],
            "elapsed_ms": round(elapsed_ms, 1),
        }
        log_lines.append(record)

        if hard_passed:
            # Convert mol to atoms_list for backbone_gen.write_lmp
            atoms_list = []
            for aid in sorted(mol["atoms"].keys()):
                a = dict(mol["atoms"][aid])
                a["id"] = aid
                a["type"] = a.get("sybyl_type", a["name"])
                atoms_list.append(a)
            lx = mol["box"]["xhi"] - mol["box"]["xlo"]
            ly = mol["box"]["yhi"] - mol["box"]["ylo"]
            lz = mol["box"]["zhi"] - mol["box"]["zlo"]
            data_path = os.path.join(out_data, f"struct_{sid:03d}.data")
            mol2_path = os.path.join(out_mol2, f"struct_{sid:03d}.mol2")
            bg.write_lmp(data_path, atoms_list, mol["bonds"], lx, ly, lz, comment=f"M_AA struct_{sid}")
            bg.write_mol2(mol2_path, atoms_list, mol["bonds"], name=f"M_AA_s{sid:03d}")

        summary_rows.append((sid, hard_passed, gates["all_quality_passed"], len(fallbacks),
                             "ALL_HARD" if hard_passed else
                             ("|".join(k for k, v in gates.items() if v is not True and isinstance(v, list)))))

    with open(log_path, "w") as f:
        for line in log_lines:
            f.write(json.dumps(line) + "\n")

    total_elapsed = time.time() - t0
    print(f"\n  Generated in {total_elapsed:.2f} s wall")
    print(f"  {'sid':>4} {'hard':>5} {'qual':>5} {'fb':>4}  fail-gates")
    for r in summary_rows:
        print(f"  {r[0]:>4} {'YES' if r[1] else 'NO':>5} {'YES' if r[2] else 'NO':>5} {r[3]:>4}  {r[4]}")

    n_hard = sum(1 for r in summary_rows if r[1])
    n_quality = sum(1 for r in summary_rows if r[2])
    print(f"\n  Hard pass rate (= will be written + go to LAMMPS): {n_hard}/{n_conf}")
    print(f"  Quality pass rate (= clean seed):                    {n_quality}/{n_conf}")
    print(f"  Log: {log_path}")
    return n_hard, n_conf


def run_pilot(n_conf=50):
    """Run Method A on all 5 pilot cells × n_conf conformers each.
    Writes per-cell outputs + per-cell summary CSV + global summary_index.csv."""
    out_data_base = os.path.join(_HERE, "out_data")
    out_mol2_base = os.path.join(_HERE, "out_mol2")
    out_logs = os.path.join(_HERE, "logs")
    os.makedirs(out_logs, exist_ok=True)

    global_summary = []   # rows: (cell_label, sid, hard, quality, fb_count, elapsed_ms)
    t0_pilot = time.time()
    for cell_idx, cell_cfg in enumerate(PILOT_CELLS):
        label = cell_cfg[0]
        out_data = os.path.join(out_data_base, label)
        out_mol2 = os.path.join(out_mol2_base, label)
        os.makedirs(out_data, exist_ok=True)
        os.makedirs(out_mol2, exist_ok=True)
        per_cell_csv = os.path.join(out_data, "summary.csv")
        log_path = os.path.join(out_logs, f"{label}.jsonl")
        log_lines = []
        cell_t0 = time.time()
        cell_summary = []

        for sid in range(1, n_conf + 1):
            t_start = time.time()
            mol, fallbacks = generate_one_conformer(cell_cfg, struct_id=sid, cell_idx=cell_idx)
            hard_passed, gates = verify.run_v1_v4(mol, expected_atoms=cell_cfg[6])
            elapsed_ms = (time.time() - t_start) * 1000

            record = {
                "struct_id": sid, "cell": label, "submethod": "A",
                "n_atoms": len(mol["atoms"]), "expected_atoms": cell_cfg[6],
                "fallback_count": len(fallbacks),
                "v1_pass": gates["V1"] is True, "v4_pass": gates["V4"] is True,
                "hard_pass": hard_passed,
                "v2_quality_pass": gates["V2_quality"] is True,
                "v3_quality_pass": gates["V3_quality"] is True,
                "all_quality_pass": gates["all_quality_passed"],
                "elapsed_ms": round(elapsed_ms, 1),
            }
            log_lines.append(record)
            cell_summary.append(record)

            if hard_passed:
                atoms_list = []
                for aid in sorted(mol["atoms"].keys()):
                    a = dict(mol["atoms"][aid]); a["id"] = aid; a["type"] = a.get("sybyl_type", a["name"])
                    atoms_list.append(a)
                lx = mol["box"]["xhi"] - mol["box"]["xlo"]
                ly = mol["box"]["yhi"] - mol["box"]["ylo"]
                lz = mol["box"]["zhi"] - mol["box"]["zlo"]
                bg.write_lmp(os.path.join(out_data, f"struct_{sid:03d}.data"),
                             atoms_list, mol["bonds"], lx, ly, lz, comment=f"{label} s{sid}")
                bg.write_mol2(os.path.join(out_mol2, f"struct_{sid:03d}.mol2"),
                              atoms_list, mol["bonds"], name=f"{label}_s{sid:03d}")

            global_summary.append((label, sid, hard_passed, gates["all_quality_passed"],
                                   len(fallbacks), round(elapsed_ms, 1)))

        with open(log_path, "w") as f:
            for line in log_lines:
                f.write(json.dumps(line) + "\n")

        with open(per_cell_csv, "w") as f:
            f.write("struct_id,hard_pass,quality_pass,fb_count,elapsed_ms\n")
            for r in cell_summary:
                f.write(f"{r['struct_id']},{r['hard_pass']},{r['all_quality_pass']},"
                        f"{r['fallback_count']},{r['elapsed_ms']}\n")

        n_hard = sum(1 for r in cell_summary if r["hard_pass"])
        n_quality = sum(1 for r in cell_summary if r["all_quality_pass"])
        cell_elapsed = time.time() - cell_t0
        print(f"  [{cell_idx+1}/{len(PILOT_CELLS)}] {label:<20s} "
              f"hard={n_hard:>3}/{n_conf} quality={n_quality:>3}/{n_conf} "
              f"({cell_elapsed:.1f}s)")

    # Global summary index
    idx_path = os.path.join(_HERE, "summary_index.csv")
    with open(idx_path, "w") as f:
        f.write("cell,struct_id,hard_pass,quality_pass,fb_count,elapsed_ms\n")
        for r in global_summary:
            f.write(",".join(str(x) for x in r) + "\n")

    total_elapsed = time.time() - t0_pilot
    n_total = len(global_summary)
    n_hard = sum(1 for r in global_summary if r[2])
    n_quality = sum(1 for r in global_summary if r[3])
    print(f"\nPILOT COMPLETE: {n_total} structures in {total_elapsed:.1f}s")
    print(f"  Hard pass: {n_hard}/{n_total} ({100*n_hard/n_total:.1f}%)")
    print(f"  Quality pass: {n_quality}/{n_total} ({100*n_quality/n_total:.1f}%)")
    print(f"  Summary: {idx_path}")
    return n_hard, n_quality, n_total


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "smoke":
        n_pass, n_total = smoke_test_m_aa(n_conf=5)
        sys.exit(0 if n_pass >= 1 else 1)
    else:
        n_hard, n_quality, n_total = run_pilot(n_conf=50)
        sys.exit(0 if n_hard >= n_total * 0.9 else 1)
