#!/usr/bin/env python3
"""
check_charges.py — are the atomic charges of a LAMMPS data file or a mol2 usable?  Stdlib only, login-safe.

usage: check_charges.py FILE [--net-charge Q] [--min-h-charge X]
  FILE              LAMMPS data file (atom_style full or charge) or .mol2
  --net-charge Q    the whole number of e the whole system is meant to carry (default 0). Pass a non-zero value
                    only after the user confirmed it.
  --min-h-charge X  the lowest H charge the user confirmed as intended (negative, e). Pass it only after the
                    user answered the NEED question that names it.

Checks
  1. charges present  not every charge is 0
  2. molecules        every molecule (atoms joined by bonds) adds up to a whole number within 0.001 e;
                      molecules with a whole non-zero charge (ions) are listed
  3. whole system     the sum is within 0.01 e of a whole number, and that number is --net-charge. This catches
                      many molecules that are each only slightly off: 10,000 x 0.0005 e = 5 e
  4. signs            H positive (unless bonded to B, Si or a metal), O negative (unless bonded to F or only to O),
                      F negative (unless bonded only to F). Wrong by more than 0.01 e is a failure, 0 to 0.01 e a
                      warning. A sign-flipped file (H negative, O positive) fails here. When the only wrong
                      signs are H, the check asks instead (NEED, with the lowest H charge); --min-h-charge then
                      accepts H down to that value (a warning), and an H below it fails
  5. size             no atom of a multi-atom molecule beyond +-1.5 e (warning)
Elements come from the mol2 atom types, or from the LAMMPS masses; atoms whose mass matches no element are
left out of check 4 and counted.

Exit 0 = PASS (warnings allowed), 3 = FAIL, 10 = NEED (everything passes except that the whole system carries a
whole-number charge other than --net-charge, or that some H are negative: ask the user each NEED question
verbatim, then re-run with the option it names), 2 = usage error or unreadable file.

Importable: check(path, net_charge=0, min_h_charge=None, ask_h=True) -> dict(verdict, items=[(label, status,
detail)], needs=[...], summary) with status 'ok' | 'warn' | 'FAIL' | 'NEED'; report(result, path) -> printable lines;
gate(path, net_charge, ...) -> exit code for a skill script that has just written `path` (prints the report; on
FAIL renames the file to <path>.QUARANTINE so it cannot be used by mistake). ask_h=False keeps a negative H a
failure: for a skill that computed the charges itself.
"""

import math
import re
import sys

MOL_TOL = 0.001      # e, per molecule
SYS_TOL = 0.01       # e, whole system
SIGN_TOL = 0.01      # e, a wrong sign smaller than this is a warning
MAX_ATOM_Q = 1.5     # e

MASSES = {  # amu -> element; matched within 0.05 amu. D counts as H.
    'H': 1.008, 'D': 2.014, 'He': 4.0026, 'Li': 6.94, 'Be': 9.0122, 'B': 10.81, 'C': 12.011, 'N': 14.007,
    'O': 15.999, 'F': 18.998, 'Ne': 20.180, 'Na': 22.990, 'Mg': 24.305, 'Al': 26.982, 'Si': 28.085,
    'P': 30.974, 'S': 32.06, 'Cl': 35.45, 'Ar': 39.948, 'K': 39.098, 'Ca': 40.078, 'Ti': 47.867,
    'V': 50.942, 'Cr': 51.996, 'Mn': 54.938, 'Fe': 55.845, 'Co': 58.933, 'Ni': 58.693, 'Cu': 63.546,
    'Zn': 65.38, 'Ga': 69.723, 'Ge': 72.630, 'As': 74.922, 'Se': 78.971, 'Br': 79.904, 'Kr': 83.798,
    'Rb': 85.468, 'Sr': 87.62, 'Zr': 91.224, 'Mo': 95.95, 'Ru': 101.07, 'Rh': 102.91, 'Pd': 106.42,
    'Ag': 107.87, 'Cd': 112.41, 'In': 114.82, 'Sn': 118.71, 'Sb': 121.76, 'I': 126.90, 'Te': 127.60,
    'Xe': 131.29, 'Cs': 132.91, 'Ba': 137.33, 'W': 183.84, 'Ir': 192.22, 'Pt': 195.08, 'Au': 196.97,
    'Hg': 200.59, 'Pb': 207.2, 'Bi': 208.98}
NONMETAL = {'H', 'C', 'N', 'O', 'S', 'P', 'Se', 'F', 'Cl', 'Br', 'I'}
SECTIONS = {'Masses', 'Atoms', 'Velocities', 'Bonds', 'Angles', 'Dihedrals', 'Impropers', 'Pair Coeffs',
            'PairIJ Coeffs', 'Bond Coeffs', 'Angle Coeffs', 'Dihedral Coeffs', 'Improper Coeffs',
            'BondBond Coeffs', 'BondAngle Coeffs', 'MiddleBondTorsion Coeffs', 'EndBondTorsion Coeffs',
            'AngleTorsion Coeffs', 'AngleAngleTorsion Coeffs', 'BondBond13 Coeffs', 'AngleAngle Coeffs',
            'Ellipsoids', 'Lines', 'Triangles', 'Bodies', 'Atom Type Labels', 'Bond Type Labels',
            'Angle Type Labels', 'Dihedral Type Labels', 'Improper Type Labels'}


class Unreadable(Exception):
    pass


def element_of_mass(m):
    best = min(MASSES, key=lambda e: abs(MASSES[e] - m))
    if abs(MASSES[best] - m) > 0.05:
        return None
    return 'H' if best == 'D' else best


def read_lammps(path):
    """atoms {id: [q, element|None, mol|None]}, bonds [(a, b)], has_bonds"""
    masses, atoms, bonds, sec, style = {}, {}, [], None, None
    with open(path) as f:
        next(f, None)                                   # title line
        for line in f:
            body = line.split('#')[0].strip()
            head = re.sub(r'\s+', ' ', body)
            if head in SECTIONS:
                sec = head
                if sec == 'Atoms':
                    m = re.search(r'#\s*(\S+)', line)
                    style = m.group(1) if m else None
                continue
            if not body:
                continue
            t = body.split()
            if sec == 'Masses':
                masses[t[0]] = float(t[1])
            elif sec == 'Atoms':
                if style is None:
                    style = 'full' if len(t) >= 7 else 'charge'
                if style == 'full':
                    atoms[int(t[0])] = [float(t[3]), t[2], int(t[1])]
                elif style == 'charge':
                    atoms[int(t[0])] = [float(t[2]), t[1], None]
                else:
                    raise Unreadable(f'atom style "{style}" has no charge column this check can read '
                                     f'(full or charge expected)')
            elif sec == 'Bonds':
                bonds.append((int(t[2]), int(t[3])))
    if not atoms:
        raise Unreadable('no Atoms section')
    for a in atoms.values():
        a[1] = element_of_mass(masses[a[1]]) if a[1] in masses else None
    return atoms, bonds


def read_mol2(path):
    atoms, bonds, sec, no_charges, line_no = {}, [], None, False, 0
    with open(path) as f:
        for line in f:
            s = line.strip()
            if s.startswith('@<TRIPOS>'):
                sec, line_no = s, 0
                continue
            line_no += 1
            if sec == '@<TRIPOS>MOLECULE' and line_no == 4 and s.upper() == 'NO_CHARGES':
                no_charges = True
            t = s.split()
            if sec == '@<TRIPOS>ATOM' and len(t) >= 6:
                if len(t) < 9:
                    raise Unreadable(f'atom {t[0]} has no charge column')
                el = t[5].split('.')[0]
                el = el[0].upper() + el[1:].lower() if el else el
                atoms[int(t[0])] = [float(t[8]), 'H' if el == 'D' else el, None]
            elif sec == '@<TRIPOS>BOND' and len(t) >= 4:
                bonds.append((int(t[1]), int(t[2])))
    if not atoms:
        raise Unreadable('no @<TRIPOS>ATOM section')
    if no_charges:
        raise Unreadable('the mol2 header says NO_CHARGES')
    return atoms, bonds


def molecules(atoms, bonds):
    """connected components of the bond graph; without any bonds, the LAMMPS molecule ids (or each atom)"""
    parent = {i: i for i in atoms}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    if bonds:
        for a, b in bonds:
            if a in parent and b in parent:
                ra, rb = root(a), root(b)
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
        key = root
    else:
        key = (lambda i: atoms[i][2]) if all(a[2] is not None for a in atoms.values()) else (lambda i: i)
    groups = {}
    for i in sorted(atoms):
        groups.setdefault(key(i), []).append(i)
    return list(groups.values())


def charge_str(n):
    return '0 e' if n == 0 else f'{n:+d} e'


def describe(ids, atoms):
    mol = {atoms[i][2] for i in ids} - {None}
    span = f'atoms {ids[0]}-{ids[-1]}' if len(ids) > 1 else f'atom {ids[0]}'
    return (f'molecule {min(mol)} ({span})' if len(mol) == 1 else span)


def check(path, net_charge=0, min_h_charge=None, ask_h=True):
    try:
        atoms, bonds = (read_mol2 if path.lower().endswith('.mol2') else read_lammps)(path)
    except (OSError, ValueError, IndexError, KeyError, StopIteration, Unreadable) as e:
        raise Unreadable(f'{path}: {e}')
    items, needs = [], []
    mols = molecules(atoms, bonds)
    total = sum(a[0] for a in atoms.values())
    summary = f'{len(atoms)} atoms, {len(mols)} molecule(s), total {total:+.4f} e'

    # 1. charges present
    nonzero = sum(abs(a[0]) > 1e-12 for a in atoms.values())
    items.append(('charges present', 'ok' if nonzero else 'FAIL',
                  f'{nonzero} of {len(atoms)} atoms carry a charge' if nonzero else
                  f'every one of the {len(atoms)} charges is 0 -- the charges were never assigned'))

    # 2. molecules
    bad, ions = [], []
    for ids in mols:
        q = sum(atoms[i][0] for i in ids)
        n = round(q)
        if abs(q - n) > MOL_TOL:
            bad.append((ids, q))
        elif n:
            ions.append((ids, n))
    if bad:
        shown = '; '.join(f'{describe(ids, atoms)} {q:+.4f} e' for ids, q in bad[:5])
        more = f'; and {len(bad) - 5} more' if len(bad) > 5 else ''
        items.append(('molecule totals', 'FAIL',
                      f'{len(bad)} of {len(mols)} molecule(s) do not add up to a whole number '
                      f'(allowed {MOL_TOL} e): {shown}{more}'))
    else:
        items.append(('molecule totals', 'ok',
                      f'all {len(mols)} molecule(s) add up to a whole number within {MOL_TOL} e'
                      + (f'; with a charge (ions): ' + ', '.join(
                          f'{describe(ids, atoms)} {charge_str(n)}' for ids, n in ions[:5])
                         + (f' and {len(ions) - 5} more' if len(ions) > 5 else '') if ions else '')))

    # 3. whole system
    n_sys = round(total)
    if abs(total - n_sys) > SYS_TOL:
        items.append(('system total', 'FAIL', f'the whole system carries {total:+.4f} e, not a whole number '
                                              f'(allowed {SYS_TOL} e)'))
    elif n_sys != net_charge:
        items.append(('system total', 'NEED', f'the whole system carries {charge_str(n_sys)}, expected {charge_str(net_charge)}'))
        needs += [f'The whole system carries a net charge of {charge_str(n_sys)} (expected {charge_str(net_charge)}).',
                  f'Is that intended? (yes = re-run the check with --net-charge {n_sys} / '
                  f'no = the charges must be fixed first)']
    else:
        items.append(('system total', 'ok', f'the whole system carries {total:+.4f} e (expected {charge_str(net_charge)})'))

    # 4. signs
    nbr = {i: [] for i in atoms}
    for a, b in bonds:
        if a in nbr and b in nbr:
            nbr[a].append(atoms[b][1]); nbr[b].append(atoms[a][1])
    wrong, near, confirmed, checked = [], [], [], {'H': 0, 'O': 0, 'F': 0}
    for i, (q, el, _) in atoms.items():
        nb = set(nbr[i])
        if el == 'H':
            if nb and not nb <= NONMETAL:
                continue
            sign = +1
        elif el == 'O':
            if 'F' in nb or (nb and nb == {'O'}):
                continue
            sign = -1
        elif el == 'F':
            if nb and nb == {'F'}:
                continue
            sign = -1
        else:
            continue
        checked[el] += 1
        if el == 'H' and q < -SIGN_TOL and min_h_charge is not None and q >= min_h_charge:
            confirmed.append((i, q))
        elif sign * q < -SIGN_TOL:
            wrong.append((i, el, q))
        elif sign * q <= 0:
            near.append((i, el, q))
    want = {'H': 'positive', 'O': 'negative', 'F': 'negative'}
    by = {}
    for i, el, q in wrong:
        by.setdefault(el, []).append((i, q))
    sign_fail = ('signs', 'FAIL', '; '.join(
        f'{len(v)} of {checked[el]} {el} not {want[el]} (atom ' +
        ', '.join(f'{i} {q:+.4f}' for i, q in v[:3]) + (', ...' if len(v) > 3 else '') + ')'
        for el, v in by.items()) + ' -- were the charges flipped or put on the wrong atoms?')
    h_need = []
    if wrong and ask_h and min_h_charge is None and all(el == 'H' for _, el, _ in wrong):
        low = min(q for _, _, q in wrong)
        floor = math.floor(low * 1e4) / 1e4
        shown = ', '.join(f'{i} {q:+.4f}' for i, _, q in sorted(wrong, key=lambda w: w[2])[:5])
        items.append(('signs', 'NEED', f'{len(wrong)} of {checked["H"]} H are negative, down to {low:+.4f} e '
                                       f'(atom {shown}{", ..." if len(wrong) > 5 else ""})'))
        h_need = [f'{len(wrong)} of {checked["H"]} H atoms have a negative charge, down to {low:+.4f} e '
                  f'(atom {shown}{", ..." if len(wrong) > 5 else ""}).',
                  f'Are these charges intended? (yes = re-run with --min-h-charge {floor:.4f} / '
                  f'no = the charges must be fixed first)']
    elif wrong:
        items.append(sign_fail)
    else:
        good = {el: checked[el] - sum(x[1] == el for x in near) - (len(confirmed) if el == 'H' else 0) for el in 'HOF'}
        items.append(('signs', 'ok', ', '.join(f'{good[el]} {el} {want[el]}' for el in 'HOF' if good[el])
                      or 'no H, O or F with a clear sign to check'))
    if confirmed:
        items.append(('signs, confirmed', 'warn', f'{len(confirmed)} H negative, down to '
                                                  f'{min(q for _, q in confirmed):+.4f} e, accepted with '
                                                  f'--min-h-charge {min_h_charge:.4f}'))
    if near:
        items.append(('signs, near zero', 'warn', f'{len(near)} H/O/F atom(s) at or within {SIGN_TOL} e of 0 on '
                                                  f'the wrong side (first: atom {near[0][0]} {near[0][1]} '
                                                  f'{near[0][2]:+.4f})'))
    unknown = sum(a[1] is None for a in atoms.values())
    if unknown:
        items.append(('elements', 'warn', f'{unknown} atom(s) whose mass matches no element were left out of '
                                          f'the sign check'))
    if not bonds:
        items.append(('bonds', 'warn', 'the file has no bonds: molecules taken from the molecule ids, sign '
                                       'exceptions (H on B/Si/metal, O on F) not checked'))

    # 5. size
    size = {}
    for ids in mols:
        if len(ids) > 1:
            for i in ids:
                if abs(atoms[i][0]) > MAX_ATOM_Q:
                    size[i] = atoms[i][0]
    if size:
        i0 = min(size)
        items.append(('charge size', 'warn', f'{len(size)} atom(s) beyond +-{MAX_ATOM_Q} e (first: atom {i0} '
                                             f'{atoms[i0][1]} {size[i0]:+.4f})'))

    status = {s for _, s, _ in items}
    if 'FAIL' in status and h_need:
        # something else fails: the negative H are reported as the failure they are without the user's answer
        items = [sign_fail if it[0] == 'signs' else it for it in items]
    elif h_need:
        needs += h_need
    verdict = 'FAIL' if 'FAIL' in status else ('NEED' if 'NEED' in status else 'PASS')
    return {'verdict': verdict, 'items': items, 'needs': needs if verdict == 'NEED' else [], 'summary': summary,
            'total': total}


def report(res, path):
    w = max(len(l) for l, _, _ in res['items'])
    out = [f'CHARGE CHECK  {path}: {res["summary"]}']
    out += [f'  {s:<4}  {l:<{w}}  {d}' for l, s, d in res['items']]
    out.append(f'VERDICT={res["verdict"]}')
    out += [f'NEED: {n}' for n in res['needs']]
    return out


def gate(path, net_charge=0, quarantine=True, min_h_charge=None, ask_h=True):
    """The charge gate for skill scripts: check the file just written, print the report, return 0 / 3 / 10.
    FAIL renames the file to <path>.QUARANTINE (unless quarantine=False); NEED keeps it for the user's answer."""
    try:
        res = check(str(path), net_charge, min_h_charge, ask_h)
    except Unreadable as e:
        print(f'CHARGE CHECK  cannot read {e}')
        print('VERDICT=FAIL')
        return 3
    print('\n'.join(report(res, path)))
    if res['verdict'] == 'FAIL':
        if quarantine:
            import os
            os.replace(path, f'{path}.QUARANTINE')
            print(f'{path} renamed to {path}.QUARANTINE: its charges are not usable. Tell the user which check '
                  f'failed; do not hand-edit the charges.')
        return 3
    return 10 if res['verdict'] == 'NEED' else 0


def main(argv):
    args, net, min_h = [], 0, None
    it = iter(argv)
    for a in it:
        if a in ('--net-charge', '--min-h-charge'):
            try:
                v = next(it)
                if a == '--net-charge':
                    net = int(v)
                else:
                    min_h = float(v)
            except (StopIteration, ValueError):
                print(__doc__.strip(), file=sys.stderr)
                return 2
        else:
            args.append(a)
    if len(args) != 1:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        res = check(args[0], net, min_h)
    except Unreadable as e:
        print(f'CHARGE CHECK  cannot read {e}')
        print('VERDICT=FAIL')
        return 2
    print('\n'.join(report(res, args[0])))
    return {'PASS': 0, 'FAIL': 3, 'NEED': 10}[res['verdict']]


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
