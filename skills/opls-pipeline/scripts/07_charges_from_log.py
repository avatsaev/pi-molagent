#!/usr/bin/env python3
"""
07_charges_from_log.py — import Hirshfeld CM5 charges from a Gaussian .log
into a LAMMPS data file, using graph-isomorphism matching.

Handles LigParGen atom reordering: the .lmp atom order is not the log atom
order, but the molecular graphs are identical. VF2 subgraph isomorphism
over element-labeled graphs gives the permutation.

Strategy:
  1. Parse .lmp → graph G_lmp. Nodes: atom idx, attr: element.
     Edges: Bonds section (ignoring bond type ids).
  2. Parse log:
     - CM5 block → element[i], charge[i] in log order.
     - Last Standard orientation → coords[i] in log order.
     - Perceive bonds by distance (covalent_radius_A + covalent_radius_B + 0.4).
     - Build G_log.
  3. VF2 isomorphism with element equality → mapping log_idx → lmp_idx.
  4. Transfer charges; verify neutrality; write new .lmp.

Usage:
  07_charges_from_log.py <input.lmp> <gaussian.log> <output.lmp>
    [--middle-unit N_TOTAL_UNITS=3 UNIT=2]
         # For polymer/trimer: match only the middle unit of the log graph
         # against the whole .lmp (e.g., monomer .lmp vs trimer .log).
         # Splits log atoms into N_TOTAL_UNITS contiguous chunks of equal size;
         # UNIT (1-based) selects the chunk to match.
"""
import sys
import os
import re
import argparse

import networkx as nx
from networkx.algorithms import isomorphism


COV_RAD = {
    'H': 0.31, 'C': 0.76, 'N': 0.71, 'O': 0.66, 'F': 0.57,
    'P': 1.07, 'S': 1.05, 'Cl': 1.02, 'Br': 1.20, 'I': 1.39,
}
Z2SYM = {1: 'H', 6: 'C', 7: 'N', 8: 'O', 9: 'F',
         15: 'P', 16: 'S', 17: 'Cl', 35: 'Br', 53: 'I'}


def parse_log_cm5_and_geometry(log_path):
    """Return (elements, charges, coords) lists, all length N, in log order."""
    with open(log_path, encoding='latin1', errors='ignore') as f:
        text = f.read()

    # CM5 block
    header_re = re.compile(r"Hirshfeld charges.*CM5 charges.*IRadAn")
    lines = text.splitlines()
    headers = [i for i, l in enumerate(lines) if header_re.search(l)]
    if not headers:
        sys.exit(f"ERROR: no CM5 header in {log_path}")
    start = headers[-1] + 2
    els, qs = [], []
    for line in lines[start:]:
        s = line.strip()
        if not s:
            break
        parts = s.split()
        if parts[0] == 'Tot':
            break
        if not parts[0].isdigit():
            break
        if len(parts) < 8:
            sys.exit(f"ERROR: malformed CM5 row: {s}")
        els.append(parts[1])
        qs.append(float(parts[7]))

    # Last Standard/Input orientation
    orient_re = re.compile(
        r'(Standard|Input) orientation:\s*\n.+?\n.+?\n\s*-+\n(.+?)\n\s*-+',
        re.DOTALL)
    matches = list(orient_re.finditer(text))
    if not matches:
        sys.exit("ERROR: no Standard/Input orientation block in log")
    last = matches[-1].group(2)
    coords = []
    els_geom = []
    for line in last.strip().split('\n'):
        p = line.split()
        if len(p) < 6:
            continue
        try:
            anum = int(p[1])
            x = float(p[3]); y = float(p[4]); z = float(p[5])
        except ValueError:
            continue
        els_geom.append(Z2SYM.get(anum, f'Z{anum}'))
        coords.append((x, y, z))

    if len(els) != len(coords):
        sys.exit(f"ERROR: CM5 N={len(els)} != geometry N={len(coords)}")
    for i, (a, b) in enumerate(zip(els, els_geom)):
        if a != b:
            sys.exit(f"ERROR: CM5/geometry element mismatch at {i}: {a} vs {b}")
    return els, qs, coords


def perceive_bonds(elements, coords, tol=0.45):
    """Distance-based bond perception.
    Bond if d(i,j) < CR(el_i) + CR(el_j) + tol."""
    edges = []
    n = len(elements)
    for i in range(n):
        cri = COV_RAD.get(elements[i], 0.75)
        xi, yi, zi = coords[i]
        for j in range(i + 1, n):
            crj = COV_RAD.get(elements[j], 0.75)
            cutoff = cri + crj + tol
            dx = xi - coords[j][0]
            dy = yi - coords[j][1]
            dz = zi - coords[j][2]
            if dx * dx + dy * dy + dz * dz < cutoff * cutoff:
                edges.append((i, j))
    return edges


def parse_lmp(lmp_path):
    """Return dict:
      lines, atom_block_start, atoms (list of dicts),
      bonds (list of (a_id, b_id) with 1-based atom ids),
      type2elem (dict),
    """
    with open(lmp_path) as f:
        lines = f.readlines()

    # Masses
    type2elem = {}
    i = 0
    while i < len(lines):
        if lines[i].strip() == 'Masses':
            j = i + 1
            while j < len(lines) and lines[j].strip() == '':
                j += 1
            while j < len(lines):
                s = lines[j].strip()
                if not s:
                    break
                if s[0].isalpha() and s not in ('Masses',):
                    break
                parts = s.split()
                try:
                    tid = int(parts[0]); mass = float(parts[1])
                except (ValueError, IndexError):
                    j += 1; continue
                for thresh, sym in [(1.5, 'H'), (14.0, 'C'), (15.0, 'N'),
                                    (17.0, 'O'), (20.0, 'F'), (33.0, 'S'),
                                    (37.0, 'Cl'), (82.0, 'Br'), (128.0, 'I'),
                                    (32.0, 'P')]:
                    if mass < thresh:
                        type2elem[tid] = sym
                        break
                else:
                    type2elem[tid] = 'X'
                j += 1
            break
        i += 1

    # Atoms
    atoms = []
    atom_block_start = None
    i = 0
    while i < len(lines):
        if lines[i].strip().startswith('Atoms'):
            j = i + 1
            while j < len(lines) and lines[j].strip() == '':
                j += 1
            atom_block_start = j
            while j < len(lines):
                s = lines[j].strip()
                if not s:
                    break
                if s.startswith('#'):
                    j += 1; continue
                p = s.split()
                if len(p) < 7:
                    break
                try:
                    aid = int(p[0])
                except ValueError:
                    break
                mol = int(p[1]); atype = int(p[2])
                q = float(p[3])
                x, y, z = float(p[4]), float(p[5]), float(p[6])
                atoms.append(dict(id=aid, mol=mol, type=atype, q=q,
                                  x=x, y=y, z=z, raw_idx=j))
                j += 1
            break
        i += 1
    if not atoms:
        sys.exit(f"ERROR: no atoms parsed from {lmp_path}")

    # Bonds
    bonds = []
    i = 0
    while i < len(lines):
        if lines[i].strip().startswith('Bonds'):
            j = i + 1
            while j < len(lines) and lines[j].strip() == '':
                j += 1
            while j < len(lines):
                s = lines[j].strip()
                if not s:
                    break
                p = s.split()
                if len(p) < 4:
                    break
                try:
                    a = int(p[2]); b = int(p[3])
                except ValueError:
                    break
                bonds.append((a, b))
                j += 1
            break
        i += 1

    return dict(lines=lines, atoms=atoms, bonds=bonds,
                atom_block_start=atom_block_start, type2elem=type2elem)


def build_lmp_graph(lmp):
    """Nodes keyed by atom_id (1-based), attr elem; edges from bonds."""
    G = nx.Graph()
    id2elem = {}
    for a in lmp['atoms']:
        el = lmp['type2elem'].get(a['type'], 'X')
        G.add_node(a['id'], elem=el)
        id2elem[a['id']] = el
    for (a, b) in lmp['bonds']:
        G.add_edge(a, b)
    return G


def build_log_graph(elements, coords):
    """Nodes keyed by 1..N; edges from perception."""
    G = nx.Graph()
    for i, el in enumerate(elements):
        G.add_node(i + 1, elem=el)
    for (i, j) in perceive_bonds(elements, coords):
        G.add_edge(i + 1, j + 1)
    return G


def subselect_unit(G_full, n_units, unit):
    """For polymer case: keep only nodes in the 'unit'-th contiguous chunk.
    Nodes are 1..N; chunk size = N/n_units; unit is 1-based.
    Returns induced subgraph."""
    n = G_full.number_of_nodes()
    if n % n_units != 0:
        sys.exit(f"ERROR: log has {n} atoms, not divisible by {n_units} units")
    chunk = n // n_units
    lo = (unit - 1) * chunk + 1
    hi = unit * chunk
    keep = set(range(lo, hi + 1))
    sub = G_full.subgraph(keep).copy()
    return sub, lo, hi


def find_iso_mapping(G_log, G_lmp):
    """Return dict log_node → lmp_node via VF2 with element-equality.
    Returns None if not isomorphic (caller should fallback).

    Robust against single spurious bond on EITHER side: if graphs differ by
    |edges| = 1, try removing each extra edge and retrying VF2.
    """
    def nm(a, b):
        return a.get('elem') == b.get('elem')
    if G_log.number_of_nodes() != G_lmp.number_of_nodes():
        return None
    GM = isomorphism.GraphMatcher(G_log, G_lmp, node_match=nm)
    if GM.is_isomorphic():
        return dict(GM.mapping)

    # Try removing a single edge from whichever graph has more edges
    import itertools
    diff = G_log.number_of_edges() - G_lmp.number_of_edges()
    if abs(diff) > 3:
        return None  # too different

    if diff > 0:
        # remove edges from G_log, one at a time (or up to `diff`)
        big, small = G_log, G_lmp
        big_label = 'log'
    else:
        big, small = G_lmp, G_log
        big_label = 'lmp'

    extra = abs(diff)
    for rm_edges in itertools.combinations(list(big.edges()), extra):
        H = big.copy()
        H.remove_edges_from(rm_edges)
        if big_label == 'log':
            GM = isomorphism.GraphMatcher(H, small, node_match=nm)
        else:
            GM = isomorphism.GraphMatcher(small, H, node_match=nm)
        if GM.is_isomorphic():
            if big_label == 'log':
                # mapping is log → lmp
                print(f"WARN: log had {extra} extra bond(s): {rm_edges}; using subgraph match.", file=sys.stderr)
                return dict(GM.mapping)
            else:
                # We matched small(log) → H(lmp minus extra). Invert.
                print(f"WARN: lmp had {extra} extra bond(s): {rm_edges}; using subgraph match.", file=sys.stderr)
                return dict(GM.mapping)
    return None


def hungarian(cost):
    """Hungarian (Kuhn-Munkres) algorithm on rectangular cost matrix (n<=m).
    Returns list of length n: col assigned to each row. O(n * m^2)."""
    n = len(cost)
    if n == 0:
        return []
    m = len(cost[0])
    INF = float('inf')
    u = [0.0] * (n + 1)
    v = [0.0] * (m + 1)
    p = [0] * (m + 1)
    way = [0] * (m + 1)
    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = [INF] * (m + 1)
        used = [False] * (m + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = INF
            j1 = 0
            for j in range(1, m + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while j0:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
    ans = [-1] * n
    for j in range(1, m + 1):
        if p[j] > 0:
            ans[p[j] - 1] = j - 1
    return ans


def coord_align_match(log_els, log_coords, lmp_atoms_by_id, lmp_id_order):
    """Fallback matcher via PCA pre-alignment + element-class Hungarian matching.

    log_els: list of elements (len N, log order)
    log_coords: list of (x,y,z) in log order (len N)
    lmp_atoms_by_id: dict atom_id → dict(x,y,z,elem)
    lmp_id_order: list of atom_ids in lmp order (len N)

    Returns dict log_node(1..N) → lmp_node(atom_id), or None on failure.
    """
    import numpy as np
    from collections import Counter

    n = len(log_els)
    if len(lmp_id_order) != n:
        return None
    lmp_els = [lmp_atoms_by_id[i]['elem'] for i in lmp_id_order]
    if Counter(log_els) != Counter(lmp_els):
        return None

    log_pts = np.array(log_coords, dtype=float)
    lmp_pts = np.array(
        [[lmp_atoms_by_id[i]['x'], lmp_atoms_by_id[i]['y'], lmp_atoms_by_id[i]['z']]
         for i in lmp_id_order], dtype=float)

    # Center
    log_c = log_pts - log_pts.mean(axis=0)
    lmp_c = lmp_pts - lmp_pts.mean(axis=0)

    # PCA axes for each
    def principal(pts):
        cov = pts.T @ pts / max(len(pts), 1)
        w, V = np.linalg.eigh(cov)
        order = np.argsort(w)[::-1]
        V = V[:, order]
        if np.linalg.det(V) < 0:
            V[:, 2] = -V[:, 2]
        return V

    V_log = principal(log_c)
    V_lmp = principal(lmp_c)
    log_rot = log_c @ V_log
    lmp_rot = lmp_c @ V_lmp

    # Try all 8 axis sign flips and pick best total matched RMSD
    best_mapping = None
    best_rmsd = float('inf')
    elem_to_log_idx = {}
    elem_to_lmp_idx = {}
    for i, e in enumerate(log_els):
        elem_to_log_idx.setdefault(e, []).append(i)
    for j, e in enumerate(lmp_els):
        elem_to_lmp_idx.setdefault(e, []).append(j)

    for flip in [(1, 1, 1), (-1, 1, 1), (1, -1, 1), (1, 1, -1),
                 (-1, -1, 1), (-1, 1, -1), (1, -1, -1), (-1, -1, -1)]:
        sx, sy, sz = flip
        lmp_try = lmp_rot * np.array([sx, sy, sz])

        # Per-element Hungarian matching
        mapping_local = {}
        total_d2 = 0.0
        ok = True
        for e, log_idxs in elem_to_log_idx.items():
            lmp_idxs = elem_to_lmp_idx.get(e, [])
            if len(log_idxs) != len(lmp_idxs):
                ok = False; break
            cost = [[float(np.linalg.norm(log_rot[i] - lmp_try[j]))
                     for j in lmp_idxs] for i in log_idxs]
            assign = hungarian(cost)
            for row, col in enumerate(assign):
                i = log_idxs[row]; j = lmp_idxs[col]
                mapping_local[i] = j
                total_d2 += cost[row][col] ** 2
        if not ok or len(mapping_local) != n:
            continue
        rmsd = (total_d2 / n) ** 0.5
        if rmsd < best_rmsd:
            best_rmsd = rmsd
            best_mapping = mapping_local

    if best_mapping is None:
        return None

    # Refine: Kabsch align using full mapping, then one more Hungarian per element
    P = log_pts  # source
    Q = np.array([[lmp_atoms_by_id[lmp_id_order[best_mapping[i]]][c]
                   for c in 'xyz'] for i in range(n)], dtype=float)  # target (reordered)

    # Kabsch: find R, t mapping P → Q
    cp = P.mean(axis=0); cq = Q.mean(axis=0)
    Pc = P - cp; Qc = Q - cq
    H = Pc.T @ Qc
    U, S, Vt = np.linalg.svd(H)
    d = np.sign(np.linalg.det(Vt.T @ U.T))
    D = np.diag([1.0, 1.0, d])
    R = Vt.T @ D @ U.T
    P_aligned = (P - cp) @ R.T + cq

    # Re-match with Hungarian per element on Kabsch-aligned coords
    refined = {}
    for e, log_idxs in elem_to_log_idx.items():
        lmp_idxs = elem_to_lmp_idx.get(e, [])
        cost = [[float(np.linalg.norm(P_aligned[i] - lmp_pts[j]))
                 for j in lmp_idxs] for i in log_idxs]
        assign = hungarian(cost)
        for row, col in enumerate(assign):
            refined[log_idxs[row]] = lmp_idxs[col]

    # Convert: log_node (1-indexed) → lmp atom_id
    out = {}
    for i in range(n):
        j = refined[i]
        out[i + 1] = lmp_id_order[j]

    # Compute final RMSD
    d2 = 0.0
    for i in range(n):
        lmp_id = out[i + 1]
        a = lmp_atoms_by_id[lmp_id]
        d = float(((P_aligned[i][0] - a['x'])**2 +
                   (P_aligned[i][1] - a['y'])**2 +
                   (P_aligned[i][2] - a['z'])**2))
        d2 += d
    final_rmsd = (d2 / n) ** 0.5
    print(f"coord_align_match_rmsd={final_rmsd:.4f}")
    return out


def write_lmp_with_charges(lmp, log_charges, log_to_lmp_mapping, output):
    """log_to_lmp_mapping[log_node (1..Nlog)] = lmp_node (atom_id).
    log_charges is 0-indexed list aligned with log order (node = i+1)."""
    lines = list(lmp['lines'])
    # Build lmp atom_id → new charge
    id_to_q = {}
    for log_node, lmp_id in log_to_lmp_mapping.items():
        log_idx = log_node - 1
        id_to_q[lmp_id] = log_charges[log_idx]
    # Patch atom lines
    for a in lmp['atoms']:
        if a['id'] not in id_to_q:
            continue  # e.g., polymer case where only middle-unit atoms matched
        new_q = id_to_q[a['id']]
        old = lines[a['raw_idx']].rstrip('\n')
        parts = old.split()
        parts[3] = f"{new_q:.6f}"
        # preserve trailing comment if any
        rest_start = 7
        core = ' '.join(parts[:rest_start])
        rest = ''
        if len(parts) > rest_start:
            rest = ' ' + ' '.join(parts[rest_start:])
        lines[a['raw_idx']] = core + rest + '\n'
    with open(output, 'w') as f:
        f.writelines(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input_lmp')
    ap.add_argument('gaussian_log')
    ap.add_argument('output_lmp')
    ap.add_argument('--middle-unit', nargs=2, type=int, metavar=('N_UNITS', 'UNIT'),
                    help='For polymer/trimer: N_UNITS chunks, extract UNIT (1-based)')
    args = ap.parse_args()

    # Parse log
    els_log, qs_log, coords_log = parse_log_cm5_and_geometry(args.gaussian_log)
    print(f"# 07_charges_from_log.py (graph-iso)")
    print(f"INPUT_LMP={args.input_lmp}")
    print(f"INPUT_LOG={args.gaussian_log}")
    print(f"N_LOG_ATOMS={len(els_log)}")

    # Parse lmp
    lmp = parse_lmp(args.input_lmp)
    print(f"N_LMP_ATOMS={len(lmp['atoms'])}")
    print(f"N_LMP_BONDS={len(lmp['bonds'])}")

    # Build log graph (full)
    G_log_full = build_log_graph(els_log, coords_log)
    print(f"N_LOG_EDGES={G_log_full.number_of_edges()}")

    # Build lmp graph
    G_lmp = build_lmp_graph(lmp)
    print(f"N_LMP_EDGES={G_lmp.number_of_edges()}")

    # Polymer case: take only the requested unit of the log graph
    if args.middle_unit:
        n_units, unit = args.middle_unit
        G_log, lo, hi = subselect_unit(G_log_full, n_units, unit)
        print(f"POLYMER_MODE=n_units={n_units}, unit={unit}, log_nodes={lo}..{hi}")
        charges_for_mapping = qs_log  # still 0-indexed; mapping will only touch unit slice
    else:
        G_log = G_log_full
        charges_for_mapping = qs_log

    # Find isomorphism
    mapping = find_iso_mapping(G_log, G_lmp)
    if mapping is not None:
        print(f"match_method=graph_iso_vf2")
    else:
        print("WARN: graphs not isomorphic; falling back to coordinate-alignment match.")
        # Build lmp_atoms_by_id and ordered id list
        lmp_atoms_by_id = {}
        for a in lmp['atoms']:
            el = lmp['type2elem'].get(a['type'], 'X')
            lmp_atoms_by_id[a['id']] = dict(x=a['x'], y=a['y'], z=a['z'], elem=el)
        lmp_id_order = [a['id'] for a in lmp['atoms']]
        if args.middle_unit:
            # Polymer: only sub-slice of log matters
            n_units, unit = args.middle_unit
            n = len(els_log)
            chunk = n // n_units
            lo = (unit - 1) * chunk
            hi = unit * chunk
            sub_els = els_log[lo:hi]
            sub_coords = coords_log[lo:hi]
            m = coord_align_match(sub_els, sub_coords, lmp_atoms_by_id, lmp_id_order)
            if m is None:
                sys.exit("ERROR: coord_align_match failed for polymer unit")
            # keys in m are 1..chunk_size; shift by lo to absolute log-node ids
            mapping = {k + lo: v for k, v in m.items()}
        else:
            m = coord_align_match(els_log, coords_log, lmp_atoms_by_id, lmp_id_order)
            if m is None:
                sys.exit("ERROR: both graph-iso and coord_align_match failed")
            mapping = m
        print(f"match_method=coord_align_hungarian")
    print(f"MATCHED_N={len(mapping)}")

    # Verify charge sum
    q_sum = sum(charges_for_mapping[n - 1] for n in mapping)
    print(f"charge_sum_over_matched={q_sum:.6f}")

    write_lmp_with_charges(lmp, charges_for_mapping, mapping, args.output_lmp)
    print(f"OUTPUT={args.output_lmp}")


if __name__ == '__main__':
    main()
