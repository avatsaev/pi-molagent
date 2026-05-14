#!/usr/bin/env python3
"""16_fix_masses.py — ensure a LAMMPS data file's Masses section uses the
LigParGen / BOSS atomic-weight values keyed by chem-env name.

Two cases:
  (a) target HAS a Masses section:
        update each row's mass column from the reference (preserve order
        and any existing comments). Original behavior.
  (b) target has NO Masses section:
        create one. VMD's `topo writelammpsdata` omits the Masses block
        when it can't infer mass for some atom types from SYBYL types
        (observed for Cl, F, Br, I in mol2). LAMMPS then errors with
        "Type N mass missing" on read_data. We rebuild the section by
        reading chem-env names from the target's Pair Coeffs comments
        and looking up each name in the reference `whole_reduced.lmp`.

The reference is typically `<workdir>/whole_comp/lammps/whole_reduced.lmp`
(LigParGen-derived), which always has a complete Masses block with
atomic weights C=12.011, S=32.067, etc.

Usage:
    16_fix_masses.py <data.lmp> <reduced.lmp> <output.lmp>
"""
import sys
import re

# Element-symbol → standard atomic weight fallback, used only if ref lookup fails.
# Values match LigParGen / OPLS conventions (e.g. S=32.067, not isotopic).
ELEMENT_MASS = {
    'H': 1.008,    'He': 4.002602,
    'Li': 6.94,    'Be': 9.0121831, 'B': 10.81,    'C': 12.011,
    'N': 14.007,   'O': 15.999,     'F': 18.998403, 'Ne': 20.1797,
    'Na': 22.98977,'Mg': 24.305,    'Al': 26.9815385,'Si': 28.085,
    'P': 30.973762,'S': 32.067,    'Cl': 35.453,    'Ar': 39.948,
    'K': 39.0983,  'Ca': 40.078,
    'Br': 79.904,
    'I': 126.90447,
}


def read_masses(path):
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


def read_pair_coef_names(path):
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


def guess_element_from_name(name):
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
        if cand2 in ELEMENT_MASS:
            return cand2
    cand1 = token[0].upper()
    if cand1 in ELEMENT_MASS:
        return cand1
    return None


def main():
    data_path, ref_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
    ref_masses = read_masses(ref_path)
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
    tid2name = read_pair_coef_names(data_path)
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
            element = guess_element_from_name(nm)
            if element is not None:
                mass = f"{ELEMENT_MASS[element]:.6f}"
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


if __name__ == '__main__':
    main()
