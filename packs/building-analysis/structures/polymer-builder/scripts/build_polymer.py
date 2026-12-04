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
3. Turn the copy about the junction bond until the torsion A-B-C-D is the
   target (IUPAC sign); A and D are the neighbours of the junction atoms on the
   backbone path of their unit. --torsion-pattern same: every junction at
   --torsion; random (both junction atoms sp2): each junction at --torsion or
   --torsion + 180 degrees at random.
   Tacticity, when the backbone path has stereocentres (sp3 atoms whose two
   substituents off the path differ): syn mirrors alternate copies, atac random
   copies, which inverts their stereocentres; iso keeps every copy as the monomer.
4. Remove the junction hydrogens and add one single bond per junction.
5. Check the atom and bond counts, the junction bonds and angles, and the
   close contacts (lib/check_contacts.py: FUSED, at bonding distance; CLASH,
   inside 70 % of van der Waals contact).
6. Write <prefix>.mol2.

Copies are rigid: no minimization.

Usage
-----
    build_polymer.py <monomer.mol2> \\
        --head <id> --tail <id> \\
        --n-monomers N \\
        [--torsion 180] [--torsion-pattern same|random] \\
        [--tacticity iso|syn|atac] [--bond-length 1.54] \\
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

import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
sys.path.insert(0, str(skill_dir("structure-convert") / "scripts"))
from molio import fmt_mol2, model, write_text  # noqa: E402
from molio.mol2_rows import rows as mol2_rows  # noqa: E402
import check_contacts  # noqa: E402


# ---------------- element utilities ----------------

TWO_LETTER = {'Cl', 'Br', 'Si'}


ELEMENT_ORDER = """H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu
Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm
Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np
Pu Am Cm Bk Cf Es Fm Md No Lr""".split()   # in order of atomic number
ELEMENTS = set(ELEMENT_ORDER)


def atomic_number(element):
    return ELEMENT_ORDER.index(element) + 1 if element in ELEMENTS else 0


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
    """The atoms (id, name, position, SYBYL type, charge, 0.0 when the line has none) and bonds (a, b,
    order) of the mol2's first MOLECULE record, read with structure-convert's molio."""
    rows, brows = mol2_rows(path)
    atoms = [{'id': r['id'], 'name': r['name'], 'x': r['x'], 'y': r['y'], 'z': r['z'], 'sybyl': r['type'],
              'q': r['charge'] if r['charge'] is not None else 0.0} for r in rows]
    return atoms, [{'a': r['a'], 'b': r['b'], 'order': r['order']} for r in brows]


def write_mol2(path, atoms, bonds, name='polymer'):
    """The chain as mol2, through molio's writer: positions with 4 decimals, charges as built."""
    s = model.Structure()
    s.title = name
    index = {}
    for k, a in enumerate(atoms):
        m = model.Atom(fmt_mol2.element_of(a['sybyl'], a['name'])[0] or element_of(a['sybyl']), a['x'], a['y'], a['z'])
        m.id, m.name, m.type, m.q = a['id'], a['name'], a['sybyl'], a.get('q', 0.0)
        m.resid, m.resname = a.get('resid', 1), a.get('resname', 'MOL')
        s.atoms.append(m)
        index[a['id']] = k
    s.bonds = [(index[b['a']], index[b['b']], b['order']) for b in bonds]
    s.carries = {'ids', 'names', 'types', 'charges', 'residues', 'bonds', 'orders'}
    write_text(path, fmt_mol2.write(s)[0])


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
    """Signed dihedral A-B-C-D in radians, IUPAC sign: positive when, looking from B
    to C, A-B turns clockwise onto C-D."""
    b1 = subv(pB, pA)
    b2 = subv(pC, pB)
    b3 = subv(pD, pC)
    b2u = unit(b2)
    n1 = cross(b1, b2)
    n2 = cross(b2, b3)
    m1 = cross(n1, b2u)
    x = dot(n1, n2)
    y = dot(m1, n2)
    return math.atan2(-y, x)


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


def backbone_path(adj, start, goal):
    """The atoms of a shortest bond path from `start` to `goal`, both included."""
    prev, queue = {start: None}, [start]
    while queue:
        x = queue.pop(0)
        if x == goal:
            break
        for y in sorted(adj[x]):
            if y not in prev:
                prev[y] = x
                queue.append(y)
    if goal not in prev:
        return [start, goal]
    path, x = [], goal
    while x is not None:
        path.append(x)
        x = prev[x]
    return path[::-1]


def stereocentres(atoms, adj, hp, hH, tp, tH):
    """The sp3 atoms of the backbone path from HEAD to TAIL parent whose two substituents off the path
    (the junction H not counted) differ, as told by colour refinement of the monomer's graph."""
    by_id = {a['id']: a for a in atoms}
    el = {a['id']: element_of(a['sybyl'] or a['name']) for a in atoms}
    colour = dict(el)
    for _ in range(len(atoms)):
        new = {x: (colour[x], tuple(sorted(colour[y] for y in adj[x]))) for x in colour}
        canon = {v: k for k, v in enumerate(sorted(set(new.values()), key=repr))}
        new = {x: canon[new[x]] for x in new}
        if len(set(new.values())) == len(set(colour.values())):
            break
        colour = new
    path = backbone_path(adj, hp, tp)
    on = set(path)
    out = []
    for x in path:
        off = [y for y in adj[x] if y not in on and y not in (hH, tH)]
        if len(off) == 2 and colour[off[0]] != colour[off[1]] and \
                hybridization_of(by_id[x], [by_id[y] for y in adj[x]]) == 'sp3':
            out.append(x)
    return out


def audit_monomer(atoms, bonds, hp, tp, head_hyb, tail_hyb, stereo):
    """Print the monomer, its junction atoms, the polymer type and the backbone stereocentres."""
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
    if head_hyb == 'sp2' and tail_hyb == 'sp2':
        print("# polymer type: CONJUGATED (both junction atoms sp2): --torsion-pattern same or random")
    elif head_hyb == 'sp3' and tail_hyb == 'sp3':
        print("# polymer type: SATURATED (both junction atoms sp3)")
    else:
        print(f"# polymer type: MIXED (HEAD {head_hyb}, TAIL {tail_hyb})")
    print("# backbone stereocentres: " + (', '.join(f"atom {x}" for x in stereo) + ": --tacticity applies"
                                          if stereo else "none: --tacticity does not apply"))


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


def backbone_neighbor(adj, start, skip, goal, element):
    """The neighbour of `start` (not `skip`) on a shortest bond path to `goal`; of several,
    the one of highest atomic number, then of lowest id. None when no path exists."""
    dist = {goal: 0}
    queue = [goal]
    while queue:
        x = queue.pop(0)
        for y in adj[x]:
            if y not in dist and y not in (start, skip):
                dist[y] = dist[x] + 1
                queue.append(y)
    near = [n for n in adj[start] if n != skip and n in dist]
    if not near:
        return None
    return min(near, key=lambda n: (dist[n], -atomic_number(element(n)), n))


def dihedral_reference(adj, by_id, parent, skip, other):
    """Atom A (or D) of the junction dihedral at junction atom `parent`, whose removed H is
    `skip`: its neighbour on the backbone path to `other`, the unit's other junction atom;
    without a path, its lowest-id heavy neighbour, else its lowest-id neighbour."""
    el = lambda i: element_of(by_id[i].get('sybyl', '') or by_id[i].get('name', ''))  # noqa: E731
    n = backbone_neighbor(adj, parent, skip, other, el)
    if n is not None:
        return n
    for n in sorted(adj[parent]):
        if n != skip and el(n) != 'H':
            return n
    for n in sorted(adj[parent]):
        if n != skip:
            return n
    raise RuntimeError('no reference neighbor found')


def build_polymer(monomer_atoms, monomer_bonds, head_parent, head_H,
                  tail_parent, tail_H, n_monomers, tacticity, bond_length,
                  rng, torsion_deg=180.0, regio='ht', stereo=False, pattern='same'):
    """Build one chain. Returns (atoms, bonds, junction kinds, mirrored units, junction torsions in degrees);
    atom ids are unique and resid = unit index (1..n).

    Unit 1 keeps the monomer's coordinates. Each next unit is a rigid copy placed
    so that its entry junction atom sits bond_length along the previous unit's
    exit C-H bond and its own entry C-H bond points back along that line: the new
    bond replaces both hydrogens and keeps the monomer's angles at both junction
    atoms. The unit is then turned about the junction bond until the dihedral
    A-B-C-D is the target (IUPAC sign), A and D being the neighbours of the junction
    atoms on the backbone path of their unit (dihedral_reference): torsion_deg, or
    with pattern 'random' torsion_deg + 180 degrees at random junctions. With
    backbone stereocentres (stereo), tacticity syn mirrors alternate units and atac
    random units, which inverts their stereocentres; the target stays."""
    flips = [False] * n_monomers
    for k in range(1, n_monomers):
        if regio == 'alt':
            flips[k] = (k % 2 == 1)
        elif regio == 'random':
            flips[k] = rng.random() < 0.5
    mirrors = [False] * n_monomers
    if stereo:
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
        other = tail_parent if parent_orig_id == head_parent else head_parent
        return dihedral_reference(adj_mono, orig_by_id, parent_orig_id, skip_orig_id, other)

    base = {a['id']: (a['x'], a['y'], a['z']) for a in monomer_atoms}
    placed, torsions = [], []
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
        target = math.radians(torsion_deg)
        if pattern == 'random' and rng.random() < 0.5:
            target += math.pi
        deg = math.degrees(target) % 360.0
        torsions.append(deg - 360.0 if deg > 180.0 + 1e-9 else deg)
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
    return all_atoms, all_bonds, junction_kinds, [k + 1 for k in range(n_monomers) if mirrors[k]], torsions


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

def close_contacts(atoms, bonds):
    """lib/check_contacts.py on the chain: FUSED pairs (closer than 1.15 x their covalent radii, a bond to
    any reader of coordinates) and CLASH pairs (inside 70 % of their van der Waals contact), 1-2 and 1-3
    pairs left out; each list closest first."""
    sites = [{'id': a['id'], 'el': (fmt_mol2.element_of(a['sybyl'], a['name'])[0] or element_of(a['sybyl'])).upper(),
              'x': a['x'], 'y': a['y'], 'z': a['z']} for a in atoms]
    return check_contacts.check_atoms(sites, [(b['a'], b['b']) for b in bonds])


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
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument('monomer', help='the repeat unit, a .mol2 file')
    ap.add_argument('--head', type=int, default=None,
                    help='HEAD atom id (1-based; dangling H or heavy parent)')
    ap.add_argument('--tail', type=int, default=None,
                    help='TAIL atom id (1-based; dangling H or heavy parent)')
    ap.add_argument('--n-monomers', type=int, default=None)
    ap.add_argument('--tacticity', choices=['iso', 'syn', 'atac'], default='iso',
                    help='stereo arrangement at the backbone stereocentres (sp3 atoms of the path from '
                    'HEAD to TAIL whose two substituents off the path differ): iso = every unit as the '
                    'monomer, syn = every other unit mirrored, atac = random units mirrored; no effect '
                    'without such a stereocentre')
    ap.add_argument('--regio', choices=['ht', 'alt', 'random'], default='ht',
                    help='regioregularity: ht = all head-to-tail (default, "regioregular"); '
                    'alt = flip every other monomer → alternating TT-HH-TT-HH junctions; '
                    'random = each monomer flipped with 50%% probability → regiorandom '
                    '(mix of HT, TT, HH).')
    ap.add_argument('--bond-length', type=float, default=None,
                    help='Å; junction bond length; default by the junction atoms: '
                    '1.54 (sp3-sp3), 1.51 (sp3-sp2), 1.48 (sp2-sp2)')
    ap.add_argument('--print-all-overlaps', action='store_true',
                    help='list every FUSED and CLASH pair instead of the first 10 of each')
    ap.add_argument('--seed', type=int, default=42,
                    help='random seed for --torsion-pattern random, --tacticity atac and --regio random')
    ap.add_argument('--torsion', '--junction-dihedral', dest='torsion', type=float, default=180.0,
                    help='torsion A-B-C-D (degrees, IUPAC sign) at each junction, A and D being the '
                    'neighbours of the junction atoms on the backbone path (for thiophene-type rings '
                    'the ring S: 0 = syn, 180 = anti; for an sp3 backbone 180 = trans)')
    ap.add_argument('--torsion-pattern', choices=['same', 'random'], default='same',
                    help='same = every junction at --torsion; random = each junction at --torsion or '
                    '--torsion + 180 at random (both junction atoms sp2 only)')
    ap.add_argument('--output-prefix', default=None,
                    help='output path stem; writes <stem>.mol2')
    args = ap.parse_args()

    # Banner — show the defaults the user could override.
    print('# polymer-builder — current options:')
    shown = {
        '--regio': args.regio,
        '--tacticity': args.tacticity,
        '--torsion': f'{args.torsion:g}°',
        '--torsion-pattern': args.torsion_pattern,
        '--bond-length': 'by junction type' if args.bond_length is None else f'{args.bond_length} Å',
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
    stereo = stereocentres(atoms, adj, hp, hH, tp, tH)
    audit_monomer(atoms, bonds, hp, tp, hyb_of[hp], hyb_of[tp], stereo)
    if args.torsion_pattern == 'random' and not (hyb_of[hp] == 'sp2' and hyb_of[tp] == 'sp2'):
        sys.exit(f"ERROR: --torsion-pattern random needs both junction atoms sp2 (a conjugated junction); "
                 f"these are {hyb_of[hp]} and {hyb_of[tp]}: use --torsion-pattern same")
    if args.tacticity != 'iso' and not stereo:
        print(f"# NOTE: --tacticity {args.tacticity} has no effect: the backbone has no stereocentre; "
              f"every unit is built as the monomer")
    if args.bond_length is None:
        hyb = sorted(hyb_of[x] for x in (hp, tp))
        args.bond_length = {('sp2', 'sp2'): 1.48, ('sp2', 'sp3'): 1.51}.get(tuple(hyb), 1.54)
        print(f'# junction bond: {args.bond_length:g} Å, the default for a {hyb[0]}-{hyb[1]} junction')
    print(f'# building: {args.n_monomers}-mer; junction torsion={args.torsion:g}°, pattern {args.torsion_pattern}'
          + (f', tacticity {args.tacticity}' if stereo else ''))
    ref = {x: dihedral_reference(adj, id_atom, x, h, y) for x, h, y in ((hp, hH, tp), (tp, tH, hp))}
    print(f"# junction torsion A-B-C-D: A and D are atom {ref[hp]} "
          f"({element_of(id_atom[ref[hp]]['sybyl'] or id_atom[ref[hp]]['name'])}) at the HEAD parent "
          f"and atom {ref[tp]} ({element_of(id_atom[ref[tp]]['sybyl'] or id_atom[ref[tp]]['name'])}) "
          f"at the TAIL parent, IUPAC sign")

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
    chain_atoms, chain_bonds, jk, mirrored, torsions = build_polymer(
        atoms, bonds, hp, hH, tp, tH,
        args.n_monomers, args.tacticity, args.bond_length, rng,
        torsion_deg=args.torsion, regio=args.regio, stereo=bool(stereo), pattern=args.torsion_pattern)
    if args.torsion_pattern == 'random':
        print('# torsions: ' + ', '.join(f'{x:g}' for x in torsions) + ' (degrees, junction 1 to N-1)')
    if stereo and args.tacticity != 'iso':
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

    # Close contacts
    cc = close_contacts(all_atoms, all_bonds)
    by_id = {a['id']: a for a in all_atoms}
    if cc['fused'] or cc['clashes']:
        print(f"# WARNING: close contacts: {len(cc['fused'])} FUSED (at bonding distance), "
              f"{len(cc['clashes'])} CLASH (inside 70 % of van der Waals contact)")
        for kind, rows, limit in (('FUSED', cc['fused'], 'bond_at'), ('CLASH', cc['clashes'], 'vdw')):
            shown = rows if args.print_all_overlaps else rows[:10]
            for r in shown:
                a, b = by_id[r['a']], by_id[r['b']]
                print(f"    {kind} {r['a']}-{r['b']}: {r['d']:.3f} Å ({'bond under' if kind == 'FUSED' else 'contact'} "
                      f"{r[limit]} Å)  monomer atom {a['orig']} ({a['sybyl']}) of unit {a['resid']}, "
                      f"monomer atom {b['orig']} ({b['sybyl']}) of unit {b['resid']}")
            if len(rows) > len(shown):
                print(f'    ... ({len(rows) - len(shown)} more {kind} — rerun with --print-all-overlaps to list every pair)')
    else:
        print('# close contacts: none (no FUSED and no CLASH pair)')

    # Write outputs
    os.makedirs(os.path.dirname(os.path.abspath(args.output_prefix)) or '.', exist_ok=True)
    write_mol2(args.output_prefix + '.mol2', all_atoms, all_bonds,
               name=f'{Path(args.monomer).stem}_{args.n_monomers}mer')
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
