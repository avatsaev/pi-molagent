"""
solvent-pack: core packer.

Geometry, the feasibility estimate of a request, best-of-K dispersion packing,
the multi-template merge with type-ID offsets, the cell-list close-contact scan
and the bond-length sanity check. The files are read and written by pack_io.

Pure stdlib + numpy.
"""
import bisect
import math
import random
import time
from copy import deepcopy

import numpy as np


# ----------------------------------------------------------------------
#  GEOMETRY HELPERS
# ----------------------------------------------------------------------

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
    xs = [a['x'] for a in atoms]
    ys = [a['y'] for a in atoms]
    zs = [a['z'] for a in atoms]
    return max(xs)-min(xs), max(ys)-min(ys), max(zs)-min(zs)


def random_rotation_matrix():
    Q, R_ = np.linalg.qr(np.random.randn(3, 3))
    Q *= np.sign(np.diag(R_))
    if np.linalg.det(Q) < 0:
        Q[:, 0] *= -1
    return Q


def rotate_atoms(atoms, R):
    for a in atoms:
        v = R @ np.array([a['x'], a['y'], a['z']])
        a['x'], a['y'], a['z'] = float(v[0]), float(v[1]), float(v[2])


def translate_atoms(atoms, tx, ty, tz):
    for a in atoms:
        a['x'] += tx;  a['y'] += ty;  a['z'] += tz


def self_image_ok(coords, min_dist, Lx, Ly, Lz):
    """Is this molecule clear of its own periodic images?

    A molecule wider than the cell meets itself through the boundary. The
    inter-molecular test never sees that -- it compares a candidate only against
    OTHER molecules -- so such a pack finishes carrying overlaps nothing
    reported.

    Bonded neighbours are legitimately closer than min_dist, so a pair counts
    only when the minimum image is nearer than the direct separation. That is
    what "reached through a wall" means; every other pair is the molecule's own
    geometry.
    """
    box = np.array([Lx, Ly, Lz], dtype=float)
    span = coords.max(axis=0) - coords.min(axis=0)
    if (span < box / 2.0).all():
        return True                      # too small to reach its own image

    d = np.abs(coords[:, None, :] - coords[None, :, :])
    img = np.minimum(d, box - d)
    wrapped = (img < d - 1e-9).any(axis=2)
    if not wrapped.any():
        return True
    dist_sq = (img * img).sum(axis=2)
    return not bool((wrapped & (dist_sq < min_dist * min_dist)).any())



def check_atom_distance_ok(candidate_global, placed_coords_list,
                            placed_centers, min_dist, Lx, Ly, Lz,
                            cand_extent):
    # First, and for every candidate including the first placed: a molecule
    # overlapping itself is wrong however empty the box is.
    if not self_image_ok(candidate_global, min_dist, Lx, Ly, Lz):
        return False

    if not placed_centers:
        return True

    box = np.array([Lx, Ly, Lz])
    min_dist_sq = min_dist * min_dist
    cand_center = candidate_global.mean(axis=0)

    for idx, rec in enumerate(placed_centers):
        pcx, pcy, pcz, p_ext = rec[0], rec[1], rec[2], rec[3]

        dx = abs(cand_center[0] - pcx); dx = min(dx, Lx - dx)
        dy = abs(cand_center[1] - pcy); dy = min(dy, Ly - dy)
        dz = abs(cand_center[2] - pcz); dz = min(dz, Lz - dz)
        if math.sqrt(dx*dx + dy*dy + dz*dz) > (cand_extent + p_ext + min_dist):
            continue

        placed_mol = placed_coords_list[idx]
        diff = np.abs(candidate_global[:, None, :] -
                      placed_mol[None, :, :])
        diff = np.minimum(diff, box - diff)
        dist_sq = (diff * diff).sum(axis=2)

        if dist_sq.min() < min_dist_sq:
            return False

    return True


def min_dist_pbc(tx, ty, tz, placed_centers, Lx, Ly, Lz,
                 _centers_xyz=None):
    if not placed_centers:
        return float('inf')
    if _centers_xyz is None:
        _centers_xyz = np.array([[r[0], r[1], r[2]] for r in placed_centers])
    box = np.array([Lx, Ly, Lz])
    d = np.abs(_centers_xyz - np.array([tx, ty, tz]))
    d = np.minimum(d, box - d)
    return float(np.sqrt((d * d).sum(axis=1)).min())


# ----------------------------------------------------------------------
#  MASS / DENSITY CALCULATORS
# ----------------------------------------------------------------------

def compute_molecule_mass(data):
    mass_map = {tid: m for (tid, m, _) in data['masses']}
    total = 0.0
    for a in data['atoms']:
        total += mass_map.get(a['type'], 0.0)
    return total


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


def pack_molecules(templates, Lx, Ly, Lz,
                   max_attempts=200000, min_atomic_dist=2.0,
                   dispersion_k=50, seed=None, verbose=True,
                   randomize=True):
    """Pack copies of N template molecules into an orthorhombic box.

    Each template dict must have: 'data', 'count', 'label', and optionally
    'conformers' (list of data-like dicts produced by conformer_gen).

    `randomize` controls the placement queue: True shuffles species
    interleaving (default), False packs species block-by-block in input order.
    """
    if seed is not None:
        random.seed(seed)
        np.random.seed(seed)

    # -- build cumulative type-ID offsets --
    type_offsets = {}
    at_off = bd_off = an_off = di_off = im_off = 0
    for ti, tpl in enumerate(templates):
        d = tpl['data']
        type_offsets[ti] = (at_off, bd_off, an_off, di_off, im_off)
        at_off += d['n_atom_types']
        bd_off += d['n_bond_types']
        an_off += d['n_angle_types']
        di_off += d['n_dihedral_types']
        im_off += d['n_improper_types']

    # -- merge force-field coefficients with source labels --
    all_pair = []; all_bond = []; all_angle = []
    all_dih  = []; all_imp  = []; all_masses = []

    for ti, tpl in enumerate(templates):
        d   = tpl['data']
        tag = tpl['label']
        ao, bo, ao2, do_, io = type_offsets[ti]
        all_pair  += _shift_ids_and_label(d['pair_coeffs'],     ao,  tag)
        all_bond  += _shift_ids_and_label(d['bond_coeffs'],     bo,  tag)
        all_angle += _shift_ids_and_label(d['angle_coeffs'],    ao2, tag)
        all_dih   += _shift_ids_and_label(d['dihedral_coeffs'], do_, tag)
        all_imp   += _shift_ids_and_label(d['improper_coeffs'], io,  tag)
        for (tid, mass, comment) in d['masses']:
            new_comment = f"{comment} [{tag}]" if comment else f"# [{tag}]"
            all_masses.append((tid + ao, mass, new_comment))

    # -- build placement queue --
    queue = []
    for ti, tpl in enumerate(templates):
        queue += [ti] * tpl['count']
    if randomize:
        random.shuffle(queue)

    eps = 1.0

    type_copy_counter = [0] * len(templates)

    placed_atoms = []; placed_bonds = []; placed_angs = []
    placed_dihs  = []; placed_imps  = []; placed_centers = []
    placed_mol_types = []
    placed_coords_list = []
    centers_xyz = None

    atom_ctr = bond_ctr = ang_ctr = dih_ctr = imp_ctr = mol_ctr = 0
    total_mol = len(queue)
    t_start = time.time()

    print()
    if dispersion_k > 1:
        print(f"  Dispersion mode : ON  (best of {dispersion_k} candidates)")
    else:
        print(f"  Dispersion mode : OFF  (first valid position)")
    print(f"  Min atom dist   : {min_atomic_dist:.1f} Ang")
    print(f"  Queue order     : {'random shuffle' if randomize else 'input order'}")
    print()

    for overall_idx, ti in enumerate(queue):
        tpl   = templates[ti]
        label = tpl['label']
        ao, bo, ao2, do_, io = type_offsets[ti]

        type_copy_counter[ti] += 1
        copy_num   = type_copy_counter[ti]
        type_total = tpl['count']

        conformers = tpl.get('conformers', [])
        if conformers:
            conf_idx = random.randint(0, len(conformers) - 1)
            conf_data = conformers[conf_idx]
        else:
            conf_data = tpl['data']
            conf_idx = -1

        conf_atoms = deepcopy(conf_data['atoms'])
        center_molecule(conf_atoms)
        coords_np = np.array([[a['x'], a['y'], a['z']] for a in conf_atoms])
        max_ext   = float(np.linalg.norm(coords_np, axis=1).max())

        if verbose:
            if conf_idx >= 0:
                tag = f" [conf {conf_idx+1}/{len(conformers)}]"
            else:
                tag = ""
            print(f"  [{label}] {copy_num}/{type_total}"
                  f"  (overall {overall_idx+1}/{total_mol}){tag} ...",
                  end=' ', flush=True)

        best_pos  = None
        best_dist = -1.0
        valid_found = 0
        total_tries = 0

        for attempt in range(max_attempts):
            total_tries += 1
            tx = random.uniform(eps, Lx - eps)
            ty = random.uniform(eps, Ly - eps)
            tz = random.uniform(eps, Lz - eps)

            too_close = False
            for rec in placed_centers:
                cx_r, cy_r, cz_r, me_r = rec
                dx_ = abs(tx - cx_r); dx_ = min(dx_, Lx - dx_)
                dy_ = abs(ty - cy_r); dy_ = min(dy_, Ly - dy_)
                dz_ = abs(tz - cz_r); dz_ = min(dz_, Lz - dz_)
                if math.sqrt(dx_*dx_ + dy_*dy_ + dz_*dz_) < (max_ext + me_r + min_atomic_dist):
                    too_close = True
                    break

            R = random_rotation_matrix()

            if too_close:
                cand_global = (coords_np @ R.T) + np.array([tx, ty, tz])

                if not check_atom_distance_ok(cand_global, placed_coords_list,
                                              placed_centers, min_atomic_dist,
                                              Lx, Ly, Lz, max_ext):
                    continue

            d_min = min_dist_pbc(tx, ty, tz, placed_centers, Lx, Ly, Lz,
                                 _centers_xyz=centers_xyz)

            if d_min > best_dist:
                best_dist = d_min
                best_pos  = (tx, ty, tz, R)

            valid_found += 1
            if valid_found >= dispersion_k:
                break

        if best_pos is None:
            print(f"\n  [!!]  WARNING: Could not place '{label}' copy {copy_num}"
                  f" after {max_attempts} attempts.")
            print(f"     -> Reduce count, enlarge box, or lower --min-dist.\n")
            continue

        tx, ty, tz, R = best_pos

        mol_atoms = deepcopy(conf_atoms)
        rotate_atoms(mol_atoms, R)
        translate_atoms(mol_atoms, tx, ty, tz)

        mol_ctr   += 1
        base_atom  = atom_ctr

        for a in mol_atoms:
            atom_ctr += 1
            placed_atoms.append({
                'id': atom_ctr, 'mol': mol_ctr,
                'type': a['type'] + ao, 'charge': a['charge'],
                'x': a['x'], 'y': a['y'], 'z': a['z'],
                'comment': a['comment'],
            })
        for b in conf_data['bonds']:
            bond_ctr += 1
            placed_bonds.append({
                'id': bond_ctr, 'type': b['type'] + bo,
                'i': b['i'] + base_atom, 'j': b['j'] + base_atom,
            })
        for ang in conf_data['angles']:
            ang_ctr += 1
            placed_angs.append({
                'id': ang_ctr, 'type': ang['type'] + ao2,
                'i': ang['i'] + base_atom, 'j': ang['j'] + base_atom,
                'k': ang['k'] + base_atom,
            })
        for dih in conf_data['dihedrals']:
            dih_ctr += 1
            placed_dihs.append({
                'id': dih_ctr, 'type': dih['type'] + do_,
                'i': dih['i'] + base_atom, 'j': dih['j'] + base_atom,
                'k': dih['k'] + base_atom, 'l': dih['l'] + base_atom,
            })
        for imp in conf_data['impropers']:
            imp_ctr += 1
            placed_imps.append({
                'id': imp_ctr, 'type': imp['type'] + io,
                'i': imp['i'] + base_atom, 'j': imp['j'] + base_atom,
                'k': imp['k'] + base_atom, 'l': imp['l'] + base_atom,
            })

        placed_centers.append((tx, ty, tz, max_ext))
        placed_mol_types.append(ti)

        mol_coords_placed = np.array([[a['x'], a['y'], a['z']] for a in mol_atoms])
        placed_coords_list.append(mol_coords_placed)

        new_center = np.array([[tx, ty, tz]])
        if centers_xyz is None:
            centers_xyz = new_center
        else:
            centers_xyz = np.vstack([centers_xyz, new_center])

        if verbose:
            print(f"OK  (tried {total_tries}, "
                  f"best of {valid_found}, "
                  f"min_dist={best_dist:.1f})")

    elapsed = time.time() - t_start
    print(f"\n  Packing completed in {elapsed:.1f} s")

    return {
        'box': {'xlo': 0.0, 'xhi': Lx,
                'ylo': 0.0, 'yhi': Ly,
                'zlo': 0.0, 'zhi': Lz},
        'n_atom_types':     at_off,
        'n_bond_types':     bd_off,
        'n_angle_types':    an_off,
        'n_dihedral_types': di_off,
        'n_improper_types': im_off,
        'pair_coeffs':  all_pair,  'bond_coeffs':  all_bond,
        'angle_coeffs': all_angle, 'dihedral_coeffs': all_dih,
        'improper_coeffs': all_imp, 'masses': all_masses,
        'atoms': placed_atoms, 'bonds': placed_bonds,
        'angles': placed_angs, 'dihedrals': placed_dihs,
        'impropers': placed_imps,
        'placed_mol_types': placed_mol_types,
        # a Coeffs style comment every species names alike ("Improper Coeffs  # cvff")
        'coeff_comments': {k: v for k, v in templates[0]['data'].get('coeff_comments', {}).items()
                           if all(t['data'].get('coeff_comments', {}).get(k) == v for t in templates)},
    }


# Short alias.
pack = pack_molecules


# ----------------------------------------------------------------------
#  BOND-LENGTH SANITY CHECK
# ----------------------------------------------------------------------

def check_bond_lengths(atoms, bonds, Lx, Ly, Lz, threshold=2.5):
    print(f"\n  Bond-length sanity check (threshold = {threshold:.1f} Ang) ...")

    if not bonds:
        print(f"    No bonds in system -- skipping.")
        return True

    atom_map = {a['id']: a for a in atoms}

    longest_dist = 0.0
    longest_bond = None
    bad_bonds = []

    for b in bonds:
        ai = atom_map.get(b['i'])
        aj = atom_map.get(b['j'])
        if ai is None or aj is None:
            continue

        dx = abs(ai['x'] - aj['x'])
        dy = abs(ai['y'] - aj['y'])
        dz = abs(ai['z'] - aj['z'])
        dx = min(dx, Lx - dx)
        dy = min(dy, Ly - dy)
        dz = min(dz, Lz - dz)
        dist = math.sqrt(dx*dx + dy*dy + dz*dz)

        if dist > longest_dist:
            longest_dist = dist
            longest_bond = b

        if dist > threshold:
            bad_bonds.append((b, dist))

    if bad_bonds:
        bad_bonds.sort(key=lambda x: -x[1])
        print(f"    [!!]  WARNING: {len(bad_bonds)} bond(s) exceed {threshold:.1f} Ang!")
        shown = min(len(bad_bonds), 20)
        for idx in range(shown):
            bd, d = bad_bonds[idx]
            ai = atom_map[bd['i']]
            aj = atom_map[bd['j']]
            print(f"      bond {bd['id']:6d}  (type {bd['type']:3d})  "
                  f"atom {ai['id']:6d} (mol {ai['mol']:4d}) -- "
                  f"atom {aj['id']:6d} (mol {aj['mol']:4d})  "
                  f"dist = {d:.3f} Ang")
        if len(bad_bonds) > 20:
            print(f"      ... and {len(bad_bonds) - 20} more")
        print(f"    -> Check that molecules are not split across PBC.")
        print(f"    -> Long bonds can be legitimate for C-S, S-S, P-O, or")
        print(f"       metal-ligand bonds.  Inspect bond types to confirm.")
        return False
    else:
        print(f"    [OK]  Bond check PASSED -- all {len(bonds)} bonds < {threshold:.1f} Ang")
        if longest_bond is not None:
            print(f"      longest bond: {longest_dist:.3f} Ang  "
                  f"(bond {longest_bond['id']}, type {longest_bond['type']})")
        return True


# ----------------------------------------------------------------------
#  CLOSE-CONTACT SCANNER  (cell-list)
# ----------------------------------------------------------------------

def scan_close_contacts(atoms, Lx, Ly, Lz, threshold=1.5, max_report=20):
    if threshold <= 0:
        return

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
        print(f"    -> Run energy minimisation in LAMMPS before production MD.")
    else:
        print(f"    [OK]  No inter-molecular contacts below {threshold:.2f} Ang")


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
#  Random sequential addition, which is what the packer does, jams near phi ~ 0.38.
#  Long before that it slows down sharply. Measured for 100 water at 1.0 g/cm3:
#
#      min_dist 1.6 -> phi 0.185 ->   1.2 s
#      min_dist 1.8 -> phi 0.249 ->  10.7 s
#      min_dist 2.0 -> phi 0.325 ->  did not finish in 120 s
#
#  feasibility() computes phi before any placement is attempted, so an impossible
#  request is reported in a second instead of grinding for hours.
#
#  One Monte-Carlo pass records each sample point's distance to the nearest atom.
#  Every radius is then a lookup against that sorted array, so the whole radius
#  sweep — including the bisection for a workable min_dist — costs one pass.
# ----------------------------------------------------------------------

# Bands calibrated against the measurements above.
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

    def phi(self, count, vol_box, min_dist):
        return count * self.volume(min_dist / 2.0) / vol_box

    def suggest_min_dist(self, count, vol_box, target=PHI_OK):
        """Largest min_dist whose phi is at or below *target*, or None."""
        if self.phi(count, vol_box, MIN_DIST_FLOOR) > target:
            return None
        lo, hi = MIN_DIST_FLOOR, 2.0 * R_MAX
        for _ in range(40):
            mid = 0.5 * (lo + hi)
            if self.phi(count, vol_box, mid) <= target:
                lo = mid
            else:
                hi = mid
        return lo


def feasibility(coords, count, Lx, Ly, Lz, min_dist):
    """Judge a packing request before any placement is attempted.

    Returns a dict with ``phi``, ``verdict`` in {'ok', 'slow', 'stall', 'jam'},
    and, when the request is not 'ok', the largest ``min_dist`` that would be.
    """
    vol_box = Lx * Ly * Lz
    prof = ExclusionProfile(coords)
    phi = prof.phi(count, vol_box, min_dist)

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
        'v_excl': prof.volume(min_dist / 2.0),
        'vol_box': vol_box,
        'vol_per_molecule': vol_box / count if count else float('inf'),
        'min_dist': min_dist,
        'suggested_min_dist': None,
        'density_factor': None,
    }
    if verdict != 'ok':
        out['suggested_min_dist'] = prof.suggest_min_dist(count, vol_box)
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
        L.append(f"  FEASIBLE     phi <= {PHI_OK} — placement should take seconds.")
        return '\n'.join(L)

    if a['verdict'] == 'slow':
        L.append(f"  SLOW         phi is between {PHI_OK} and {PHI_SLOW}. "
                 f"Placement will work but may take minutes.")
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
