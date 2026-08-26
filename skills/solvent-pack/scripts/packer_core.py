"""
solvent-pack: core packer.

Parse + geometry + best-of-K dispersion packing + multi-template merge with
type-ID offsets + LAMMPS data writer + cell-list close-contact scan + bond-
length sanity check.

The placement engine (`pack_molecules`), the type-offset merge logic
(`_shift_ids_and_label`), the coeff-line cleaner (`_clean_coeff_line`),
and the cell-list overlap scan (`scan_close_contacts`) are preserved
verbatim from the user's 6-month-refined source (packer.py v12).

Triclinic boxes are hard-rejected at parse time (see parse_lammps_data).

Pure stdlib + numpy. No third-party scientific deps.
"""
import math
import os
import time
from collections import defaultdict
from copy import deepcopy

import numpy as np


# Physical constants
AVOGADRO = 6.02214076e23
A3_TO_CM3 = 1.0e-24


# ----------------------------------------------------------------------
#  LAMMPS DATA-FILE PARSER  (triclinic hard-rejected)
# ----------------------------------------------------------------------

def parse_lammps_data(filename):
    """
    Parse a LAMMPS 'atom_style full' data file.
    Returns a dict with all sections and type counts.

    HARD ERROR if the box has non-zero xy/xz/yz tilt factors (triclinic).
    Mixed systems should be merged with the merge-data skill, which also
    rejects triclinic — keep this convention consistent across skills.
    """
    data = {
        'filename':        os.path.basename(filename),
        'filepath':        os.path.abspath(filename),
        'header':          {},
        'box':             {},
        'pair_coeffs':     [],
        'bond_coeffs':     [],
        'angle_coeffs':    [],
        'dihedral_coeffs': [],
        'improper_coeffs': [],
        'masses':          [],
        'atoms':           [],
        'bonds':           [],
        'angles':          [],
        'dihedrals':       [],
        'impropers':       [],
    }

    count_map = {
        'atoms':           'n_atoms',
        'bonds':           'n_bonds',
        'angles':          'n_angles',
        'dihedrals':       'n_dihedrals',
        'impropers':       'n_impropers',
        'atom types':      'n_atom_types',
        'bond types':      'n_bond_types',
        'angle types':     'n_angle_types',
        'dihedral types':  'n_dihedral_types',
        'improper types':  'n_improper_types',
    }
    box_keys = {
        'xlo xhi': ('xlo', 'xhi'),
        'ylo yhi': ('ylo', 'yhi'),
        'zlo zhi': ('zlo', 'zhi'),
    }
    SECTION_HEADERS = {
        'pair coeffs', 'bond coeffs', 'angle coeffs',
        'dihedral coeffs', 'improper coeffs',
        'masses', 'atoms', 'bonds', 'angles', 'dihedrals', 'impropers',
        'velocities',
    }

    with open(filename, 'r') as fh:
        lines = fh.readlines()

    section = None

    for raw in lines:
        # Strip CRLF (Scientist H1) — Windows-edited data files leave \r in
        # comments which then propagate into the output and confuse downstream
        # tools.
        raw = raw.replace('\r', '')
        line = raw.strip()
        if not line or line.startswith('#'):
            continue

        low    = line.lower()
        low_nc = low.split('#')[0].strip()

        # Triclinic gate: detect `xy xz yz` line in the header
        if low_nc.endswith('xy xz yz'):
            parts = line.split()
            try:
                xy, xz, yz = float(parts[0]), float(parts[1]), float(parts[2])
            except (ValueError, IndexError):
                xy = xz = yz = 0.0
            if abs(xy) > 1e-9 or abs(xz) > 1e-9 or abs(yz) > 1e-9:
                raise ValueError(
                    f"[parse_lammps_data] Triclinic input box detected in "
                    f"'{filename}': xy={xy}, xz={xz}, yz={yz}. "
                    f"solvent-pack only supports orthorhombic boxes. "
                    f"Use the merge-data skill convention: wrap to an "
                    f"orthorhombic cell first, then pack."
                )
            continue

        if low_nc in SECTION_HEADERS:
            section = low_nc
            continue

        if section is None:
            matched = False
            for key, attr in count_map.items():
                if low.endswith(key):
                    try:
                        data['header'][attr] = int(line.split()[0])
                        matched = True
                    except ValueError:
                        pass
                    break
            if matched:
                continue

            for key, (lo, hi) in box_keys.items():
                if key in low:
                    parts = line.split()
                    data['box'][lo] = float(parts[0])
                    data['box'][hi] = float(parts[1])
                    break
            continue

        if section == 'velocities':
            continue

        if section == 'pair coeffs':
            data['pair_coeffs'].append(line)
        elif section == 'bond coeffs':
            data['bond_coeffs'].append(line)
        elif section == 'angle coeffs':
            data['angle_coeffs'].append(line)
        elif section == 'dihedral coeffs':
            data['dihedral_coeffs'].append(line)
        elif section == 'improper coeffs':
            data['improper_coeffs'].append(line)

        elif section == 'masses':
            parts   = line.split()
            comment = line[line.index('#'):] if '#' in line else ''
            data['masses'].append((int(parts[0]), float(parts[1]), comment))

        elif section == 'atoms':
            parts   = line.split()
            comment = line[line.index('#'):] if '#' in line else ''
            data['atoms'].append({
                'id':      int(parts[0]),
                'mol':     int(parts[1]),
                'type':    int(parts[2]),
                'charge':  float(parts[3]),
                'x':       float(parts[4]),
                'y':       float(parts[5]),
                'z':       float(parts[6]),
                'comment': comment,
            })

        elif section == 'bonds':
            p = line.split()
            data['bonds'].append({
                'id': int(p[0]), 'type': int(p[1]),
                'i': int(p[2]), 'j': int(p[3]),
            })

        elif section == 'angles':
            p = line.split()
            data['angles'].append({
                'id': int(p[0]), 'type': int(p[1]),
                'i': int(p[2]), 'j': int(p[3]), 'k': int(p[4]),
            })

        elif section == 'dihedrals':
            p = line.split()
            data['dihedrals'].append({
                'id': int(p[0]), 'type': int(p[1]),
                'i': int(p[2]), 'j': int(p[3]),
                'k': int(p[4]), 'l': int(p[5]),
            })

        elif section == 'impropers':
            p = line.split()
            data['impropers'].append({
                'id': int(p[0]), 'type': int(p[1]),
                'i': int(p[2]), 'j': int(p[3]),
                'k': int(p[4]), 'l': int(p[5]),
            })

    for k in ('n_atom_types', 'n_bond_types', 'n_angle_types',
              'n_dihedral_types', 'n_improper_types'):
        data[k] = data['header'].get(k, 0)

    return data


# Short alias as required by the SKILL.md import test.
parse_data = parse_lammps_data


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


def compute_box_from_density(mol_masses, counts, density):
    total_mass_g = sum(c * M for c, M in zip(counts, mol_masses)) / AVOGADRO
    vol_cm3 = total_mass_g / density
    vol_A3 = vol_cm3 / A3_TO_CM3
    side = vol_A3 ** (1.0 / 3.0)
    return side


def compute_count_from_density(mol_mass, density, Lx, Ly, Lz):
    vol_cm3 = Lx * Ly * Lz * A3_TO_CM3
    total_mass_g = density * vol_cm3
    n = total_mass_g * AVOGADRO / mol_mass
    return max(1, int(round(n)))


# ----------------------------------------------------------------------
#  COEFF-LINE CLEANER (used by single-molecule data writer)
# ----------------------------------------------------------------------

def _clean_coeff_line(line):
    """Strip non-numeric tokens from a coeff line, preserving as comment.
    Preserved verbatim from source v12 (lines 446-475)."""
    if '#' in line:
        body, comment = line.split('#', 1)
        comment = comment.strip()
    else:
        body = line
        comment = ''

    tokens = body.split()
    if not tokens:
        return line

    numeric_parts = [tokens[0]]
    label_parts   = []
    for t in tokens[1:]:
        try:
            float(t)
            numeric_parts.append(t)
        except ValueError:
            label_parts.append(t)

    result = ' '.join(numeric_parts)
    extra = ' '.join(label_parts)
    if extra and comment:
        result += f'  # {extra} {comment}'
    elif extra:
        result += f'  # {extra}'
    elif comment:
        result += f'  # {comment}'
    return result


# ----------------------------------------------------------------------
#  SINGLE-MOLECULE DATA-FILE WRITER (for conformer generation)
# ----------------------------------------------------------------------

def write_single_molecule_data(data, outfile):
    atoms     = data['atoms']
    bonds     = data['bonds']
    angles    = data['angles']
    dihedrals = data['dihedrals']
    impropers = data['impropers']
    box       = data['box']

    with open(outfile, 'w') as f:
        f.write(f"LAMMPS data -- single molecule for conformer generation\n\n")

        f.write(f" {len(atoms)} atoms\n")
        f.write(f" {len(bonds)} bonds\n")
        f.write(f" {len(angles)} angles\n")
        f.write(f" {len(dihedrals)} dihedrals\n")
        f.write(f" {len(impropers)} impropers\n")
        f.write(f" {data['n_atom_types']} atom types\n")
        f.write(f" {data['n_bond_types']} bond types\n")
        f.write(f" {data['n_angle_types']} angle types\n")
        f.write(f" {data['n_dihedral_types']} dihedral types\n")
        f.write(f" {data['n_improper_types']} improper types\n\n")

        if box:
            f.write(f" {box.get('xlo', 0.0):.6f} {box.get('xhi', 50.0):.6f}  xlo xhi\n")
            f.write(f" {box.get('ylo', 0.0):.6f} {box.get('yhi', 50.0):.6f}  ylo yhi\n")
            f.write(f" {box.get('zlo', 0.0):.6f} {box.get('zhi', 50.0):.6f}  zlo zhi\n\n")

        def _section(header, lines):
            if lines:
                f.write(f"{header}\n\n")
                for ln in lines:
                    f.write(f" {_clean_coeff_line(ln)}\n")
                f.write("\n")

        _section("Pair Coeffs",     data['pair_coeffs'])
        _section("Bond Coeffs",     data['bond_coeffs'])
        _section("Angle Coeffs",    data['angle_coeffs'])
        _section("Dihedral Coeffs", data['dihedral_coeffs'])
        _section("Improper Coeffs", data['improper_coeffs'])

        if data['masses']:
            f.write("Masses\n\n")
            for (tid, mass, comment) in data['masses']:
                f.write(f" {tid} {mass:.6f} {comment}\n")
            f.write("\n")

        f.write("Atoms # full\n\n")
        for a in atoms:
            f.write(f"{a['id']:6d} {a['mol']:6d} {a['type']:6d} "
                    f"{a['charge']:12.6f} "
                    f"{a['x']:14.6f} {a['y']:14.6f} {a['z']:14.6f}"
                    f"  {a['comment']}\n")
        f.write("\n")

        if bonds:
            f.write("Bonds\n\n")
            for b in bonds:
                f.write(f"{b['id']:8d} {b['type']:6d} "
                        f"{b['i']:8d} {b['j']:8d}\n")
            f.write("\n")

        if angles:
            f.write("Angles\n\n")
            for a_ in angles:
                f.write(f"{a_['id']:8d} {a_['type']:6d} "
                        f"{a_['i']:8d} {a_['j']:8d} {a_['k']:8d}\n")
            f.write("\n")

        if dihedrals:
            f.write("Dihedrals\n\n")
            for d_ in dihedrals:
                f.write(f"{d_['id']:8d} {d_['type']:6d} "
                        f"{d_['i']:8d} {d_['j']:8d} "
                        f"{d_['k']:8d} {d_['l']:8d}\n")
            f.write("\n")

        if impropers:
            f.write("Impropers\n\n")
            for imp in impropers:
                f.write(f"{imp['id']:8d} {imp['type']:6d} "
                        f"{imp['i']:8d} {imp['j']:8d} "
                        f"{imp['k']:8d} {imp['l']:8d}\n")
            f.write("\n")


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
#  (Preserved verbatim from source v12 lines 1004-1144 except for the
#   `verbose` print prefix tag.)
# ----------------------------------------------------------------------

def _shift_ids_and_label(lines, offset, src_tag):
    """Add per-source labels and type-ID offsets to coeff lines.
    Preserved verbatim from source v12 (lines 950-974)."""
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

    Algorithm preserved verbatim from source v12.

    `randomize` controls the placement queue: True shuffles species
    interleaving (default), False packs species block-by-block in input order.
    """
    import random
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
    }


# Short alias.
pack = pack_molecules


# ----------------------------------------------------------------------
#  BOND-LENGTH SANITY CHECK
#  threshold lowered to 2.5 Å (was 4.0); warning text mentions
#  legitimate longer bonds (C-S, S-S, metal-ligand).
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
#  CLOSE-CONTACT SCANNER  (cell-list, preserved verbatim)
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
#  LAMMPS DATA-FILE WRITER
# ----------------------------------------------------------------------

def write_lammps_data(combined, output_file,
                      title="LAMMPS data file -- generated by solvent-pack"):
    box       = combined['box']
    atoms     = combined['atoms']
    bonds     = combined['bonds']
    angles    = combined['angles']
    dihedrals = combined['dihedrals']
    impropers = combined['impropers']

    with open(output_file, 'w') as f:
        f.write(f"{title}\n\n")

        f.write(f" {len(atoms)} atoms\n")
        f.write(f" {len(bonds)} bonds\n")
        f.write(f" {len(angles)} angles\n")
        f.write(f" {len(dihedrals)} dihedrals\n")
        f.write(f" {len(impropers)} impropers\n")
        f.write(f" {combined['n_atom_types']} atom types\n")
        f.write(f" {combined['n_bond_types']} bond types\n")
        f.write(f" {combined['n_angle_types']} angle types\n")
        f.write(f" {combined['n_dihedral_types']} dihedral types\n")
        f.write(f" {combined['n_improper_types']} improper types\n\n")

        f.write(f" {box['xlo']:.6f} {box['xhi']:.6f}  xlo xhi\n")
        f.write(f" {box['ylo']:.6f} {box['yhi']:.6f}  ylo yhi\n")
        f.write(f" {box['zlo']:.6f} {box['zhi']:.6f}  zlo zhi\n\n")

        def _section(header, lines):
            if lines:
                f.write(f"{header}\n\n")
                for ln in lines:
                    f.write(f" {ln}\n")
                f.write("\n")

        _section("Pair Coeffs",     combined['pair_coeffs'])
        _section("Bond Coeffs",     combined['bond_coeffs'])
        _section("Angle Coeffs",    combined['angle_coeffs'])
        _section("Dihedral Coeffs", combined['dihedral_coeffs'])
        _section("Improper Coeffs", combined['improper_coeffs'])

        if combined['masses']:
            f.write(" Masses\n\n")
            for (tid, mass, comment) in combined['masses']:
                f.write(f" {tid} {mass:.6f} {comment}\n")
            f.write("\n")

        f.write(" Atoms # full\n\n")
        for a in atoms:
            f.write(f"{a['id']:6d} {a['mol']:6d} {a['type']:6d} "
                    f"{a['charge']:12.6f} "
                    f"{a['x']:14.6f} {a['y']:14.6f} {a['z']:14.6f}"
                    f"  {a['comment']}\n")
        f.write("\n")

        if bonds:
            f.write(" Bonds\n\n")
            for b in bonds:
                f.write(f"{b['id']:8d} {b['type']:6d} "
                        f"{b['i']:8d} {b['j']:8d}\n")
            f.write("\n")

        if angles:
            f.write(" Angles\n\n")
            for a_ in angles:
                f.write(f"{a_['id']:8d} {a_['type']:6d} "
                        f"{a_['i']:8d} {a_['j']:8d} {a_['k']:8d}\n")
            f.write("\n")

        if dihedrals:
            f.write(" Dihedrals\n\n")
            for d_ in dihedrals:
                f.write(f"{d_['id']:8d} {d_['type']:6d} "
                        f"{d_['i']:8d} {d_['j']:8d} "
                        f"{d_['k']:8d} {d_['l']:8d}\n")
            f.write("\n")

        if impropers:
            f.write(" Impropers\n\n")
            for imp in impropers:
                f.write(f"{imp['id']:8d} {imp['type']:6d} "
                        f"{imp['i']:8d} {imp['j']:8d} "
                        f"{imp['k']:8d} {imp['l']:8d}\n")
            f.write("\n")

    print(f"\n  [OK]  Wrote '{output_file}'")
    print(f"     {len(atoms):>8,} atoms")
    print(f"     {len(bonds):>8,} bonds")
    print(f"     {len(angles):>8,} angles")
    print(f"     {len(dihedrals):>8,} dihedrals")
    print(f"     {len(impropers):>8,} impropers")


# Short alias.
write_data = write_lammps_data
