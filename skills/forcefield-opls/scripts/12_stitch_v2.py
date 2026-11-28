#!/usr/bin/env python3
"""
12_stitch_v2.py — assemble a whole-molecule LAMMPS data file from
multiple fragment LigParGen outputs (complementary-cuts scheme).

Logic:
  - Reference topology (atoms/bonds/angles/dihedrals/impropers INSTANCES)
    comes from a reference .lmp (either the whole-molecule .lmp if we
    have it for regression testing, or from VMD run on original mol2
    for a universal pipeline).
  - Each fragment has: raw LigParGen .lmp + fragment_info.json
    (atom_map new_id → (orig_id, is_cap, dist_from_cap))
  - For each instance in reference, find fragment(s) where ALL involved
    atoms have dist_from_cap > R (trusted zone).
  - Extract coefficients from first eligible fragment; verify other
    eligible fragments agree.
  - Compress identical-coefficient instances into type classes.
  - Write output .lmp.

Usage:
  12_stitch_v2.py \
      --reference <whole.lmp OR original.mol2> \
      --frag name=lmp_path:info_json_path [--frag ...] \
      --R <int> \
      --output <out.lmp> \
      [--tolerance 1e-6]
"""
import sys
import os
import json
import argparse
import re
from collections import defaultdict, OrderedDict


# ----------------------- .lmp parsing ------------------------

def parse_lmp_full(path):
    """Return dict with header counts, atoms, bonds/angles/dihedrals/impropers
    with type ids, and all coefficient sections as type_id → list of coef tokens."""
    lines = open(path).readlines()
    out = {'atoms': {}, 'masses': {}, 'type_comments': {},
           'pair_coeffs': {}, 'bond_coeffs': {}, 'angle_coeffs': {},
           'dihedral_coeffs': {}, 'improper_coeffs': {},
           'bonds': [], 'angles': [], 'dihedrals': [], 'impropers': [],
           'box': None}
    # Parse box dimensions from header
    box = {}
    for line in lines:
        for k in ('xlo xhi', 'ylo yhi', 'zlo zhi'):
            if k in line:
                p = line.split()
                box[k.split()[0]] = float(p[0])
                box[k.split()[1]] = float(p[1])
    if len(box) == 6:
        out['box'] = box

    def parse_section_header(name):
        for i, l in enumerate(lines):
            s = l.strip()
            if s == name or s.startswith(name + ' '):
                j = i + 1
                while j < len(lines) and lines[j].strip() == '':
                    j += 1
                return j
        return None

    def read_numeric_block(j, parse_fn):
        while j < len(lines):
            s = lines[j].strip()
            if not s:
                break
            if not s[0].isdigit() and not s[0] in '-+':
                break
            parse_fn(s)
            j += 1
        return j

    # Masses
    j = parse_section_header('Masses')
    if j is not None:
        def mparse(s):
            m = re.match(r'(\d+)\s+([\d.eE+-]+)(?:\s*#\s*(\S+))?', s)
            if m:
                tid = int(m.group(1))
                out['masses'][tid] = float(m.group(2))
                if m.group(3):
                    out['type_comments'].setdefault('atom', {})[tid] = m.group(3)
        read_numeric_block(j, mparse)

    # Coefficient sections
    coeff_map = [('Pair Coeffs', 'pair_coeffs', 'atom'),
                 ('Bond Coeffs', 'bond_coeffs', 'bond'),
                 ('Angle Coeffs', 'angle_coeffs', 'angle'),
                 ('Dihedral Coeffs', 'dihedral_coeffs', 'dihedral'),
                 ('Improper Coeffs', 'improper_coeffs', 'improper')]
    for sec, key, kind in coeff_map:
        j = parse_section_header(sec)
        if j is None:
            continue

        def mkparse(key=key, kind=kind):
            def pp(s):
                m = re.match(r'(\d+)\s+(.+?)(?:\s*#\s*(.+))?$', s)
                if m:
                    tid = int(m.group(1))
                    coefs = tuple(m.group(2).split())
                    out[key][tid] = coefs
                    if m.group(3):
                        nm = tuple(m.group(3).strip().split('-'))
                        out['type_comments'].setdefault(kind, {})[tid] = nm
            return pp
        read_numeric_block(j, mkparse())

    # Atoms
    j = parse_section_header('Atoms')
    if j is not None:
        def aparse(s):
            p = s.split()
            if len(p) >= 7:
                out['atoms'][int(p[0])] = {
                    'mol': int(p[1]), 'type': int(p[2]),
                    'q': float(p[3]), 'x': float(p[4]),
                    'y': float(p[5]), 'z': float(p[6]),
                }
        read_numeric_block(j, aparse)

    # Bonds/Angles/Dihedrals/Impropers (instance lists)
    for sec, key, ncols in [('Bonds', 'bonds', 3), ('Angles', 'angles', 4),
                            ('Dihedrals', 'dihedrals', 5),
                            ('Impropers', 'impropers', 5)]:
        j = parse_section_header(sec)
        if j is None:
            continue

        def mkparse(key=key, ncols=ncols):
            def pp(s):
                p = s.split()
                if len(p) >= ncols + 1:
                    # skip row_id (p[0]), keep (tid, atom_ids...)
                    out[key].append(tuple(int(x) for x in p[1:ncols + 1]))
            return pp
        read_numeric_block(j, mkparse())

    return out


# ----------------------- canonicalization for matching ------------------------

def canon_bond(t): return tuple(sorted(t))
def canon_angle(t):
    a, b, c = t
    lo, hi = (a, c) if a <= c else (c, a)
    return (lo, b, hi)
def canon_dih(t):
    r = tuple(reversed(t))
    return t if t <= r else r
def canon_imp(t): return tuple(sorted(t))


# ----------------------- trusted-zone logic ------------------------

def load_fragment(frag_name, lmp_path, info_path):
    lmp = parse_lmp_full(lmp_path)
    info = json.load(open(info_path))
    # atom_map: fragment new_id (as int) → (orig_id, is_cap, dist_from_cap)
    atom_map = {}
    for k, v in info['atom_map'].items():
        atom_map[int(k)] = v
    # orig_id → (new_id, dist_from_cap), skipping caps
    orig_to_new = {}
    for new_id, (orig_id, is_cap, dist) in atom_map.items():
        if is_cap or orig_id is None:
            continue
        orig_to_new[int(orig_id)] = (new_id, int(dist))
    return {'name': frag_name, 'lmp': lmp, 'info': info,
            'orig_to_new': orig_to_new, 'atom_map': atom_map}


def instance_trusted(orig_atom_ids, frag, R):
    """Return (eligible, new_atom_ids_in_frag) if ALL orig atoms are in
    frag's trusted zone (dist_from_cap > R). Else (False, None)."""
    new_ids = []
    for oid in orig_atom_ids:
        if oid not in frag['orig_to_new']:
            return False, None
        new_id, dist = frag['orig_to_new'][oid]
        if dist <= R:
            return False, None
        new_ids.append(new_id)
    return True, tuple(new_ids)


# ----------------------- coefficient extraction ------------------------

def atom_coeffs(frag, new_id):
    """Return (mass, pair_coef_tuple) for a fragment atom."""
    atom = frag['lmp']['atoms'][new_id]
    type_id = atom['type']
    mass = frag['lmp']['masses'].get(type_id)
    pair = frag['lmp']['pair_coeffs'].get(type_id)
    return mass, pair


def find_bond_coef(frag, new_a, new_b):
    """Find the Bond Coeff in frag for the instance involving new_a, new_b."""
    for row in frag['lmp']['bonds']:
        tid, a, b = row
        if {a, b} == {new_a, new_b}:
            return frag['lmp']['bond_coeffs'].get(tid)
    return None


def find_angle_coef(frag, new_a, new_b, new_c):
    for row in frag['lmp']['angles']:
        tid, a, b, c = row
        if b == new_b and {a, c} == {new_a, new_c}:
            return frag['lmp']['angle_coeffs'].get(tid)
    return None


def find_dihedral_coef(frag, new_a, new_b, new_c, new_d):
    for row in frag['lmp']['dihedrals']:
        tid, a, b, c, d = row
        if (a, b, c, d) == (new_a, new_b, new_c, new_d) or \
           (a, b, c, d) == (new_d, new_c, new_b, new_a):
            return frag['lmp']['dihedral_coeffs'].get(tid)
    return None


def find_improper_coef(frag, new_a, new_b, new_c, new_d):
    target = sorted((new_a, new_b, new_c, new_d))
    for row in frag['lmp']['impropers']:
        tid, a, b, c, d = row
        if sorted((a, b, c, d)) == target:
            return frag['lmp']['improper_coeffs'].get(tid)
    return None


# ----------------------- stitch ------------------------

def tuples_equal(a, b, tol=1e-6):
    if a is None or b is None:
        return a == b
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        try:
            if abs(float(x) - float(y)) > tol:
                return False
        except (ValueError, TypeError):
            if x != y:
                return False
    return True


def _frag_dist_of_atoms(frag, orig_atom_ids):
    """For each orig_id, return dist_from_cap in this fragment.
    Returns min over all caps, or +inf if not in frag."""
    dists = []
    for oid in orig_atom_ids:
        if oid not in frag['orig_to_new']:
            return None  # atom not in this fragment
        _, d = frag['orig_to_new'][oid]
        dists.append(d)
    return min(dists) if dists else None


def stitch(reference, fragments, R, tolerance=1e-6, best_available=False):
    """For each instance in reference, find eligible fragments, extract coeffs,
    verify consistency. Return dict of assembled coefficients + instance lists.

    If best_available=True, pick the fragment with max dist_from_cap for each
    instance (no abort on 'no trusted fragment'). Contamination at near-cap
    atoms is accepted. Inconsistency still flagged if trusted fragments
    disagree."""
    result = {
        'atom_instances': {},   # orig_id → (mass, pair_coef_tuple)
        'bond_instances': {},   # canon(orig_a, orig_b) → coef_tuple
        'angle_instances': {},
        'dihedral_instances': {},
        'improper_instances': {},
        'miss_counts': {'atom': 0, 'bond': 0, 'angle': 0,
                        'dihedral': 0, 'improper': 0},
        'inconsistency_counts': {'atom': 0, 'bond': 0, 'angle': 0,
                                 'dihedral': 0, 'improper': 0},
        'missing_instances': {'atom': [], 'bond': [], 'angle': [],
                              'dihedral': [], 'improper': []},
        'charges': {},
        'inconsistencies': {'atom': [], 'bond': [], 'angle': [],
                            'dihedral': [], 'improper': []},
    }

    # Atoms
    for orig_id in sorted(reference['atoms'].keys()):
        candidates = []
        # Strict (trusted-zone) candidates
        for frag in fragments:
            ok, new_ids = instance_trusted((orig_id,), frag, R)
            if ok:
                mass, pair = atom_coeffs(frag, new_ids[0])
                candidates.append((frag['name'], mass, pair, frag))
        # Best-available fallback
        if not candidates and best_available:
            best_d = -1; best = None
            for frag in fragments:
                d = _frag_dist_of_atoms(frag, (orig_id,))
                if d is None:
                    continue
                if d > best_d:
                    best_d = d
                    new_ids = (frag['orig_to_new'][orig_id][0],)
                    mass, pair = atom_coeffs(frag, new_ids[0])
                    best = (frag['name'], mass, pair, frag)
            if best is not None:
                candidates.append(best)
                # Track as "contamination" — this atom lived in the near-cap zone
                result.setdefault('near_cap_atoms', []).append(orig_id)
        if not candidates:
            result['miss_counts']['atom'] += 1
            result['missing_instances']['atom'].append(orig_id)
            continue
        # Consistency check (only across strict-trusted candidates).
        # On inconsistency: pick the candidate whose atom is deepest in its
        # trusted zone (wider chemical context).
        all_agree = all((tuples_equal((candidates[0][1],), (c[1],), tolerance)
                         and tuples_equal(candidates[0][2], c[2], tolerance))
                        for c in candidates[1:])
        if not all_agree:
            def score(tup):
                frag = tup[3]
                d = _frag_dist_of_atoms(frag, (orig_id,))
                return d if d is not None else 0
            candidates.sort(key=lambda t: -score(t))
            result['inconsistency_counts']['atom'] += 1
            result['inconsistencies']['atom'].append(
                (orig_id, candidates[0][:3], candidates[1][:3]))
        chosen = candidates[0]
        result['atom_instances'][orig_id] = (chosen[1], chosen[2])
        # Transfer per-atom charge from the chosen fragment (fixes all-zero
        # charges in final .lmp; VMD skeleton has no charges).
        new_id = chosen[3]['orig_to_new'][orig_id][0]
        result['charges'][orig_id] = chosen[3]['lmp']['atoms'][new_id]['q']

    # Helper to process bonded instances
    def process_instances(kind, ref_list, canon_fn, find_fn, tuple_size):
        for row in ref_list:
            orig_ids = row[1:1 + tuple_size]
            key = canon_fn(orig_ids)
            candidates = []
            for frag in fragments:
                ok, new_ids = instance_trusted(orig_ids, frag, R)
                if not ok:
                    continue
                coef = find_fn(frag, *new_ids)
                if coef is not None:
                    candidates.append((frag['name'], coef))
            # Best-available fallback
            if not candidates and best_available:
                best_d = -1; best = None
                for frag in fragments:
                    d = _frag_dist_of_atoms(frag, orig_ids)
                    if d is None:
                        continue
                    new_ids_ba = tuple(frag['orig_to_new'][oid][0] for oid in orig_ids)
                    coef = find_fn(frag, *new_ids_ba)
                    if coef is None:
                        continue
                    if d > best_d:
                        best_d = d
                        best = (frag['name'], coef)
                if best is not None:
                    candidates.append(best)
                    result.setdefault(f'near_cap_{kind}s', []).append(orig_ids)
            if not candidates:
                result['miss_counts'][kind] += 1
                result['missing_instances'][kind].append(orig_ids)
                continue
            # Resolve: if all candidates agree → easy. Else pick the one whose
            # involved atoms are deepest in the fragment's trusted zone (min-dist-
            # from-cap highest). For cut-adjacent terms this reliably prefers the
            # bridge fragment (wider chemical context) over the keep fragment
            # (narrow context, cap nearby). Inconsistency is still RECORDED, but
            # not blocking.
            all_agree = all(tuples_equal(candidates[0][1], c[1], tolerance)
                            for c in candidates[1:])
            if not all_agree:
                # Two-key ranking:
                # Primary: prefer NON-ZERO coefficients over all-zero. A
                #   fragment with all-zero coeffs for a biaryl dihedral means
                #   LigParGen never assigned the torsion in that fragment's
                #   context; the non-zero candidate carries the real physics.
                # Secondary: deepest min-dist-from-cap (wider chemical context,
                #   typically the bridge fragment).
                def is_all_zero(coef):
                    # For nharmonic dihedral the first slot is the style integer
                    # (e.g. '4'); skip it. For other kinds all slots are params.
                    tail = coef[1:] if kind == 'dihedral' else coef
                    try:
                        return all(abs(float(v)) < 1e-10 for v in tail)
                    except (ValueError, TypeError):
                        return False
                def score(name):
                    frag = next(f for f in fragments if f['name'] == name)
                    d = _frag_dist_of_atoms(frag, orig_ids)
                    return d if d is not None else 0
                candidates.sort(key=lambda c: (is_all_zero(c[1]), -score(c[0])))
                result['inconsistency_counts'][kind] += 1
                result['inconsistencies'][kind].append(
                    (orig_ids, candidates[0], candidates[1]))
            chosen = candidates[0]
            result[f'{kind}_instances'][key] = chosen[1]

    process_instances('bond', reference['bonds'], canon_bond,
                      find_bond_coef, 2)
    process_instances('angle', reference['angles'], canon_angle,
                      find_angle_coef, 3)
    process_instances('dihedral', reference['dihedrals'], canon_dih,
                      find_dihedral_coef, 4)
    process_instances('improper', reference['impropers'], canon_imp,
                      find_improper_coef, 4)

    return result


# ----------------------- writer ------------------------

def compress_and_write(reference, assembled, output_path, fragments=None):
    if fragments is None:
        fragments = []
    """Given per-instance coefficients, compress to types and write LAMMPS data."""
    # Atoms: group by (mass, pair_coef_tuple)
    atom_type_of = {}
    type_to_atoms = {}
    atom_type_specs = OrderedDict()   # (mass, pair) → new_tid
    for oid, (mass, pair) in assembled['atom_instances'].items():
        key = (mass, pair)
        if key not in atom_type_specs:
            atom_type_specs[key] = len(atom_type_specs) + 1
        atom_type_of[oid] = atom_type_specs[key]

    # Inherit chem-env type names from fragments for Pair Coeffs comments.
    # Scan all fragments; for each (mass, pair) key, record the name used
    # by the fragment that has that combo. Used later when writing Pair Coeffs
    # comments so the final .lmp is readable and downstream tools (e.g.
    # 13_write_named_mol2.py) can produce a named mol2.
    type_name_by_key = {}
    for frag in fragments:
        lmp = frag['lmp']
        pair_names = lmp.get('type_comments', {}).get('atom', {})
        for ftid, name in pair_names.items():
            mass = lmp['masses'].get(ftid)
            pair = lmp['pair_coeffs'].get(ftid)
            if mass is None or pair is None:
                continue
            key = (mass, pair)
            # First-seen wins for stability (deterministic given frag order).
            if key not in type_name_by_key:
                type_name_by_key[key] = name

    # Bonds: group by coef_tuple + atom-type-tuple (canonical)
    def type_group(orig_ids, coef):
        atype_tuple = tuple(atom_type_of[oid] for oid in orig_ids)
        return (tuple(coef), atype_tuple)
    bond_type_specs = OrderedDict()
    angle_type_specs = OrderedDict()
    dihedral_type_specs = OrderedDict()
    improper_type_specs = OrderedDict()

    def register_type(specs, coef, type_tuple):
        key = (tuple(coef), type_tuple)
        if key not in specs:
            specs[key] = len(specs) + 1
        return specs[key]

    # Reproduce ordered reference instance lists, but using our types
    out_bonds, out_angles, out_dih, out_imp = [], [], [], []
    for row in reference['bonds']:
        _, a, b = row
        coef = assembled['bond_instances'].get(canon_bond((a, b)))
        if coef is None:
            continue
        tt = tuple(sorted((atom_type_of[a], atom_type_of[b])))
        tid = register_type(bond_type_specs, coef, tt)
        out_bonds.append((tid, a, b))

    for row in reference['angles']:
        _, a, b, c = row
        coef = assembled['angle_instances'].get(canon_angle((a, b, c)))
        if coef is None:
            continue
        outer = tuple(sorted((atom_type_of[a], atom_type_of[c])))
        tt = (outer[0], atom_type_of[b], outer[1])
        tid = register_type(angle_type_specs, coef, tt)
        out_angles.append((tid, a, b, c))

    for row in reference['dihedrals']:
        _, a, b, c, d = row
        coef = assembled['dihedral_instances'].get(canon_dih((a, b, c, d)))
        if coef is None:
            continue
        t = (atom_type_of[a], atom_type_of[b], atom_type_of[c], atom_type_of[d])
        r = tuple(reversed(t))
        tt = t if t <= r else r
        tid = register_type(dihedral_type_specs, coef, tt)
        out_dih.append((tid, a, b, c, d))

    for row in reference['impropers']:
        _, a, b, c, d = row
        coef = assembled['improper_instances'].get(canon_imp((a, b, c, d)))
        if coef is None:
            continue
        tt = tuple(sorted((atom_type_of[a], atom_type_of[b],
                           atom_type_of[c], atom_type_of[d])))
        tid = register_type(improper_type_specs, coef, tt)
        out_imp.append((tid, a, b, c, d))

    # Write
    N = len(reference['atoms'])
    with open(output_path, 'w') as f:
        f.write("LAMMPS data file generated by 12_stitch_v2.py\n\n")
        f.write(f" {N} atoms\n")
        f.write(f" {len(out_bonds)} bonds\n")
        f.write(f" {len(out_angles)} angles\n")
        f.write(f" {len(out_dih)} dihedrals\n")
        f.write(f" {len(out_imp)} impropers\n\n")
        f.write(f" {len(atom_type_specs)} atom types\n")
        f.write(f" {len(bond_type_specs)} bond types\n")
        f.write(f" {len(angle_type_specs)} angle types\n")
        f.write(f" {len(dihedral_type_specs)} dihedral types\n")
        f.write(f" {len(improper_type_specs)} improper types\n\n")
        # box: inherit from reference skeleton if available (so both whole
        # and fragmented paths use the same VMD-supplied box — keeps SP
        # vdW/Coul identical regardless of which path produced the file).
        ref_box = reference.get('box')
        if ref_box:
            f.write(f" {ref_box['xlo']:.6f} {ref_box['xhi']:.6f} xlo xhi\n")
            f.write(f" {ref_box['ylo']:.6f} {ref_box['yhi']:.6f} ylo yhi\n")
            f.write(f" {ref_box['zlo']:.6f} {ref_box['zhi']:.6f} zlo zhi\n\n")
        else:
            xs = [a['x'] for a in reference['atoms'].values()]
            ys = [a['y'] for a in reference['atoms'].values()]
            zs = [a['z'] for a in reference['atoms'].values()]
            f.write(f" {min(xs)-5:.6f} {max(xs)+5:.6f} xlo xhi\n")
            f.write(f" {min(ys)-5:.6f} {max(ys)+5:.6f} ylo yhi\n")
            f.write(f" {min(zs)-5:.6f} {max(zs)+5:.6f} zlo zhi\n\n")

        # Masses
        f.write("Masses\n\n")
        for (mass, pair), tid in atom_type_specs.items():
            f.write(f" {tid} {mass}\n")
        f.write("\n")

        # Build atom_type_id → chem-env name lookup for all bonded coeff
        # comments (symmetric with the whole-path 11_apply_ff output).
        def _name_of(key):
            v = type_name_by_key.get(key)
            if isinstance(v, (list, tuple)):
                return '-'.join(v)
            return v or ''
        atom_tid_to_name = {}
        for (mass, pair), tid in atom_type_specs.items():
            atom_tid_to_name[tid] = _name_of((mass, pair)) or f'T{tid}'

        def _names_tuple(tt):
            return '-'.join(atom_tid_to_name.get(t, f'T{t}') for t in tt)

        # Pair Coeffs
        f.write("Pair Coeffs\n\n")
        for (mass, pair), tid in atom_type_specs.items():
            coef_str = ' '.join(pair) if pair else '0.0 0.0'
            name = atom_tid_to_name.get(tid, '')
            tail = f'  # {name}' if name else ''
            f.write(f" {tid} {coef_str}{tail}\n")
        f.write("\n")

        # Bond Coeffs
        f.write("Bond Coeffs\n\n")
        for (coef, tt), tid in bond_type_specs.items():
            f.write(f" {tid} {' '.join(coef)} # {_names_tuple(tt)}\n")
        f.write("\n")

        # Angle Coeffs
        f.write("Angle Coeffs\n\n")
        for (coef, tt), tid in angle_type_specs.items():
            f.write(f" {tid} {' '.join(coef)} # {_names_tuple(tt)}\n")
        f.write("\n")

        # Dihedral Coeffs
        f.write("Dihedral Coeffs\n\n")
        for (coef, tt), tid in dihedral_type_specs.items():
            f.write(f" {tid} {' '.join(coef)} # {_names_tuple(tt)}\n")
        f.write("\n")

        # Improper Coeffs (cvff: d and n must be integers)
        f.write("Improper Coeffs\n\n")
        for (coef, tt), tid in improper_type_specs.items():
            try:
                c = [coef[0], str(int(float(coef[1]))), str(int(float(coef[2])))]
            except (ValueError, IndexError):
                c = list(coef)
            f.write(f" {tid} {' '.join(c)} # {_names_tuple(tt)}\n")
        f.write("\n")

        # Atoms — use charges transferred from fragment LigParGen output.
        # VMD skeleton has q=0 for all atoms; without this override the final
        # file would have zero electrostatics.
        f.write("Atoms # full\n\n")
        charges = assembled.get('charges', {})
        for oid in sorted(reference['atoms'].keys()):
            a = reference['atoms'][oid]
            q = charges.get(oid, a['q'])
            f.write(f" {oid} {a['mol']} {atom_type_of[oid]} "
                    f"{q:.6f} {a['x']:.6f} {a['y']:.6f} {a['z']:.6f}\n")
        f.write("\n")

        # Bonds/Angles/Dihedrals/Impropers
        f.write("Bonds\n\n")
        for i, (tid, a, b) in enumerate(out_bonds, 1):
            f.write(f" {i} {tid} {a} {b}\n")
        f.write("\n")

        f.write("Angles\n\n")
        for i, (tid, a, b, c) in enumerate(out_angles, 1):
            f.write(f" {i} {tid} {a} {b} {c}\n")
        f.write("\n")

        f.write("Dihedrals\n\n")
        for i, (tid, a, b, c, d) in enumerate(out_dih, 1):
            f.write(f" {i} {tid} {a} {b} {c} {d}\n")
        f.write("\n")

        f.write("Impropers\n\n")
        for i, (tid, a, b, c, d) in enumerate(out_imp, 1):
            f.write(f" {i} {tid} {a} {b} {c} {d}\n")
        f.write("\n")


# ----------------------- main ------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--reference', required=True,
                    help='Reference .lmp with topology instance lists (whole-molecule)')
    ap.add_argument('--frag', action='append', required=True,
                    help='Format: name=lmp_path:info_json_path')
    ap.add_argument('--R', type=int, required=True,
                    help='Contamination radius: atoms within R bonds of a cap are untrusted')
    ap.add_argument('--output', required=True)
    ap.add_argument('--tolerance', type=float, default=1e-6)
    ap.add_argument('--best-available', action='store_true',
                    help='Pick best-available fragment per atom (max dist_from_cap) '
                    'when no strictly-trusted fragment exists. Near-cap contamination '
                    'accepted and reported but not blocking.')
    ap.add_argument('--zero-fill-missing', action='store_true',
                    help='For any instance not coverable by any fragment (e.g. junction '
                    'instances in multi-cut polymers), emit default zero coefficients '
                    'rather than aborting. Coefficients marked in MISSES.txt for manual '
                    'patching. Use for extreme cases (oversized polymers).')
    args = ap.parse_args()

    ref = parse_lmp_full(args.reference)
    fragments = []
    for spec in args.frag:
        name, paths = spec.split('=', 1)
        lmp_path, info_path = paths.split(':', 1)
        fragments.append(load_fragment(name, lmp_path, info_path))

    print(f"# 12_stitch_v2.py (R={args.R})")
    print(f"REFERENCE={args.reference}  N_atoms={len(ref['atoms'])}  "
          f"N_bonds={len(ref['bonds'])}  N_angles={len(ref['angles'])}  "
          f"N_dih={len(ref['dihedrals'])}  N_imp={len(ref['impropers'])}")
    for f in fragments:
        print(f"FRAG {f['name']}: {f['info']['n_atoms']} atoms, "
              f"{len(f['orig_to_new'])} orig-mappable, caps={len(f['info']['cap_new_ids'])}")

    assembled = stitch(ref, fragments, args.R, args.tolerance,
                       best_available=args.best_available)

    total_miss = sum(assembled['miss_counts'].values())
    total_inc = sum(assembled['inconsistency_counts'].values())
    print(f"MISSES (by section): {assembled['miss_counts']}")
    print(f"INCONSISTENCIES (by section): {assembled['inconsistency_counts']}")
    print(f"TOTAL_MISS={total_miss}  TOTAL_INCONSISTENT={total_inc}")

    if total_miss > 0:
        for kind, lst in assembled['missing_instances'].items():
            if lst:
                print(f"  first 5 missing {kind}: {lst[:5]}")
    if total_inc > 0:
        for kind, lst in assembled['inconsistencies'].items():
            if lst:
                print(f"  first 3 inconsistent {kind}: {lst[:3]}")

    def write_misses_report(path):
        """Write the missed/inconsistent-instance diagnostic. Used by BOTH the
        zero-fill path (which proceeds) and the abort path (which exits)."""
        with open(path, 'w') as f:
            f.write(f"R={args.R}\n")
            for kind, lst in assembled['missing_instances'].items():
                f.write(f"{kind} misses ({len(lst)}):\n")
                for x in lst[:100]:
                    f.write(f"  {x}\n")
            for kind, lst in assembled['inconsistencies'].items():
                f.write(f"{kind} inconsistencies ({len(lst)}):\n")
                for x in lst[:50]:
                    f.write(f"  {x}\n")

    # Zero-fill missing instances if requested (junction regions of polymers)
    if args.zero_fill_missing and total_miss > 0:
        # Extend assembled instance dicts with zero-fill entries
        zero_fills = {'atom': 0, 'bond': 0, 'angle': 0, 'dihedral': 0, 'improper': 0}
        # Atoms: use mass 12.011 as default, zero pair coef
        for oid in assembled['missing_instances']['atom']:
            assembled['atom_instances'][oid] = (12.011, ('0.0', '0.0'))
            zero_fills['atom'] += 1
        # Bond: (K=0, r0=1.5)
        for orig_ids in assembled['missing_instances']['bond']:
            assembled['bond_instances'][canon_bond(orig_ids)] = ('0.0', '1.5')
            zero_fills['bond'] += 1
        # Angle: (K=0, theta0=120)
        for orig_ids in assembled['missing_instances']['angle']:
            assembled['angle_instances'][canon_angle(orig_ids)] = ('0.0', '120.0')
            zero_fills['angle'] += 1
        # Dihedral: nharmonic style 4 0 0 0 0
        for orig_ids in assembled['missing_instances']['dihedral']:
            assembled['dihedral_instances'][canon_dih(orig_ids)] = ('4', '0.0', '0.0', '0.0', '0.0')
            zero_fills['dihedral'] += 1
        # Improper: cvff 0 -1 2
        for orig_ids in assembled['missing_instances']['improper']:
            assembled['improper_instances'][canon_imp(orig_ids)] = ('0.0', '-1', '2')
            zero_fills['improper'] += 1
        print(f"ZERO-FILL: {zero_fills}")
        # Record WHICH instances were faked before the counter is consumed —
        # zero-filled coefficients are physically meaningless and must stay
        # auditable. (Previously this report was lost: the counter was cleared
        # before the writer below could fire.)
        diag = args.output + '.MISSES.txt'
        write_misses_report(diag)
        print(f"DIAGNOSTIC={diag}  (zero-filled instances listed — patch them "
              f"from a reference before production use)")
        total_miss = 0  # consumed

    # Abort cleanly on misses — no silent truncation. Inconsistencies are
    # deterministically resolved (deepest-trusted wins) and logged for audit
    # but NOT blocking.
    if total_miss > 0:
        print(f"ABORT: {total_miss} unresolved misses. No output written. "
              f"Redesign cuts or increase R tolerance.",
              file=sys.stderr)
        # Still write a "DIAGNOSTIC" file listing missed instances for user to see
        diag = args.output + '.MISSES.txt'
        write_misses_report(diag)
        print(f"DIAGNOSTIC={diag}", file=sys.stderr)
        sys.exit(2)

    compress_and_write(ref, assembled, args.output, fragments=fragments)
    print(f"OUTPUT={args.output}")


if __name__ == '__main__':
    main()
