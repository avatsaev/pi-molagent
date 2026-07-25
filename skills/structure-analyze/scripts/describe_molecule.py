#!/usr/bin/env python3
"""
describe_molecule.py — one-command molecular structure summary.

Runs auto_detect (rings, ring systems, junctions, sidechains) + head/tail
detection on a single input and emits a clean combined report.

Accepts .mol2 or LAMMPS .data/.lmp.
- mol2 is parsed directly in Python; NO VMD in the loop.
  This is critical: VMD's topo retypebonds / distance-based bond guessing
  can add spurious bonds that break sp2/aromaticity detection.
- LAMMPS .data / .lmp is parsed via auto_detect's built-in parser.

Usage:
    describe_molecule.py <input.mol2 | input.data | input.lmp> [--json] [--raw]
"""
import sys
import os
import argparse
import subprocess
import json
from pathlib import Path
from collections import defaultdict

HERE = Path(__file__).parent.resolve()
sys.path.insert(0, str(HERE))

import auto_detect  # noqa: E402


# ============================================================
# ELEMENT / MASS TABLE (for mol2 → data conversion)
# ============================================================

_ELEMENT_MASS = {
    'H': 1.008, 'Li': 6.94, 'Be': 9.01, 'B': 10.81,
    'C': 12.011, 'N': 14.007, 'O': 15.999, 'F': 18.998,
    'Na': 22.99, 'Mg': 24.305, 'Al': 26.982, 'Si': 28.086,
    'P': 30.974, 'S': 32.06, 'Cl': 35.45, 'K': 39.098,
    'Ca': 40.078, 'Br': 79.904, 'I': 126.904,
}


def element_from_sybyl(sybyl_type, atom_name):
    """Extract element from SYBYL type like 'C.ar', 'N.am', 'S.3'."""
    base = sybyl_type.split('.')[0]
    if base in _ELEMENT_MASS:
        return base
    # Two-letter elements might need case-match
    if base.capitalize() in _ELEMENT_MASS:
        return base.capitalize()
    # Fallback: try atom name first letters
    if atom_name:
        if len(atom_name) >= 2 and atom_name[:2] in _ELEMENT_MASS:
            return atom_name[:2]
        if atom_name[0] in _ELEMENT_MASS:
            return atom_name[0]
    return 'C'  # last-resort default


# ============================================================
# MOL2 → auto_detect data-dict (no VMD)
# ============================================================

def mol2_to_data_dict(path):
    """
    Parse a .mol2 file directly into the dict that auto_detect.parse_data_file
    would produce. Bonds come straight from the @<TRIPOS>BOND section
    (authoritative, no geometry-guessing).

    Element/mass for each atom is inferred from SYBYL type. Atom type IDs are
    assigned one per unique element so auto_detect's mass-based classifier works.
    """
    atoms = {}
    bonds_raw = []
    section = None
    with open(path) as fh:
        for line in fh:
            s = line.rstrip('\n')
            t = s.strip()
            if t.startswith('@<TRIPOS>'):
                section = t[len('@<TRIPOS>'):].strip()
                continue
            if not t:
                continue
            if section == 'ATOM':
                p = t.split()
                if len(p) >= 6 and p[0].isdigit():
                    aid = int(p[0])
                    name = p[1]
                    x, y, z = float(p[2]), float(p[3]), float(p[4])
                    sybyl = p[5]
                    charge = p[8] if len(p) >= 9 else '0.0'
                    atoms[aid] = {
                        'name': name, 'sybyl': sybyl,
                        'x': x, 'y': y, 'z': z, 'charge': charge,
                    }
            elif section == 'BOND':
                p = t.split()
                if len(p) >= 4 and p[0].isdigit():
                    bonds_raw.append((int(p[0]), int(p[1]), int(p[2]), p[3]))

    # Assign element to each atom
    elements = {}
    for aid, a in atoms.items():
        elements[aid] = element_from_sybyl(a['sybyl'], a['name'])

    # One atom type per unique element
    unique_elems = sorted(set(elements.values()), key=lambda e: _ELEMENT_MASS.get(e, 12.0))
    elem_to_tid = {e: i + 1 for i, e in enumerate(unique_elems)}
    masses = {tid: str(_ELEMENT_MASS.get(e, 12.0)) for e, tid in elem_to_tid.items()}
    type_id_to_name = {tid: e for e, tid in elem_to_tid.items()}

    # Build data dict matching auto_detect.parse_data_file output
    data = {
        'header_line': f'from mol2: {os.path.basename(path)}',
        'atoms': {},
        'bonds': [],
        'angles': [],
        'dihedrals': [],
        'impropers': [],
        'box': {'xlo': 0, 'xhi': 0, 'ylo': 0, 'yhi': 0, 'zlo': 0, 'zhi': 0,
                'xy': 0, 'xz': 0, 'yz': 0},
        'masses': masses,
        'atom_type_names': type_id_to_name,
        'type_id_to_name': type_id_to_name,
        'name_to_type_id': {v: k for k, v in type_id_to_name.items()},
        'pair_coeffs_lines': [],
        'bond_coeffs_lines': [],
        'angle_coeffs_lines': [],
        'dihedral_coeffs_lines': [],
        'improper_coeffs_lines': [],
        'masses_lines': [],
        'n_atom_types': len(unique_elems),
        'n_bond_types': 0, 'n_angle_types': 0,
        'n_dihedral_types': 0, 'n_improper_types': 0,
    }
    for aid, a in atoms.items():
        data['atoms'][aid] = {
            'mol': 1, 'type_id': elem_to_tid[elements[aid]],
            'charge': a['charge'],
            'x': a['x'], 'y': a['y'], 'z': a['z'],
            'comment': a['sybyl'],
        }
    # Bonds in auto_detect format: (bond_id, type_id, a1, a2)
    for bid, a1, a2, order in bonds_raw:
        data['bonds'].append((bid, 1, a1, a2))
    return data


# ============================================================
# Output parsing — only needed if we call auto_detect as subprocess.
# Not used here because we call detect_all() in-process.
# ============================================================

def summarize_result(data, result):
    """Produce a parsed summary dict for the JSON output."""
    ring_sizes = defaultdict(int)
    for r in result['all_rings']:
        ring_sizes[len(r)] += 1
    sidechain_sizes = [len(arm) for arm in result['sidechain_arms']]
    heavy_dihs = result.get('heavy_atom_backbone_dihedrals', []) or []
    return {
        'n_atoms': len(data['atoms']),
        'n_bonds': len(data['bonds']),
        'rings_total': len(result['all_rings']),
        'rings_aromatic': len(result['aromatic_rings']),
        'rings_nonaromatic': len(result['non_aromatic_rings']),
        'ring_sizes': dict(ring_sizes),
        'ring_systems': [len(s) for s in result['ring_systems']],
        'n_backbone_bonds': len(result['backbone_bonds']),
        'backbone_dihedrals': result['n_backbone_dihedrals'],
        'n_junctions': len(result['junction_atoms']),
        'n_sidechain_arms': len(result['sidechain_arms']),
        'sidechain_arm_sizes': sidechain_sizes,
        # New (2026-05): populated only for ring-free molecules.
        'heavy_atom_backbone_dihedrals': [list(q) for q in heavy_dihs],
        'n_heavy_atom_backbone_dihedrals': len(heavy_dihs),
    }


def run_head_tail(path):
    """Run detect_head_tail.py on a mol2. Returns parsed JSON dict or None."""
    if Path(path).suffix.lower() != '.mol2':
        return None
    script = HERE / 'detect_head_tail.py'
    r = subprocess.run(['python3', str(script), path, '--json'],
                       capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout:
        return None
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return None


# ============================================================
# MAIN
# ============================================================

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('input')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--raw', action='store_true',
                    help='also print auto_detect full summary')
    ap.add_argument('--max-ring-size', type=int, default=7,
                    help='largest ring size the cycle search will find (default 7, '
                         'validated on the NFA examples; raising it detects true '
                         'macrocycles like ethylenedioxy straps but ALSO surfaces '
                         'spurious fused-perimeter rings on multi-ring cores — the '
                         'ring filter is not a true SSSR)')
    args = ap.parse_args()

    ext = Path(args.input).suffix.lower()
    if ext == '.mol2':
        data = mol2_to_data_dict(args.input)
    elif ext in ('.data', '.lmp'):
        data = auto_detect.parse_data_file(args.input)
    else:
        raise ValueError(f'Unsupported extension: {ext}')

    result = auto_detect.detect_all(data, max_ring_size=args.max_ring_size)
    s = summarize_result(data, result)

    ht = run_head_tail(args.input) if ext == '.mol2' else None

    report = {
        'input': os.path.abspath(args.input),
        'structure': s,
        'polymer_sites': ht,
    }

    if args.json:
        print(json.dumps(report, indent=2))
        return

    print(f"# describe_molecule.py — {args.input}")
    print(f"# atoms={s['n_atoms']}  bonds={s['n_bonds']}")
    print(f"# ---- ring system ----")
    print(f"Total rings: {s['rings_total']}  "
          f"(aromatic: {s['rings_aromatic']}, non-aromatic: {s['rings_nonaromatic']})")
    if s['ring_sizes']:
        parts = [f"{c}×{k}-mem" for k, c in sorted(s['ring_sizes'].items())]
        print(f"Ring sizes: {', '.join(parts)}")
    print(f"Ring systems (fused clusters): {len(s['ring_systems'])} → sizes {s['ring_systems']}")
    fused_count = sum(1 for sz in s['ring_systems'] if sz > 6)
    if fused_count:
        print(f"  {fused_count} fused multi-ring system(s); "
              f"{len(s['ring_systems']) - fused_count} standalone ring(s)")
    print(f"# ---- side chains ----")
    print(f"Junction atoms (sp3 C: ring → sidechain): {s['n_junctions']}")
    print(f"Sidechain arms: {s['n_sidechain_arms']}  → heavy-atom lengths {s['sidechain_arm_sizes']}")
    print(f"# ---- polymer / backbone ----")
    print(f"Backbone bonds (inter-ring-system): {s['n_backbone_bonds']}")
    print(f"Backbone dihedrals: {s['backbone_dihedrals']}")
    if ht and ht.get('head_atom'):
        print(f"Polymerization HEAD atom: {ht['head_atom']}")
        print(f"Polymerization TAIL atom: {ht['tail_atom']}")
        print(f"HEAD↔TAIL graph distance: {ht['head_tail_graph_distance']}")
    else:
        print(f"No polymerization head/tail detected (discrete molecule or input not mol2)")

    if args.raw:
        print('\n=== auto_detect full summary ===')
        auto_detect.print_summary(data, result)


if __name__ == '__main__':
    main()
