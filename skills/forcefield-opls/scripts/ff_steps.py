"""ff_steps.py -- the steps finalize.py runs after LigParGen, one function each.

STEPS maps the file name each step had as a script of its own to its main(); finalize.py runs
them by that name, with the command line the script took.
"""

import argparse
import os
import re
import sys
from collections import Counter
from collections import OrderedDict
from collections import defaultdict
from pathlib import Path


# ============================================================================
# 01_validate_topology.py: 01_validate_topology.py — verify that LigParGen's .lmp bond topology
# ============================================================================

def validate_parse_mol2_bonds_and_elements(path):
    atoms = {}
    bonds = []
    section = None
    for l in open(path):
        s = l.strip()
        if s.startswith('@<TRIPOS>'):
            section = s[len('@<TRIPOS>'):].strip()
            continue
        if section == 'ATOM' and s:
            p = s.split()
            if len(p) < 6:
                continue
            aid = int(p[0])
            # Element: try col 6 (SYBYL) first, fall back to col 2
            e = p[5].split('.')[0]
            if len(e) == 2 and e[1].islower():
                el = e[0].upper() + e[1].lower()
            elif e and e[0].isupper() and (len(e) == 1 or not e[1].islower()):
                el = e[0]
            else:
                # chem-env name → parse element letter
                import re
                m = re.search(r'([A-Z][a-z]?)(\d+)$', p[1])
                el = m.group(1) if m else p[1][0]
            atoms[aid] = el
        elif section == 'BOND' and s:
            p = s.split()
            if len(p) >= 3:
                bonds.append((int(p[1]), int(p[2])))
    return atoms, bonds

def validate_parse_lmp_bonds_and_elements(path):
    atoms = {}
    bonds = []
    type2elem = {}
    lines = open(path).readlines()

    # Masses
    i = 0
    while i < len(lines):
        if lines[i].strip() == 'Masses':
            j = i + 1
            while j < len(lines) and lines[j].strip() == '':
                j += 1
            while j < len(lines):
                t = lines[j].strip()
                if not t or t[0].isalpha():
                    break
                pp = t.split()
                try:
                    tid = int(pp[0])
                    m = float(pp[1])
                except Exception:
                    break
                for thresh, sym in [(1.5, 'H'), (14.0, 'C'), (15.0, 'N'),
                                    (17.0, 'O'), (20.0, 'F'), (33.0, 'S'),
                                    (37.0, 'Cl'), (82.0, 'Br'), (128.0, 'I'),
                                    (32.0, 'P')]:
                    if m < thresh:
                        type2elem[tid] = sym
                        break
                else:
                    type2elem[tid] = 'X'
                j += 1
            break
        i += 1

    # Atoms
    i = 0
    while i < len(lines):
        if lines[i].strip().startswith('Atoms'):
            j = i + 1
            while j < len(lines) and lines[j].strip() == '':
                j += 1
            while j < len(lines):
                t = lines[j].strip()
                if not t:
                    break
                pp = t.split()
                try:
                    aid = int(pp[0])
                    tid = int(pp[2])
                    atoms[aid] = type2elem.get(tid, 'X')
                except Exception:
                    break
                j += 1
            break
        i += 1

    # Bonds
    i = 0
    while i < len(lines):
        if lines[i].strip().startswith('Bonds'):
            j = i + 1
            while j < len(lines) and lines[j].strip() == '':
                j += 1
            while j < len(lines):
                t = lines[j].strip()
                if not t:
                    break
                pp = t.split()
                try:
                    a = int(pp[2]); b = int(pp[3])
                    bonds.append((a, b))
                except Exception:
                    break
                j += 1
            break
        i += 1
    return atoms, bonds

def validate_bond_element_histogram(atoms, bonds):
    return Counter(tuple(sorted([atoms[a], atoms[b]])) for (a, b) in bonds)

def validate_main():
    ap = argparse.ArgumentParser()
    ap.add_argument('reference_mol2')
    ap.add_argument('ligpargen_lmp')
    ap.add_argument('--allow-diff', type=int, default=0)
    args = ap.parse_args()

    ra, rb = validate_parse_mol2_bonds_and_elements(args.reference_mol2)
    la, lb = validate_parse_lmp_bonds_and_elements(args.ligpargen_lmp)

    rh = validate_bond_element_histogram(ra, rb)
    lh = validate_bond_element_histogram(la, lb)
    print(f"REF_BONDS={len(rb)}  elements={dict(rh)}")
    print(f"LMP_BONDS={len(lb)}  elements={dict(lh)}")

    diff_add = lh - rh  # extra bonds in lmp
    diff_miss = rh - lh  # bonds missing in lmp
    n_add = sum(diff_add.values())
    n_miss = sum(diff_miss.values())
    print(f"EXTRA_IN_LMP={dict(diff_add)}")
    print(f"MISSING_IN_LMP={dict(diff_miss)}")
    total_diff = n_add + n_miss
    print(f"TOTAL_DIFF={total_diff}")

    if total_diff <= args.allow_diff:
        print("TOPOLOGY_VALID=yes")
        sys.exit(0)
    print("TOPOLOGY_VALID=no")
    sys.exit(1)


# ============================================================================
# 11_apply_ff.py: 11_apply_ff.py — apply FF.txt coefficients to a VMD/TopoTools LAMMPS data file.
# ============================================================================

apply_ff_SECTIONS = ['Pair Coeffs', 'Bond Coeffs', 'Angle Coeffs',
            'Dihedral Coeffs', 'Improper Coeffs']

def apply_ff_parse_ff_txt(path):
    """Return dict: section_name -> OrderedDict keyed by name tuple -> list of coeff tokens.

    Names are KEPT VERBATIM (not sorted) — we canonicalize at lookup time.
    """
    out = {s: OrderedDict() for s in apply_ff_SECTIONS}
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

def apply_ff_canonicalize(name_tuple, kind):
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

def apply_ff_parse_vmd_data(path):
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
    coeff_names = {s: {} for s in apply_ff_SECTIONS}
    current = None
    for raw in lines:
        s = raw.strip()
        if s in ['# ' + h for h in apply_ff_SECTIONS] or s in apply_ff_SECTIONS:
            # entering a new section's comment block
            for h in apply_ff_SECTIONS:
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

def apply_ff_lookup(ff, kind_section, name_tuple, kind):
    """Look up coefficients by canonical form. Returns (coefs, matched_key) or (None, None)."""
    can = apply_ff_canonicalize(name_tuple, kind)
    for k, v in ff[kind_section].items():
        if apply_ff_canonicalize(k, kind) == can:
            return v, k
    return None, None

def apply_ff_lookup_improper(ff, name_tuple):
    """Improper lookup: try all 6 permutations of the 3 outer atoms around the center.
    FF.txt stores impropers in LigParGen's order (not always center-first).
    Try both center-first and center-last conventions with permuted outers."""
    import itertools
    for key in ff['Improper Coeffs']:
        if sorted(key) == sorted(name_tuple):
            return ff['Improper Coeffs'][key], key
    return None, None

def apply_ff_main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input_data')
    ap.add_argument('ff_txt')
    ap.add_argument('output_lmp')
    ap.add_argument('--dihedral-style', default='nharmonic')
    ap.add_argument('--improper-style', default='cvff')
    args = ap.parse_args()

    vmd = apply_ff_parse_vmd_data(args.input_data)
    ff = apply_ff_parse_ff_txt(args.ff_txt)

    print(f"# 11_apply_ff.py")
    print(f"INPUT_DATA={args.input_data}")
    print(f"FF_TXT={args.ff_txt}")
    for s in apply_ff_SECTIONS:
        print(f"VMD {s}: {len(vmd['coeff_names'][s])} types")
        print(f"FF  {s}: {len(ff[s])} entries")

    # Build coefficient blocks to insert
    coefs_blocks = {s: [] for s in apply_ff_SECTIONS}
    misses = {s: [] for s in apply_ff_SECTIONS}

    kind_for = {
        'Pair Coeffs': 'atom',
        'Bond Coeffs': 'bond',
        'Angle Coeffs': 'angle',
        'Dihedral Coeffs': 'dihedral',
        'Improper Coeffs': 'improper',
    }

    for sec in apply_ff_SECTIONS:
        for tid in sorted(vmd['coeff_names'][sec]):
            names = vmd['coeff_names'][sec][tid]
            if sec == 'Improper Coeffs':
                coefs, matched = apply_ff_lookup_improper(ff, names)
            else:
                coefs, matched = apply_ff_lookup(ff, sec, names, kind_for[sec])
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
        for hdr in apply_ff_SECTIONS:
            if s == hdr or s == '# ' + hdr or s.startswith('# ' + hdr):
                # start
                if hdr not in section_range:
                    section_range[hdr] = [idx, idx]
    # End of each range = up to the next header line or blank-before-capital-section
    # Simpler: re-parse carefully.
    # We'll emit each line, but when we enter a coefficient block, replace its body with ours.
    header_set = set(['# ' + h for h in apply_ff_SECTIONS])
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


# ============================================================================
# 13_write_named_mol2.py: 13_write_named_mol2.py — write a human-readable mol2 alongside the final .lmp.
# ============================================================================

def named_mol2_parse_final_lmp(path):
    """Pull out atoms (with charges + type ids) and type-name map from Pair Coeffs."""
    atoms = {}                 # aid → {mol, type_id, q, x, y, z}
    type_name = {}             # type_id → chem-env name
    with open(path) as f:
        lines = f.readlines()

    # Parse Pair Coeffs for type names (trailing # NAME comments)
    in_pair = False
    for line in lines:
        s = line.strip()
        if s.startswith('Pair Coeffs'):
            in_pair = True
            continue
        if in_pair:
            if not s:
                if type_name:
                    in_pair = False
                continue
            if s and s.split()[0].isdigit() and '#' in s:
                tid = int(s.split()[0])
                name = s.split('#', 1)[1].strip()
                type_name[tid] = name

    # Parse Atoms section
    in_atoms = False
    for line in lines:
        s = line.strip()
        if s.startswith('Atoms'):
            in_atoms = True
            continue
        if in_atoms:
            if not s:
                if atoms:
                    break
                continue
            p = s.split()
            if len(p) >= 7 and p[0].isdigit():
                atoms[int(p[0])] = {
                    'mol': int(p[1]), 'type_id': int(p[2]), 'q': float(p[3]),
                    'x': float(p[4]), 'y': float(p[5]), 'z': float(p[6]),
                }
    return atoms, type_name

def named_mol2_parse_mol2_bonds_and_sybyl(path):
    """Return (sybyl_per_atom_id, bonds_list) — bonds_list of dicts."""
    sybyl = {}
    bonds = []
    sec = None
    for line in open(path):
        t = line.strip()
        if t.startswith('@<TRIPOS>'):
            sec = t[len('@<TRIPOS>'):].strip()
            continue
        if not t:
            continue
        if sec == 'ATOM':
            p = t.split()
            if len(p) >= 6 and p[0].isdigit():
                sybyl[int(p[0])] = p[5]
        elif sec == 'BOND':
            p = t.split()
            if len(p) >= 4 and p[0].isdigit():
                bonds.append({'a': int(p[1]), 'b': int(p[2]), 'order': p[3]})
    return sybyl, bonds

def named_mol2_write_named_mol2(atoms, type_name, sybyl, bonds, out_path, title='stitched'):
    n_atoms = len(atoms)
    n_bonds = len(bonds)
    with open(out_path, 'w') as f:
        f.write(f'# Named mol2 written by 13_write_named_mol2.py\n')
        f.write('@<TRIPOS>MOLECULE\n')
        f.write(f'{title}\n')
        f.write(f' {n_atoms} {n_bonds} 0 0 0\n')
        f.write('SMALL\nUSER_CHARGES\n\n')
        f.write('@<TRIPOS>ATOM\n')
        for aid in sorted(atoms.keys()):
            a = atoms[aid]
            name = type_name.get(a['type_id'], f'T{a["type_id"]}')
            # mol2 atom-name col should be <=8 chars for most readers; trim if needed
            name_out = name if len(name) <= 8 else name[:8]
            sybyl_out = sybyl.get(aid, 'X')
            f.write(f' {aid:6d} {name_out:<8s} '
                    f'{a["x"]:12.6f} {a["y"]:12.6f} {a["z"]:12.6f} '
                    f'{sybyl_out:<8s} 1 RES {a["q"]:.6f}\n')
        f.write('@<TRIPOS>BOND\n')
        for i, b in enumerate(bonds, 1):
            f.write(f' {i:6d} {b["a"]:6d} {b["b"]:6d} {b["order"]}\n')

def named_mol2_main():
    ap = argparse.ArgumentParser()
    ap.add_argument('final_lmp')
    ap.add_argument('original_mol2')
    ap.add_argument('output_mol2')
    args = ap.parse_args()

    atoms, type_name = named_mol2_parse_final_lmp(args.final_lmp)
    sybyl, bonds = named_mol2_parse_mol2_bonds_and_sybyl(args.original_mol2)
    title = Path(args.output_mol2).stem
    named_mol2_write_named_mol2(atoms, type_name, sybyl, bonds, args.output_mol2, title)
    print(f'# wrote {len(atoms)} atoms, {len(bonds)} bonds → {args.output_mol2}')
    missing = [tid for tid in set(a['type_id'] for a in atoms.values())
               if tid not in type_name]
    if missing:
        print(f'# WARNING: {len(missing)} type ids missing names (used T<id>): '
              f'{missing[:5]}')


# ============================================================================
# 16_fix_masses.py: 16_fix_masses.py — ensure a LAMMPS data file's Masses section uses the
# ============================================================================

# Element-symbol → standard atomic weight fallback, used only if ref lookup fails.
# Values match LigParGen / OPLS conventions (e.g. S=32.067, not isotopic).
masses_ELEMENT_MASS = {
    'H': 1.008,    'He': 4.002602,
    'Li': 6.94,    'Be': 9.0121831, 'B': 10.81,    'C': 12.011,
    'N': 14.007,   'O': 15.999,     'F': 18.998403, 'Ne': 20.1797,
    'Na': 22.98977,'Mg': 24.305,    'Al': 26.9815385,'Si': 28.085,
    'P': 30.973762,'S': 32.067,    'Cl': 35.453,    'Ar': 39.948,
    'K': 39.0983,  'Ca': 40.078,
    'Br': 79.904,
    'I': 126.90447,
}

def masses_read_masses(path):
    """Return dict name -> mass_str from Masses section (name from # comment)."""
    out = {}
    with open(path) as f:
        lines = f.readlines()
    j = None
    for i, ln in enumerate(lines):
        if ln.strip() == 'Masses':
            j = i + 1
            break
    while j and j < len(lines):
        s = lines[j].strip()
        if not s:
            j += 1
            continue
        if s[0].isalpha():
            break
        m = re.match(r'(\d+)\s+([\d.eE+-]+)\s*(?:#\s*(\S+))?', s)
        if m:
            _, mass, name = m.group(1), m.group(2), m.group(3)
            if name:
                out[name] = mass
        j += 1
    return out

def masses_read_pair_coef_names(path):
    """Read Pair Coeffs section: type_id -> chem-env name."""
    out = {}
    in_p = False
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            bare = s.split('#', 1)[0].strip()
            if bare == 'Pair Coeffs':
                in_p = True
                continue
            if in_p:
                if not s:
                    if out:
                        break
                    continue
                if s and s[0].isalpha() and 'Coeff' not in bare:
                    break
                # Match a numeric tid + (any whitespace tokens) + comment
                m = re.match(r'(\d+)\s+\S+(?:\s+\S+)?\s*#\s*(\S+)', s)
                if m:
                    out[int(m.group(1))] = m.group(2)
    return out

def masses_guess_element_from_name(name):
    """Heuristic: chem-env names follow `<MOL>_<E><number>` (e.g. WHO_C7,
    PM6_Cl1, Y6_S1). Element token is the alpha prefix after the
    underscore. Try 2-letter first, then 1-letter."""
    if '_' not in name:
        # Fall back to leading alpha chars of full name
        head = re.match(r'([A-Za-z]+)', name)
        token = head.group(1) if head else ''
    else:
        suffix = name.split('_', 1)[1]
        head = re.match(r'([A-Za-z]+)', suffix)
        token = head.group(1) if head else ''
    if not token:
        return None
    # Try 2-letter (e.g. Cl, Br) before 1-letter (C, B).
    if len(token) >= 2:
        cand2 = token[0].upper() + token[1].lower()
        if cand2 in masses_ELEMENT_MASS:
            return cand2
    cand1 = token[0].upper()
    if cand1 in masses_ELEMENT_MASS:
        return cand1
    return None

def masses_main():
    data_path, ref_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
    ref_masses = masses_read_masses(ref_path)
    with open(data_path) as f:
        lines = f.readlines()

    # Detect whether target has a Masses section.
    has_masses = any(ln.strip() == 'Masses' for ln in lines)

    if has_masses:
        # Path (a): update existing block in place.
        i = 0
        out = []
        while i < len(lines):
            out.append(lines[i])
            if lines[i].strip() == 'Masses':
                out.append(lines[i + 1])  # blank line
                i += 2
                while i < len(lines):
                    s = lines[i].strip()
                    if not s:
                        out.append(lines[i])
                        i += 1
                        continue
                    if s[0].isalpha():
                        break
                    m = re.match(
                        r'(\s*\d+\s+)([\d.eE+-]+)(\s*#\s*(\S+).*)?$',
                        lines[i].rstrip('\n'))
                    if m and m.group(4) and m.group(4) in ref_masses:
                        new = (f"{m.group(1)}{ref_masses[m.group(4)]}"
                               f"{m.group(3) or ''}\n")
                        out.append(new)
                    else:
                        out.append(lines[i])
                    i += 1
            else:
                i += 1
        with open(out_path, 'w') as f:
            f.writelines(out)
        print(f"# masses updated (existing block): {out_path}")
        return

    # Path (b): no Masses block — create one.
    tid2name = masses_read_pair_coef_names(data_path)
    if not tid2name:
        print(f"ERROR: target has no Masses block AND no parseable "
              f"Pair Coeffs comments in {data_path}")
        sys.exit(1)

    # Build masses block: prefer ref_masses[name], else fall back to
    # element-symbol heuristic on chem-env name.
    masses_lines = ['Masses\n', '\n']
    fallbacks, failures = [], []
    for tid in sorted(tid2name):
        nm = tid2name[tid]
        mass = ref_masses.get(nm)
        if mass is None:
            element = masses_guess_element_from_name(nm)
            if element is not None:
                mass = f"{masses_ELEMENT_MASS[element]:.6f}"
                fallbacks.append((nm, element, mass))
            else:
                failures.append(nm)
                mass = '1.0'
        masses_lines.append(f" {tid} {mass} # {nm}\n")
    masses_lines.append('\n')

    if fallbacks:
        print(f"# Masses fallback (ref miss, element-guess): "
              f"{len(fallbacks)} types")
        for nm, el, ms in fallbacks[:5]:
            print(f"  - {nm} -> {el} ({ms})")
    if failures:
        print(f"# Masses FAILURE (no ref, no element guess): "
              f"{len(failures)} types defaulted to 1.0")
        for nm in failures[:5]:
            print(f"  - {nm}")

    # Insert before "Atoms" section.
    out = []
    inserted = False
    for line in lines:
        s = line.strip()
        bare = s.split('#', 1)[0].strip()
        if not inserted and (bare == 'Atoms' or bare.startswith('Atoms')):
            out.extend(masses_lines)
            inserted = True
        out.append(line)
    if not inserted:
        print(f"ERROR: no Atoms section found in {data_path}")
        sys.exit(1)
    with open(out_path, 'w') as f:
        f.writelines(out)
    print(f"# masses created (new block, {len(tid2name)} types): {out_path}")


# ============================================================================
# 16b_fix_charges.py: 16b_fix_charges.py — copy CM1A-LBCC charges from a reference LAMMPS data
# ============================================================================

def charges_parse_pair_names(path):
    """Pair Coeffs: type_id -> chem-env name."""
    out = {}
    in_p = False
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            bare = s.split('#', 1)[0].strip()
            if bare == 'Pair Coeffs':
                in_p = True
                continue
            if in_p:
                if not s:
                    if out:
                        break
                    continue
                if s and s[0].isalpha() and 'Coeff' not in bare:
                    break
                m = re.match(r'(\d+)\s+\S+(?:\s+\S+)?\s*#\s*(\S+)', s)
                if m:
                    out[int(m.group(1))] = m.group(2)
    return out

def charges_parse_atoms(path):
    """Atoms section -> list of dicts with id, mol, type, q, x, y, z, comment."""
    out = []
    in_a = False
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            bare = s.split('#', 1)[0].strip()
            if bare == 'Atoms' or bare.startswith('Atoms'):
                in_a = True
                continue
            if in_a:
                if not s:
                    if out:
                        break
                    continue
                if not s.split()[0].isdigit():
                    if out:
                        break
                    continue
                cleaned = s.split('#', 1)
                data = cleaned[0].split()
                if len(data) < 7:
                    continue
                comment = ('#' + cleaned[1]) if len(cleaned) > 1 else ''
                out.append({
                    'id': int(data[0]),
                    'mol': data[1],
                    'type': int(data[2]),
                    'q': float(data[3]),
                    'x': float(data[4]),
                    'y': float(data[5]),
                    'z': float(data[6]),
                    'comment': comment.rstrip('\n'),
                    'raw_x': data[4],
                    'raw_y': data[5],
                    'raw_z': data[6],
                })
    return out

def charges_main():
    if len(sys.argv) < 4:
        print("Usage: 16b_fix_charges.py <target.lmp> <reference.lmp> <out.lmp>")
        sys.exit(2)
    target_path, ref_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]

    target_atoms = charges_parse_atoms(target_path)
    ref_atoms = charges_parse_atoms(ref_path)

    target_pair = charges_parse_pair_names(target_path)
    ref_pair = charges_parse_pair_names(ref_path)

    if not target_atoms:
        print(f"ERROR: no atoms parsed from target {target_path}")
        sys.exit(1)
    if not ref_atoms:
        print(f"ERROR: no atoms parsed from reference {ref_path}")
        sys.exit(1)
    if len(target_atoms) != len(ref_atoms):
        print(f"WARN: atom count mismatch — target={len(target_atoms)} "
              f"ref={len(ref_atoms)}")

    # Build xyz -> charge maps at 4-, 3-, 2-decimal tolerances.
    def keyed(a, dp):
        return (round(a['x'], dp), round(a['y'], dp), round(a['z'], dp))

    # Safety: detect collisions (multiple ref atoms at same xyz key) so that
    # silent last-write-wins doesn't mask a wrong charge assignment. We still
    # build the map (for the no-collision case), but warn if collisions
    # exist at the tightest workable tolerance.
    def build_map(atoms, dp):
        out = {}
        coll = set()
        for a in atoms:
            k = keyed(a, dp)
            if k in out and out[k]['id'] != a['id']:
                coll.add(k)
            out[k] = a
        return out, coll

    ref_4, coll_4 = build_map(ref_atoms, 4)
    ref_3, coll_3 = build_map(ref_atoms, 3)
    ref_2, coll_2 = build_map(ref_atoms, 2)
    if coll_4:
        print(f"# WARN: {len(coll_4)} reference atoms collide at 4dp xyz")
    if coll_3 and not coll_4:
        # If 3dp collides but 4dp doesn't, we still prefer 4dp matches first
        # (the loop below tries 4dp before 3dp), so this is just informational.
        print(f"# INFO: {len(coll_3)} reference atoms collide at 3dp xyz; "
              f"4dp tier is unique — no issue if all targets match at 4dp")

    matched_4 = matched_3 = matched_2 = 0
    fail = []
    target_charges = {}
    name_mismatches = []

    for a in target_atoms:
        ref = ref_4.get(keyed(a, 4))
        match_dp = 4
        if ref is None:
            ref = ref_3.get(keyed(a, 3))
            match_dp = 3
        if ref is None:
            ref = ref_2.get(keyed(a, 2))
            match_dp = 2
        if ref is None:
            fail.append(a['id'])
            target_charges[a['id']] = a['q']
            continue
        if match_dp == 4:
            matched_4 += 1
        elif match_dp == 3:
            matched_3 += 1
        else:
            matched_2 += 1
        target_charges[a['id']] = ref['q']
        # Cross-check chem-env name agreement.
        tn = target_pair.get(a['type'])
        rn = ref_pair.get(ref['type'])
        if tn and rn and tn != rn:
            name_mismatches.append((a['id'], tn, rn))

    matched = matched_4 + matched_3 + matched_2
    print(f"# 16b_fix_charges: target={len(target_atoms)} ref={len(ref_atoms)}")
    print(f"# matched: 4dp={matched_4} 3dp={matched_3} 2dp={matched_2} "
          f"total={matched}/{len(target_atoms)}")
    if fail:
        print(f"# WARN: {len(fail)} atoms had NO xyz match — kept original "
              f"charge. Showing first 5 ids: {fail[:5]}")
    if name_mismatches:
        print(f"# WARN: {len(name_mismatches)} chem-env name mismatches "
              f"(first 5):")
        for mm in name_mismatches[:5]:
            print(f"  - aid={mm[0]} target='{mm[1]}' ref='{mm[2]}'")

    # Net-charge sanity check.
    sum_old = sum(a['q'] for a in target_atoms)
    sum_new = sum(target_charges[a['id']] for a in target_atoms)
    print(f"# net charge: target_old={sum_old:.6f}  → new={sum_new:.6f}")

    # Rewrite Atoms section with new charges (keep id/mol/type/xyz/comment
    # exactly as in target — only charge column changes).
    with open(target_path) as fh:
        lines = fh.readlines()
    out = []
    in_a = False
    for line in lines:
        s = line.strip()
        bare = s.split('#', 1)[0].strip()
        if bare == 'Atoms' or bare.startswith('Atoms'):
            in_a = True
            out.append(line)
            continue
        if in_a:
            if not s:
                out.append(line)
                # Don't break here — we need to copy any trailing lines too.
                # The "in atoms" boolean stops once we see a non-atom data line.
                continue
            toks = s.split()
            if not toks or not toks[0].isdigit():
                in_a = False
                out.append(line)
                continue
            cleaned = s.split('#', 1)
            data = cleaned[0].split()
            comment = ('  #' + cleaned[1]) if len(cleaned) > 1 else ''
            comment = comment.rstrip('\n')
            aid = int(data[0])
            mol = data[1]
            tid = data[2]
            x, y, z = data[4], data[5], data[6]
            new_q = target_charges.get(aid, float(data[3]))
            out.append(
                f" {aid} {mol} {tid} {new_q:.6f} {x} {y} {z}{comment}\n")
        else:
            out.append(line)
    with open(out_path, 'w') as fh:
        fh.writelines(out)
    print(f"# wrote {out_path}")


# ============================================================================
# 17_fix_improper_centers.py: 17_fix_improper_centers.py — enforce central-atom-at-position-1 for every
# ============================================================================

def imp_centres_parse_mol2_bonds_by_coord(path):
    """Return (coord_of_mol2_atom_id → mol2_id, adjacency dict keyed by mol2_id).
    We match LAMMPS atoms to mol2 atoms by coordinate (3dp rounding with -0.0→0.0)."""
    atoms_by_coord = {}
    xyz_by_id = {}
    adj = defaultdict(set)
    with open(path) as f:
        lines = f.readlines()
    mode = None
    for line in lines:
        t = line.strip()
        if t.startswith('@<TRIPOS>ATOM'):
            mode = 'a'; continue
        if t.startswith('@<TRIPOS>BOND'):
            mode = 'b'; continue
        if t.startswith('@<TRIPOS>'):
            mode = None; continue
        if not t:
            continue
        p = t.split()
        if mode == 'a' and len(p) >= 5 and p[0].isdigit():
            aid = int(p[0])
            def norm(v): return 0.0 if abs(v) < 5e-4 else v
            x, y, z = norm(float(p[2])), norm(float(p[3])), norm(float(p[4]))
            atoms_by_coord[(round(x, 3), round(y, 3), round(z, 3))] = aid
            xyz_by_id[aid] = (x, y, z)
        elif mode == 'b' and len(p) >= 3 and p[0].isdigit():
            a, b = int(p[1]), int(p[2])
            adj[a].add(b); adj[b].add(a)
    return atoms_by_coord, adj, xyz_by_id

imp_centres_COORD_TOL = 1e-2

def imp_centres_nearest_within(key, xyz, atoms_by_coord, xyz_by_id, tol=imp_centres_COORD_TOL):
    """Neighbour-cell fallback for the exact rounded-key lookup.

    An exact key match fails whenever a coordinate sits on a rounding boundary.
    A mol2 written with four decimals can hold 21.6725, which rounds to 21.672;
    the same atom round-tripped through VMD comes back as 21.672501, which
    rounds to 21.673. The two are 1e-6 A apart and are the same atom, but their
    keys differ, so the atom was silently dropped from the mapping and every
    improper touching it kept whatever centre VMD had guessed -- position 4 for
    some fused-ring sp2 centres, which is wrong under improper_style harmonic.
    It grew with molecule size: 0 dropped atoms on a 158-atom monomer, 9 on a
    470-atom 3-mer, 18 on a 782-atom 5-mer.

    So: look in the 26 neighbouring cells too and take the nearest real atom
    within tol. Bonded atoms are never closer than ~0.9 A, so a 0.01 A window
    cannot match the wrong one.
    """
    best = None
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                k = (round(key[0] + dx * 0.001, 3),
                     round(key[1] + dy * 0.001, 3),
                     round(key[2] + dz * 0.001, 3))
                aid = atoms_by_coord.get(k)
                if aid is None:
                    continue
                p = xyz_by_id[aid]
                d = ((p[0] - xyz[0]) ** 2 + (p[1] - xyz[1]) ** 2
                     + (p[2] - xyz[2]) ** 2) ** 0.5
                if d <= tol and (best is None or d < best[0]):
                    best = (d, aid)
    return best[1] if best else None

def imp_centres_parse_lmp(path):
    with open(path) as f:
        lines = f.readlines()
    # Find Atoms section → {lammps_id: (x, y, z)}
    coords = {}
    i = 0
    while i < len(lines):
        if lines[i].strip().startswith('Atoms'):
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            while j < len(lines):
                s = lines[j].strip()
                if not s:
                    j += 1; continue
                if s[0].isalpha():
                    break
                # LAMMPS full style: id mol type q x y z [...]
                p = s.split('#')[0].split()
                if len(p) >= 7 and p[0].isdigit():
                    coords[int(p[0])] = (float(p[4]), float(p[5]), float(p[6]))
                j += 1
            break
        i += 1
    return lines, coords

def imp_centres_find_center(atoms, adj):
    """Return the atom bonded to all 3 others (or None if ambiguous/missing)."""
    s = set(atoms)
    cands = [a for a in atoms if all(o in adj[a] for o in s - {a})]
    return cands[0] if len(cands) == 1 else None

def imp_centres_main():
    ap = argparse.ArgumentParser()
    ap.add_argument('original_mol2')
    ap.add_argument('input_lmp')
    ap.add_argument('output_lmp')
    args = ap.parse_args()

    mol2_by_coord, mol2_adj, mol2_xyz = imp_centres_parse_mol2_bonds_by_coord(args.original_mol2)
    lmp_lines, lmp_coords = imp_centres_parse_lmp(args.input_lmp)

    # Map LAMMPS atom_id → mol2 atom_id via coord match
    def norm(v): return 0.0 if abs(v) < 5e-4 else v
    lmp_to_mol2 = {}
    for lid, (x, y, z) in lmp_coords.items():
        k = (round(norm(x), 3), round(norm(y), 3), round(norm(z), 3))
        hit = mol2_by_coord.get(k)
        if hit is None:
            hit = imp_centres_nearest_within(k, (norm(x), norm(y), norm(z)),
                                 mol2_by_coord, mol2_xyz)
        if hit is not None:
            lmp_to_mol2[lid] = hit
    if len(lmp_to_mol2) != len(lmp_coords):
        print(f"WARN coord mapping: {len(lmp_to_mol2)}/{len(lmp_coords)} atoms matched",
              file=sys.stderr)

    # Rewrite Impropers section
    out = []
    i = 0
    fixed = 0
    ambiguous = 0
    total = 0
    while i < len(lmp_lines):
        out.append(lmp_lines[i])
        if lmp_lines[i].strip() == 'Impropers':
            j = i + 1
            while j < len(lmp_lines) and not lmp_lines[j].strip():
                out.append(lmp_lines[j]); j += 1
            while j < len(lmp_lines):
                s = lmp_lines[j].strip()
                if not s:
                    out.append(lmp_lines[j]); j += 1; continue
                if s[0].isalpha():
                    break
                p = s.split()
                if len(p) >= 6 and p[0].isdigit():
                    total += 1
                    iid, tid = int(p[0]), int(p[1])
                    lmp_atoms = [int(p[2]), int(p[3]), int(p[4]), int(p[5])]
                    # Translate to mol2 ids for center finding
                    mol2_atoms = [lmp_to_mol2.get(a) for a in lmp_atoms]
                    if None in mol2_atoms:
                        ambiguous += 1
                        out.append(lmp_lines[j])
                    else:
                        center_m = imp_centres_find_center(mol2_atoms, mol2_adj)
                        if center_m is None:
                            ambiguous += 1
                            out.append(lmp_lines[j])
                        else:
                            center_l = lmp_atoms[mol2_atoms.index(center_m)]
                            if center_l == lmp_atoms[0]:
                                out.append(lmp_lines[j])
                            else:
                                fixed += 1
                                others = [a for a in lmp_atoms if a != center_l]
                                new = f" {iid} {tid} {center_l} {others[0]} {others[1]} {others[2]}\n"
                                out.append(new)
                    j += 1
                else:
                    out.append(lmp_lines[j]); j += 1
            i = j
            continue
        i += 1

    with open(args.output_lmp, 'w') as f:
        f.writelines(out)

    print(f"# 17_fix_improper_centers: {total} impropers, {fixed} reordered, "
          f"{ambiguous} ambiguous (left as-is)")
    # The corrected output is already written above. Ambiguity is informational,
    # so exit 0: a non-zero status would short-circuit the caller's `&&` chain,
    # leaving final.lmp.tmp on disk and the unreordered final.lmp in place.
    if ambiguous:
        sys.exit(0)


# ============================================================================
# 18_apply_harmonic_impropers.py: 18_apply_harmonic_impropers.py — override Improper Coeffs to use OPLS-AA
# ============================================================================

def imp_harmonic_element_from_chem_env_name(name):
    """Extract element symbol from a chem-env name like 'WHO_O1' or 'PRO_C12'."""
    parts = name.rsplit('_', 1)
    if len(parts) != 2:
        return None
    tail = parts[1]
    elem = tail.rstrip('0123456789')
    return elem or None

def imp_harmonic_has_oxygen(comment):
    """Check if any of the 4 chem-env names in a comment is element O."""
    s = comment.strip().lstrip('#').strip()
    names = s.split('-')
    if len(names) != 4:
        return False
    for n in names:
        if imp_harmonic_element_from_chem_env_name(n) == 'O':
            return True
    return False

def imp_harmonic_rewrite_impropers(lines):
    out = []
    in_section = False
    n_replaced = 0
    n_o_branch = 0
    for line in lines:
        s = line.rstrip('\n')
        stripped = s.strip()
        if stripped == 'Improper Coeffs':
            in_section = True
            out.append(line)
            continue
        if in_section and re.match(r'^[A-Z][a-z]', stripped):
            # next section header — stop replacing
            in_section = False
        if in_section and stripped and stripped[0].isdigit():
            # parse: "<id> <K> <d> <n> # <comment>" or similar
            m = re.match(r'^(\s*)(\d+)\s+([\-0-9.eE]+)(\s+[\-0-9.eE]+)?(\s+[\-0-9.eE]+)?\s*(#.*)?$', s)
            if m:
                lead, idx, _k, _d, _n, comment = m.groups()
                comment = comment or ''
                k_new = 136.4 if imp_harmonic_has_oxygen(comment) else 86.6
                if k_new == 136.4:
                    n_o_branch += 1
                # write canonical: "<id> <K> 0 <comment>"
                out.append(f"{lead}{idx} {k_new} 0 {comment}\n" if comment else f"{lead}{idx} {k_new} 0\n")
                n_replaced += 1
                continue
        out.append(line)
    return out, n_replaced, n_o_branch

def imp_harmonic_main():
    if len(sys.argv) < 2 or len(sys.argv) > 3:
        sys.stderr.write("Usage: 18_apply_harmonic_impropers.py <input.lmp> [<output.lmp>]\n")
        sys.exit(2)
    in_path = sys.argv[1]
    out_path = sys.argv[2] if len(sys.argv) == 3 else in_path
    with open(in_path) as f:
        lines = f.readlines()
    new_lines, n_replaced, n_o = imp_harmonic_rewrite_impropers(lines)
    with open(out_path, 'w') as f:
        f.writelines(new_lines)
    sys.stderr.write(
        f"# 18_apply_harmonic_impropers: {n_replaced} improper-type lines replaced "
        f"(K=86.6: {n_replaced - n_o}, K=136.4 [has O]: {n_o}); "
        f"output → {out_path}\n"
    )


# ============================================================================
# 18_export_FF_from_lmp.py: 18_export_FF_from_lmp.py — extract a single, name-keyed FF.txt from a
# ============================================================================

def export_ff_parse_final_lmp(path):
    with open(path) as f:
        lines = f.readlines()
    def find(sec):
        for i, l in enumerate(lines):
            s = l.strip()
            if s == sec or s.startswith(sec + ' ') or s.startswith(sec + '\t'):
                j = i + 1
                while j < len(lines) and not lines[j].strip():
                    j += 1
                return j
        return None

    def read_block(start):
        if start is None: return []
        out = []
        j = start
        while j < len(lines):
            s = lines[j].strip()
            if not s:
                j += 1; continue
            if s[0].isalpha():
                break
            out.append(s)
            j += 1
        return out

    # Pair Coeffs: tid coefs... # name
    type_name = {}
    pair_coefs = {}
    for row in read_block(find('Pair Coeffs')):
        m = re.match(r'(\d+)\s+([^#]+?)(?:\s*#\s*(\S+))?\s*$', row)
        if m:
            tid = int(m.group(1))
            coefs = m.group(2).split()
            type_name[tid] = m.group(3) or ''
            pair_coefs[tid] = coefs

    # Atoms — id mol type q x y z ...
    atom_type = {}
    for row in read_block(find('Atoms')):
        p = row.split('#')[0].split()
        if len(p) >= 3 and p[0].isdigit():
            atom_type[int(p[0])] = int(p[2])

    def read_bonded(sec_coef, sec_inst, n_atoms):
        coef = {}
        for row in read_block(find(sec_coef)):
            p = row.split('#')[0].split()
            if p and p[0].isdigit():
                coef[int(p[0])] = p[1:]
        inst = {}  # type_id → representative tuple of atom_ids
        for row in read_block(find(sec_inst)):
            p = row.split('#')[0].split()
            if len(p) >= 2 + n_atoms and p[0].isdigit():
                tid = int(p[1])
                atoms = tuple(int(x) for x in p[2:2 + n_atoms])
                inst.setdefault(tid, atoms)
        return coef, inst

    bond_c,  bond_i  = read_bonded('Bond Coeffs',     'Bonds',     2)
    angle_c, angle_i = read_bonded('Angle Coeffs',    'Angles',    3)
    dih_c,   dih_i   = read_bonded('Dihedral Coeffs', 'Dihedrals', 4)
    imp_c,   imp_i   = read_bonded('Improper Coeffs', 'Impropers', 4)
    return (type_name, pair_coefs, atom_type,
            bond_c, bond_i, angle_c, angle_i, dih_c, dih_i, imp_c, imp_i)

def export_ff_names_for(atom_ids, atom_type, type_name):
    return tuple(type_name.get(atom_type.get(a, -1), f'?{a}') for a in atom_ids)

def export_ff_write_ff(path, data):
    (type_name, pair_coefs, atom_type,
     bond_c, bond_i, angle_c, angle_i, dih_c, dih_i, imp_c, imp_i) = data
    with open(path, 'w') as f:
        f.write('# Pair Coeffs\n\n### merged\n')
        for tid in sorted(pair_coefs):
            coefs = ' '.join(pair_coefs[tid])
            name = type_name.get(tid, '')
            f.write(f'{coefs} # {name}\n')
        for label, coef, inst, n in [('Bond', bond_c, bond_i, 2),
                                      ('Angle', angle_c, angle_i, 3),
                                      ('Dihedral', dih_c, dih_i, 4),
                                      ('Improper', imp_c, imp_i, 4)]:
            f.write(f'\n# {label} Coeffs\n\n### merged\n')
            for tid in sorted(coef):
                coefs = ' '.join(coef[tid])
                atoms = inst.get(tid)
                if atoms:
                    names = export_ff_names_for(atoms, atom_type, type_name)
                    name_str = '-'.join(names)
                else:
                    name_str = '(unused)'
                f.write(f'{coefs} # {name_str}\n')

def export_ff_main():
    if len(sys.argv) != 3:
        sys.exit('Usage: 18_export_FF_from_lmp.py <final.lmp> <FF_out.txt>')
    data = export_ff_parse_final_lmp(sys.argv[1])
    export_ff_write_ff(sys.argv[2], data)
    print(f'# extracted FF from {sys.argv[1]} → {sys.argv[2]}')
    tn, pc, _, bc, _, ac, _, dc, _, ic, _ = data
    print(f'#   types: pair={len(pc)} bond={len(bc)} angle={len(ac)} '
          f'dihedral={len(dc)} improper={len(ic)}')


# ============================================================================
# 21_expand_types.py: 21_expand_types.py — expand a compressed LAMMPS data file so that every
# ============================================================================

def expand_read_lmp(path):
    with open(path) as f:
        lines = f.readlines()
    def find(sec):
        for i, l in enumerate(lines):
            s = l.strip()
            if s == sec or s.startswith(sec + ' ') or s.startswith(sec + '\t'):
                j = i + 1
                while j < len(lines) and not lines[j].strip():
                    j += 1
                return j
        return None
    def block(start):
        out = []
        j = start
        if j is None: return out
        while j < len(lines):
            s = lines[j].strip()
            if not s: j += 1; continue
            if s[0].isalpha(): break
            out.append(s); j += 1
        return out

    masses = {}
    for row in block(find('Masses')):
        p = row.split('#')[0].split()
        if p and p[0].isdigit():
            masses[int(p[0])] = float(p[1])
    pair = {}
    for row in block(find('Pair Coeffs')):
        p = row.split('#')[0].split()
        if p and p[0].isdigit():
            pair[int(p[0])] = tuple(p[1:])
    bondc = {}
    for row in block(find('Bond Coeffs')):
        p = row.split('#')[0].split()
        if p and p[0].isdigit():
            bondc[int(p[0])] = tuple(p[1:])
    anglec = {}
    for row in block(find('Angle Coeffs')):
        p = row.split('#')[0].split()
        if p and p[0].isdigit():
            anglec[int(p[0])] = tuple(p[1:])
    dihc = {}
    for row in block(find('Dihedral Coeffs')):
        p = row.split('#')[0].split()
        if p and p[0].isdigit():
            dihc[int(p[0])] = tuple(p[1:])
    impc = {}
    for row in block(find('Improper Coeffs')):
        p = row.split('#')[0].split()
        if p and p[0].isdigit():
            impc[int(p[0])] = tuple(p[1:])
    atoms = []  # list of (aid, mol, tid, q, x, y, z)
    for row in block(find('Atoms')):
        p = row.split('#')[0].split()
        if len(p) >= 7 and p[0].isdigit():
            atoms.append((int(p[0]), int(p[1]), int(p[2]),
                          float(p[3]), float(p[4]), float(p[5]), float(p[6])))

    def read_bonded(sec, n):
        out = []
        for row in block(find(sec)):
            p = row.split()
            if len(p) >= 2 + n and p[0].isdigit():
                out.append((int(p[0]), int(p[1]),
                            tuple(int(x) for x in p[2:2 + n])))
        return out
    bonds = read_bonded('Bonds', 2)
    angles = read_bonded('Angles', 3)
    dihs = read_bonded('Dihedrals', 4)
    imps = read_bonded('Impropers', 4)
    box = {}
    for line in lines:
        for k in ('xlo xhi', 'ylo yhi', 'zlo zhi'):
            if k in line:
                p = line.split()
                box[k.split()[0]] = float(p[0]); box[k.split()[1]] = float(p[1])
    return dict(masses=masses, pair=pair, bondc=bondc, anglec=anglec,
                dihc=dihc, impc=impc, atoms=atoms,
                bonds=bonds, angles=angles, dihs=dihs, imps=imps, box=box)

def expand_expand(lmp):
    """Give every atom its own type, every bonded instance its own type."""
    new_masses = {}
    new_pair = {}
    atom_new_tid = {}
    for idx, (aid, mol, tid, q, x, y, z) in enumerate(lmp['atoms'], 1):
        atom_new_tid[aid] = idx
        new_masses[idx] = lmp['masses'][tid]
        new_pair[idx] = lmp['pair'][tid]
    new_bondc, new_bonds = {}, []
    for i, (_, tid, ids) in enumerate(lmp['bonds'], 1):
        new_bondc[i] = lmp['bondc'][tid]
        new_bonds.append((i, i, ids))
    new_anglec, new_angles = {}, []
    for i, (_, tid, ids) in enumerate(lmp['angles'], 1):
        new_anglec[i] = lmp['anglec'][tid]
        new_angles.append((i, i, ids))
    new_dihc, new_dihs = {}, []
    for i, (_, tid, ids) in enumerate(lmp['dihs'], 1):
        new_dihc[i] = lmp['dihc'][tid]
        new_dihs.append((i, i, ids))
    new_impc, new_imps = {}, []
    for i, (_, tid, ids) in enumerate(lmp['imps'], 1):
        new_impc[i] = lmp['impc'][tid]
        new_imps.append((i, i, ids))
    return dict(masses=new_masses, pair=new_pair, bondc=new_bondc,
                anglec=new_anglec, dihc=new_dihc, impc=new_impc,
                atoms=[(aid, mol, atom_new_tid[aid], q, x, y, z)
                       for aid, mol, tid, q, x, y, z in lmp['atoms']],
                bonds=new_bonds, angles=new_angles, dihs=new_dihs,
                imps=new_imps, box=lmp['box'])

def expand_write_lmp(path, lmp):
    a = lmp
    with open(path, 'w') as f:
        f.write('LAMMPS data file (expanded by 21_expand_types.py)\n\n')
        f.write(f' {len(a["atoms"])} atoms\n')
        f.write(f' {len(a["bonds"])} bonds\n')
        f.write(f' {len(a["angles"])} angles\n')
        f.write(f' {len(a["dihs"])} dihedrals\n')
        f.write(f' {len(a["imps"])} impropers\n\n')
        f.write(f' {len(a["masses"])} atom types\n')
        f.write(f' {len(a["bondc"])} bond types\n')
        f.write(f' {len(a["anglec"])} angle types\n')
        f.write(f' {len(a["dihc"])} dihedral types\n')
        f.write(f' {len(a["impc"])} improper types\n\n')
        b = a['box']
        f.write(f' {b["xlo"]:.6f} {b["xhi"]:.6f} xlo xhi\n')
        f.write(f' {b["ylo"]:.6f} {b["yhi"]:.6f} ylo yhi\n')
        f.write(f' {b["zlo"]:.6f} {b["zhi"]:.6f} zlo zhi\n\n')
        f.write('Masses\n\n')
        for tid in sorted(a['masses']):
            f.write(f' {tid} {a["masses"][tid]}\n')
        for label, d in [('Pair', a['pair']),
                          ('Bond', a['bondc']),
                          ('Angle', a['anglec']),
                          ('Dihedral', a['dihc']),
                          ('Improper', a['impc'])]:
            f.write(f'\n{label} Coeffs\n\n')
            for tid in sorted(d):
                f.write(f' {tid} {" ".join(d[tid])}\n')
        f.write('\nAtoms\n\n')
        for aid, mol, tid, q, x, y, z in a['atoms']:
            f.write(f' {aid} {mol} {tid} {q:.6f} {x:.6f} {y:.6f} {z:.6f}\n')
        for label, items, n in [('Bonds', a['bonds'], 2),
                                 ('Angles', a['angles'], 3),
                                 ('Dihedrals', a['dihs'], 4),
                                 ('Impropers', a['imps'], 4)]:
            f.write(f'\n{label}\n\n')
            for idx, tid, ids in items:
                f.write(f' {idx} {tid} {" ".join(str(x) for x in ids)}\n')

def expand_main():
    lmp = expand_read_lmp(sys.argv[1])
    exp = expand_expand(lmp)
    expand_write_lmp(sys.argv[2], exp)
    print(f'# expanded: {len(lmp["atoms"])} atoms, now {len(exp["masses"])} atom types '
          f'({len(exp["bondc"])} bond types, {len(exp["anglec"])} angle types, '
          f'{len(exp["dihc"])} dihedral types, {len(exp["impc"])} improper types)')


# ============================================================================
# 23_dedupe_impropers.py: 23_dedupe_impropers.py — lossless improper-type compression.
# ============================================================================

imp_dedupe_SECTION_NAMES = {
    "Masses", "Pair Coeffs", "Bond Coeffs", "Angle Coeffs", "Dihedral Coeffs",
    "Improper Coeffs", "Atoms", "Velocities", "Bonds", "Angles", "Dihedrals",
    "Impropers",
}

def imp_dedupe_section_of(line):
    """Return the section name if this line is a section header, else None.
    Handles trailing comments such as 'Atoms # full'."""
    s = line.split('#')[0].strip()
    return s if s in imp_dedupe_SECTION_NAMES else None

def imp_dedupe_body_rows(lines, header_idx):
    """Yield (index, stripped-before-comment, full-line) for a section body."""
    for j in range(header_idx + 1, len(lines)):
        if imp_dedupe_section_of(lines[j]) is not None:
            break
        s = lines[j].split('#')[0].strip()
        if s:
            yield j, s, lines[j]

def imp_dedupe_main():
    if len(sys.argv) != 3:
        print("Usage: 23_dedupe_impropers.py <input.lmp> <output.lmp>",
              file=sys.stderr)
        sys.exit(2)
    inp, outp = sys.argv[1], sys.argv[2]
    lines = open(inp).read().split('\n')
    # Keep a trailing empty element only if the file ended with a newline; we
    # rejoin with '\n' at the end so round-trip is faithful.

    # locate section headers
    hdr = {}
    for i, l in enumerate(lines):
        s = imp_dedupe_section_of(l)
        if s is not None and s not in hdr:
            hdr[s] = i

    # --- if there are no impropers, this is a no-op: copy verbatim ---
    if "Impropers" not in hdr or "Improper Coeffs" not in hdr:
        open(outp, 'w').write('\n'.join(lines))
        print("no impropers — copied unchanged")
        return

    # --- atom_id -> atom_type_id (Atoms: id mol type q x y z ...) ---
    atype = {}
    for _, _, raw in imp_dedupe_body_rows(lines, hdr["Atoms"]):
        p = raw.split()
        atype[int(p[0])] = int(p[2])

    # --- old improper type -> (coeff token tuple, comment string) ---
    old_coeff = {}
    old_comment = {}
    for _, s, raw in imp_dedupe_body_rows(lines, hdr["Improper Coeffs"]):
        toks = s.split()
        tid = int(toks[0])
        old_coeff[tid] = tuple(toks[1:])
        cmt = raw.split('#', 1)
        old_comment[tid] = cmt[1].strip() if len(cmt) > 1 else ""

    # --- improper instances: (id, old_type, a1..a4, comment) in file order ---
    instances = []
    for _, s, raw in imp_dedupe_body_rows(lines, hdr["Impropers"]):
        toks = s.split()
        iid, otype = int(toks[0]), int(toks[1])
        a1, a2, a3, a4 = (int(toks[2]), int(toks[3]), int(toks[4]), int(toks[5]))
        cmt = raw.split('#', 1)
        instances.append((iid, otype, a1, a2, a3, a4,
                          cmt[1].strip() if len(cmt) > 1 else ""))

    # --- regroup by key = (coeff, center_type, sorted(neighbor_types)) ---
    def key_for(otype, a1, a2, a3, a4):
        coeff = old_coeff[otype]
        center_t = atype[a1]                       # a1 = central atom (pos 1)
        nbr_t = tuple(sorted((atype[a2], atype[a3], atype[a4])))
        return (coeff, center_t, nbr_t)

    keys = {}
    for (_, otype, a1, a2, a3, a4, _) in instances:
        k = key_for(otype, a1, a2, a3, a4)
        keys.setdefault(k, None)
    ordered_keys = sorted(keys.keys())
    key_to_newid = {k: n for n, k in enumerate(ordered_keys, 1)}
    M = len(ordered_keys)

    # coeff + representative comment per new id
    new_coeff = {key_to_newid[k]: k[0] for k in ordered_keys}
    new_comment = {}
    for (_, otype, a1, a2, a3, a4, _cmt) in instances:
        nid = key_to_newid[key_for(otype, a1, a2, a3, a4)]
        if nid not in new_comment:
            new_comment[nid] = old_comment.get(otype, "")
    # instance id -> new type id
    inst_newtype = {}
    for (iid, otype, a1, a2, a3, a4, _cmt) in instances:
        inst_newtype[iid] = key_to_newid[key_for(otype, a1, a2, a3, a4)]

    n_old_types = len(old_coeff)
    print(f"impropers: {len(instances)} instances | "
          f"{n_old_types} old types -> {M} deduped types")

    # --- rewrite output ---
    out = []
    i = 0
    n = len(lines)
    skip = False
    while i < n:
        line = lines[i]
        if skip:
            if imp_dedupe_section_of(line) is not None:
                skip = False   # process this header below
            else:
                i += 1
                continue
        # "N improper types" header count
        if re.match(r'^\s*\d+\s+improper types\s*$', line):
            out.append(re.sub(r'(\s*)\d+(\s+improper types)',
                              r'\g<1>%d\g<2>' % M, line))
            i += 1
            continue
        sec = imp_dedupe_section_of(line)
        if sec == "Improper Coeffs":
            out.append(line)          # header
            out.append('')            # blank
            for nid in range(1, M + 1):
                cmt = new_comment.get(nid, "")
                tail = ' # ' + cmt if cmt else ''
                out.append(' %d %s%s' % (nid, ' '.join(new_coeff[nid]), tail))
            out.append('')            # trailing blank before next section
            i += 1
            skip = True
            continue
        if sec == "Impropers":
            out.append(line)          # header
            out.append('')            # blank
            for (iid, otype, a1, a2, a3, a4, cmt) in instances:
                tail = ' # ' + cmt if cmt else ''
                out.append(' %d %d %d %d %d %d%s'
                           % (iid, inst_newtype[iid], a1, a2, a3, a4, tail))
            out.append('')            # trailing blank
            i += 1
            skip = True
            continue
        out.append(line)
        i += 1

    open(outp, 'w').write('\n'.join(out))


STEPS = {
    "01_validate_topology.py": validate_main,
    "11_apply_ff.py": apply_ff_main,
    "13_write_named_mol2.py": named_mol2_main,
    "16_fix_masses.py": masses_main,
    "16b_fix_charges.py": charges_main,
    "17_fix_improper_centers.py": imp_centres_main,
    "18_apply_harmonic_impropers.py": imp_harmonic_main,
    "18_export_FF_from_lmp.py": export_ff_main,
    "21_expand_types.py": expand_main,
    "23_dedupe_impropers.py": imp_dedupe_main,
}
