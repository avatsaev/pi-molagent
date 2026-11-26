#!/usr/bin/env python3
"""build_polymer.py — build an N-monomer linear chain from one .mol2 monomer.

Inputs
------
Monomer geometry: a Tripos .mol2 file.
User-supplied HEAD and TAIL atom IDs (1-based). Each can be either the
dangling terminal H or its heavy parent — the script resolves.

Operation
---------
1. Parse monomer; resolve head/tail (heavy-parent + dangling-H on each side).
2. Compute end-to-end vector v = tail_parent - head_parent.
   Per-copy translation = v + (bond_length / |v|) * v
   → next monomer's head_parent lands bond_length away from previous
     monomer's tail_parent, collinear with the monomer axis.
3. For each of N copies, translate, remove junction Hs at internal joints,
   add a single C-C (or whatever element) bond across each junction.
4. Apply tacticity rotation around each junction-bond axis:
     iso    → θ_k = 0           (all same orientation)
     syn    → θ_k = π each step (alternate orientation)
     atac   → θ_k = uniform[0,2π)
5. Overlap check across the chain (pairwise min distance).
6. Write <prefix>.mol2.

Geometry is purely translational — no minimization. The user is responsible
for downstream relaxation. The script does warn about any atom-atom distance
below a threshold.

Usage
-----
    build_polymer.py <monomer.mol2> \\
        --head <id> --tail <id> \\
        --n-monomers N \\
        --tacticity {iso,syn,atac} \\
        --bond-length 1.54 \\
        --output-prefix <path/stem>

Outputs:
    <output-prefix>.mol2
    (printed to stdout: sanity report + overlap warnings)
"""
import argparse
import math
import os
import random
import sys
from collections import defaultdict
from pathlib import Path


# ---------------- element + mass utilities ----------------

ELEMENT_MASS = {
    'H': 1.008, 'C': 12.011, 'N': 14.007, 'O': 15.999, 'F': 18.998,
    'P': 30.974, 'S': 32.067, 'Cl': 35.453, 'Br': 79.904, 'I': 126.904,
    'Si': 28.086, 'B': 10.811,
}


def element_of(sybyl_or_name):
    """Extract element from a SYBYL type string or atom name."""
    if not sybyl_or_name:
        return 'X'
    # SYBYL types: C.2, N.ar, Cl etc.
    if '.' in sybyl_or_name:
        return sybyl_or_name.split('.')[0]
    # Two-letter elements
    if len(sybyl_or_name) >= 2 and sybyl_or_name[:2].capitalize() in ELEMENT_MASS:
        return sybyl_or_name[:2].capitalize()
    return sybyl_or_name[0].upper()


# ---------------- mol2 I/O ----------------

def parse_mol2(path):
    atoms, bonds = [], []
    mode = None
    with open(path) as f:
        for line in f:
            t = line.strip()
            if t.startswith('@<TRIPOS>ATOM'):
                mode = 'atom'; continue
            if t.startswith('@<TRIPOS>BOND'):
                mode = 'bond'; continue
            if t.startswith('@<TRIPOS>'):
                mode = 'other'; continue
            if not t:
                continue
            p = t.split()
            if mode == 'atom' and len(p) >= 6 and p[0].isdigit():
                atoms.append({
                    'id': int(p[0]), 'name': p[1],
                    'x': float(p[2]), 'y': float(p[3]), 'z': float(p[4]),
                    'sybyl': p[5],
                    'q': float(p[8]) if len(p) > 8 else 0.0,
                })
            elif mode == 'bond' and len(p) >= 4 and p[0].isdigit():
                bonds.append({'a': int(p[1]), 'b': int(p[2]), 'order': p[3]})
    return atoms, bonds


def write_mol2(path, atoms, bonds, name='polymer'):
    with open(path, 'w') as f:
        f.write('@<TRIPOS>MOLECULE\n')
        f.write(f'{name}\n')
        f.write(f' {len(atoms)} {len(bonds)} 0 0 0\n')
        f.write('SMALL\nUSER_CHARGES\n\n')
        f.write('@<TRIPOS>ATOM\n')
        for a in atoms:
            f.write(f"{a['id']:6d} {a['name']:<6s} "
                    f"{a['x']:10.4f} {a['y']:10.4f} {a['z']:10.4f} "
                    f"{a['sybyl']:<8s} {a.get('resid', 1):>3d} "
                    f"{a.get('resname', 'MOL'):<4s} {a.get('q', 0.0):10.4f}\n")
        f.write('@<TRIPOS>BOND\n')
        for i, b in enumerate(bonds, 1):
            f.write(f" {i:6d} {b['a']:6d} {b['b']:6d} {b['order']}\n")


# ---------------- geometry ----------------

def subv(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def addv(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
def scale(a, s): return (a[0] * s, a[1] * s, a[2] * s)
def norm(a): return math.sqrt(a[0] ** 2 + a[1] ** 2 + a[2] ** 2)
def unit(a):
    n = norm(a)
    if n < 1e-12:
        raise ValueError('zero vector')
    return (a[0] / n, a[1] / n, a[2] / n)
def dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def rodrigues(v, k, theta):
    """Rotate vector v around unit axis k by angle theta (radians)."""
    c, s = math.cos(theta), math.sin(theta)
    return addv(addv(scale(v, c), scale(cross(k, v), s)),
                scale(k, dot(k, v) * (1 - c)))


def dihedral_angle(pA, pB, pC, pD):
    """Signed dihedral A-B-C-D in radians, conventional sign."""
    b1 = subv(pB, pA)
    b2 = subv(pC, pB)
    b3 = subv(pD, pC)
    b2u = unit(b2)
    n1 = cross(b1, b2)
    n2 = cross(b2, b3)
    m1 = cross(n1, b2u)
    x = dot(n1, n2)
    y = dot(m1, n2)
    return math.atan2(y, x)


def rotate_atoms_around_axis(atoms_idx, all_atoms, axis_point, axis_dir, theta):
    """Rotate a subset of atoms around an axis passing through axis_point
    with direction axis_dir (must be unit)."""
    for i in atoms_idx:
        a = all_atoms[i]
        p = (a['x'], a['y'], a['z'])
        rel = subv(p, axis_point)
        rot = rodrigues(rel, axis_dir, theta)
        new = addv(rot, axis_point)
        a['x'], a['y'], a['z'] = new


# ---------------- monomer analysis ----------------

def build_adj(atoms, bonds):
    adj = defaultdict(set)
    for b in bonds:
        adj[b['a']].add(b['b']); adj[b['b']].add(b['a'])
    return adj


def resolve_junction(atoms, bonds, given_id, adj):
    """Accept either heavy parent or dangling H. Return (parent_id, H_id).
    Here 'H' means the dangling hydrogen to be removed at the junction."""
    id_to_atom = {a['id']: a for a in atoms}
    a = id_to_atom[given_id]
    el = element_of(a.get('sybyl', '') or a.get('name', ''))
    if el == 'H':
        for n in adj[given_id]:
            if element_of(id_to_atom[n].get('sybyl', '') or id_to_atom[n].get('name', '')) != 'H':
                return n, given_id
        raise RuntimeError(f'atom {given_id} is H but has no heavy neighbor')
    # Heavy — find its bonded H
    for n in adj[given_id]:
        if element_of(id_to_atom[n].get('sybyl', '') or id_to_atom[n].get('name', '')) == 'H':
            return given_id, n
    raise RuntimeError(f'atom {given_id} has no bonded H')


def hybridization_of(atom):
    """Return 'sp2' / 'sp3' / 'other' from the SYBYL type."""
    s = atom.get('sybyl', '') or ''
    if '.ar' in s or '.2' in s:
        return 'sp2'
    if '.3' in s:
        return 'sp3'
    return 'other'


def audit_monomer(atoms, bonds, hp, hH, tp, tH, tacticity):
    """Print a concise, universal audit of the monomer + what tacticity
    means for it. Works for any polymer — uses SYBYL hybridization at the
    junction atoms to diagnose whether a real stereocenter exists."""
    id_to_atom = {a['id']: a for a in atoms}
    n_heavy = sum(1 for a in atoms
                  if element_of(a['sybyl'] or a['name']) != 'H')
    n_h = len(atoms) - n_heavy
    elems = {}
    for a in atoms:
        el = element_of(a['sybyl'] or a['name'])
        elems[el] = elems.get(el, 0) + 1
    composition = ', '.join(f"{k}{v}" for k, v in sorted(elems.items()))
    print(f"# monomer: {len(atoms)} atoms ({n_heavy} heavy, {n_h} H), "
          f"{len(bonds)} bonds  [{composition}]")
    head_hyb = hybridization_of(id_to_atom[hp])
    tail_hyb = hybridization_of(id_to_atom[tp])
    hel = element_of(id_to_atom[hp]['sybyl'] or id_to_atom[hp]['name'])
    tel = element_of(id_to_atom[tp]['sybyl'] or id_to_atom[tp]['name'])
    print(f"# junction atoms: HEAD parent = atom {hp} ({hel}, {head_hyb}); "
          f"TAIL parent = atom {tp} ({tel}, {tail_hyb})")
    both_sp2 = head_hyb == 'sp2' and tail_hyb == 'sp2'
    if both_sp2:
        print("# polymer type: CONJUGATED (both junction atoms are sp2).")
        print("#   No stereocenter at the junction → iso/syn/atac produce")
        print("#   conformers, not stereoisomers. Use 'iso' for the standard")
        print("#   regioregular head-to-tail coplanar chain; 'syn' for")
        print("#   alternating side-chain orientation; 'atac' for random.")
    elif head_hyb == 'sp3' and tail_hyb == 'sp3':
        print("# polymer type: VINYL-like (both junction atoms sp3).")
        print("#   Classical tacticity applies: iso = all same side,")
        print("#   syn = alternating up/down, atac = random.")
    else:
        print(f"# polymer type: MIXED (HEAD {head_hyb}, TAIL {tail_hyb}).")
        print("#   Tacticity partially defined — iso gives the straightest")
        print("#   chain; syn/atac produce conformers.")
    print(f"# tacticity requested: {tacticity}")


# ---------------- polymer build ----------------

def build_polymer(monomer_atoms, monomer_bonds, head_parent, head_H,
                  tail_parent, tail_H, n_monomers, tacticity, bond_length,
                  rng, junction_dihedral_deg=0.0, regio='ht'):
    """Build one chain. Returns (atoms, bonds) with atom ids globally unique
    and resid=monomer_index (1..n). Translation-only; tacticity via rotation
    around each junction bond."""
    id_to_orig = {a['id']: a for a in monomer_atoms}
    # Pre-compute end-to-end vector and per-copy translation
    hp = (id_to_orig[head_parent]['x'], id_to_orig[head_parent]['y'], id_to_orig[head_parent]['z'])
    tp = (id_to_orig[tail_parent]['x'], id_to_orig[tail_parent]['y'], id_to_orig[tail_parent]['z'])
    v = subv(tp, hp)
    v_len = norm(v)
    if v_len < 1e-6:
        raise RuntimeError('HEAD and TAIL parents coincide — cannot build')
    unit_v = unit(v)
    trans_per_copy = addv(v, scale(unit_v, bond_length))  # = (v_len + bond_length) * unit_v

    # Regio: decide which monomers to flip (180° about x). A flipped monomer
    # has its HEAD and TAIL swapped in space — it points opposite to unflipped
    # monomers. Junction identity (HT/TT/HH) is determined by the flip state
    # of adjacent monomers.
    flips = [False] * n_monomers
    for k in range(1, n_monomers):
        if regio == 'ht':
            flips[k] = False
        elif regio == 'alt':
            flips[k] = (k % 2 == 1)
        elif regio == 'random':
            flips[k] = rng.random() < 0.5
    # Per-monomer effective endpoints (parent + dangling H) for "entry" (where
    # this monomer connects to the previous) and "exit" (where next monomer
    # connects to this one).
    def entry_parent(k): return tail_parent if flips[k] else head_parent
    def entry_H(k):      return tail_H      if flips[k] else head_H
    def exit_parent(k):  return head_parent if flips[k] else tail_parent
    def exit_H(k):       return head_H      if flips[k] else tail_H

    all_atoms = []         # new id → atom dict
    all_bonds = []
    global_id = 0
    copy_maps = []         # per-copy: orig_id → new_id

    for k in range(n_monomers):
        offset = scale(trans_per_copy, float(k))
        m = {}
        for a in monomer_atoms:
            global_id += 1
            new = dict(a)
            new['id'] = global_id
            # Apply flip (180° around x axis) if this monomer is flipped.
            if flips[k]:
                new['x'] = a['x']
                new['y'] = -a['y']
                new['z'] = -a['z']
            else:
                new['x'] = a['x']
                new['y'] = a['y']
                new['z'] = a['z']
            new['x'] += offset[0]; new['y'] += offset[1]; new['z'] += offset[2]
            new['resid'] = k + 1
            new['resname'] = f'M{k+1:03d}'
            all_atoms.append(new)
            m[a['id']] = global_id
        copy_maps.append(m)
        for b in monomer_bonds:
            all_bonds.append({'a': m[b['a']], 'b': m[b['b']], 'order': b['order']})

    # Pick reference atoms A (in monomer k-1, bonded to tail_parent, not tail_H)
    # and D (in monomer k, bonded to head_parent, not head_H) — used to align
    # the junction dihedral.
    adj_mono = build_adj(monomer_atoms, monomer_bonds)
    orig_by_id = {a['id']: a for a in monomer_atoms}
    def pick_ref_in_monomer(parent_orig_id, skip_orig_id):
        for n in sorted(adj_mono[parent_orig_id]):
            if n == skip_orig_id:
                continue
            if element_of(orig_by_id[n].get('sybyl', '') or orig_by_id[n].get('name', '')) == 'H':
                continue
            return n
        # Fallback: any neighbor
        for n in sorted(adj_mono[parent_orig_id]):
            if n != skip_orig_id:
                return n
        raise RuntimeError('no reference neighbor found')

    ref_tail_orig = pick_ref_in_monomer(tail_parent, tail_H)
    ref_head_orig = pick_ref_in_monomer(head_parent, head_H)

    # Junction alignment + tacticity (per junction, k >= 1).
    # Step 1: rotate monomer k to set dihedral (A-B-C-D) = 0 (coplanar).
    # Step 2: apply tacticity offset (iso=0, syn=π alternating, atac=random).
    if n_monomers > 1:
        for k in range(1, n_monomers):
            # Junction at k connects exit of (k-1) to entry of (k).
            prev_exit = exit_parent(k - 1)
            this_entry = entry_parent(k)
            prev_tp_id = copy_maps[k - 1][prev_exit]
            this_hp_id = copy_maps[k][this_entry]
            # Reference atoms for dihedral alignment: heavy neighbor of the
            # junction atom on each side (away from the junction).
            A_orig = pick_ref_in_monomer(prev_exit, exit_H(k - 1))
            D_orig = pick_ref_in_monomer(this_entry, entry_H(k))
            A_id = copy_maps[k - 1][A_orig]
            D_id = copy_maps[k][D_orig]
            id_to_obj = {a['id']: a for a in all_atoms}
            A = id_to_obj[A_id]; B = id_to_obj[prev_tp_id]
            C = id_to_obj[this_hp_id]; D = id_to_obj[D_id]
            axis_point = (B['x'], B['y'], B['z'])
            try:
                axis_dir = unit(subv((C['x'], C['y'], C['z']), axis_point))
            except ValueError:
                continue
            # Current dihedral A-B-C-D
            curr = dihedral_angle((A['x'], A['y'], A['z']),
                                  (B['x'], B['y'], B['z']),
                                  (C['x'], C['y'], C['z']),
                                  (D['x'], D['y'], D['z']))
            # Desired dihedral based on tacticity
            iso_target = math.radians(junction_dihedral_deg)
            if tacticity == 'iso':
                target = iso_target
            elif tacticity == 'syn':
                target = (iso_target + math.pi) if (k % 2 == 1) else iso_target
            elif tacticity == 'atac':
                target = rng.uniform(0.0, 2 * math.pi)
            else:
                target = iso_target
            delta = target - curr
            if abs(delta) < 1e-6:
                continue
            # Rotate all atoms of monomer k around the junction bond axis
            mon_k_ids = set(copy_maps[k].values())
            rotate_atoms_around_axis(
                [i for i, a in enumerate(all_atoms) if a['id'] in mon_k_ids],
                all_atoms, axis_point, axis_dir, delta)

    # Remove internal junction Hs (exit-H of copies 0..N-2 + entry-H of 1..N-1)
    to_remove = set()
    for k in range(n_monomers - 1):
        to_remove.add(copy_maps[k][exit_H(k)])
    for k in range(1, n_monomers):
        to_remove.add(copy_maps[k][entry_H(k)])

    all_atoms = [a for a in all_atoms if a['id'] not in to_remove]
    all_bonds = [b for b in all_bonds
                 if b['a'] not in to_remove and b['b'] not in to_remove]

    # Add junction bonds (exit_parent of k → entry_parent of k+1)
    junction_kinds = []
    for k in range(n_monomers - 1):
        all_bonds.append({
            'a': copy_maps[k][exit_parent(k)],
            'b': copy_maps[k + 1][entry_parent(k + 1)],
            'order': '1',
        })
        # Label the junction kind based on the flips
        left_kind = 'T' if not flips[k] else 'H'
        right_kind = 'H' if not flips[k + 1] else 'T'
        junction_kinds.append(left_kind + right_kind)
    return all_atoms, all_bonds, junction_kinds


def renumber(atoms, bonds):
    """Atom ids 1..N in chain order, after the junction hydrogens are removed."""
    remap = {a['id']: k for k, a in enumerate(atoms, 1)}
    out_atoms = []
    for a in atoms:
        new = dict(a); new['id'] = remap[a['id']]
        out_atoms.append(new)
    out_bonds = [{'a': remap[b['a']], 'b': remap[b['b']], 'order': b['order']}
                 for b in bonds]
    return out_atoms, out_bonds


# ---------------- overlap / sanity ----------------

def find_overlaps(atoms, threshold=0.9):
    """O(N^2) but fine for polymers < 10k atoms. Returns list of close pairs."""
    close = []
    n = len(atoms)
    th2 = threshold * threshold
    for i in range(n):
        ai = atoms[i]
        for j in range(i + 1, n):
            aj = atoms[j]
            dx = ai['x'] - aj['x']; dy = ai['y'] - aj['y']; dz = ai['z'] - aj['z']
            d2 = dx * dx + dy * dy + dz * dz
            if d2 < th2:
                close.append((ai['id'], aj['id'], math.sqrt(d2)))
    return close


def sanity_check(atoms, bonds, n_monomer_atoms, n_monomer_bonds, n_monomers):
    exp_atoms = n_monomer_atoms * n_monomers - 2 * (n_monomers - 1)
    exp_bonds = n_monomer_bonds * n_monomers - 2 * (n_monomers - 1) + (n_monomers - 1)
    ok = len(atoms) == exp_atoms and len(bonds) == exp_bonds
    return {
        'expected_atoms': exp_atoms,
        'actual_atoms': len(atoms),
        'expected_bonds': exp_bonds,
        'actual_bonds': len(bonds),
        'ok': ok,
    }


# ---------------- main ----------------

def prompt_int(msg):
    while True:
        s = input(msg).strip()
        try:
            return int(s)
        except ValueError:
            print('  (expected an integer)')


def prompt_str(msg):
    while True:
        s = input(msg).strip()
        if s:
            return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('monomer', help='mol2 or LAMMPS data file')
    ap.add_argument('--head', type=int, default=None,
                    help='HEAD atom id (1-based; dangling H or heavy parent)')
    ap.add_argument('--tail', type=int, default=None,
                    help='TAIL atom id (1-based; dangling H or heavy parent)')
    ap.add_argument('--n-monomers', type=int, default=None)
    ap.add_argument('--tacticity', choices=['iso', 'syn', 'atac'], default='iso')
    ap.add_argument('--regio', choices=['ht', 'alt', 'random'], default='ht',
                    help='regioregularity: ht = all head-to-tail (default, "regioregular"); '
                    'alt = flip every other monomer → alternating TT-HH-TT-HH junctions; '
                    'random = each monomer flipped with 50%% probability → regiorandom '
                    '(mix of HT, TT, HH).')
    ap.add_argument('--bond-length', type=float, default=1.54,
                    help='Å; inter-monomer C-C single bond (default 1.54)')
    ap.add_argument('--overlap-threshold', type=float, default=0.9,
                    help='Å; atoms closer than this trigger a warning')
    ap.add_argument('--print-all-overlaps', action='store_true',
                    help='list every overlapping pair instead of the first 10')
    ap.add_argument('--seed', type=int, default=42,
                    help='RNG seed for atactic tacticity')
    ap.add_argument('--junction-dihedral', type=float, default=0.0,
                    help='target dihedral (degrees) at each junction. 0 = coplanar '
                    'aromatic rings; 30-40 typical for conjugated polymers to '
                    'avoid steric clash. iso: every junction at this value; '
                    'syn: alternately this value and this value + 180; '
                    'atac: ignored (random).')
    ap.add_argument('--output-prefix', default=None,
                    help='output path stem; writes <stem>.mol2')
    args = ap.parse_args()

    # Banner — show the defaults the user could override.
    print('# polymer-builder — current options:')
    shown = {
        '--regio': args.regio,
        '--tacticity': args.tacticity,
        '--junction-dihedral': f'{args.junction_dihedral}°',
        '--bond-length': f'{args.bond_length} Å',
        '--overlap-threshold': f'{args.overlap_threshold} Å',
        '--seed': args.seed,
    }
    for k, v in shown.items():
        print(f'#   {k:<22s} = {v}')
    print('# (override any of these on the command line; missing required '
          'values will be prompted below)\n')

    # Prompt for any missing required values.
    if args.head is None:
        args.head = prompt_int('  HEAD atom id (1-based) ? ')
    if args.tail is None:
        args.tail = prompt_int('  TAIL atom id (1-based) ? ')
    if args.n_monomers is None:
        args.n_monomers = prompt_int('  number of monomers ? ')
    if args.output_prefix is None:
        args.output_prefix = prompt_str(
            '  output path without extension (e.g. out/pm6_5mer; '
            'writes <prefix>.mol2) ? ')

    # Parse
    ext = Path(args.monomer).suffix.lower()
    if ext != '.mol2':
        sys.exit(f'Unknown extension: {ext}. Use a .mol2 monomer; '
                 'structure-convert converts other formats.')
    atoms, bonds = parse_mol2(args.monomer)
    print(f'# input: {args.monomer}  atoms={len(atoms)}  bonds={len(bonds)}')

    adj = build_adj(atoms, bonds)
    hp, hH = resolve_junction(atoms, bonds, args.head, adj)
    tp, tH = resolve_junction(atoms, bonds, args.tail, adj)
    if hp == tp:
        sys.exit('ERROR: head and tail resolve to the same heavy atom')
    audit_monomer(atoms, bonds, hp, hH, tp, tH, args.tacticity)
    # Print the dihedral actually used, not a literal 0.
    _coplanar = ' (coplanar)' if args.junction_dihedral == 0 else ''
    print(f'# building: {args.n_monomers}-mer; '
          f'junctions aligned to dihedral={args.junction_dihedral:g}°{_coplanar} '
          f'then tacticity applied')

    # Center monomer, then rotate so that head→tail is along +z.
    id_to_atom = {a['id']: a for a in atoms}
    cx = sum(a['x'] for a in atoms) / len(atoms)
    cy = sum(a['y'] for a in atoms) / len(atoms)
    cz = sum(a['z'] for a in atoms) / len(atoms)
    for a in atoms:
        a['x'] -= cx; a['y'] -= cy; a['z'] -= cz
    # Align head_parent → tail_parent with +z
    hp_p = (id_to_atom[hp]['x'], id_to_atom[hp]['y'], id_to_atom[hp]['z'])
    tp_p = (id_to_atom[tp]['x'], id_to_atom[tp]['y'], id_to_atom[tp]['z'])
    chain_dir = unit(subv(tp_p, hp_p))
    z_hat = (0.0, 0.0, 1.0)
    cosang = max(-1.0, min(1.0, dot(chain_dir, z_hat)))
    if cosang < 0.9999:
        if cosang < -0.9999:
            # antiparallel — rotate 180° around x
            for a in atoms:
                a['y'] = -a['y']; a['z'] = -a['z']
        else:
            axis = unit(cross(chain_dir, z_hat))
            angle = math.acos(cosang)
            for a in atoms:
                new = rodrigues((a['x'], a['y'], a['z']), axis, angle)
                a['x'], a['y'], a['z'] = new

    rng = random.Random(args.seed)
    chain_atoms, chain_bonds, jk = build_polymer(
        atoms, bonds, hp, hH, tp, tH,
        args.n_monomers, args.tacticity, args.bond_length, rng,
        junction_dihedral_deg=args.junction_dihedral, regio=args.regio)
    if jk:
        # TH is the same junction as HT, labelled from the other side.
        tally = {'HT': 0, 'TT': 0, 'HH': 0}
        for j in jk:
            tally['HT' if j == 'TH' else j] += 1
        print(f'# regio={args.regio}; junctions: '
              + ', '.join(f'{k}={v}' for k, v in tally.items() if v))

    all_atoms, all_bonds = renumber(chain_atoms, chain_bonds)

    # Sanity
    sanity = sanity_check(all_atoms, all_bonds, len(atoms), len(bonds),
                          args.n_monomers)
    print(f'# sanity: atoms={sanity["actual_atoms"]}/{sanity["expected_atoms"]}  '
          f'bonds={sanity["actual_bonds"]}/{sanity["expected_bonds"]}  '
          f'ok={sanity["ok"]}')
    if not sanity['ok']:
        print('# WARNING: atom or bond count mismatch — check logic')

    # Overlap
    close = find_overlaps(all_atoms, args.overlap_threshold)
    if close:
        print(f'# WARNING: {len(close)} atom pair(s) within {args.overlap_threshold} Å:')
        shown = close if args.print_all_overlaps else close[:10]
        for ida, idb, d in shown:
            print(f'    {ida}-{idb}: {d:.3f} Å')
        if len(close) > len(shown):
            print(f'    ... ({len(close) - len(shown)} more — '
                  f'rerun with --print-all-overlaps to list every pair)')
    else:
        print(f'# overlap check: no atoms closer than {args.overlap_threshold} Å')

    # Write outputs
    os.makedirs(os.path.dirname(os.path.abspath(args.output_prefix)) or '.', exist_ok=True)
    write_mol2(args.output_prefix + '.mol2', all_atoms, all_bonds,
               name=f'{Path(args.monomer).stem}_{args.n_monomers}mer_{args.tacticity}')
    print(f'# wrote {args.output_prefix}.mol2')

    # Re-read the written file and count its connected components: one chain
    # of the expected size, with the expected bond count.
    print('\n# post-write sanity check (independent re-parse of the file):')
    mol2_atoms_re, mol2_bonds_re = parse_mol2(args.output_prefix + '.mol2')

    def count_components(atoms, bonds):
        adj = defaultdict(set)
        for b in bonds:
            adj[b['a']].add(b['b']); adj[b['b']].add(b['a'])
        ids = {a['id'] for a in atoms}
        seen = set()
        comps = 0
        sizes = []
        for s in ids:
            if s in seen:
                continue
            comps += 1
            stack = [s]; size = 0
            while stack:
                x = stack.pop()
                if x in seen: continue
                seen.add(x); size += 1
                for n in adj[x]:
                    if n not in seen:
                        stack.append(n)
            sizes.append(size)
        return comps, sizes

    m_comp, m_sizes = count_components(mol2_atoms_re, mol2_bonds_re)
    print(f'#   mol2 : {len(mol2_atoms_re)} atoms, {len(mol2_bonds_re)} bonds, '
          f'{m_comp} disconnected component(s), sizes={sorted(m_sizes, reverse=True)}')
    print(f'#   expected: 1 component, {sanity["expected_atoms"]} atoms, '
          f'{sanity["expected_bonds"]} bonds')
    all_ok = (len(mol2_atoms_re) == sanity['expected_atoms']
              and len(mol2_bonds_re) == sanity['expected_bonds']
              and m_comp == 1)
    if all_ok:
        print('#   OK: the .mol2 file matches the expected topology.')
    else:
        print('#   WARNING: inconsistency — inspect the output file.')


if __name__ == '__main__':
    main()
