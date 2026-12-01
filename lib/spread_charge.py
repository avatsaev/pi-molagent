#!/usr/bin/env python3
"""
spread_charge.py — make each molecule add up to a whole number by spreading its leftover evenly over its atoms.
Stdlib only, login-safe. Use only after the user said yes to exactly this; solvent-pack runs it on its own copy
of a molecule whose leftover the charge check takes as rounding (at most 0.001 e).

usage: spread_charge.py FILE [FILE ...]
  FILE  LAMMPS data file (atom_style full or charge) or .mol2. Several files must hold the same atoms with the
        same charges (e.g. final.lmp + final.mol2 + final.data of one molecule); all get the same new charges.

For every molecule (atoms joined by bonds) whose total is off the nearest whole number, every atom of it gets the
same shift. New charges are written with 6 decimals, and the last rounding step goes to the atom with the largest
|q|, so the molecule adds up exactly as written. Files are edited in place; only the charge column changes.
Refuses, writing nothing, when the files disagree or a molecule is more than 0.5 e off (that is an error in the
charges, not a leftover). Run check_charges.py afterwards.

Exit 0 = done (or nothing to do), 3 = refused, 2 = usage error or unreadable file.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_charges import SECTIONS, Unreadable, charge_str, molecules, read_lammps, read_mol2  # noqa: E402

MAX_LEFTOVER = 0.5


def charge_tokens(path, lines):
    """{atom id: (line index, start, end)} of the charge token"""
    out, sec, style = {}, None, None
    mol2 = path.lower().endswith('.mol2')
    for k, line in enumerate(lines):
        s = line.strip()
        if mol2:
            if s.startswith('@<TRIPOS>'):
                sec = s
                continue
            col = 8 if sec == '@<TRIPOS>ATOM' else None
        else:
            body = line.split('#')[0].strip()
            head = re.sub(r'\s+', ' ', body)
            if k and head in SECTIONS:
                sec = head
                if sec == 'Atoms':
                    m = re.search(r'#\s*(\S+)', line)
                    style = m.group(1) if m else None
                continue
            if sec != 'Atoms' or not body:
                continue
            if style is None:
                style = 'full' if len(body.split()) >= 7 else 'charge'
            col = 3 if style == 'full' else 2
        if col is None:
            continue
        toks = list(re.finditer(r'\S+', line.split('#')[0] if not mol2 else line))
        if len(toks) > col:
            out[int(toks[0].group())] = (k, toks[col].start(), toks[col].end())
    return out


def main(argv):
    if not argv:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    data = []
    for p in argv:
        try:
            atoms, bonds = (read_mol2 if p.lower().endswith('.mol2') else read_lammps)(p)
            lines = open(p).read().split('\n')
        except (OSError, ValueError, IndexError, KeyError, StopIteration, Unreadable) as e:
            print(f'SPREAD  cannot read {p}: {e}')
            return 2
        data.append((p, atoms, bonds, lines, charge_tokens(p, lines)))
    p0, atoms0, bonds0 = data[0][:3]
    for p, atoms, _, _, tok in data:
        if set(atoms) != set(atoms0) or set(tok) != set(atoms0):
            print(f'SPREAD  refused: {p} and {p0} do not hold the same atoms')
            return 3
        diff = max(abs(atoms[i][0] - atoms0[i][0]) for i in atoms0)
        if diff > 1e-4:
            print(f'SPREAD  refused: {p} and {p0} carry different charges (up to {diff:.4f} e apart)')
            return 3
    new, plan = {}, []
    for ids in molecules(atoms0, bonds0):
        q = sum(atoms0[i][0] for i in ids)
        n = round(q)
        if abs(q - n) < 1e-6:
            continue
        if abs(q - n) > MAX_LEFTOVER:
            print(f'SPREAD  refused: atoms {ids[0]}-{ids[-1]} total {q:+.4f} e, more than {MAX_LEFTOVER} e from '
                  f'a whole number -- an error in the charges, not a leftover. Nothing was written.')
            return 3
        d = (n - q) / len(ids)
        qn = {i: round(atoms0[i][0] + d, 6) for i in ids}
        big = max(ids, key=lambda i: abs(qn[i]))
        qn[big] = round(qn[big] + (n - sum(qn.values())), 6)
        new.update(qn)
        plan.append((ids, q, n, d))
    if not plan:
        print('SPREAD  nothing to do: every molecule already adds up to a whole number')
        return 0
    for p, atoms, _, lines, tok in data:
        for i, qv in new.items():
            k, a, b = tok[i]
            s = f'{qv:.6f}'
            lines[k] = lines[k][:a] + s.rjust(b - a) + lines[k][b:] if len(s) < b - a else lines[k][:a] + s + lines[k][b:]
        with open(p, 'w') as f:
            f.write('\n'.join(lines))
    for ids, q, n, d in plan:
        print(f'SPREAD  atoms {ids[0]}-{ids[-1]} ({len(ids)} atoms): total {q:+.4f} e -> {charge_str(n)}, '
              f'{d:+.6f} e added to every atom')
    print('SPREAD  written: ' + ', '.join(p for p, *_ in data))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
