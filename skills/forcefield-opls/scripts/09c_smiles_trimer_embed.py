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
    """Write a mol2 with the provided SYBYL types (RDKit's PDBWriter doesn't
    keep SYBYL — we hand-roll a minimal mol2 writer here)."""
    conf = mol.GetConformer()
    n_atoms = mol.GetNumAtoms()
    n_bonds = mol.GetNumBonds()
    with open(path, 'w') as f:
        f.write('@<TRIPOS>MOLECULE\n')
        f.write(f'{mol_name}\n')
        f.write(f' {n_atoms} {n_bonds} 0 0 0\n')
        f.write('SMALL\nUSER_CHARGES\n\n')
        f.write('@<TRIPOS>ATOM\n')
        for i in range(n_atoms):
            atom = mol.GetAtomWithIdx(i)
            p = conf.GetAtomPosition(i)
            sty = sybyl_types[i] if i < len(sybyl_types) else atom.GetSymbol()
            # SYBYL fallback: derive from element + aromaticity
            if sty == atom.GetSymbol() and len(sty) <= 2:
                if atom.GetIsAromatic():
                    sty = atom.GetSymbol() + '.ar'
                elif atom.GetSymbol() == 'C':
                    if atom.GetHybridization().name == 'SP3':
                        sty = 'C.3'
                    elif atom.GetHybridization().name == 'SP2':
                        sty = 'C.2'
                    elif atom.GetHybridization().name == 'SP':
                        sty = 'C.1'
                elif atom.GetSymbol() == 'O':
                    sty = 'O.3' if atom.GetHybridization().name == 'SP3' else 'O.2'
                elif atom.GetSymbol() == 'N':
                    sty = 'N.3' if atom.GetHybridization().name == 'SP3' else 'N.2'
            name = f'{atom.GetSymbol()}'
            f.write(f"{i+1:6d} {name:<6s} "
                    f"{p.x:10.4f} {p.y:10.4f} {p.z:10.4f} "
                    f"{sty:<8s} {1:>3d} {'MOL':<4s} {0.0:10.4f}\n")
        f.write('@<TRIPOS>BOND\n')
        for i, b in enumerate(mol.GetBonds(), 1):
            order = b.GetBondType()
            order_str = '1'
            if str(order) == 'AROMATIC':
                order_str = 'ar'
            elif str(order) == 'DOUBLE':
                order_str = '2'
            elif str(order) == 'TRIPLE':
                order_str = '3'
            f.write(f' {i:6d} {b.GetBeginAtomIdx()+1:6d} {b.GetEndAtomIdx()+1:6d} {order_str}\n')


def main():
    ap = argparse.ArgumentParser()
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
