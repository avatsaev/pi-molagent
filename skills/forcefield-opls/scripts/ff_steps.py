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
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'structure-convert' / 'scripts'))
from molio.mol2_rows import rows as mol2_rows  # noqa: E402
from molio import lammps_full  # noqa: E402


def fixed6(v):
    """v as the number "%.6f" writes: the value the old text writers stored."""
    return float("%.6f" % v)


def pair_names(path):
    """Pair Coeffs of a LAMMPS data file: type id -> the first word of the line's comment."""
    return {int(t): rest.split("#", 1)[1].split()[0] for t, rest in lammps_full.read(path).coeffs("Pair Coeffs")
            if "#" in rest and rest.split("#", 1)[1].split()}


# ============================================================================
# 01_validate_topology.py: 01_validate_topology.py — verify that LigParGen's .lmp bond topology
# ============================================================================

def validate_parse_mol2_bonds_and_elements(path):
    import re
    A, B = mol2_rows(path)
    atoms = {}
    for a in A:
        e = a["type"].split('.')[0]
        if len(e) == 2 and e[1].islower():
            el = e[0].upper() + e[1].lower()
        elif e and e[0].isupper() and (len(e) == 1 or not e[1].islower()):
            el = e[0]
        else:
            m = re.search(r'([A-Z][a-z]?)(\d+)$', a["name"])
            el = m.group(1) if m else a["name"][0]
        atoms[a["id"]] = el
    return atoms, [(b["a"], b["b"]) for b in B]

def validate_parse_lmp_bonds_and_elements(path):
    d = lammps_full.read(path)
    type2elem = {}
    for t, rest in d.coeffs("Masses"):
        m = float(rest.split("#")[0].split()[0])
        for thresh, sym in [(1.5, 'H'), (14.0, 'C'), (15.0, 'N'), (17.0, 'O'), (20.0, 'F'), (33.0, 'S'),
                            (37.0, 'Cl'), (82.0, 'Br'), (128.0, 'I'), (32.0, 'P')]:
            if m < thresh:
                type2elem[int(t)] = sym
                break
        else:
            type2elem[int(t)] = 'X'
    atoms = {a.id: type2elem.get(int(a.type), 'X') for a in d.atoms}
    bonds = [(ids[0], ids[1]) for _, _, ids, _ in d.rows("Bonds")] if "Bonds" in d.sections else []
    return atoms, bonds

def validate_bond_element_histogram(atoms, bonds):
    return Counter(tuple(sorted([atoms[a], atoms[b]])) for (a, b) in bonds)

def validate_main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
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
    """The type names of the commented-out "# <Section> Coeffs" blocks of a VMD/TopoTools
    LAMMPS data file: {section: {type id: (name, ...)}}."""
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

    return dict(coeff_names=coeff_names)

def apply_ff_lookup(ff, kind_section, name_tuple, kind):
    """Look up coefficients by canonical form. Returns (coefs, matched_key) or (None, None)."""
    can = apply_ff_canonicalize(name_tuple, kind)
    for k, v in ff[kind_section].items():
        if apply_ff_canonicalize(k, kind) == can:
            return v, k
    return None, None

apply_ff_KIND = {'Pair Coeffs': 'pair', 'Bond Coeffs': 'bond', 'Angle Coeffs': 'angle',
                 'Dihedral Coeffs': 'dihedral', 'Improper Coeffs': 'improper'}
apply_ff_ROWS = {'Bond Coeffs': 'Bonds', 'Angle Coeffs': 'Angles', 'Dihedral Coeffs': 'Dihedrals',
                 'Improper Coeffs': 'Impropers'}


def apply_ff_instances(d, sec, tid):
    """The atom ids of every atom (Pair Coeffs) or term of type <tid> in the data file <d>, in file order."""
    if sec == 'Pair Coeffs':
        return [(a.id,) for a in d.atoms if int(a.type) == int(tid)]
    rows = apply_ff_ROWS[sec]
    return [tuple(ids) for _, t, ids, _ in d.rows(rows) if int(t) == int(tid)] if rows in d.sections else []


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
    ap = argparse.ArgumentParser(allow_abbrev=False)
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
                continue
            # LAMMPS improper_style cvff requires d and n as integers.
            if sec == 'Improper Coeffs' and args.improper_style == 'cvff' and coefs:
                try:
                    coefs = [coefs[0],
                             str(int(float(coefs[1]))),
                             str(int(float(coefs[2])))]
                except (ValueError, IndexError):
                    pass
            coefs_blocks[sec].append((tid, names, coefs))

    total_miss = sum(len(m) for m in misses.values())
    print(f"TOTAL_MISSES={total_miss}")

    # VMD's file with a real Coeffs section for each of its commented type-name blocks
    d = lammps_full.read(args.input_data)
    if total_miss:
        # a type FF.txt has no coefficients for is never written: nothing is written, each such term is named
        n_inst = sum(len(apply_ff_instances(d, sec, tid)) for sec, ms in misses.items() for tid, _ in ms)
        print(f"MISSING: {n_inst} terms of {args.input_data} have no coefficients in {args.ff_txt}; "
              f"{args.output_lmp} was not written")
        for sec, ms in misses.items():
            for tid, nms in ms:
                inst = apply_ff_instances(d, sec, tid)
                what = "atom" if sec == "Pair Coeffs" else "instance"
                first = (f", the first {'atom' if sec == 'Pair Coeffs' else 'atoms'} "
                         f"{'-'.join(str(a) for a in inst[0])}") if inst else ""
                print(f"MISSING {apply_ff_KIND[sec]} {'-'.join(nms)}: {len(inst)} {what}"
                      f"{'' if len(inst) == 1 else 's'}{first}")
        sys.exit(3)
    for sec in apply_ff_SECTIONS:
        if vmd['coeff_names'][sec]:
            d.set_lines(sec, [f"{tid} {' '.join(coefs)}  # {'-'.join(nms)}" for tid, nms, coefs in coefs_blocks[sec]])
    lammps_full.write(d, args.output_lmp)
    print(f"OUTPUT={args.output_lmp}")


# ============================================================================
# 13_write_named_mol2.py: 13_write_named_mol2.py — write a human-readable mol2 alongside the final .lmp.
# ============================================================================

def named_mol2_parse_final_lmp(path):
    """Pull out atoms (with charges + type ids) and type-name map from Pair Coeffs."""
    d = lammps_full.read(path)
    atoms = {a.id: {"mol": a.mol, "type_id": int(a.type), "q": a.q, "x": a.x, "y": a.y, "z": a.z}
             for a in d.atoms}
    type_name = {int(t): rest.split("#", 1)[1].strip() for t, rest in d.coeffs("Pair Coeffs") if "#" in rest}
    return atoms, type_name

def named_mol2_parse_mol2_bonds_and_sybyl(path):
    """Return (sybyl_per_atom_id, bonds_list) — bonds_list of dicts."""
    A, B = mol2_rows(path)
    return {a["id"]: a["type"] for a in A}, [{"a": b["a"], "b": b["b"], "order": b["order"]} for b in B]

def named_mol2_write_named_mol2(atoms, type_name, sybyl, bonds, out_path, title='stitched'):
    """final.mol2: each atom named by its chem-env type (cut to 8 characters), its SYBYL type from
    the input mol2, the charge of final.lmp; positions and charges with 6 decimals."""
    from molio import fmt_mol2, model, write_text
    s = model.Structure()
    s.title = title
    index = {}
    for k, aid in enumerate(sorted(atoms)):
        a = atoms[aid]
        name = type_name.get(a['type_id'], f'T{a["type_id"]}')[:8]
        el = fmt_mol2.element_of(sybyl.get(aid, 'X'), name)[0] or 'X'
        m = model.Atom(el, fixed6(a['x']), fixed6(a['y']), fixed6(a['z']))
        m.id, m.name, m.type, m.q, m.resid, m.resname = aid, name, sybyl.get(aid, 'X'), fixed6(a['q']), 1, 'RES'
        s.atoms.append(m)
        index[aid] = k
    s.bonds = [(index[b['a']], index[b['b']], b['order']) for b in bonds]
    s.carries = {'ids', 'names', 'types', 'charges', 'residues', 'bonds', 'orders'}
    write_text(out_path, fmt_mol2.write(s, decimals=6)[0])

def named_mol2_main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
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
    for _, rest in lammps_full.read(path).coeffs("Masses"):
        data, _, cmt = rest.partition("#")
        if cmt.split():
            out[cmt.split()[0]] = data.split()[0]
    return out

def masses_read_pair_coef_names(path):
    """Read Pair Coeffs section: type_id -> chem-env name."""
    return pair_names(path)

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
    d = lammps_full.read(data_path)

    if "Masses" in d.sections:
        # (a): each mass whose comment names a type of the reference takes the reference's mass
        lines = []
        for tid, rest in d.coeffs("Masses"):
            data, sep, cmt = rest.partition("#")
            name = cmt.split()[0] if cmt.split() else None
            if name in ref_masses and len(data.split()) == 1:
                lines.append(f"{tid} {ref_masses[name]}  # {cmt.strip()}")
            else:
                lines.append(f"{tid}{rest}")
        d.set_lines("Masses", lines)
        lammps_full.write(d, out_path)
        print(f"# masses updated (existing block): {out_path}")
        return

    # (b): no Masses section: one from the reference by name, else from the element of the name
    tid2name = masses_read_pair_coef_names(data_path)
    if not tid2name:
        print(f"ERROR: target has no Masses block AND no parseable "
              f"Pair Coeffs comments in {data_path}")
        sys.exit(1)
    lines, fallbacks, failures = [], [], []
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
        lines.append(f"{tid} {mass}  # {nm}")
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
    d.set_lines("Masses", lines)
    lammps_full.write(d, out_path)
    print(f"# masses created (new block, {len(tid2name)} types): {out_path}")


# ============================================================================
# 16b_fix_charges.py: 16b_fix_charges.py — copy CM1A-LBCC charges from a reference LAMMPS data
# ============================================================================

def charges_parse_pair_names(path):
    """Pair Coeffs: type_id -> chem-env name."""
    return pair_names(path)

def charges_parse_atoms(path):
    """Atoms section -> list of dicts with id, mol, type, q, x, y, z."""
    return [{"id": a.id, "mol": str(a.mol), "type": int(a.type), "q": a.q, "x": a.x, "y": a.y, "z": a.z}
            for a in lammps_full.read(path).atoms]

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

    # only the charge of each atom changes; it is stored as the old writer printed it, %.6f
    d = lammps_full.read(target_path)
    for a in d.atoms:
        a.q = fixed6(target_charges.get(a.id, a.q))
    lammps_full.write(d, out_path)
    print(f"# wrote {out_path}")


# ============================================================================
# The improper options; 17_fix_improper_centers.py (harmonic-optimized); 17_ligpargen_impropers.py (cvff and
# harmonic-converted)
# ============================================================================

# option: (LAMMPS improper_style, label)
IMPROPER_OPTIONS = {
    "cvff": ("cvff", "LigParGen's impropers as LigParGen writes them: its four atoms in its order, its K, d, n"),
    "harmonic-converted": ("harmonic", "LigParGen's impropers converted to improper_style harmonic: "
                                       "K = K_cvff n^2/2, chi0 = 180 with the centre on the hinge, else 0"),
    "harmonic-optimized": ("harmonic", "custom optimized parametrization (unpublished; reference to follow)"),
}
IMPROPER_OLD = ("the improper style 'harmonic' names two options: give --improper-style harmonic-converted "
                "(LigParGen's impropers converted to improper_style harmonic) or --improper-style harmonic-optimized "
                "(custom optimized parametrization (unpublished; reference to follow))")


def improper_header(option):
    """The comment line final.lmp carries after its title: the improper option and its label."""
    return f"# forcefield-opls improper option: {option} ({IMPROPER_OPTIONS[option][1]})"


def imp_centres_parse_mol2_bonds_by_coord(path):
    """Return (coord_of_mol2_atom_id → mol2_id, adjacency dict keyed by mol2_id).
    We match LAMMPS atoms to mol2 atoms by coordinate (3dp rounding with -0.0→0.0)."""
    A, B = mol2_rows(path, min_fields=5)
    by, xyz, adj = {}, {}, defaultdict(set)
    norm = lambda v: 0.0 if abs(v) < 5e-4 else v
    for a in A:
        x, y, z = norm(a["x"]), norm(a["y"]), norm(a["z"])
        by[(round(x, 3), round(y, 3), round(z, 3))] = a["id"]
        xyz[a["id"]] = (x, y, z)
    for b in B:
        adj[b["a"]].add(b["b"]); adj[b["b"]].add(b["a"])
    return by, adj, xyz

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
    return {a.id: (a.x, a.y, a.z) for a in lammps_full.read(path).atoms}

def imp_centres_find_center(atoms, adj):
    """Return the atom bonded to all 3 others (or None if ambiguous/missing)."""
    s = set(atoms)
    cands = [a for a in atoms if all(o in adj[a] for o in s - {a})]
    return cands[0] if len(cands) == 1 else None

def imp_centres_map(original_mol2, input_lmp):
    """(LAMMPS atom id -> mol2 atom id by coordinates, the mol2's adjacency)."""
    mol2_by_coord, mol2_adj, mol2_xyz = imp_centres_parse_mol2_bonds_by_coord(original_mol2)
    lmp_coords = imp_centres_parse_lmp(input_lmp)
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
    return lmp_to_mol2, mol2_adj

def imp_centre_of(lmp_atoms, lmp_to_mol2, mol2_adj):
    """The atom of an improper bonded to the other three, else None."""
    mol2_atoms = [lmp_to_mol2.get(x) for x in lmp_atoms]
    center_m = None if None in mol2_atoms else imp_centres_find_center(mol2_atoms, mol2_adj)
    return None if center_m is None else lmp_atoms[mol2_atoms.index(center_m)]

def imp_centre_moved(lmp_atoms, centre):
    """The centre to position 1, the other three in their order."""
    return [centre] + [x for x in lmp_atoms if x != centre]

def imp_centres_main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument('original_mol2')
    ap.add_argument('input_lmp')
    ap.add_argument('output_lmp')
    args = ap.parse_args()
    lmp_to_mol2, mol2_adj = imp_centres_map(args.original_mol2, args.input_lmp)

    # each improper whose centre is found exchanges it with the atom at position 1; the other two keep their places
    d = lammps_full.read(args.input_lmp)
    rows, fixed, ambiguous = [], 0, 0
    for iid, tid, lmp_atoms, cmt in d.rows("Impropers"):
        center_l = imp_centre_of(lmp_atoms, lmp_to_mol2, mol2_adj)
        if center_l is None:
            ambiguous += 1
        elif center_l != lmp_atoms[0]:
            fixed += 1
            k = lmp_atoms.index(center_l)
            lmp_atoms = list(lmp_atoms)
            lmp_atoms[0], lmp_atoms[k] = lmp_atoms[k], lmp_atoms[0]
        rows.append((iid, tid, lmp_atoms, cmt))
    total = len(rows)
    if "Impropers" in d.sections:
        d.set_rows("Impropers", rows)
    lammps_full.write(d, args.output_lmp)

    print(f"# 17_fix_improper_centers: {total} impropers, {fixed} reordered, "
          f"{ambiguous} ambiguous (left as-is)")
    # The corrected output is already written above. Ambiguity is informational,
    # so exit 0: a non-zero status would short-circuit the caller's `&&` chain,
    # leaving final.lmp.tmp on disk and the unreordered final.lmp in place.
    if ambiguous:
        sys.exit(0)


def imp_type_names(d):
    """Atom id -> the chem-env name of its type (the Pair Coeffs comment)."""
    names = pair_names_of(d)
    return {a.id: names.get(int(a.type), f"T{a.type}") for a in d.atoms}


def pair_names_of(d):
    return {int(t): rest.split("#", 1)[1].split()[0] for t, rest in d.coeffs("Pair Coeffs")
            if "#" in rest and rest.split("#", 1)[1].split()}


def imp_number(v):
    return str(float(v))


def imp_harmonic_converted(coef, order, centre, rid):
    """harmonic-converted of one improper: (K_h, chi0) of LigParGen's K, d, n (K_h = K n^2 / 2) in <order>, chi0 180
    with <centre> at position 2 or 3 (on the hinge), else 0. A coefficient already of this option (two values: K_h,
    chi0; a chain from a bundle of this option) keeps K_h. ValueError for d other than -1, n other than 2, no centre."""
    if centre is None:
        raise ValueError(f"improper {rid} ({'-'.join(map(str, order))}): its centre (the atom bonded to the other "
                         f"three) cannot be found, so its flat angle is not known")
    chi0 = "180.0" if order.index(centre) in (1, 2) else "0.0"
    if len(coef) == 2:
        return [imp_number(coef[0]), chi0]
    try:
        k, dd, n = float(coef[0]), int(float(coef[1])), int(float(coef[2]))
    except (ValueError, IndexError):
        raise ValueError(f"improper {rid} ({'-'.join(map(str, order))}): coefficients {' '.join(coef)} are not "
                         f"cvff's K d n")
    if dd != -1 or n != 2:
        raise ValueError(f"improper {rid} ({'-'.join(map(str, order))}): K d n = {' '.join(coef)}; "
                         f"harmonic-converted takes d = -1 and n = 2 only")
    return [imp_number(k * n * n / 2.0), chi0]


def imp_ligpargen_main():
    """17_ligpargen_impropers.py <original.mol2> <in.lmp> <out.lmp> --source <lpg_impropers.json>
    [--option cvff|harmonic-converted]: every improper of <in.lmp> (VMD's) whose four atoms LigParGen has gets
    LigParGen's order and K, d, n from <source>; one without (VMD only) keeps VMD's order with the centre moved to
    position 1, and its own coefficients; LigParGen's impropers on four atoms VMD has not (LigParGen only) are left
    out. harmonic-converted converts every one (imp_harmonic_converted). One type per improper (23_dedupe_impropers
    groups them). Exit 3 when harmonic-converted cannot convert one."""
    import json
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument('original_mol2')
    ap.add_argument('input_lmp')
    ap.add_argument('output_lmp')
    ap.add_argument('--source', required=True)
    ap.add_argument('--option', choices=("cvff", "harmonic-converted"), default="cvff")
    args = ap.parse_args()
    src = json.loads(Path(args.source).read_text())
    lpg = {}
    for order, coef in ((tuple(e[0]), tuple(str(c) for c in e[1])) for e in src.get("impropers", [])):
        lpg.setdefault(frozenset(order), (order, coef))
    lmp_to_mol2, mol2_adj = imp_centres_map(args.original_mol2, args.input_lmp)
    d = lammps_full.read(args.input_lmp)
    coeff = {int(t): rest.partition("#")[0].split() for t, rest in d.coeffs("Improper Coeffs")}
    name = imp_type_names(d)
    rows, lines, used = [], [], set()
    n_lpg = n_vmd = 0
    for k, (iid, tid, ids, cmt) in enumerate(d.rows("Impropers"), 1):
        key = frozenset(ids)
        centre = imp_centre_of(ids, lmp_to_mol2, mol2_adj)
        if key in lpg and len(key) == 4:
            order, coef = list(lpg[key][0]), list(lpg[key][1])
            used.add(key)
            n_lpg += 1
        else:
            order = imp_centre_moved(ids, centre) if centre is not None else list(ids)
            coef = list(coeff.get(int(tid), []))
            n_vmd += 1
        if args.option == "harmonic-converted":
            try:
                coef = imp_harmonic_converted(coef, order, centre, iid)
            except ValueError as e:
                print(f"ERROR: {e}")
                sys.exit(3)
        else:
            coef = [imp_number(coef[0]), str(int(float(coef[1]))), str(int(float(coef[2])))]
        rows.append((iid, str(k), order, cmt))
        lines.append(f"{k} {' '.join(coef)}  # {'-'.join(name[a] for a in order)}")
    if rows:
        d.header["improper types"] = len(lines)
        d.set_lines("Improper Coeffs", lines)
        d.set_rows("Impropers", rows)
    lammps_full.write(d, args.output_lmp)
    print(f"# 17_ligpargen_impropers: {len(rows)} impropers, {n_lpg} in LigParGen's order ({src.get('source', '')}), "
          f"{n_vmd} VMD only (centre moved first), {len(set(lpg) - used)} LigParGen only (left out), "
          f"{src.get('by_rule', 0)} hinge partner(s) by rule ({src.get('rule', 'none needed')}); option {args.option}")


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

def imp_harmonic_rewrite_impropers(d):
    """Improper Coeffs of `d` to harmonic: K = 136.4 when one of the 4 names is O, else 86.6;
    chi0 = 0. Returns (types replaced, of them with O)."""
    lines, n_o = [], 0
    for tid, rest in d.coeffs("Improper Coeffs"):
        comment = ("#" + rest.split("#", 1)[1]) if "#" in rest else ""
        k_new = 136.4 if imp_harmonic_has_oxygen(comment) else 86.6
        n_o += k_new == 136.4
        lines.append(f"{tid} {k_new} 0" + (f"  # {comment[1:].strip()}" if comment[1:].strip() else ""))
    if lines:
        d.set_lines("Improper Coeffs", lines)
    return len(lines), n_o

def imp_harmonic_main():
    if len(sys.argv) < 2 or len(sys.argv) > 3:
        sys.stderr.write("Usage: 18_apply_harmonic_impropers.py <input.lmp> [<output.lmp>]\n")
        sys.exit(2)
    in_path = sys.argv[1]
    out_path = sys.argv[2] if len(sys.argv) == 3 else in_path
    d = lammps_full.read(in_path)
    n_replaced, n_o = imp_harmonic_rewrite_impropers(d)
    lammps_full.write(d, out_path)
    sys.stderr.write(
        f"# 18_apply_harmonic_impropers: {n_replaced} improper-type lines replaced "
        f"(K=86.6: {n_replaced - n_o}, K=136.4 [has O]: {n_o}); "
        f"output → {out_path}\n"
    )


# ============================================================================
# 18_export_FF_from_lmp.py: 18_export_FF_from_lmp.py — extract a single, name-keyed FF.txt from a
# ============================================================================

def export_ff_parse_final_lmp(path):
    d = lammps_full.read(path)
    type_name, pair = {}, {}
    for t, rest in d.coeffs("Pair Coeffs"):
        data, sep, cmt = rest.partition("#")
        type_name[int(t)] = cmt.split()[0] if sep and cmt.split() else ""
        pair[int(t)] = data.split()
    atom_type = {a.id: int(a.type) for a in d.atoms}

    def bonded(sc, si):
        coef = {int(t): rest.split("#")[0].split() for t, rest in d.coeffs(sc)}
        inst = {}
        if si in d.sections:
            for rid, rt, ids, _ in d.rows(si):
                inst.setdefault(int(rt), tuple(ids))
        return coef, inst
    b = bonded("Bond Coeffs", "Bonds"); a = bonded("Angle Coeffs", "Angles")
    dh = bonded("Dihedral Coeffs", "Dihedrals"); im = bonded("Improper Coeffs", "Impropers")
    return (type_name, pair, atom_type, b[0], b[1], a[0], a[1], dh[0], dh[1], im[0], im[1])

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
    d = lammps_full.read(path)
    def coeffs(name):
        return {int(t): tuple(rest.split("#", 1)[0].split()) for t, rest in d.coeffs(name)}
    def rows(name):
        return [(r[0], int(r[1]), tuple(r[2])) for r in d.rows(name)] if name in d.sections else []
    box = {}
    for k in ("xlo xhi", "ylo yhi", "zlo zhi"):
        if k in d.box:
            box[k.split()[0]], box[k.split()[1]] = d.box[k][0], d.box[k][1]
    return dict(masses={int(t): float(r.split("#")[0].split()[0]) for t, r in d.coeffs("Masses")},
                pair=coeffs("Pair Coeffs"), bondc=coeffs("Bond Coeffs"), anglec=coeffs("Angle Coeffs"),
                dihc=coeffs("Dihedral Coeffs"), impc=coeffs("Improper Coeffs"),
                atoms=[(a.id, a.mol, int(a.type), a.q, a.x, a.y, a.z) for a in d.atoms],
                bonds=rows("Bonds"), angles=rows("Angles"), dihs=rows("Dihedrals"), imps=rows("Impropers"),
                box=box)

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
    d = lammps_full.DataFile()
    d.title = "LAMMPS data file (expanded by 21_expand_types.py)"
    d.header = {"atom types": len(a["masses"]), "bond types": len(a["bondc"]), "angle types": len(a["anglec"]),
                "dihedral types": len(a["dihc"]), "improper types": len(a["impc"]),
                "atoms": len(a["atoms"]), "bonds": len(a["bonds"]), "angles": len(a["angles"]),
                "dihedrals": len(a["dihs"]), "impropers": len(a["imps"])}
    b = a["box"]
    d.box = {"xlo xhi": [b["xlo"], b["xhi"]], "ylo yhi": [b["ylo"], b["yhi"]], "zlo zhi": [b["zlo"], b["zhi"]]}
    d.set_lines("Masses", [f"{tid} {a['masses'][tid]}" for tid in sorted(a["masses"])])
    for label, coeffs in [("Pair", a["pair"]), ("Bond", a["bondc"]), ("Angle", a["anglec"]),
                          ("Dihedral", a["dihc"]), ("Improper", a["impc"])]:
        d.set_lines(f"{label} Coeffs", [f"{tid} {' '.join(coeffs[tid])}" for tid in sorted(coeffs)])
    d.atoms_comment = None   # "Atoms" with no style comment: the compressor reads only bare headers
    d.atoms = [lammps_full.Atom(aid, mol, tid, q, x, y, z) for aid, mol, tid, q, x, y, z in a["atoms"]]
    for label, items in [("Bonds", a["bonds"]), ("Angles", a["angles"]), ("Dihedrals", a["dihs"]), ("Impropers", a["imps"])]:
        d.set_rows(label, [(idx, tid, list(ids), "") for idx, tid, ids in items])
    lammps_full.write(d, path)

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

def imp_dedupe_main():
    if len(sys.argv) not in (3, 4) or sys.argv[3:] not in ([], ["--bonded-centre"]):
        print("Usage: 23_dedupe_impropers.py <input.lmp> <output.lmp> [--bonded-centre]",
              file=sys.stderr)
        sys.exit(2)
    inp, outp = sys.argv[1], sys.argv[2]
    bonded_centre = sys.argv[3:] == ["--bonded-centre"]
    d = lammps_full.read(inp)
    if "Impropers" not in d.sections or "Improper Coeffs" not in d.sections:
        lammps_full.write(d, outp)
        print("no impropers — copied unchanged")
        return

    atype = {a.id: int(a.type) for a in d.atoms}
    adj = defaultdict(set)
    for _, _, (a, b), _ in d.rows("Bonds"):
        adj[a].add(b)
        adj[b].add(a)
    old_coeff, old_comment = {}, {}
    for tid, rest in d.coeffs("Improper Coeffs"):
        data, sep, cmt = rest.partition("#")
        old_coeff[int(tid)] = tuple(data.split())
        old_comment[int(tid)] = cmt.strip() if sep else ""
    instances = [(iid, int(otype), *ids, cmt) for iid, otype, ids, cmt in d.rows("Impropers")]

    # one type per (coefficients, centre type, sorted neighbour types); the centre is a1, or with --bonded-centre
    # the atom bonded to the other three (a1 when none or several are)
    def key_for(otype, a1, a2, a3, a4):
        ids = (a1, a2, a3, a4)
        c = (imp_centres_find_center(ids, adj) or a1) if bonded_centre else a1
        return (old_coeff[otype], atype[c], tuple(sorted(atype[x] for x in ids if x != c)))

    ordered_keys = sorted({key_for(*inst[1:6]) for inst in instances})
    key_to_newid = {k: n for n, k in enumerate(ordered_keys, 1)}
    M = len(ordered_keys)
    new_comment = {}
    for inst in instances:
        new_comment.setdefault(key_to_newid[key_for(*inst[1:6])], old_comment.get(inst[1], ""))
    print(f"impropers: {len(instances)} instances | "
          f"{len(old_coeff)} old types -> {M} deduped types")

    d.header["improper types"] = M
    d.set_lines("Improper Coeffs", [
        f"{nid} {' '.join(k[0])}" + (f"  # {new_comment[nid]}" if new_comment.get(nid) else "")
        for k, nid in key_to_newid.items()])
    d.set_rows("Impropers", [(inst[0], key_to_newid[key_for(*inst[1:6])], list(inst[2:6]), inst[6])
                             for inst in instances])
    lammps_full.write(d, outp)


STEPS = {
    "01_validate_topology.py": validate_main,
    "11_apply_ff.py": apply_ff_main,
    "13_write_named_mol2.py": named_mol2_main,
    "16_fix_masses.py": masses_main,
    "16b_fix_charges.py": charges_main,
    "17_fix_improper_centers.py": imp_centres_main,
    "17_ligpargen_impropers.py": imp_ligpargen_main,
    "18_apply_harmonic_impropers.py": imp_harmonic_main,
    "18_export_FF_from_lmp.py": export_ff_main,
    "21_expand_types.py": expand_main,
    "23_dedupe_impropers.py": imp_dedupe_main,
}
