#!/usr/bin/env python3
"""09c_smiles_trimer_embed.py — RDKit-based fallback for constructing a
trimer mol2 when polymer-builder's rigid-body translation produces
unfixable overlaps (e.g. vinyl polymers with bulky side chains).

Inputs
------
    monomer_mol2   : sanitized monomer mol2 (with HEAD/TAIL convention atoms)
    head_id        : 1-based atom id of HEAD (dangling H or its heavy parent)
    tail_id        : 1-based atom id of TAIL (dangling H or its heavy parent)
    n_monomers     : 3 (default) — generic
    output_mol2    : path to the trimer mol2 to write

Method
------
    1. Read monomer with RDKit.
    2. Identify HEAD-parent (the heavy atom bonded to dangling HEAD-H) and
       TAIL-parent (heavy bonded to dangling TAIL-H).
    3. Remove the dangling HEAD-H of internal copies (joined to previous)
       and dangling TAIL-H of internal copies (joined to next).
    4. Build N copies as one editable mol; add N-1 inter-copy bonds.
    5. EmbedMolecule via ETKDGv3 + UFF optimization (RDKit handles all
       geometry — no rigid-rotation overlap).
    6. Sanitize, write mol2 with SYBYL atom types preserved.

Heavy-RDKit — runs on SLURM only (Rule #0).
"""
import argparse
import os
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


def load_mol2_with_rdkit(path):
    from rdkit import Chem
    m = Chem.MolFromMol2File(path, sanitize=False, removeHs=False)
    if m is None:
        raise RuntimeError(f'RDKit could not parse {path}')
    Chem.SanitizeMol(m)
    return m


def build_adj_from_rdkit(mol):
    adj = defaultdict(set)
    for b in mol.GetBonds():
        a, c = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
        adj[a].add(c); adj[c].add(a)
    return adj


def resolve_junction(mol, given_id_1based, adj):
    """Accept either the heavy-atom or its dangling H. Return (parent_idx, H_idx)
    using 0-based indices for RDKit."""
    given = given_id_1based - 1
    a = mol.GetAtomWithIdx(given)
    if a.GetSymbol() == 'H':
        for n in adj[given]:
            if mol.GetAtomWithIdx(n).GetSymbol() != 'H':
                return n, given
        raise RuntimeError(f'atom {given_id_1based} is H with no heavy neighbor')
    # heavy → find a bonded H
    for n in adj[given]:
        if mol.GetAtomWithIdx(n).GetSymbol() == 'H':
            return given, n
    raise RuntimeError(f'atom {given_id_1based} has no bonded H')


def build_polymer_rdkit(monomer, head_parent, head_h, tail_parent, tail_h,
                        n_monomers):
    """Construct an N-monomer polymer via RDKit RWMol. Internal copies lose
    head_h (joined to previous) and tail_h (joined to next). End copies keep
    their terminal Hs.

    Returns: RDKit mol with N-1 inter-copy bonds, ready for embedding.
    """
    from rdkit import Chem
    n_atoms = monomer.GetNumAtoms()
    rw = Chem.RWMol()
    # Per-copy mapping: original_idx → new_idx in `rw`
    maps = []
    sybyl_types = []  # parallel to atoms in `rw`; carries SYBYL through

    for k in range(n_monomers):
        m = {}
        for i in range(n_atoms):
            atom = monomer.GetAtomWithIdx(i)
            # Skip Hs that will be removed (internal junctions).
            if (k > 0 and i == head_h) or (k < n_monomers - 1 and i == tail_h):
                continue
            new_atom = Chem.Atom(atom.GetSymbol())
            new_atom.SetFormalCharge(atom.GetFormalCharge())
            new_atom.SetNoImplicit(True)
            new_atom.SetNumExplicitHs(atom.GetNumExplicitHs())
            new_idx = rw.AddAtom(new_atom)
            m[i] = new_idx
            # Pull SYBYL type from the input mol2 prop (if available)
            try:
                stype = atom.GetProp('_TriposAtomType')
            except Exception:
                stype = atom.GetSymbol()
            sybyl_types.append(stype)
        maps.append(m)
        # Intra-monomer bonds (only between atoms that are still in `m`)
        for b in monomer.GetBonds():
            a = b.GetBeginAtomIdx(); c = b.GetEndAtomIdx()
            if a in m and c in m:
                bt = b.GetBondType()
                rw.AddBond(m[a], m[c], bt)

    # Inter-monomer bonds: tail_parent of copy k → head_parent of copy k+1
    from rdkit.Chem import BondType
    for k in range(n_monomers - 1):
        rw.AddBond(maps[k][tail_parent], maps[k + 1][head_parent], BondType.SINGLE)

    # Sanitize
    new_mol = rw.GetMol()
    Chem.SanitizeMol(new_mol)
    return new_mol, sybyl_types


def embed_and_optimize(mol, max_attempts=5):
    """RDKit ETKDGv3 + UFF optimization. Try multiple seeds if the first
    embedding fails to converge."""
    from rdkit.Chem import AllChem
    for seed in (42, 7, 17, 137, 2024):
        params = AllChem.ETKDGv3()
        params.randomSeed = seed
        params.useRandomCoords = True
        cid = AllChem.EmbedMolecule(mol, params)
        if cid >= 0:
            try:
                AllChem.UFFOptimizeMolecule(mol, maxIters=2000)
            except Exception as e:
                sys.stderr.write(f'UFF opt warning: {e}\n')
            return seed
    raise RuntimeError('RDKit EmbedMolecule failed for all seeds')


def write_mol2(path, mol, sybyl_types, mol_name='trimer'):
    """The embedded chain as mol2 through molio, with the SYBYL types carried from the monomer
    (an atom with none gets one from element, aromaticity and hybridization)."""
    sys.path.insert(0, str(skill_dir("structure-convert") / "scripts"))
    from molio import fmt_mol2, model, write_text
    conf = mol.GetConformer()
    s = model.Structure()
    s.title = mol_name
    for i, atom in enumerate(mol.GetAtoms()):
        p = conf.GetAtomPosition(i)
        el = atom.GetSymbol()
        sty = sybyl_types[i] if i < len(sybyl_types) else el
        if sty == el and len(sty) <= 2:
            hyb = atom.GetHybridization().name
            if atom.GetIsAromatic():
                sty = el + '.ar'
            elif el == 'C':
                sty = {'SP3': 'C.3', 'SP2': 'C.2', 'SP': 'C.1'}.get(hyb, sty)
            elif el == 'O':
                sty = 'O.3' if hyb == 'SP3' else 'O.2'
            elif el == 'N':
                sty = 'N.3' if hyb == 'SP3' else 'N.2'
        a = model.Atom(el, p.x, p.y, p.z)
        a.id, a.name, a.type, a.q, a.resid, a.resname = i + 1, el, sty, 0.0, 1, 'MOL'
        s.atoms.append(a)
    order = {'AROMATIC': 'ar', 'DOUBLE': '2', 'TRIPLE': '3'}
    s.bonds = [(b.GetBeginAtomIdx(), b.GetEndAtomIdx(), order.get(str(b.GetBondType()), '1'))
               for b in mol.GetBonds()]
    s.carries = {'ids', 'names', 'types', 'charges', 'residues', 'bonds', 'orders'}
    write_text(path, fmt_mol2.write(s)[0])


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument('monomer_mol2')
    ap.add_argument('--head', type=int, required=True)
    ap.add_argument('--tail', type=int, required=True)
    ap.add_argument('--n-monomers', type=int, default=3)
    ap.add_argument('--output', required=True)
    args = ap.parse_args()

    # Load monomer with RDKit
    print(f'# loading {args.monomer_mol2}', flush=True)
    monomer = load_mol2_with_rdkit(args.monomer_mol2)
    n_atoms = monomer.GetNumAtoms()
    print(f'# monomer: {n_atoms} atoms, {monomer.GetNumBonds()} bonds', flush=True)

    adj = build_adj_from_rdkit(monomer)
    head_p, head_h = resolve_junction(monomer, args.head, adj)
    tail_p, tail_h = resolve_junction(monomer, args.tail, adj)
    print(f'# resolved: HEAD parent=atom {head_p+1} (H={head_h+1})  '
          f'TAIL parent=atom {tail_p+1} (H={tail_h+1})', flush=True)

    if head_p == tail_p:
        sys.exit('ERROR: HEAD and TAIL resolve to the same heavy atom')

    # Build polymer
    print(f'# building {args.n_monomers}-mer via RDKit RWMol', flush=True)
    poly, sybyl_types = build_polymer_rdkit(monomer, head_p, head_h, tail_p, tail_h,
                                             args.n_monomers)
    print(f'# polymer: {poly.GetNumAtoms()} atoms, {poly.GetNumBonds()} bonds', flush=True)

    # Embed + optimize
    print('# embedding via ETKDGv3 + UFF optimization', flush=True)
    seed = embed_and_optimize(poly)
    print(f'# embedded with seed={seed}', flush=True)

    # Write output
    os.makedirs(os.path.dirname(os.path.abspath(args.output)) or '.', exist_ok=True)
    write_mol2(args.output, poly, sybyl_types, mol_name=os.path.splitext(os.path.basename(args.output))[0])
    print(f'# wrote {args.output}', flush=True)


if __name__ == '__main__':
    main()
