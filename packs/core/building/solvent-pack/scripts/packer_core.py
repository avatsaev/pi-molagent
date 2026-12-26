"""
solvent-pack: core packer.

Geometry, the feasibility estimate of a request, best-of-K random placement of one or more species with a cell
grid of the atoms already placed, the check of the packed file against the molecules it was made from, and the
close-contact scan. The files are read and written by pack_io.

Pure stdlib + numpy.
"""
import bisect
import math
import random
import time

import numpy as np


class PackError(Exception):
    """A request the packer cannot fulfil in full; nothing is written."""


# ----------------------------------------------------------------------
#  GEOMETRY HELPERS
# ----------------------------------------------------------------------

def coordinates(atoms):
    return np.array([[a['x'], a['y'], a['z']] for a in atoms], dtype=float).reshape(-1, 3)


def center_molecule(atoms):
    n = len(atoms)
    if n == 0:
        return
    cx = sum(a['x'] for a in atoms) / n
    cy = sum(a['y'] for a in atoms) / n
    cz = sum(a['z'] for a in atoms) / n
    for a in atoms:
        a['x'] -= cx;  a['y'] -= cy;  a['z'] -= cz


def molecule_extent(atoms):
    if not atoms:
        return 0.0
    return max(math.sqrt(a['x']**2 + a['y']**2 + a['z']**2) for a in atoms)


def molecule_dimensions(atoms):
    if not atoms:
        return 0.0, 0.0, 0.0
    X = coordinates(atoms)
    return tuple(float(v) for v in X.max(axis=0) - X.min(axis=0))


def random_rotation_matrix():
    Q, R_ = np.linalg.qr(np.random.randn(3, 3))
    Q *= np.sign(np.diag(R_))
    if np.linalg.det(Q) < 0:
        Q[:, 0] *= -1
    return Q


def bond_pairs(bonds):
    """The bonds of a packer dict as 0-based atom indices (atoms numbered 1..n in order)."""
    return np.array([(b['i'] - 1, b['j'] - 1) for b in bonds], dtype=int).reshape(-1, 2)


def pair_lengths(X, pairs, box=None):
    d = X[pairs[:, 0]] - X[pairs[:, 1]]
    if box is not None:
        d = d - box * np.round(d / box)
    return np.linalg.norm(d, axis=1)


def parts(n_atoms, pairs):
    """The number of unconnected parts of a molecule."""
    up = list(range(n_atoms))

    def top(i):
        while up[i] != i:
            up[i] = up[up[i]]
            i = up[i]
        return i
    for i, j in pairs:
        up[top(int(i))] = top(int(j))
    return len({top(i) for i in range(n_atoms)})


def split_bonds(data, longest=2.5):
    """Bonds of the input that are long as written and short through a wall of its own box: the molecule is cut
    by the box and must be made whole before it can be packed."""
    b = data.get('box') or {}
    pairs = bond_pairs(data['bonds'])
    if not len(pairs) or not all(f'{ax}{e}' in b for ax in 'xyz' for e in ('lo', 'hi')):
        return 0
    L = np.array([b[f'{ax}hi'] - b[f'{ax}lo'] for ax in 'xyz'])
    if (L <= 0).any():
        return 0
    X = coordinates(data['atoms'])
    d, m = pair_lengths(X, pairs), pair_lengths(X, pairs, L)
    return int(((d > longest) & (m < d - 1e-6)).sum())


def self_image_ok(coords, min_dist, Lx, Ly, Lz):
    """Is this molecule clear of its own periodic images?

    An atom reaches the image of another only when the molecule is longer along an axis than the box side less
    min_dist. Bonded neighbours are closer than min_dist by nature, so a pair counts only when the image is
    nearer than the direct separation.
    """
    box = np.array([Lx, Ly, Lz], dtype=float)
    span = coords.max(axis=0) - coords.min(axis=0)
    if (span <= box - min_dist).all():
        return True
    d = np.abs(coords[:, None, :] - coords[None, :, :])
    d_img = np.abs(d - box * np.round(d / box))
    wrapped = (d_img < d - 1e-9).any(axis=2)
    if not wrapped.any():
        return True
    dist_sq = (d_img * d_img).sum(axis=2)
    return not bool((wrapped & (dist_sq < min_dist * min_dist)).any())


class PlacedAtoms:
    """The atoms placed so far, in a periodic grid of cells at least `reach` wide: near() tells whether an atom of
    a candidate lies within `reach` of a placed one, by minimum image, looking only at the cells around it."""

    MAX_CELLS = 2_000_000

    def __init__(self, box, reach, n_atoms):
        self.box = np.array(box, dtype=float)
        self.reach = float(reach)
        width = max(self.reach, (float(np.prod(self.box)) / self.MAX_CELLS) ** (1.0 / 3.0), 1e-3)
        self.n = np.maximum(1, np.floor(self.box / width).astype(np.int64))
        self.stride = np.array([self.n[1] * self.n[2], self.n[2], 1], dtype=np.int64)
        cells = int(np.prod(self.n))
        self.count = np.zeros(cells, dtype=np.int32)
        self.slot = np.full((cells, 4), -1, dtype=np.int32)
        self.xyz = np.empty((n_atoms, 3))
        self.used = 0
        steps = [(-1, 0, 1) if k > 2 else tuple(range(int(k))) for k in self.n]
        self.around = np.array([(i, j, k) for i in steps[0] for j in steps[1] for k in steps[2]], dtype=np.int64)

    def _cell(self, X):
        """The wrapped positions and their cells."""
        W = X - self.box * np.floor(X / self.box)
        c = np.floor(W / self.box * self.n).astype(np.int64)
        return W, np.minimum(np.maximum(c, 0), self.n - 1)

    def near(self, X):
        if not self.used:
            return False
        W, c = self._cell(X)
        key = ((c[:, None, :] + self.around[None, :, :]) % self.n) @ self.stride
        i, k = np.nonzero(self.count[key])
        if not len(i):
            return False
        s = self.slot[key[i, k]]
        row, col = np.nonzero(s >= 0)
        d = W[i[row]] - self.xyz[s[row, col]]
        d -= self.box * np.round(d / self.box)
        return bool((d * d).sum(axis=1).min() < self.reach * self.reach)

    def add(self, X):
        W, c = self._cell(X)
        key = c @ self.stride
        order = np.argsort(key, kind='stable')
        k = key[order]
        first = np.r_[0, np.nonzero(np.diff(k))[0] + 1]
        rank = np.arange(len(k)) - np.repeat(first, np.diff(np.r_[first, len(k)]))
        at = self.count[k] + rank
        if at.max() >= self.slot.shape[1]:
            more = int(at.max()) + 4 - self.slot.shape[1]
            self.slot = np.hstack([self.slot, np.full((len(self.count), more), -1, dtype=np.int32)])
        self.slot[k, at] = self.used + order
        np.add.at(self.count, k, 1)
        self.xyz[self.used:self.used + len(W)] = W
        self.used += len(W)


# ----------------------------------------------------------------------
#  MASS / VOLUME
# ----------------------------------------------------------------------

def compute_molecule_mass(data):
    mass_map = {tid: m for (tid, m, _) in data['masses']}
    total = 0.0
    for a in data['atoms']:
        total += mass_map.get(a['type'], 0.0)
    return total


def vdw_volume(coords, radii, step=0.2):
    """The volume (Ang^3) inside the van der Waals spheres of a molecule, on a grid of `step` Ang."""
    X = np.asarray(coords, dtype=float)
    r = np.asarray(radii, dtype=float)
    lo = X.min(axis=0) - r.max() - step
    n = np.ceil((X.max(axis=0) + r.max() + step - lo) / step).astype(int) + 1
    inside = np.zeros(n, dtype=bool)
    for x, rad in zip(X, r):
        a = np.floor((x - rad - lo) / step).astype(int)
        b = np.ceil((x + rad - lo) / step).astype(int) + 1
        g = [((np.arange(a[k], b[k]) + 0.5) * step + lo[k] - x[k]) ** 2 for k in range(3)]
        inside[a[0]:b[0], a[1]:b[1], a[2]:b[2]] |= (g[0][:, None, None] + g[1][None, :, None]
                                                    + g[2][None, None, :]) <= rad * rad
    return float(inside.sum()) * step ** 3


# ----------------------------------------------------------------------
#  PRE-CHECKS
# ----------------------------------------------------------------------

def precheck(templates, Lx, Ly, Lz):
    ok = True
    min_box = min(Lx, Ly, Lz)
    for tpl in templates:
        label = tpl['label']
        dx, dy, dz = tpl['dimensions']
        max_dim = max(dx, dy, dz)

        if max_dim > min_box * 0.9:
            print(f"\n  [!]  WARNING: '{label}' longest dim = {max_dim:.1f} Ang "
                  f"vs smallest box side {min_box:.1f} Ang.")
            print(f"     Molecule may not fit or will wrap heavily under PBC.\n")
        if max_dim > min_box:
            ok = False
    return ok


# ----------------------------------------------------------------------
#  PACKING ENGINE
# ----------------------------------------------------------------------

def _shift_ids_and_label(lines, offset, src_tag):
    """Add per-source labels and type-ID offsets to coeff lines."""
    out = []
    for line in lines:
        parts = line.split(None, 1)
        rest  = parts[1] if len(parts) > 1 else ''
        new_id = int(parts[0]) + offset
        if '#' in rest:
            new_line = f"{new_id} {rest.rstrip()} [{src_tag}]"
        else:
            new_line = f"{new_id} {rest}  # [{src_tag}]"
        out.append(new_line)
    return out


TYPE_COUNTS = ('n_atom_types', 'n_bond_types', 'n_angle_types', 'n_dihedral_types', 'n_improper_types')
TERMS = (('bonds', 'ij', 1), ('angles', 'ijk', 2), ('dihedrals', 'ijkl', 3), ('impropers', 'ijkl', 4))


def pack_molecules(templates, Lx, Ly, Lz,
                   max_attempts=200000, min_atomic_dist=2.0,
                   dispersion_k=50, seed=None, verbose=True,
                   randomize=True, coeff_comments=None):
    """Pack copies of the template molecules into an orthorhombic box, or raise PackError.

    Each template dict must have: 'data' (atoms numbered 1..n in order), 'count', 'label', and optionally
    'conformers' (a list of coordinate arrays). `randomize` places the largest species first, False the species
    in input order. The molecules are written species by species, in input order.
    """
    if seed is not None:
        random.seed(seed)
        np.random.seed(seed)

    # -- types and force field: each species keeps its own, one after the other --
    offsets, total = [], [0] * len(TYPE_COUNTS)
    coeffs = {k: [] for k in ('pair_coeffs', 'bond_coeffs', 'angle_coeffs', 'dihedral_coeffs', 'improper_coeffs')}
    masses = []
    for tpl in templates:
        d, tag = tpl['data'], tpl['label']
        offsets.append(tuple(total))
        for off, key in zip(total, coeffs):
            coeffs[key] += _shift_ids_and_label(d[key], off, tag)
        for (tid, mass, comment) in d['masses']:
            masses.append((tid + total[0], mass, f"{comment} [{tag}]" if comment else f"# [{tag}]"))
        total = [t + d[k] for t, k in zip(total, TYPE_COUNTS)]

    # -- placement queue --
    queue = []
    for ti, tpl in enumerate(templates):
        queue += [ti] * tpl['count']
    if randomize:
        random.shuffle(queue)
        queue.sort(key=lambda ti: -templates[ti]['extent'])     # stable: a small one still fits where a large one does not

    eps = 1.0
    box = (Lx, Ly, Lz)
    n_atoms = sum(t['count'] * len(t['data']['atoms']) for t in templates)
    placed = PlacedAtoms(box, min_atomic_dist, n_atoms)
    centers = np.empty((len(queue), 3))
    copies = [[] for _ in templates]        # per species: (conformer or -1, positions)
    rigid = []
    for tpl in templates:
        X = coordinates(tpl['data']['atoms'])
        rigid.append(X - X.mean(axis=0))

    t_start = time.time()
    print()
    if dispersion_k > 1:
        print(f"  Dispersion mode : ON  (best of {dispersion_k} candidates)")
    else:
        print(f"  Dispersion mode : OFF  (first valid position)")
    print(f"  Min atom dist   : {min_atomic_dist:.1f} Ang")
    if len(templates) > 1:
        print(f"  Queue order     : {'largest species first' if randomize else 'input order'}")
    print()

    tries_all, mark = 0, max(1, len(queue) // 10)
    for n_done, ti in enumerate(queue):
        tpl = templates[ti]
        conformers = tpl.get('conformers') or []
        conf = random.randint(0, len(conformers) - 1) if conformers else -1
        shape = conformers[conf] if conformers else rigid[ti]

        best, best_dist, valid = None, -1.0, 0
        for _attempt in range(max_attempts):
            tries_all += 1
            t = np.array([random.uniform(eps, Lx - eps), random.uniform(eps, Ly - eps),
                          random.uniform(eps, Lz - eps)])
            X = shape @ random_rotation_matrix().T + t
            if placed.near(X) or not self_image_ok(X, min_atomic_dist, Lx, Ly, Lz):
                continue
            if n_done:
                d = np.abs(centers[:n_done] - t)
                d = np.minimum(d, placed.box - d)
                d_min = float(np.sqrt((d * d).sum(axis=1)).min())
            else:
                d_min = float('inf')
            if d_min > best_dist:
                best, best_dist = (X, t), d_min
            valid += 1
            if valid >= dispersion_k:
                break

        if best is None:
            raise PackError(f"copy {len(copies[ti]) + 1} of {tpl['count']} of '{tpl['label']}' found no free place in "
                            f"{max_attempts} attempts; {n_done} of {len(queue)} molecules were placed.")
        placed.add(best[0])
        centers[n_done] = best[1]
        copies[ti].append((conf, best[0]))
        if verbose and ((n_done + 1) % mark == 0 or n_done + 1 == len(queue)):
            print(f"  placed {n_done + 1}/{len(queue)} molecules  ({tries_all} attempts, "
                  f"{time.time() - t_start:.1f} s)", flush=True)

    print(f"\n  Packing completed in {time.time() - t_start:.1f} s")

    # -- one system: molecules species by species --
    atoms, terms, mol = [], {k: [] for k, _, _ in TERMS}, 0
    for tpl, off, done in zip(templates, offsets, copies):
        d = tpl['data']
        for _conf, X in done:
            mol += 1
            base = len(atoms)
            for a, (x, y, z) in zip(d['atoms'], X.tolist()):
                atoms.append({'id': len(atoms) + 1, 'mol': mol, 'type': a['type'] + off[0], 'charge': a['charge'],
                              'x': x, 'y': y, 'z': z, 'comment': a['comment']})
            for key, ends, k in TERMS:
                rows = terms[key]
                for r in d[key]:
                    new = {'id': len(rows) + 1, 'type': r['type'] + off[k]}
                    for e in ends:
                        new[e] = r[e] + base
                    rows.append(new)

    if coeff_comments is None:
        coeff_comments = templates[0]['data'].get('coeff_comments', {})
    return {'box': {'xlo': 0.0, 'xhi': Lx, 'ylo': 0.0, 'yhi': Ly, 'zlo': 0.0, 'zhi': Lz},
            **dict(zip(TYPE_COUNTS, total)), **coeffs, 'masses': masses, 'atoms': atoms, **terms,
            'coeff_comments': coeff_comments,
            'copies': [[conf for conf, _ in done] for done in copies]}


# Short alias.
pack = pack_molecules


# ----------------------------------------------------------------------
#  THE PACKED FILE AGAINST ITS MOLECULES
# ----------------------------------------------------------------------

def check_packed(back, templates, copies, box, tol):
    """Every copy in the file just written, against the molecule it was made from. `back` is what pack_io.read_back
    read from the file: 'xyz' by atom number, 'bonds' (0-based pairs, None for a format without bonds), 'types'
    (None for a format without a force field). Returns the list of problems, [] when the file is right."""
    X, L = back['xyz'], np.array(box, dtype=float)
    want = sum(len(c) * len(t['data']['atoms']) for t, c in zip(templates, copies))
    if len(X) != want:
        return [f"{len(X)} atoms in the file, {want} asked for"]
    bad, at, at_bond, off_type, n_bonds, worst = [], 0, 0, 0, 0, 0.0
    bonds = back['bonds']
    for t, confs in zip(templates, copies):
        d, n = t['data'], len(t['data']['atoms'])
        pairs = bond_pairs(d['bonds'])
        chain = np.array([(i, i + 1) for i in range(n - 1)], dtype=int).reshape(-1, 2)
        types = np.array([a['type'] for a in d['atoms']]) + off_type
        shapes = t.get('conformers') or []
        base = coordinates(d['atoms'])
        ref = {}
        wrong_bond = wrong_shape = wrong_type = 0
        for conf in confs:
            if conf not in ref:
                S = shapes[conf] if conf >= 0 else base
                ref[conf] = (pair_lengths(S, pairs), pair_lengths(S, chain))
            Y = X[at:at + n]
            if bonds is not None:
                p = bonds[at_bond:at_bond + len(pairs)] - at
                if len(p) != len(pairs) or (p < 0).any() or (p >= n).any():
                    wrong_bond += max(1, len(pairs))
                elif len(p):
                    e = np.abs(pair_lengths(Y, p, L) - ref[conf][0])
                    worst = max(worst, float(e.max()))
                    wrong_bond += int((e > tol).sum())
                at_bond += len(pairs)
                n_bonds += len(pairs)
            if len(chain):
                wrong_shape += int((np.abs(pair_lengths(Y, chain) - ref[conf][1]) > tol).any())
            if back['types'] is not None:
                wrong_type += int((back['types'][at:at + n] != types).any())
            at += n
        for k, what in ((wrong_bond, 'bonds with another length than in the molecule'),
                        (wrong_shape, 'copies with another shape than the molecule'),
                        (wrong_type, 'copies with other atom types than the molecule')):
            if k:
                bad.append(f"'{t['label']}': {k} {what}")
        off_type += d['n_atom_types']
    if bonds is not None and len(bonds) != n_bonds:
        bad.append(f"{len(bonds)} bonds in the file, {n_bonds} asked for")
    if not bad:
        print(f"    [OK]  Every copy is whole: {sum(map(len, copies))} molecules, {len(X)} atoms"
              + (f", {n_bonds} bonds, none changed by more than {worst:.4f} Ang" if n_bonds else ''))
    return bad


# ----------------------------------------------------------------------
#  CLOSE-CONTACT SCANNER  (cell-list)
# ----------------------------------------------------------------------

def scan_close_contacts(atoms, Lx, Ly, Lz, threshold=1.5, max_report=20):
    """Print the contacts below `threshold` Ang between atoms of two molecules; returns their number."""
    if threshold <= 0:
        return 0

    print(f"\n  Scanning for inter-molecular contacts < {threshold:.2f} Ang ...")
    t0 = time.time()

    n = len(atoms)
    coords = np.array([[a['x'], a['y'], a['z']] for a in atoms])
    mols   = np.array([a['mol'] for a in atoms])

    cell_size = max(threshold, 3.0)
    nx = max(1, int(Lx / cell_size))
    ny = max(1, int(Ly / cell_size))
    nz = max(1, int(Lz / cell_size))
    sx, sy, sz = Lx / nx, Ly / ny, Lz / nz

    cells = {}
    for i in range(n):
        cx_ = int(coords[i, 0] % Lx / sx) % nx
        cy_ = int(coords[i, 1] % Ly / sy) % ny
        cz_ = int(coords[i, 2] % Lz / sz) % nz
        key = (cx_, cy_, cz_)
        if key not in cells:
            cells[key] = []
        cells[key].append(i)

    close_pairs = []
    th2 = threshold * threshold

    for (cx_, cy_, cz_), indices in cells.items():
        for dcx in (-1, 0, 1):
            for dcy in (-1, 0, 1):
                for dcz in (-1, 0, 1):
                    nkey = ((cx_+dcx) % nx, (cy_+dcy) % ny, (cz_+dcz) % nz)
                    if nkey not in cells:
                        continue
                    for i in indices:
                        for j in cells[nkey]:
                            if j <= i:
                                continue
                            if mols[i] == mols[j]:
                                continue
                            dx_ = abs(coords[i, 0] - coords[j, 0])
                            dy_ = abs(coords[i, 1] - coords[j, 1])
                            dz_ = abs(coords[i, 2] - coords[j, 2])
                            dx_ = min(dx_, Lx - dx_)
                            dy_ = min(dy_, Ly - dy_)
                            dz_ = min(dz_, Lz - dz_)
                            d2 = dx_*dx_ + dy_*dy_ + dz_*dz_
                            if d2 < th2:
                                close_pairs.append((i, j, math.sqrt(d2)))

    elapsed = time.time() - t0
    n_close = len(close_pairs)
    print(f"    found {n_close} close contact(s)  ({elapsed:.1f} s)")

    if n_close > 0:
        close_pairs.sort(key=lambda x: x[2])
        shown = min(n_close, max_report)
        print(f"    worst {shown}:")
        for idx in range(shown):
            i, j, d = close_pairs[idx]
            ai = atoms[i]
            aj = atoms[j]
            print(f"      atom {ai['id']:6d} (mol {ai['mol']:4d}) -- "
                  f"atom {aj['id']:6d} (mol {aj['mol']:4d})  "
                  f"dist = {d:.3f} Ang")
        if n_close > max_report:
            print(f"      ... and {n_close - max_report} more")
    else:
        print(f"    [OK]  No inter-molecular contacts below {threshold:.2f} Ang")
    return n_close


# ----------------------------------------------------------------------
#  FEASIBILITY
#
#  The packer rejects a placement when any atom of the new molecule lies within
#  ``min_dist`` of any atom of an already-placed molecule. That is the same as
#  requiring the molecules' *exclusion bodies* — the union of spheres of radius
#  ``min_dist / 2`` centred on every atom — never to overlap.
#
#  So feasibility is a packing-fraction question:
#
#      phi = count * V_excl / V_box
#
#  Random sequential addition, which is what the packer does, jams near phi ~ 0.38;
#  long before that it slows down sharply (references/packing.md holds the measurement).
#
#  feasibility() computes phi before any placement is attempted, so an impossible
#  request is reported in a second instead of grinding for hours.
#
#  One Monte-Carlo pass records each sample point's distance to the nearest atom.
#  Every radius is then a lookup against that sorted array, so the whole radius
#  sweep — including the bisection for a workable min_dist — costs one pass.
# ----------------------------------------------------------------------

# Bands calibrated against that measurement.
PHI_OK = 0.20
PHI_SLOW = 0.30
PHI_JAM = 0.38

R_MAX = 3.0        # largest exclusion radius profiled, i.e. min_dist 6.0 Ang
MIN_DIST_FLOOR = 0.8   # shorter than a chemical bond; meaningless below this


class ExclusionProfile:
    """Volume of the union of spheres around a molecule, for any radius.

    Deterministic for a given seed.
    """

    def __init__(self, coords, seed=20260817):
        if not coords:
            raise ValueError("no atoms")
        n = len(coords)
        samples = max(20000, min(120000, 3_000_000 // n))

        xs = [c[0] for c in coords]
        ys = [c[1] for c in coords]
        zs = [c[2] for c in coords]
        lo = (min(xs) - R_MAX, min(ys) - R_MAX, min(zs) - R_MAX)
        hi = (max(xs) + R_MAX, max(ys) + R_MAX, max(zs) + R_MAX)
        self.box_v = (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2])

        grid = None
        if n > 64:
            cell = R_MAX
            grid = {}
            for c in coords:
                k = (int((c[0] - lo[0]) / cell), int((c[1] - lo[1]) / cell),
                     int((c[2] - lo[2]) / cell))
                grid.setdefault(k, []).append(c)
            neigh = [(i, j, k) for i in (-1, 0, 1) for j in (-1, 0, 1)
                     for k in (-1, 0, 1)]

        rng = random.Random(seed)
        r_max2 = R_MAX * R_MAX
        nearest = []
        for _ in range(samples):
            px = rng.uniform(lo[0], hi[0])
            py = rng.uniform(lo[1], hi[1])
            pz = rng.uniform(lo[2], hi[2])

            if grid is None:
                best = r_max2
                for (ax, ay, az) in coords:
                    d2 = (px - ax) ** 2 + (py - ay) ** 2 + (pz - az) ** 2
                    if d2 < best:
                        best = d2
            else:
                kx = int((px - lo[0]) / R_MAX)
                ky = int((py - lo[1]) / R_MAX)
                kz = int((pz - lo[2]) / R_MAX)
                best = r_max2
                for (dx, dy, dz) in neigh:
                    for (ax, ay, az) in grid.get((kx + dx, ky + dy, kz + dz), ()):
                        d2 = (px - ax) ** 2 + (py - ay) ** 2 + (pz - az) ** 2
                        if d2 < best:
                            best = d2
            if best < r_max2:
                nearest.append(best ** 0.5)

        nearest.sort()
        self._nearest = nearest
        self._samples = samples

    def volume(self, radius):
        """Union volume at *radius*. Free after construction."""
        if radius <= 0.0:
            return 0.0
        r = min(radius, R_MAX)
        covered = bisect.bisect_right(self._nearest, r)
        return self.box_v * covered / self._samples


def _phi(species, vol_box, min_dist):
    return sum(n * prof.volume(min_dist / 2.0) for prof, n in species) / vol_box


def suggest_min_dist(species, vol_box, target=PHI_OK):
    """Largest min_dist whose phi is at or below *target*, or None."""
    if _phi(species, vol_box, MIN_DIST_FLOOR) > target:
        return None
    lo, hi = MIN_DIST_FLOOR, 2.0 * R_MAX
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if _phi(species, vol_box, mid) <= target:
            lo = mid
        else:
            hi = mid
    return lo


def feasibility(species, Lx, Ly, Lz, min_dist):
    """Judge a packing request before any placement is attempted; species is [(ExclusionProfile, count)].

    Returns a dict with ``phi``, ``verdict`` in {'ok', 'slow', 'stall', 'jam'},
    and, when the request is not 'ok', the largest ``min_dist`` that would be.
    """
    vol_box = Lx * Ly * Lz
    count = sum(n for _, n in species)
    phi = _phi(species, vol_box, min_dist)

    if phi <= PHI_OK:
        verdict = 'ok'
    elif phi <= PHI_SLOW:
        verdict = 'slow'
    elif phi <= PHI_JAM:
        verdict = 'stall'
    else:
        verdict = 'jam'

    out = {
        'phi': phi,
        'verdict': verdict,
        'vol_box': vol_box,
        'vol_per_molecule': vol_box / count if count else float('inf'),
        'min_dist': min_dist,
        'suggested_min_dist': None,
        'density_factor': None,
    }
    if verdict != 'ok':
        out['suggested_min_dist'] = suggest_min_dist(species, vol_box)
        out['density_factor'] = PHI_OK / phi
    return out


def feasibility_report(a, count):
    """Human-readable verdict. Every line states a number the user can act on."""
    L = [
        f"  exclusion-volume fraction phi = {a['phi']:.3f} "
        f"(min_dist {a['min_dist']:.2f} Ang, {count} molecules, "
        f"{a['vol_per_molecule']:.1f} Ang^3 each)",
    ]
    if a['verdict'] == 'ok':
        L.append(f"  FEASIBLE     phi <= {PHI_OK}")
        return '\n'.join(L)

    if a['verdict'] == 'slow':
        L.append(f"  SLOW         phi is between {PHI_OK} and {PHI_SLOW}. "
                 f"Placement will work but takes longer.")
    elif a['verdict'] == 'stall':
        L.append(f"  WILL STALL   phi is above {PHI_SLOW}. Random sequential "
                 f"placement grinds here and may never finish.")
    else:
        L.append(f"  IMPOSSIBLE   phi is above the RSA jamming limit "
                 f"{PHI_JAM}. No placement order can succeed.")

    L.append("  Options, both of which are yours to choose:")
    if a['suggested_min_dist'] is not None:
        L.append(f"    - lower min_dist to {a['suggested_min_dist']:.2f} Ang "
                 f"(phi ~ {PHI_OK:.2f})")
    else:
        L.append(f"    - no min_dist above {MIN_DIST_FLOOR} Ang makes this box "
                 f"feasible")
    if a['density_factor'] is not None:
        L.append(f"    - pack at {a['density_factor']:.2f}x this density into a "
                 f"larger box, then compress with NPT to the target density")
    return '\n'.join(L)
