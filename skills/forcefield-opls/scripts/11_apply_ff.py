#!/usr/bin/env python3
"""
11_apply_ff.py — apply FF.txt coefficients to a VMD/TopoTools LAMMPS data file.

VMD produces a .data with empty Coeff sections (only type → name comments).
FF.txt (from 06_index_merge.py) has coefficients keyed by chem-env name tuples.
This script fills in the Coeff sections, producing a ready-to-simulate .lmp.

Key feature: name matching is ORDER-INVARIANT where appropriate:
  - Bond:  (A, B) == (B, A)
  - Angle: (A, B, C) == (C, B, A) — center atom fixed
  - Dihedral: (A, B, C, D) == (D, C, B, A)
  - Improper: center atom at position X (depends on style).

Usage:
  11_apply_ff.py <input.data> <FF.txt> <output.lmp>
    [--dihedral-style {nharmonic,opls,fourier}]  (default nharmonic, matches FF.txt style 4 = nharmonic 4-term)
    [--improper-style cvff]
"""
import sys
import re
import os
import argparse
from collections import OrderedDict


SECTIONS = ['Pair Coeffs', 'Bond Coeffs', 'Angle Coeffs',
            'Dihedral Coeffs', 'Improper Coeffs']


def parse_ff_txt(path):
    """Return dict: section_name -> OrderedDict keyed by name tuple -> list of coeff tokens.

    Names are KEPT VERBATIM (not sorted) — we canonicalize at lookup time.
    """
    out = {s: OrderedDict() for s in SECTIONS}
    current = None
    for line in open(path):
        s = line.rstrip('\n')
        if not s.strip():
            continue
        if s.strip().startswith('# '):
            m = re.match(r'#\s*(Pair Coeffs|Bond Coeffs|Angle Coeffs|Dihedral Coeffs|Improper Coeffs)',
                         s.strip())
            if m:
                current = m.group(1)
                continue
            # molecule sub-header (### anisole) — ignore
            continue
        if s.strip().startswith('###'):
            continue
        if current is None:
            continue
        # Data line: coefficients # NAME[-NAME...]
        if '#' not in s:
            continue
        coef_part, comment = s.split('#', 1)
        names = comment.strip().split('-')
        names = tuple(n.strip() for n in names)
        coefs = coef_part.split()
        out[current][names] = coefs
    return out


def canonicalize(name_tuple, kind):
    """Return a canonical form of the name tuple for matching.
    - Pair: singleton, no change.
    - Bond: sort.
    - Angle: preserve center; sort outer two (A,B,C) → (min(A,C), B, max(A,C)).
    - Dihedral: normalize by lex order of tuple vs reversed — pick smaller.
    - Improper: leave as-is (caller may try permutations).
    """
    t = name_tuple
    if kind == 'atom':
        return t
    if kind == 'bond':
        return tuple(sorted(t))
    if kind == 'angle':
        a, b, c = t
        lo, hi = (a, c) if a <= c else (c, a)
        return (lo, b, hi)
    if kind == 'dihedral':
        rev = tuple(reversed(t))
        return t if t <= rev else rev
    if kind == 'improper':
        return t
    return t


def parse_vmd_data(path):
    """Parse VMD/TopoTools LAMMPS data file.
    Returns dict with sections and type→name maps."""
    lines = open(path).readlines()

    # Extract type → name maps from Coeff comment blocks.
    # Block format:
    #   # <Section>
    #   #
    #   # <tid> <name>
    #   # <tid> <name>
    #   <blank line>  ← end of block
    # Sections appear in a fixed order. Parse each block until blank.
    coeff_names = {s: {} for s in SECTIONS}
    current = None
    for raw in lines:
        s = raw.strip()
        if s in ['# ' + h for h in SECTIONS] or s in SECTIONS:
            # entering a new section's comment block
            for h in SECTIONS:
                if s == '# ' + h or s == h:
                    current = h
                    break
            continue
        if s == '' or not s.startswith('#'):
            # blank or non-comment → end of comment block for that section
            current = None
            continue
        if current is None:
            continue
        # parse "# <tid> <names>"
        mm = re.match(r'#\s*(\d+)\s+([A-Za-z0-9_\-]+)\s*$', s)
        if mm:
            tid = int(mm.group(1))
            names = tuple(mm.group(2).split('-'))
            coeff_names[current][tid] = names

    # Also parse Masses for atom name→type_id mapping (in case we need elements)
    mass_info = {}
    i = 0
    while i < len(lines):
        if lines[i].strip() == 'Masses':
            j = i + 1
            while j < len(lines) and lines[j].strip() == '':
                j += 1
            while j < len(lines):
                t = lines[j].rstrip('\n').strip()
                if not t:
                    break
                # "1 12.011 # ANI_C1"
                mm = re.match(r'(\d+)\s+([\d.]+)(?:\s*#\s*([A-Za-z0-9_]+))?', t)
                if mm:
                    tid = int(mm.group(1))
                    mass = float(mm.group(2))
                    nm = mm.group(3)
                    mass_info[tid] = (mass, nm)
                else:
                    break
                j += 1
            break
        i += 1
    # Merge with coeff_names['Pair Coeffs'] if present
    if 'Pair Coeffs' in coeff_names:
        for tid, nms in coeff_names['Pair Coeffs'].items():
            # nms may be (name,) — keep as atom name
            if tid not in mass_info:
                mass_info[tid] = (None, nms[0] if nms else None)
            elif mass_info[tid][1] is None:
                mass_info[tid] = (mass_info[tid][0], nms[0] if nms else None)
    return dict(lines=lines, coeff_names=coeff_names, mass_info=mass_info)


def lookup(ff, kind_section, name_tuple, kind):
    """Look up coefficients by canonical form. Returns (coefs, matched_key) or (None, None)."""
    can = canonicalize(name_tuple, kind)
    for k, v in ff[kind_section].items():
        if canonicalize(k, kind) == can:
            return v, k
    return None, None


def lookup_improper(ff, name_tuple):
    """Improper lookup: try all 6 permutations of the 3 outer atoms around the center.
    FF.txt stores impropers in LigParGen's order (not always center-first).
    Try both center-first and center-last conventions with permuted outers."""
    import itertools
    for key in ff['Improper Coeffs']:
        if sorted(key) == sorted(name_tuple):
            return ff['Improper Coeffs'][key], key
    return None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input_data')
    ap.add_argument('ff_txt')
    ap.add_argument('output_lmp')
    ap.add_argument('--dihedral-style', default='nharmonic')
    ap.add_argument('--improper-style', default='cvff')
    args = ap.parse_args()

    vmd = parse_vmd_data(args.input_data)
    ff = parse_ff_txt(args.ff_txt)

    print(f"# 11_apply_ff.py")
    print(f"INPUT_DATA={args.input_data}")
    print(f"FF_TXT={args.ff_txt}")
    for s in SECTIONS:
        print(f"VMD {s}: {len(vmd['coeff_names'][s])} types")
        print(f"FF  {s}: {len(ff[s])} entries")

    # Build coefficient blocks to insert
    coefs_blocks = {s: [] for s in SECTIONS}
    misses = {s: [] for s in SECTIONS}

    kind_for = {
        'Pair Coeffs': 'atom',
        'Bond Coeffs': 'bond',
        'Angle Coeffs': 'angle',
        'Dihedral Coeffs': 'dihedral',
        'Improper Coeffs': 'improper',
    }

    for sec in SECTIONS:
        for tid in sorted(vmd['coeff_names'][sec]):
            names = vmd['coeff_names'][sec][tid]
            if sec == 'Improper Coeffs':
                coefs, matched = lookup_improper(ff, names)
            else:
                coefs, matched = lookup(ff, sec, names, kind_for[sec])
            if coefs is None:
                misses[sec].append((tid, names))
                # Use zero fallback
                if sec == 'Pair Coeffs':
                    coefs = ['0.0', '0.0']
                elif sec == 'Bond Coeffs':
                    coefs = ['0.0', '1.0']
                elif sec == 'Angle Coeffs':
                    coefs = ['0.0', '120.0']
                elif sec == 'Dihedral Coeffs':
                    coefs = ['4', '0.0', '0.0', '0.0', '0.0']
                elif sec == 'Improper Coeffs':
                    coefs = ['0.0', '-1', '2']
            # LAMMPS improper_style cvff requires d and n as integers.
            if sec == 'Improper Coeffs' and args.improper_style == 'cvff' and coefs:
                try:
                    coefs = [coefs[0],
                             str(int(float(coefs[1]))),
                             str(int(float(coefs[2])))]
                except (ValueError, IndexError):
                    pass
            coefs_blocks[sec].append((tid, names, coefs))

    # Report misses
    total_miss = sum(len(m) for m in misses.values())
    print(f"TOTAL_MISSES={total_miss}")
    for sec, ms in misses.items():
        if ms:
            print(f"MISS {sec}: {len(ms)}")
            for tid, nms in ms[:5]:
                print(f"  - type {tid}: {'-'.join(nms)}")

    # Write output: preserve VMD header, replace Coeff sections
    lines = list(vmd['lines'])
    out = []
    i = 0
    # Identify replacement ranges
    # For each section: find its header line, then skip contents until blank or next section
    section_range = {}
    for idx, l in enumerate(lines):
        s = l.strip()
        for hdr in SECTIONS:
            if s == hdr or s == '# ' + hdr or s.startswith('# ' + hdr):
                # start
                if hdr not in section_range:
                    section_range[hdr] = [idx, idx]
    # End of each range = up to the next header line or blank-before-capital-section
    # Simpler: re-parse carefully.
    # We'll emit each line, but when we enter a coefficient block, replace its body with ours.
    header_set = set(['# ' + h for h in SECTIONS])
    i = 0
    while i < len(lines):
        l = lines[i]
        s = l.strip()
        replaced = False
        if s in header_set:
            hdr = s[2:]  # strip '# '
            # Emit real LAMMPS header (uncommented) + coefficients + blank
            out.append(hdr + '\n\n')
            for tid, nms, coefs in coefs_blocks[hdr]:
                name_str = '-'.join(nms)
                out.append(f"{tid:4d} {' '.join(coefs)} # {name_str}\n")
            out.append('\n')
            # Skip the original comment-block body: consume until blank line,
            # stopping before another section header.
            j = i + 1
            while j < len(lines):
                ts = lines[j].strip()
                if ts in header_set:
                    break
                if ts == '':
                    j += 1
                    break
                if ts.startswith('#'):
                    j += 1
                    continue
                break
            i = j
            replaced = True
        if not replaced:
            out.append(l)
            i += 1

    with open(args.output_lmp, 'w') as f:
        f.writelines(out)
    print(f"OUTPUT={args.output_lmp}")


if __name__ == '__main__':
    main()
