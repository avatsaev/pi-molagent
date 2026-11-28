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
2. Place each next copy so that its entry junction atom sits bond_length along
   the previous copy's exit C-H bond, with its own entry C-H bond pointing back
   along that line: the new bond replaces both hydrogens and keeps the
   monomer's angles at both junction atoms.
3. Turn the copy about the junction bond by the target dihedral A-B-C-D plus
   its dihedral as placed (IUPAC sign), so the junction ends at twice its
   dihedral as placed plus the target, not at the target. Tacticity, conjugated
   or mixed monomers: iso keeps the target, syn adds 180 degrees at alternate
   junctions, atac draws it at random. Vinyl monomers (both junction atoms
   sp3): syn mirrors alternate copies, atac random copies, which inverts their
   stereocentres.
4. Remove the junction hydrogens and add one single bond per junction.
5. Check the atom and bond counts, the junction bonds and angles, and the
   atom pairs closer than the overlap threshold.
6. Write <prefix>.mol2.

Copies are rigid: no minimization. The script reports every atom pair closer
than the threshold.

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


# ---------------- element utilities ----------------

TWO_LETTER = {'Cl', 'Br', 'Si'}


ELEMENTS = set("""H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu
Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm
Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np
Pu Am Cm Bk Cf Es Fm Md No Lr""".split())


def element_of(sybyl_or_name):
    """Extract element from a SYBYL type string or atom name: an element symbol in
    exact case ('Hg', 'Fe', 'C.ar'), else the first letter unless the first two
    letters are Cl, Br or Si in any case ('cl', 'BR'), as in GAFF types."""
    if not sybyl_or_name:
        return 'X'
    if sybyl_or_name.split('.')[0] in ELEMENTS:
        return sybyl_or_name.split('.')[0]
    # SYBYL types: C.2, N.ar, Cl etc.
    if '.' in sybyl_or_name:
        return sybyl_or_name.split('.')[0]
    # Two-letter elements
    if len(sybyl_or_name) >= 2 and sybyl_or_name[:2].capitalize() in TWO_LETTER:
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
    """Signed dihedral A-B-C-D in radians, with the sign opposite to IUPAC's."""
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


# ---------------- monomer analysis ----------------

def build_adj(atoms, bonds):
    adj = defaultdict(set)
    for b in bonds:
        adj[b['a']].add(b['b']); adj[b['b']].add(b['a'])
    return adj


def resolve_junction(atoms, given_id, adj):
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


def hybridization_of(atom, neighbours):
    """Return 'sp2' / 'sp3' / 'other' from the SYBYL type. A carbon whose type has no
    hybridization (a bare element, or a force-field type) is told by its bonded atoms:
    four is sp3, three in a plane (angles summing to more than 350 degrees) sp2;
    such a carbon with other neighbours returns None: its hybridization cannot be told."""
    s = atom.get('sybyl', '') or ''
    if '.ar' in s or '.2' in s:
        return 'sp2'
    if '.3' in s:
        return 'sp3'
    if '.' in s or element_of(s or atom.get('name', '')) != 'C':
        return 'other'
    if len(neighbours) == 4:
        return 'sp3'
    if len(neighbours) == 3:
        p = (atom['x'], atom['y'], atom['z'])
        v = [subv((n['x'], n['y'], n['z']), p) for n in neighbours]
        total = sum(math.degrees(math.acos(max(-1.0, min(1.0, dot(v[i], v[j]) / (norm(v[i]) * norm(v[j]))))))
                    for i, j in ((0, 1), (0, 2), (1, 2)))
        if total > 350.0:
            return 'sp2'
    return None


def audit_monomer(atoms, bonds, hp, tp, head_hyb, tail_hyb, tacticity):
    """Print a concise, universal audit of the monomer + what tacticity
    means for it. Works for any polymer — uses the hybridization of the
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
    hel = element_of(id_to_atom[hp]['sybyl'] or id_to_atom[hp]['name'])
    tel = element_of(id_to_atom[tp]['sybyl'] or id_to_atom[tp]['name'])
    print(f"# junction atoms: HEAD parent = atom {hp} ({hel}, {head_hyb}); "
          f"TAIL parent = atom {tp} ({tel}, {tail_hyb})")
    both_sp2 = head_hyb == 'sp2' and tail_hyb == 'sp2'
    if both_sp2:
        print("# polymer type: CONJUGATED (both junction atoms are sp2).")
        print("#   No stereocenter at the junction → iso/syn/atac produce")
        print("#   conformers, not stereoisomers: 'iso' gives every junction the")
        print("#   same target dihedral, 'syn' alternates it by 180 degrees,")
        print("#   'atac' draws it at random.")
    elif head_hyb == 'sp3' and tail_hyb == 'sp3':
        print("# polymer type: VINYL-like (both junction atoms sp3).")
        print("#   Classical tacticity applies: iso = every unit as the monomer,")
        print("#   syn = every other unit mirrored, atac = random units mirrored.")
    else:
        print(f"# polymer type: MIXED (HEAD {head_hyb}, TAIL {tail_hyb}).")
        print("#   Tacticity partially defined — iso gives the straightest")
        print("#   chain; syn/atac produce conformers.")
    print(f"# tacticity requested: {tacticity}")


# ---------------- polymer build ----------------

def rotation_onto(e, f):
    """The rotation (a function of a vector) that takes unit vector e onto unit vector f."""
    c = max(-1.0, min(1.0, dot(e, f)))
    axis = cross(e, f)
    s = norm(axis)
    if s < 1e-9:
        if c > 0:
            return lambda v: v
        ref = (1.0, 0.0, 0.0) if abs(e[0]) < 0.9 else (0.0, 1.0, 0.0)
        perp = unit(cross(e, ref))
        return lambda v: rodrigues(v, perp, math.pi)
    axis = scale(axis, 1.0 / s)
    ang = math.atan2(s, c)
    return lambda v: rodrigues(v, axis, ang)


def backbone_neighbor(adj, start, skip, goal):
    """The neighbour of `start` (not `skip`) on the shortest bond path to `goal`."""
    prev = {start: None}
    queue = [start]
    while queue:
        x = queue.pop(0)
        if x == goal:
            break
        for y in sorted(adj[x]):
            if y not in prev and y != skip:
                prev[y] = x
                queue.append(y)
    if goal not in prev:
        return None
    x = goal
    while prev[x] != start:
        x = prev[x]
    return x


def build_polymer(monomer_atoms, monomer_bonds, head_parent, head_H,
                  tail_parent, tail_H, n_monomers, tacticity, bond_length,
                  rng, junction_dihedral_deg=0.0, regio='ht', vinyl=False):
    """Build one chain. Returns (atoms, bonds, junction kinds, mirrored units);
    atom ids are unique and resid = unit index (1..n).

    Unit 1 keeps the monomer's coordinates. Each next unit is a rigid copy placed
    so that its entry junction atom sits bond_length along the previous unit's
    exit C-H bond and its own entry C-H bond points back along that line: the new
    bond replaces both hydrogens and keeps the monomer's angles at both junction
    atoms. The unit is then turned about the junction bond by the target dihedral
    A-B-C-D plus its dihedral as placed (IUPAC sign), so it ends at twice its
    dihedral as placed plus the target, not at the target. Tacticity, conjugated or
    mixed monomers: iso keeps the target, syn adds 180 degrees at alternate junctions,
    atac draws it at random. Vinyl monomers (both junction atoms sp3): syn mirrors
    alternate units and atac random units, which inverts their stereocentres; the
    target stays."""
    flips = [False] * n_monomers
    for k in range(1, n_monomers):
        if regio == 'alt':
            flips[k] = (k % 2 == 1)
        elif regio == 'random':
            flips[k] = rng.random() < 0.5
    mirrors = [False] * n_monomers
    if vinyl:
        for k in range(1, n_monomers):
            if tacticity == 'syn':
                mirrors[k] = (k % 2 == 1)
            elif tacticity == 'atac':
                mirrors[k] = rng.random() < 0.5

    def entry_parent(k): return tail_parent if flips[k] else head_parent
    def entry_H(k):      return tail_H      if flips[k] else head_H
    def exit_parent(k):  return head_parent if flips[k] else tail_parent
    def exit_H(k):       return head_H      if flips[k] else tail_H

    adj_mono = build_adj(monomer_atoms, monomer_bonds)
    orig_by_id = {a['id']: a for a in monomer_atoms}

    def pick_ref_in_monomer(parent_orig_id, skip_orig_id):
        if vinyl:
            other = tail_parent if parent_orig_id == head_parent else head_parent
            n = backbone_neighbor(adj_mono, parent_orig_id, skip_orig_id, other)
            if n is not None:
                return n
        for n in sorted(adj_mono[parent_orig_id]):
            if n == skip_orig_id:
                continue
            if element_of(orig_by_id[n].get('sybyl', '') or orig_by_id[n].get('name', '')) == 'H':
                continue
            return n
        for n in sorted(adj_mono[parent_orig_id]):
            if n != skip_orig_id:
                return n
        raise RuntimeError('no reference neighbor found')

    base = {a['id']: (a['x'], a['y'], a['z']) for a in monomer_atoms}
    placed = []
    for k in range(n_monomers):
        coords = {i: (p[0], p[1], -p[2]) for i, p in base.items()} if mirrors[k] else dict(base)
        if k == 0:
            placed.append(coords)
            continue
        prev = placed[k - 1]
        B = prev[exit_parent(k - 1)]
        xdir = unit(subv(prev[exit_H(k - 1)], B))
        C = addv(B, scale(xdir, bond_length))
        ep, eh = entry_parent(k), entry_H(k)
        turn = rotation_onto(unit(subv(coords[eh], coords[ep])), scale(xdir, -1.0))
        new = {i: addv(turn(subv(p, coords[ep])), C) for i, p in coords.items()}
        A = prev[pick_ref_in_monomer(exit_parent(k - 1), exit_H(k - 1))]
        D = new[pick_ref_in_monomer(ep, eh)]
        target = math.radians(junction_dihedral_deg)
        if not vinyl and tacticity == 'syn' and k % 2 == 1:
            target += math.pi
        elif not vinyl and tacticity == 'atac':
            target = rng.uniform(0.0, 2 * math.pi)
        delta = target - dihedral_angle(A, B, C, D)
        placed.append({i: addv(rodrigues(subv(p, B), xdir, delta), B) for i, p in new.items()})

    all_atoms, all_bonds, copy_maps = [], [], []
    global_id = 0
    for k in range(n_monomers):
        m = {}
        for a in monomer_atoms:
            global_id += 1
            new = dict(a)
            new['id'] = global_id
            new['orig'] = a['id']
            new['x'], new['y'], new['z'] = placed[k][a['id']]
            new['resid'] = k + 1
            new['resname'] = f'M{k+1:03d}'
            all_atoms.append(new)
            m[a['id']] = global_id
        copy_maps.append(m)
        for b in monomer_bonds:
            all_bonds.append({'a': m[b['a']], 'b': m[b['b']], 'order': b['order']})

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
        left_kind = 'T' if not flips[k] else 'H'
        right_kind = 'H' if not flips[k + 1] else 'T'
        junction_kinds.append(left_kind + right_kind)
    return all_atoms, all_bonds, junction_kinds, [k + 1 for k in range(n_monomers) if mirrors[k]]


def junction_check(atoms, bonds, monomer_atoms, hp, hH, tp, tH):
    """Junction bond lengths, and the largest difference between an angle at a
    junction atom and the same angle with the removed hydrogen in the monomer."""
    pos = {a['id']: (a['x'], a['y'], a['z']) for a in atoms}
    res = {a['id']: a['resid'] for a in atoms}
    mpos = {a['id']: (a['x'], a['y'], a['z']) for a in monomer_atoms}
    orig = {a['id']: a['orig'] for a in atoms}
    adj = build_adj(atoms, bonds)

    def ang(p, q, r):
        u, v = subv(p, q), subv(r, q)
        return math.degrees(math.acos(max(-1.0, min(1.0, dot(u, v) / (norm(u) * norm(v))))))
    lengths, worst = [], 0.0
    for b in bonds:
        i, j = b['a'], b['b']
        if res[i] == res[j]:
            continue
        lengths.append(norm(subv(pos[i], pos[j])))
        for x, y in ((i, j), (j, i)):
            mx = orig.get(x)
            removed = hH if mx == hp else (tH if mx == tp else None)
            if removed is None:
                continue
            for z in adj[x]:
                if z == y or res[z] != res[x] or z not in orig:
                    continue
                worst = max(worst, abs(ang(pos[z], pos[x], pos[y]) - ang(mpos[orig[z]], mpos[mx], mpos[removed])))
    return lengths, worst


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
    """Atom pairs closer than threshold, closest first, found with a grid of threshold-sized cells."""
    cell = max(threshold, 0.5)
    grid = defaultdict(list)
    for k, a in enumerate(atoms):
        grid[(int(math.floor(a['x'] / cell)), int(math.floor(a['y'] / cell)), int(math.floor(a['z'] / cell)))].append(k)
    th2 = threshold * threshold
    close = []
    for (gx, gy, gz), here in grid.items():
        near = [j for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
                for j in grid.get((gx + dx, gy + dy, gz + dz), ())]
        for i in here:
            ai = atoms[i]
            for j in near:
                if j <= i:
                    continue
                aj = atoms[j]
                d2 = (ai['x'] - aj['x']) ** 2 + (ai['y'] - aj['y']) ** 2 + (ai['z'] - aj['z']) ** 2
                if d2 < th2:
                    close.append((ai['id'], aj['id'], math.sqrt(d2)))
    close.sort(key=lambda c: (c[2], c[0], c[1]))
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
    ap.add_argument('monomer', help='the repeat unit, a .mol2 file')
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
    ap.add_argument('--bond-length', type=float, default=None,
                    help='Å; junction bond length; default by the junction atoms: '
                    '1.54 (sp3-sp3), 1.51 (sp3-sp2), 1.48 (sp2-sp2)')
    ap.add_argument('--overlap-threshold', type=float, default=0.9,
                    help='Å; atoms closer than this trigger a warning')
    ap.add_argument('--print-all-overlaps', action='store_true',
                    help='list every overlapping pair instead of the first 10')
    ap.add_argument('--seed', type=int, default=42,
                    help='random seed for --tacticity atac and --regio random')
    ap.add_argument('--junction-dihedral', type=float, default=None,
                    help='target of the turn at each junction, in degrees; default 0 '
                    'for conjugated monomers and 180 when both junction atoms are sp3. '
                    'Conjugated: iso uses this value at every junction, syn alternately '
                    'this value + 180 and this value from the first junction, atac a '
                    'random angle instead. sp3 junctions: this value at every junction. '
                    'A junction ends at twice its dihedral as placed plus the target '
                    '(IUPAC sign), not at the target.')
    ap.add_argument('--output-prefix', default=None,
                    help='output path stem; writes <stem>.mol2')
    args = ap.parse_args()

    # Banner — show the defaults the user could override.
    print('# polymer-builder — current options:')
    shown = {
        '--regio': args.regio,
        '--tacticity': args.tacticity,
        '--junction-dihedral': 'by junction type' if args.junction_dihedral is None else f'{args.junction_dihedral}°',
        '--bond-length': 'by junction type' if args.bond_length is None else f'{args.bond_length} Å',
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
    hp, hH = resolve_junction(atoms, args.head, adj)
    tp, tH = resolve_junction(atoms, args.tail, adj)
    if hp == tp:
        sys.exit('ERROR: head and tail resolve to the same heavy atom')
    id_atom = {a['id']: a for a in atoms}
    hyb_of = {x: hybridization_of(id_atom[x], [id_atom[n] for n in adj[x]]) for x in (hp, tp)}
    for x in (hp, tp):
        if hyb_of[x] is None:
            sys.exit(f"ERROR: cannot tell the hybridization of junction atom {x} "
                     f"({element_of(id_atom[x]['sybyl'] or id_atom[x]['name'])}, type {id_atom[x]['sybyl']}, "
                     f"{len(adj[x])} bonded atoms): a junction carbon without a typed hybridization "
                     f"needs four bonded atoms (sp3) or three in a plane (sp2); give the complete "
                     f"monomer, or SYBYL atom types (C.ar, C.2, C.3)")
    audit_monomer(atoms, bonds, hp, tp, hyb_of[hp], hyb_of[tp], args.tacticity)
    vinyl = hyb_of[hp] == 'sp3' and hyb_of[tp] == 'sp3'
    if args.junction_dihedral is None:
        args.junction_dihedral = 180.0 if vinyl else 0.0
    if args.bond_length is None:
        hyb = sorted(hyb_of[x] for x in (hp, tp))
        args.bond_length = {('sp2', 'sp2'): 1.48, ('sp2', 'sp3'): 1.51}.get(tuple(hyb), 1.54)
        print(f'# junction bond: {args.bond_length:g} Å, the default for a {hyb[0]}-{hyb[1]} junction')
    print(f'# building: {args.n_monomers}-mer; '
          f'junction target dihedral={args.junction_dihedral:g}°, then tacticity applied')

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
    chain_atoms, chain_bonds, jk, mirrored = build_polymer(
        atoms, bonds, hp, hH, tp, tH,
        args.n_monomers, args.tacticity, args.bond_length, rng,
        junction_dihedral_deg=args.junction_dihedral, regio=args.regio, vinyl=vinyl)
    if vinyl and args.tacticity != 'iso':
        print('# tacticity: mirrored units ' + (', '.join(str(k) for k in mirrored) or 'none'))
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
    lengths, worst = junction_check(all_atoms, all_bonds, atoms, hp, hH, tp, tH)
    if lengths:
        print(f'# junction check: {len(lengths)} bonds of {min(lengths):.3f}-{max(lengths):.3f} Å; '
              f'angles at the junction atoms within {worst:.2f}° of the monomer\'s angles '
              f'{"(OK)" if worst < 0.5 and max(lengths) - min(lengths) < 1e-3 else "(WARNING)"}')

    # Overlap
    close = find_overlaps(all_atoms, args.overlap_threshold)
    if close:
        print(f'# WARNING: {len(close)} atom pair(s) within {args.overlap_threshold} Å:')
        shown = close if args.print_all_overlaps else close[:10]
        by_id = {a['id']: a for a in all_atoms}
        for ida, idb, d in shown:
            a, b = by_id[ida], by_id[idb]
            print(f"    {ida}-{idb}: {d:.3f} Å  monomer atom {a['orig']} ({a['sybyl']}) of unit {a['resid']}, "
                  f"monomer atom {b['orig']} ({b['sybyl']}) of unit {b['resid']}")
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
