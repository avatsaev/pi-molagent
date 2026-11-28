#!/usr/bin/env python3
"""
Auto-detect structural features of a conjugated polymer from a LAMMPS data file.

Detects rings (aromatic and non-aromatic), backbone bonds (between ring systems,
else chain bonds), junction atoms (sp3 carbons linking rings to sidechains), and sidechain arms.

USAGE:
    python auto_detect.py some_crystal.data [anchor_a anchor_b]

If anchor atom IDs are not provided, the module will still detect rings,
backbone bonds, junctions, and sidechains -- but the n_backbone_dihedrals
count will not account for PBC-bond connectivity.
"""

import sys
from collections import defaultdict, deque


# ============================================================
# MASS-BASED ELEMENT LOOKUP
# ============================================================

_ELEMENT_TABLE = [
    (1.1,   'H'),
    (6.5,   'Li'),
    (9.5,   'Be'),
    (11.0,  'B'),
    (13.0,  'C'),
    (15.0,  'N'),
    (17.0,  'O'),
    (19.5,  'F'),
    (21.0,  'Ne'),
    (24.0,  'Na'),
    (26.0,  'Mg'),
    (28.0,  'Al'),
    (29.5,  'Si'),
    (31.5,  'P'),
    (33.5,  'S'),
    (36.5,  'Cl'),
    (40.0,  'Ar'),
    (40.5,  'K'),
    (42.0,  'Ca'),
    (56.0,  'Fe'),
    (64.0,  'Cu'),
    (66.0,  'Zn'),
    (80.0,  'Br'),
    (128.0, 'I'),
]


def get_element_from_mass(data, atom_id):
    """Return element symbol ('C', 'H', 'O', 'S', 'N', etc.) based on mass."""
    tid = data["atoms"][atom_id]["type_id"]
    mass = float(data["masses"].get(tid, "12.0"))
    for threshold, elem in _ELEMENT_TABLE:
        if mass < threshold:
            return elem
    return 'X'


def is_hydrogen(data, atom_id):
    """Check if atom is hydrogen (mass < 2.0)."""
    tid = data["atoms"][atom_id]["type_id"]
    return float(data["masses"].get(tid, "12.0")) < 2.0


def atom_n_bonds(graph, atom_id):
    """Count bonds for an atom from the adjacency graph."""
    return len(graph.get(atom_id, set()))


# ============================================================
# LAMMPS DATA FILE PARSER (standalone, self-contained)
# ============================================================

def parse_data_file(filename):
    """
    Parse a LAMMPS data file into a structured dict.

    Handles both VMD-commented Coeffs (# Pair Coeffs / # 1  E_C4)
    and FF-applied uncommented Coeffs (Pair Coeffs / 1 0.07 3.55 # E_C4).
    """
    with open(filename, 'r') as f:
        lines = f.read().split('\n')

    data = {
        "header_line": lines[0],
        "atoms": {},
        "bonds": [],
        "angles": [],
        "dihedrals": [],
        "impropers": [],
        "box": {"xlo": 0, "xhi": 0, "ylo": 0, "yhi": 0, "zlo": 0, "zhi": 0,
                "xy": 0, "xz": 0, "yz": 0},
        "masses": {},
        "atom_type_names": {},
        "type_id_to_name": {},
        "name_to_type_id": {},
        "pair_coeffs_lines": [],
        "bond_coeffs_lines": [],
        "angle_coeffs_lines": [],
        "dihedral_coeffs_lines": [],
        "improper_coeffs_lines": [],
        "masses_lines": [],
        "n_atom_types": 0, "n_bond_types": 0, "n_angle_types": 0,
        "n_dihedral_types": 0, "n_improper_types": 0,
    }

    # Header counts and box
    for line in lines[1:20]:
        s = line.strip()
        if "atom types" in s:     data["n_atom_types"] = int(s.split()[0])
        elif "bond types" in s:   data["n_bond_types"] = int(s.split()[0])
        elif "angle types" in s:  data["n_angle_types"] = int(s.split()[0])
        elif "dihedral types" in s: data["n_dihedral_types"] = int(s.split()[0])
        elif "improper types" in s: data["n_improper_types"] = int(s.split()[0])
        elif "xlo" in s:
            p = s.split(); data["box"]["xlo"] = float(p[0]); data["box"]["xhi"] = float(p[1])
        elif "ylo" in s:
            p = s.split(); data["box"]["ylo"] = float(p[0]); data["box"]["yhi"] = float(p[1])
        elif "zlo" in s:
            p = s.split(); data["box"]["zlo"] = float(p[0]); data["box"]["zhi"] = float(p[1])
        elif "xy" in s and "xz" in s:
            p = s.split()
            data["box"]["xy"] = float(p[0]); data["box"]["xz"] = float(p[1]); data["box"]["yz"] = float(p[2])

    def find_section(name):
        for i, line in enumerate(lines):
            if line.strip().startswith(name):
                return i
        return None

    def collect_section_lines(idx):
        """Collect lines from section start until blank line (after data begins)."""
        if idx is None:
            return []
        result = []
        for i in range(idx, len(lines)):
            result.append(lines[i])
            if i > idx + 1 and not lines[i].strip():
                break
        return result

    def extract_names_from_coeffs(raw_lines):
        """Extract {type_id: name} from either commented or uncommented coeffs lines."""
        names = {}
        for line in raw_lines:
            s = line.strip()
            if s.startswith('#'):
                # Commented format: '# 1  E_C4'
                content = s.lstrip('#').strip()
                parts = content.split()
                if len(parts) >= 2 and parts[0].isdigit():
                    names[int(parts[0])] = parts[1]
            elif s and s[0].isdigit() and '#' in s:
                # Uncommented format: '1 0.07 3.55 # E_C4'
                tid = int(s.split()[0])
                name = s.split('#')[1].strip()
                names[tid] = name
        return names

    # Try both commented and uncommented section names
    for prefix, key in [
        ("Pair Coeffs", "pair_coeffs_lines"),
        ("Bond Coeffs", "bond_coeffs_lines"),
        ("Angle Coeffs", "angle_coeffs_lines"),
        ("Dihedral Coeffs", "dihedral_coeffs_lines"),
        ("Improper Coeffs", "improper_coeffs_lines"),
    ]:
        idx = find_section("# " + prefix)
        if idx is None:
            idx = find_section(prefix)
        data[key] = collect_section_lines(idx)

    # Pair Coeffs type names
    pair_names = extract_names_from_coeffs(data["pair_coeffs_lines"])
    data["atom_type_names"] = pair_names
    data["type_id_to_name"] = dict(pair_names)
    data["name_to_type_id"] = {v: k for k, v in pair_names.items()}

    # Masses
    idx = find_section("Masses")
    data["masses_lines"] = collect_section_lines(idx)
    for line in data["masses_lines"]:
        s = line.strip()
        if s and not s.startswith('#') and s.split()[0].isdigit():
            parts = s.split()
            data["masses"][int(parts[0])] = parts[1]
            # If no pair coeffs names, get names from masses comments
            if '#' in s:
                tid = int(parts[0])
                name = s.split('#')[1].strip()
                if tid not in data["atom_type_names"]:
                    data["atom_type_names"][tid] = name
                    data["type_id_to_name"][tid] = name
                    data["name_to_type_id"][name] = tid

    # Atoms
    idx = find_section("Atoms")
    if idx is not None:
        for i in range(idx + 1, len(lines)):
            s = lines[i].strip()
            if not s:
                if data["atoms"]:
                    break
                continue
            parts = s.split()
            if len(parts) >= 7 and parts[0].isdigit():
                aid = int(parts[0])
                comment = s.split('#', 1)[1].strip() if '#' in s else ''
                data["atoms"][aid] = {
                    "mol": int(parts[1]), "type_id": int(parts[2]),
                    "charge": parts[3],
                    "x": float(parts[4]), "y": float(parts[5]), "z": float(parts[6]),
                    "comment": comment,
                }

    # Topology
    def parse_topo(section_name, n_ids):
        idx = find_section(section_name)
        if idx is None:
            return []
        entries = []
        for i in range(idx + 1, len(lines)):
            s = lines[i].strip()
            if not s:
                if entries:
                    break
                continue
            parts = s.split()
            if len(parts) >= (2 + n_ids) and parts[0].isdigit():
                entries.append(tuple(int(p) for p in parts[:2 + n_ids]))
            elif not parts[0].isdigit():
                break
        return entries

    data["bonds"] = parse_topo("Bonds", 2)
    data["angles"] = parse_topo("Angles", 3)
    data["dihedrals"] = parse_topo("Dihedrals", 4)
    data["impropers"] = parse_topo("Impropers", 4)

    return data


# ============================================================
# BOND GRAPH
# ============================================================

def build_bond_graph(data):
    """Build adjacency dict {atom_id: set of neighbor atom_ids} from bonds."""
    graph = defaultdict(set)
    for entry in data["bonds"]:
        _, _, a1, a2 = entry
        graph[a1].add(a2)
        graph[a2].add(a1)
    return graph


# ============================================================
# RING DETECTION (DFS cycle-finding, sizes 3 to max_size)
# ============================================================

def find_rings(graph, max_size=7):
    """
    Find all unique rings of size 3 to max_size using DFS cycle-finding.
    Returns a list of frozensets, each containing the atom IDs of one ring.
    """
    rings = []
    nodes = sorted(graph.keys())
    seen = set()

    for start in nodes:
        stack = [(start, [start])]
        while stack:
            current, path = stack.pop()
            if len(path) > max_size + 1:
                continue
            for neighbor in sorted(graph[current]):
                if neighbor == start and len(path) >= 3:
                    ring = frozenset(path)
                    if ring not in seen and 3 <= len(ring) <= max_size:
                        seen.add(ring)
                        rings.append(ring)
                elif neighbor not in path and neighbor > start:
                    stack.append((neighbor, path + [neighbor]))
    return rings


def filter_independent_rings(rings, graph):
    """
    Filter out composite/spurious rings that are envelopes of rings accepted before them.
    Rings are taken smallest first, ties by lowest atom id.

    Two filters:
    1. Edge-set symmetric difference: the bonds among the candidate's atoms
       equal the symmetric difference of the bond sets of two or three rings
       accepted before it (a perimeter with a fusion bond inside does not match).
    2. Atom-subset check: if ALL atoms of a candidate ring already appear in
       the union of two rings accepted before it, it's an envelope ring (e.g.,
       the outer perimeter of two fused thiophenes).
    """
    if not rings:
        return []

    def get_ring_edge_set(ring):
        """Get every bond (as frozensets) between two atoms of the ring, chords included."""
        edges = set()
        for a in ring:
            for b in graph[a]:
                if b in ring:
                    edges.add(frozenset({a, b}))
        return edges

    # Sort by size (smallest first), then by min atom ID for stability
    sorted_rings = sorted(rings, key=lambda r: (len(r), min(r)))

    independent = []
    independent_edges = []

    for ring in sorted_rings:
        ring_es = get_ring_edge_set(ring)
        is_composite = False

        # Check 1: edge-set symmetric difference (pairs and triples)
        for i in range(len(independent)):
            for j in range(i + 1, len(independent)):
                sym_diff = independent_edges[i] ^ independent_edges[j]
                if sym_diff == ring_es:
                    is_composite = True
                    break
            if is_composite:
                break

        if not is_composite and len(independent) >= 3:
            for i in range(len(independent)):
                for j in range(i + 1, len(independent)):
                    for k in range(j + 1, len(independent)):
                        sym_diff = independent_edges[i] ^ independent_edges[j] ^ independent_edges[k]
                        if sym_diff == ring_es:
                            is_composite = True
                            break
                    if is_composite:
                        break
                if is_composite:
                    break

        # Check 2: atom-subset envelope — if all atoms of this ring are
        # contained in the union of any pair of rings accepted before it,
        # this ring is just the outer perimeter of those two fused/bridged rings.
        if not is_composite:
            for i in range(len(independent)):
                for j in range(i + 1, len(independent)):
                    union_atoms = independent[i] | independent[j]
                    if ring <= union_atoms:  # subset check
                        is_composite = True
                        break
                if is_composite:
                    break

        if not is_composite:
            independent.append(ring)
            independent_edges.append(ring_es)

    return independent


# ============================================================
# RING CLASSIFICATION (aromatic vs non-aromatic)
# ============================================================

def classify_rings(data, graph, rings):
    """
    Classify rings as aromatic or non-aromatic.

    A ring is aromatic if ALL atoms satisfy:
      - Carbon with exactly 3 bonds (sp2)
      - Sulfur with exactly 2 bonds (thiophene)
      - Nitrogen with 2 or 3 bonds (pyridine/pyrrole)

    A ring is NOT aromatic if any atom is:
      - Carbon with 4 bonds (sp3)
      - Oxygen in a ring where adjacent carbons are sp3 (e.g., ProDOT dioxole)
    """
    aromatic = []
    non_aromatic = []

    for ring in rings:
        ring_is_aromatic = True
        for atom_id in ring:
            elem = get_element_from_mass(data, atom_id)
            nbonds = atom_n_bonds(graph, atom_id)

            if elem == 'C':
                if nbonds != 3:
                    # sp3 carbon (4 bonds) or unusual bonding breaks aromaticity
                    ring_is_aromatic = False
                    break
            elif elem == 'S':
                if nbonds != 2:
                    ring_is_aromatic = False
                    break
            elif elem == 'N':
                if nbonds not in (2, 3):
                    ring_is_aromatic = False
                    break
            elif elem == 'O':
                # Oxygen CAN be aromatic in furan (5-membered, 2 bonds,
                # and adjacent carbons are sp2). Check adjacent carbons.
                if nbonds != 2:
                    ring_is_aromatic = False
                    break
                # Check that adjacent carbons in the ring are sp2 (3 bonds)
                o_neighbors_in_ring = [n for n in graph[atom_id] if n in ring]
                all_adj_sp2 = True
                for adj in o_neighbors_in_ring:
                    adj_elem = get_element_from_mass(data, adj)
                    adj_nbonds = atom_n_bonds(graph, adj)
                    if adj_elem == 'C' and adj_nbonds != 3:
                        all_adj_sp2 = False
                        break
                if not all_adj_sp2:
                    ring_is_aromatic = False
                    break
            else:
                # Unknown heteroatom -- assume non-aromatic
                ring_is_aromatic = False
                break

        if ring_is_aromatic:
            aromatic.append(ring)
        else:
            non_aromatic.append(ring)

    return aromatic, non_aromatic


# ============================================================
# RING SYSTEMS (connected components of fused/bridged rings)
# ============================================================

def find_ring_systems(rings):
    """
    Group rings into ring systems. Two rings are in the same system
    if they share at least one atom (fused or spiro).

    Returns a list of sets, where each set is the union of all atom IDs
    in one ring system.
    """
    if not rings:
        return []

    # Build an adjacency among ring indices
    n = len(rings)
    adj = defaultdict(set)
    for i in range(n):
        for j in range(i + 1, n):
            if rings[i] & rings[j]:
                adj[i].add(j)
                adj[j].add(i)

    # BFS to find connected components
    visited = set()
    systems = []
    for start in range(n):
        if start in visited:
            continue
        component_atoms = set()
        queue = deque([start])
        while queue:
            idx = queue.popleft()
            if idx in visited:
                continue
            visited.add(idx)
            component_atoms |= rings[idx]
            for neighbor in adj[idx]:
                if neighbor not in visited:
                    queue.append(neighbor)
        systems.append(component_atoms)

    return systems


# ============================================================
# RING BOND SET
# ============================================================

def get_ring_bonds(rings, graph):
    """Get set of bonds (as frozensets) that lie inside any ring."""
    ring_bonds = set()
    for ring in rings:
        for a in ring:
            for b in graph[a]:
                if b in ring:
                    ring_bonds.add(frozenset({a, b}))
    return ring_bonds


# ============================================================
# BACKBONE BOND DETECTION
# ============================================================

def find_backbone_bonds(data, graph, rings, ring_systems):
    """
    Find bonds connecting atoms in DIFFERENT ring systems where
    both atoms are in some ring and the bond is NOT inside any ring.
    When there is none, return the chain bonds instead (see below).
    """
    ring_bonds = get_ring_bonds(rings, graph)

    # Map each atom to which ring system(s) it belongs to
    atom_to_system = {}
    for sys_idx, system in enumerate(ring_systems):
        for atom_id in system:
            atom_to_system[atom_id] = sys_idx

    backbone_bonds = []
    for entry in data["bonds"]:
        _, _, a1, a2 = entry
        bond_key = frozenset({a1, a2})
        if bond_key in ring_bonds:
            continue  # skip bonds inside a ring
        if a1 in atom_to_system and a2 in atom_to_system:
            if atom_to_system[a1] != atom_to_system[a2]:
                backbone_bonds.append((a1, a2))

    # No bond joins two ring systems (a vinyl polymer such as polystyrene, whose
    # rings hang off a chain of sp3 carbons; one ring system; ring systems linked
    # through a non-ring atom): take the chain bonds instead, each a bond between
    # two non-ring heavy atoms
    # where both ends carry another heavy neighbour, so the bond continues a
    # chain rather than ending at a terminal group.
    if not backbone_bonds:
        ring_atoms = set(atom_to_system)
        for entry in data["bonds"]:
            _, _, a1, a2 = entry
            if a1 in ring_atoms or a2 in ring_atoms:
                continue
            if is_hydrogen(data, a1) or is_hydrogen(data, a2):
                continue
            n1 = [n for n in graph[a1] if n != a2 and not is_hydrogen(data, n)]
            n2 = [n for n in graph[a2] if n != a1 and not is_hydrogen(data, n)]
            if n1 and n2:
                backbone_bonds.append((a1, a2))

    return backbone_bonds


# ============================================================
# JUNCTION ATOM DETECTION
# ============================================================

def find_junction_atoms(data, graph, ring_atoms):
    """
    Find sp3 carbons (4 bonds) that:
      - Are NOT inside any ring
      - Are bonded to at least one ring atom
      - Are bonded to at least one non-ring atom
    """
    junctions = []
    for atom_id in sorted(data["atoms"].keys()):
        if atom_id in ring_atoms:
            continue
        elem = get_element_from_mass(data, atom_id)
        if elem != 'C':
            continue
        nbonds = atom_n_bonds(graph, atom_id)
        if nbonds != 4:
            continue
        neighbors = graph[atom_id]
        has_ring_neighbor = any(n in ring_atoms for n in neighbors)
        has_nonring_neighbor = any(n not in ring_atoms for n in neighbors)
        if has_ring_neighbor and has_nonring_neighbor:
            junctions.append(atom_id)
    return junctions


# ============================================================
# SIDECHAIN ARM TRACING
# ============================================================

def trace_sidechain_arms(data, graph, junction_atoms, ring_atoms):
    """
    From each junction atom, trace outward through heavy atoms.
    Each non-ring, non-hydrogen neighbor of the junction starts an arm.
    Follow each arm to its terminus; ring atoms on the way are followed too.

    Returns a list of lists, where each inner list is an ordered sequence
    of heavy-atom IDs from junction outward to terminus.
    """
    all_arms = []

    for junc in junction_atoms:
        # Find non-ring heavy-atom neighbors (these start arms)
        arm_starts = []
        for n in sorted(graph[junc]):
            if n in ring_atoms:
                continue
            if is_hydrogen(data, n):
                continue
            arm_starts.append(n)

        for start in arm_starts:
            # DFS trace from start, going away from junction
            arm = [start]
            visited = {junc, start}
            current = start
            while True:
                # Find next heavy atom neighbor not yet visited; ring atoms are followed too
                next_atoms = []
                for n in sorted(graph[current]):
                    if n in visited:
                        continue
                    if is_hydrogen(data, n):
                        continue
                    next_atoms.append(n)

                if len(next_atoms) == 0:
                    # Terminus reached
                    break
                elif len(next_atoms) == 1:
                    # Linear chain, keep going
                    nxt = next_atoms[0]
                    arm.append(nxt)
                    visited.add(nxt)
                    current = nxt
                else:
                    # Branch point: trace each sub-branch recursively
                    # For simplicity, we follow each branch as a separate arm
                    # but include the common prefix
                    sub_arms = _trace_branches(data, graph, current, visited, next_atoms)
                    for sub in sub_arms:
                        all_arms.append(arm + sub)
                    arm = None
                    break

            if arm is not None:
                all_arms.append(arm)

    return all_arms


def _trace_branches(data, graph, branch_point, visited, branch_starts):
    """
    Trace multiple branches from a branch point.
    Returns a list of sub-arm lists.
    """
    sub_arms = []
    for start in branch_starts:
        arm = [start]
        local_visited = set(visited) | {start}
        current = start
        while True:
            next_atoms = []
            for n in sorted(graph[current]):
                if n in local_visited:
                    continue
                if is_hydrogen(data, n):
                    continue
                next_atoms.append(n)

            if len(next_atoms) == 0:
                break
            elif len(next_atoms) == 1:
                nxt = next_atoms[0]
                arm.append(nxt)
                local_visited.add(nxt)
                current = nxt
            else:
                # Deeper branch -- recurse
                deeper = _trace_branches(data, graph, current, local_visited, next_atoms)
                for d in deeper:
                    sub_arms.append(arm + d)
                arm = None
                break

        if arm is not None:
            sub_arms.append(arm)

    return sub_arms


# ============================================================
# MASTER DETECT FUNCTION
# ============================================================

def find_heavy_atom_backbone_dihedrals(data, graph):
    """
    Detect rotatable heavy-atom backbone dihedrals in molecules with no ring found
    (e.g., DME, diglyme, n-alkanes, oligo-ethers).

    A 'key' dihedral is a 4-atom sequence (a1-a2-a3-a4) where:
      - all four atoms are heavy (not hydrogen),
      - a2 and a3 are bonded (central rotatable bond),
      - a1 is a heavy neighbour of a2 with a1 != a3,
      - a4 is a heavy neighbour of a3 with a4 != a2,
      - a1 != a4 (not a degenerate 3-cycle).

    For DME this yields exactly 3 dihedrals: COCC1, OCCO, COCC2.

    This routine is a separate subroutine, called only when `len(rings) == 0`.
    Ring-bearing molecules use `find_backbone_bonds()`.

    Parameters
    ----------
    data : dict
        Parsed LAMMPS data file (from parse_data_file).
    graph : dict
        Bond-adjacency graph (from build_bond_graph).

    Returns
    -------
    list of (a1, a2, a3, a4) tuples
        Each tuple is canonicalised so reverse traversals are deduplicated:
        the tuple stored is the lexicographic min of (a1,a2,a3,a4) and
        (a4,a3,a2,a1). Result is sorted ascending.
    """
    seen = set()
    out = []
    # Iterate over each heavy-heavy central bond (a2 < a3) to avoid double counting
    for a2 in sorted(graph.keys()):
        if is_hydrogen(data, a2):
            continue
        for a3 in graph[a2]:
            if a3 <= a2:
                continue
            if is_hydrogen(data, a3):
                continue
            # Heavy neighbours on a2 side (exclude a3)
            for a1 in graph[a2]:
                if a1 == a3 or is_hydrogen(data, a1):
                    continue
                # Heavy neighbours on a3 side (exclude a2 and a1 to avoid 3-cycles)
                for a4 in graph[a3]:
                    if a4 == a2 or a4 == a1 or is_hydrogen(data, a4):
                        continue
                    quad = (a1, a2, a3, a4)
                    rev = (a4, a3, a2, a1)
                    canon = min(quad, rev)
                    if canon in seen:
                        continue
                    seen.add(canon)
                    out.append(canon)
    out.sort()
    return out


def detect_all(data, anchor_a=None, anchor_b=None, max_ring_size=7):
    """
    Master detection function.

    Parameters
    ----------
    data : dict
        Parsed LAMMPS data file (from parse_data_file).
    anchor_a, anchor_b : int or None
        Endpoints of the PBC bond (known after H deletion).
        If None, detection proceeds without PBC-bond awareness.
    max_ring_size : int
        Largest ring the cycle search finds.

    Returns
    -------
    dict with keys:
        all_rings            : list of sets (independent rings, 3 to max_ring_size atoms)
        aromatic_rings       : list of sets (only aromatic rings)
        non_aromatic_rings   : list of sets
        ring_atoms           : set of all atoms in any ring
        aromatic_ring_atoms  : set of atoms in aromatic rings only
        ring_systems         : list of sets (connected ring components)
        backbone_bonds       : list of (a1, a2) connecting different ring systems,
                               else the chain bonds (find_backbone_bonds)
        junction_atoms       : list of atom IDs (sp3 C linking ring to sidechain)
        sidechain_arms       : list of lists (ordered heavy-atom IDs from junction outward)
        n_backbone_dihedrals : int
        heavy_atom_backbone_dihedrals : list of (a1,a2,a3,a4) — populated only
                                        when len(all_rings)==0 (ring-free
                                        molecules); empty list otherwise.
    """
    graph = build_bond_graph(data)

    # --- Ring detection ---
    raw_rings = find_rings(graph, max_size=max_ring_size)
    independent_rings = filter_independent_rings(raw_rings, graph)

    # Convert to sets for convenience
    all_rings = [set(r) for r in independent_rings]

    # --- Aromatic classification ---
    aromatic_rings, non_aromatic_rings = classify_rings(data, graph, all_rings)

    ring_atoms = set()
    for ring in all_rings:
        ring_atoms |= ring

    aromatic_ring_atoms = set()
    for ring in aromatic_rings:
        aromatic_ring_atoms |= ring

    # --- Ring systems ---
    ring_systems = find_ring_systems([frozenset(r) for r in all_rings])

    # --- Backbone bonds ---
    backbone_bonds = find_backbone_bonds(data, graph,
                                         [frozenset(r) for r in all_rings],
                                         ring_systems)

    # --- Junction atoms ---
    junction_atoms = find_junction_atoms(data, graph, ring_atoms)

    # --- Sidechain arms ---
    sidechain_arms = trace_sidechain_arms(data, graph, junction_atoms, ring_atoms)

    # --- Backbone dihedrals count ---
    # Each backbone bond has one rotatable dihedral.
    # Also count the PBC bond if anchor atoms are in different ring systems.
    n_backbone_dihedrals = len(backbone_bonds)

    if anchor_a is not None and anchor_b is not None:
        atom_to_system = {}
        for sys_idx, system in enumerate(ring_systems):
            for atom_id in system:
                atom_to_system[atom_id] = sys_idx
        if (anchor_a in atom_to_system and anchor_b in atom_to_system
                and atom_to_system[anchor_a] != atom_to_system[anchor_b]):
            # PBC bond also connects different ring systems
            pbc_already_counted = False
            for a1, a2 in backbone_bonds:
                if (a1 == anchor_a and a2 == anchor_b) or (a1 == anchor_b and a2 == anchor_a):
                    pbc_already_counted = True
                    break
            if not pbc_already_counted:
                n_backbone_dihedrals += 1

    # --- Heavy-atom backbone dihedrals (subroutine, only for ring-free molecules) ---
    heavy_atom_backbone_dihedrals = []
    if not all_rings:
        heavy_atom_backbone_dihedrals = find_heavy_atom_backbone_dihedrals(data, graph)

    # --- Warnings ---
    if not all_rings:
        print("  WARNING: No rings detected in the molecule.")
        if heavy_atom_backbone_dihedrals:
            print(f"  INFO: detected {len(heavy_atom_backbone_dihedrals)} "
                  f"heavy-atom backbone dihedral(s) (ring-free fallback).")
    if not aromatic_rings:
        print("  WARNING: No aromatic rings detected.")
    if not junction_atoms:
        print("  WARNING: No junction atoms (sp3 C linking ring to sidechain) found.")
    if not sidechain_arms:
        print("  WARNING: No sidechain arms found.")
    if len(all_rings) == 1 and not backbone_bonds:
        print("  WARNING: Only 1 ring found -- no backbone bonds possible.")

    return {
        "all_rings": all_rings,
        "aromatic_rings": [set(r) for r in aromatic_rings],
        "non_aromatic_rings": [set(r) for r in non_aromatic_rings],
        "ring_atoms": ring_atoms,
        "aromatic_ring_atoms": aromatic_ring_atoms,
        "ring_systems": ring_systems,
        "backbone_bonds": backbone_bonds,
        "junction_atoms": junction_atoms,
        "sidechain_arms": sidechain_arms,
        "n_backbone_dihedrals": n_backbone_dihedrals,
        "heavy_atom_backbone_dihedrals": heavy_atom_backbone_dihedrals,
    }


def backbone_label(result):
    """Which rule found the backbone bonds: ring-to-ring, or the chain bonds."""
    bb = result["backbone_bonds"]
    if bb and bb[0][0] not in result["ring_atoms"]:
        return "chain; no bond joins two ring systems"
    return "inter-ring-system"


# ============================================================
# PRETTY-PRINT HELPERS
# ============================================================

def _atom_label(data, atom_id):
    """Short label for an atom: ID (element, type_name)."""
    elem = get_element_from_mass(data, atom_id)
    tid = data["atoms"][atom_id]["type_id"]
    name = data["type_id_to_name"].get(tid,
           data["atom_type_names"].get(tid, f"type{tid}"))
    return f"{atom_id}({elem},{name})"


def print_summary(data, result):
    """Print a human-readable summary of detect_all results."""
    graph = build_bond_graph(data)

    print("=" * 64)
    print("  AUTO-DETECT STRUCTURAL SUMMARY")
    print("=" * 64)
    print(f"  Total atoms:  {len(data['atoms'])}")
    print(f"  Total bonds:  {len(data['bonds'])}")
    print()

    # Rings
    print(f"  Rings found:  {len(result['all_rings'])}  "
          f"(aromatic: {len(result['aromatic_rings'])}, "
          f"non-aromatic: {len(result['non_aromatic_rings'])})")

    for i, ring in enumerate(result['all_rings']):
        is_arom = ring in result['aromatic_rings']
        tag = "AROMATIC" if is_arom else "non-arom"
        labels = [_atom_label(data, a) for a in sorted(ring)]
        print(f"    Ring {i+1} ({len(ring)}-mem, {tag}): {', '.join(labels)}")

    # Ring systems
    print(f"\n  Ring systems: {len(result['ring_systems'])}")
    for i, system in enumerate(result['ring_systems']):
        print(f"    System {i+1}: {len(system)} atoms  {sorted(system)}")

    # Backbone bonds
    print(f"\n  Backbone bonds ({backbone_label(result)}): {len(result['backbone_bonds'])}")
    for a1, a2 in result['backbone_bonds']:
        print(f"    {_atom_label(data, a1)} -- {_atom_label(data, a2)}")

    print(f"\n  Backbone dihedrals: {result['n_backbone_dihedrals']}")

    # Junction atoms
    print(f"\n  Junction atoms (sp3 C, ring<->sidechain): {len(result['junction_atoms'])}")
    for junc in result['junction_atoms']:
        neighbors = sorted(graph[junc])
        ring_nbrs = [n for n in neighbors if n in result['ring_atoms']]
        nonring_nbrs = [n for n in neighbors if n not in result['ring_atoms']]
        print(f"    {_atom_label(data, junc)}  "
              f"ring-side: {[_atom_label(data, n) for n in ring_nbrs]}  "
              f"sidechain-side: {[_atom_label(data, n) for n in nonring_nbrs]}")

    # Sidechain arms
    print(f"\n  Sidechain arms: {len(result['sidechain_arms'])}")
    for i, arm in enumerate(result['sidechain_arms']):
        labels = [_atom_label(data, a) for a in arm]
        print(f"    Arm {i+1} ({len(arm)} heavy atoms): {' -> '.join(labels)}")

    print("=" * 64)


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <lammps_data_file> [anchor_a anchor_b]")
        sys.exit(1)

    data_file = sys.argv[1]
    anchor_a = int(sys.argv[2]) if len(sys.argv) > 3 else None
    anchor_b = int(sys.argv[3]) if len(sys.argv) > 3 else None

    print(f"  Parsing: {data_file}")
    data = parse_data_file(data_file)
    print(f"  Atoms: {len(data['atoms'])}  Bonds: {len(data['bonds'])}")

    if anchor_a is not None and anchor_b is not None:
        print(f"  Anchor atoms: {anchor_a}, {anchor_b}")
    else:
        print("  No anchor atoms specified (PBC bond not accounted for).")

    print()
    result = detect_all(data, anchor_a, anchor_b)
    print_summary(data, result)
