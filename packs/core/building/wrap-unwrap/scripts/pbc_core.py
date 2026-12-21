"""Core wrap/unwrap algorithms. PBC = orthorhombic only."""
from __future__ import annotations
import math
from collections import deque

TOL = 1e-12


def _box_dim(box_lo, box_hi):
    L = [box_hi[d] - box_lo[d] for d in range(3)]
    for d in range(3):
        if L[d] <= 0:
            raise ValueError(f"box dim {d}: hi ({box_hi[d]}) must be > lo ({box_lo[d]})")
    return L


def wrap_atoms(coords, box_lo, box_hi, image_flags=None):
    """Wrap N×3 coords into [lo, hi).
    Returns (wrapped[N][3], accumulated_image_flags[N][3]).
    If image_flags is provided, the returned flags = input + n (so we never lose info).
    """
    L = _box_dim(box_lo, box_hi)
    N = len(coords)
    wrapped = [[0.0, 0.0, 0.0] for _ in range(N)]
    flags = [[0, 0, 0] for _ in range(N)]
    for a in range(N):
        for d in range(3):
            x = coords[a][d]
            delta = x - box_lo[d]
            n = int(math.floor(delta / L[d]))
            xw = x - n * L[d]
            # Float-edge snap
            if xw >= box_hi[d] - TOL:
                xw = box_lo[d]
                n += 1
            wrapped[a][d] = xw
            inp = image_flags[a][d] if image_flags is not None else 0
            flags[a][d] = inp + n
    return wrapped, flags


def real_coords(coords_wrapped, box_lo, box_hi, image_flags):
    """real[a][d] = coord[a][d] + image_flag[a][d] * L[d]"""
    L = _box_dim(box_lo, box_hi)
    return [[coords_wrapped[a][d] + image_flags[a][d] * L[d] for d in range(3)]
            for a in range(len(coords_wrapped))]


def connected_components(n_atoms, bonds):
    """Build adjacency, return (components, adj_list)."""
    adj = [[] for _ in range(n_atoms)]
    for (i, j) in bonds:
        if i == j: continue
        adj[i].append(j); adj[j].append(i)
    seen = [False] * n_atoms
    comps = []
    for s in range(n_atoms):
        if seen[s]: continue
        q = deque([s]); seen[s] = True; comp = []
        while q:
            x = q.popleft(); comp.append(x)
            for y in adj[x]:
                if not seen[y]:
                    seen[y] = True; q.append(y)
        comps.append(comp)
    return comps, adj


def unwrap_atoms(coords, box_lo, box_hi, bonds, strict=True):
    """Unwrap via BFS per connected component, root = lowest-index atom.
    Returns new N×3 list (does not mutate input).
    Raises if strict and any bond violates I2 (length > L/2 in any dim) after BFS.
    """
    L = _box_dim(box_lo, box_hi)
    N = len(coords)
    r = [[coords[a][d] for d in range(3)] for a in range(N)]
    comps, adj = connected_components(N, bonds)

    for comp in comps:
        root = min(comp)
        q = deque([root]); visited = {root}
        while q:
            i = q.popleft()
            for j in adj[i]:
                if j in visited: continue
                for d in range(3):
                    diff = r[j][d] - r[i][d]
                    n = int(round(diff / L[d]))
                    r[j][d] -= n * L[d]
                visited.add(j); q.append(j)

    if strict:
        for (i, j) in bonds:
            for d in range(3):
                diff = abs(r[j][d] - r[i][d])
                if diff > L[d] / 2.0 + 1e-9:
                    raise ValueError(
                        f"unwrap I2 violation: bond ({i},{j}) dim={d} "
                        f"|diff|={diff:.6f} > L/2={L[d]/2:.6f}. "
                        "Structure contains a bond longer than half the box."
                    )
    return r


_R_COV = {  # Pyykko covalent radii (Å)
    'H':0.31,'D':0.31,'He':0.28,'Li':1.28,'Be':0.96,'B':0.84,'C':0.76,
    'N':0.71,'O':0.66,'F':0.57,'Ne':0.58,'Na':1.66,'Mg':1.41,'Al':1.21,
    'Si':1.11,'P':1.07,'S':1.05,'Cl':1.02,'Ar':1.06,'K':2.03,'Ca':1.76,
    'Br':1.20,'I':1.39,
}

def autodetect_bonds(coords, elements, box_lo, box_hi, slack=1.2, cutoff_max=None):
    """Min-image bond detection via cell list. O(N) for fixed density.
    elements: list of strings (e.g. 'C', 'H', 'O', ...). Unknown elements use 0.8 Å.
    Bond if |r_ij|_min-image < slack * (R_i + R_j).
    Returns list of (i,j) 0-based pairs, i < j.
    """
    L = _box_dim(box_lo, box_hi)
    N = len(coords)
    if N == 0: return []
    # Conservative max cutoff: 2*(max R)*slack
    Rs = [_R_COV.get(e.capitalize(), 0.8) for e in elements]  # BR, br and Br are bromine
    if cutoff_max is None:
        Rmax = max(Rs)
        cutoff_max = 2.0 * Rmax * slack  # ≈ 2.5 Å for C-C, up to ≈ 3.5 Å for I-I

    # Cell-list: cell size = cutoff_max
    nx = max(1, int(L[0] / cutoff_max))
    ny = max(1, int(L[1] / cutoff_max))
    nz = max(1, int(L[2] / cutoff_max))
    cells = {}
    # Wrap coords into [lo, hi) for cell assignment
    def cell_of(p):
        cx = math.floor((p[0] - box_lo[0]) / L[0] * nx) % nx
        cy = math.floor((p[1] - box_lo[1]) / L[1] * ny) % ny
        cz = math.floor((p[2] - box_lo[2]) / L[2] * nz) % nz
        return (cx, cy, cz)
    for i in range(N):
        cells.setdefault(cell_of(coords[i]), []).append(i)

    bonds = []
    seen = set()
    for (cx, cy, cz), idxs in cells.items():
        # Scan this cell + 26 neighbors (with PBC wrap)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    ncx = (cx + dx) % nx
                    ncy = (cy + dy) % ny
                    ncz = (cz + dz) % nz
                    neighbor = cells.get((ncx, ncy, ncz), [])
                    for i in idxs:
                        Ri = Rs[i]
                        for j in neighbor:
                            if j <= i: continue  # canonical i<j and skip self
                            key = (i, j)
                            if key in seen: continue
                            seen.add(key)
                            Rj = Rs[j]
                            cutoff = slack * (Ri + Rj)
                            d2 = 0.0
                            for k in range(3):
                                dk = coords[j][k] - coords[i][k]
                                dk -= L[k] * round(dk / L[k])
                                d2 += dk*dk
                                if d2 > cutoff*cutoff: break
                            if d2 < cutoff*cutoff:
                                bonds.append((i, j))
    bonds.sort()
    return bonds
