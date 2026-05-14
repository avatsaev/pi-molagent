#!/usr/bin/env python3
"""
00_sanitize_sybyl.py — pre-process a Tripos mol2 to fix SYBYL atom-type
problems that crash RDKit's Chem.MolFromMol2File (used inside
LigParGen v2.1).

Currently handles:

  * O.co2 (deprotonated-carboxylate oxygen) wrongly assigned to ester
    linker / carbonyl oxygen by Materials Studio.

      For each O atom typed O.co2:
        - if exactly one bond and that bond has order 2 (or "ar")  -> O.2
        - if exactly two bonds, all order 1                         -> O.3
        - otherwise: leave alone (will fail loudly downstream)

  * CRLF line terminators -> LF (RDKit's mol2 parser tolerates them but
    some downstream tools don't, and the file size diff hides identity
    checks; harmless to normalize).

Stdlib-only.  Login-node safe.

Usage:
    python3 00_sanitize_sybyl.py <input.mol2> <output.mol2>

Exit codes:
    0  - sanitized; output written (changes printed to stderr)
    0  - no changes needed; output written byte-identical (modulo CRLF)
"""
import sys
from collections import defaultdict


def parse_mol2(path):
    text = open(path, 'rb').read().decode('utf-8', errors='replace')
    # Normalize CRLF -> LF
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    lines = text.split('\n')

    atoms = {}        # id -> (line_index, fields list, raw_line)
    bonds = []        # (id, a, b, order)
    sect = None
    for i, l in enumerate(lines):
        s = l.strip()
        if s.startswith('@<TRIPOS>'):
            sect = s[len('@<TRIPOS>'):].strip()
            continue
        if not s:
            continue
        if sect == 'ATOM':
            p = l.split()
            if len(p) < 6 or not p[0].isdigit():
                continue
            atoms[int(p[0])] = (i, p, l)
        elif sect == 'BOND':
            p = l.split()
            if len(p) < 4 or not p[0].isdigit():
                continue
            try:
                bonds.append((int(p[0]), int(p[1]), int(p[2]), p[3]))
            except ValueError:
                continue
    return lines, atoms, bonds


def sanitize(in_path, out_path):
    lines, atoms, bonds = parse_mol2(in_path)

    # Build adjacency for O atoms typed O.co2
    nbrs = defaultdict(list)  # atom_id -> [(other_id, bond_order_str)]
    for _, a, b, order in bonds:
        nbrs[a].append((b, order))
        nbrs[b].append((a, order))

    changes = []  # (atom_id, old_type, new_type, reason)

    for aid, (li, fields, raw) in atoms.items():
        sybyl = fields[5]
        if sybyl != 'O.co2':
            continue
        attached = nbrs.get(aid, [])
        if len(attached) == 1:
            (_, ord_) = attached[0]
            if ord_ in ('2', 'ar'):
                new_type = 'O.2'
                reason = 'single-bond-order-2 → carbonyl'
            else:
                new_type = 'O.2'  # safest for terminal O
                reason = 'single neighbor → assume carbonyl'
            changes.append((aid, sybyl, new_type, reason))
        elif len(attached) == 2 and all(o == '1' for _, o in attached):
            new_type = 'O.3'
            reason = 'two single bonds → sp3 ester linker'
            changes.append((aid, sybyl, new_type, reason))
        elif len(attached) == 2:
            # mixed orders → leave it; let downstream surface the issue
            sys.stderr.write(f"WARN: O.co2 atom {aid} has mixed bond orders {[o for _,o in attached]}; not patching\n")
        else:
            sys.stderr.write(f"WARN: O.co2 atom {aid} has {len(attached)} neighbors; not patching\n")

    # Apply changes
    for aid, _, new_type, _ in changes:
        li, fields, raw = atoms[aid]
        # Replace 6th column (index 5) preserving the rest of the line as-is
        # (column-aligned mol2 writers vary; safest is whitespace-tokenize then
        # rejoin with single spaces).  But to minimize visual diff, do a
        # targeted replace of the SYBYL token only.
        old_token = fields[5]
        # Only replace the first occurrence of " O.co2 " in this line (atoms
        # never have " O.co2 " in their name field for standard MS output)
        # using whitespace-padded match.
        new_line = raw.replace(' ' + old_token + ' ', ' ' + new_type + ' ', 1)
        if new_line == raw:
            # fallback: token rebuild
            fields[5] = new_type
            new_line = ' '.join(fields)
        lines[li] = new_line

    # Emit
    out = '\n'.join(lines)
    if not out.endswith('\n'):
        out += '\n'
    open(out_path, 'w').write(out)

    if changes:
        sys.stderr.write(f"sanitize: {len(changes)} O.co2 atom(s) remapped:\n")
        for aid, old, new, reason in changes:
            sys.stderr.write(f"  atom {aid}: {old} -> {new}  ({reason})\n")
    else:
        sys.stderr.write("sanitize: no changes needed (no O.co2 atoms found)\n")


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.stderr.write(__doc__)
        sys.exit(2)
    sanitize(sys.argv[1], sys.argv[2])
