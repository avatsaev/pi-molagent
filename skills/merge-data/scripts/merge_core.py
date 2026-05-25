"""6-stage merge pipeline: parse → canonicalize → replicate-B → wrap → assemble → overlap-delete → compact+write."""
from __future__ import annotations
import math, sys, os
from pathlib import Path
# Locate sibling wrap-unwrap skill: skills/merge-data/scripts/ -> ../../wrap-unwrap/scripts
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent.parent / "wrap-unwrap" / "scripts"))
from pbc_core import wrap_atoms


def replicate(d, nx, ny, nz):
    """Tile dict d by (nx, ny, nz) periodic copies. Box dims grow by the same factor.
    Atom/mol/bond/angle/dihed/improp IDs are offset per tile; topology cleanly duplicated.
    """
    if nx == 1 and ny == 1 and nz == 1:
        return
    Lx = d["box_hi"][0] - d["box_lo"][0]
    Ly = d["box_hi"][1] - d["box_lo"][1]
    Lz = d["box_hi"][2] - d["box_lo"][2]

    base_atoms = list(d["atoms"])
    base_bonds = list(d.get("bonds", []))
    base_ang   = list(d.get("angles", []))
    base_dih   = list(d.get("dihedrals", []))
    base_imp   = list(d.get("impropers", []))

    N0 = len(base_atoms)
    M0 = max((a["mol"] for a in base_atoms), default=0)
    nB0, nA0, nD0, nI0 = len(base_bonds), len(base_ang), len(base_dih), len(base_imp)

    tile = 0
    for ix in range(nx):
        for iy in range(ny):
            for iz in range(nz):
                if (ix, iy, iz) == (0, 0, 0):
                    continue
                tile += 1
                a_off = N0 * tile
                m_off = M0 * tile
                dx, dy, dz = ix * Lx, iy * Ly, iz * Lz
                for a in base_atoms:
                    d["atoms"].append({**a,
                        "id": a["id"] + a_off, "mol": a["mol"] + m_off,
                        "x": a["x"] + dx, "y": a["y"] + dy, "z": a["z"] + dz})
                for i, b in enumerate(base_bonds, start=1):
                    d["bonds"].append({**b,
                        "id": i + nB0 * tile,
                        "i": b["i"] + a_off, "j": b["j"] + a_off})
                for i, e in enumerate(base_ang, start=1):
                    d["angles"].append({**e, "id": i + nA0 * tile,
                        "atoms": tuple(x + a_off for x in e["atoms"])})
                for i, e in enumerate(base_dih, start=1):
                    d["dihedrals"].append({**e, "id": i + nD0 * tile,
                        "atoms": tuple(x + a_off for x in e["atoms"])})
                for i, e in enumerate(base_imp, start=1):
                    d["impropers"].append({**e, "id": i + nI0 * tile,
                        "atoms": tuple(x + a_off for x in e["atoms"])})

    d["n_atoms"]     = len(d["atoms"])
    d["n_bonds"]     = len(d["bonds"])
    d["n_angles"]    = len(d["angles"])
    d["n_dihedrals"] = len(d["dihedrals"])
    d["n_impropers"] = len(d["impropers"])
    d["box_hi"][0]   = d["box_lo"][0] + nx * Lx
    d["box_hi"][1]   = d["box_lo"][1] + ny * Ly
    d["box_hi"][2]   = d["box_lo"][2] + nz * Lz

def canonicalize(d):
    """Renumber atoms 1..N, mols 1..M, types 1..T in input order. In-place modification of dict."""
    # Atom IDs in Atoms-section order
    old2new_atom = {}
    for new_id, a in enumerate(d["atoms"], start=1):
        old2new_atom[a["id"]] = new_id

    # Mol IDs: first-appearance order, mol 0 gets remapped to its own slot
    mol_order = []
    seen_mol = {}
    for a in d["atoms"]:
        if a["mol"] not in seen_mol:
            seen_mol[a["mol"]] = len(mol_order) + 1
            mol_order.append(a["mol"])
    old2new_mol = dict(seen_mol)

    # Atom types
    type_order = []
    seen_t = {}
    for a in d["atoms"]:
        if a["type"] not in seen_t:
            seen_t[a["type"]] = len(type_order) + 1
            type_order.append(a["type"])
    old2new_atype = dict(seen_t)

    # Apply to atoms
    for a in d["atoms"]:
        a["id"] = old2new_atom[a["id"]]
        a["mol"] = old2new_mol[a["mol"]]
        a["type"] = old2new_atype[a["type"]]

    # Bond/angle/dihedral/improper types — collect old type ids in first appearance order
    def renum_topo(entries, key_old2new):
        type_order = []
        seen = {}
        for e in entries:
            if e["type"] not in seen:
                seen[e["type"]] = len(type_order) + 1
                type_order.append(e["type"])
        for new_id, e in enumerate(entries, start=1):
            e["id"] = new_id
            e["type"] = seen[e["type"]]
            e["atoms"] = tuple(key_old2new[a] for a in e["atoms"])
        return seen

    bond_type_map = {}
    if d.get("bonds"):
        seen = {}; order = []
        for b in d["bonds"]:
            if b["type"] not in seen:
                seen[b["type"]] = len(order) + 1; order.append(b["type"])
        for new_id, b in enumerate(d["bonds"], start=1):
            b["id"] = new_id; b["type"] = seen[b["type"]]
            b["i"] = old2new_atom[b["i"]]; b["j"] = old2new_atom[b["j"]]
        bond_type_map = seen

    ang_type_map = renum_topo(d.get("angles", []), old2new_atom)
    dih_type_map = renum_topo(d.get("dihedrals", []), old2new_atom)
    imp_type_map = renum_topo(d.get("impropers", []), old2new_atom)

    # Masses + Coeffs lines: remap leading type id
    if d.get("masses"):
        d["masses"] = {old2new_atype[t]: m for t, m in d["masses"].items() if t in old2new_atype}
    def remap_coeffs(entries, type_map):
        if not entries: return entries
        return [(type_map[t], rest) for t, rest in entries if t in type_map]
    d["pair_coeffs"] = remap_coeffs(d.get("pair_coeffs", []), old2new_atype)
    d["bond_coeffs"] = remap_coeffs(d.get("bond_coeffs", []), bond_type_map)
    d["angle_coeffs"] = remap_coeffs(d.get("angle_coeffs", []), ang_type_map)
    d["dihedral_coeffs"] = remap_coeffs(d.get("dihedral_coeffs", []), dih_type_map)
    d["improper_coeffs"] = remap_coeffs(d.get("improper_coeffs", []), imp_type_map)

    # Update counts to reflect renumber
    d["n_atoms"] = len(d["atoms"])
    d["n_bonds"] = len(d.get("bonds", []))
    d["n_angles"] = len(d.get("angles", []))
    d["n_dihedrals"] = len(d.get("dihedrals", []))
    d["n_impropers"] = len(d.get("impropers", []))
    d["n_atom_types"] = len(old2new_atype)
    d["n_bond_types"] = len(bond_type_map)
    d["n_angle_types"] = len(ang_type_map)
    d["n_dihedral_types"] = len(dih_type_map)
    d["n_improper_types"] = len(imp_type_map)


def wrap_pre_pass(d, target_lo=None, target_hi=None):
    """Wrap atoms in d into target box (if any are outside). Accumulate image flags.
    Unwrapping uses d's own box (because input flags reference it). Wrapping uses
    target box (defaults to d's box if not given). Critical for merge: after the
    merged box is decided, atoms must be wrapped into THAT box so image flags
    are consistent with the merged box's dimensions — otherwise LAMMPS will
    report 'bond atom missing in image check'."""
    src_lo = d["box_lo"]; src_hi = d["box_hi"]
    if target_lo is None: target_lo = src_lo
    if target_hi is None: target_hi = src_hi
    coords = [[a["x"], a["y"], a["z"]] for a in d["atoms"]]
    flags  = [[a["ix"], a["iy"], a["iz"]] for a in d["atoms"]]
    # Real coords first (account for existing flags) — use SOURCE box dimensions
    from pbc_core import real_coords as _rc
    real = _rc(coords, src_lo, src_hi, flags)
    # Wrap into TARGET box; new image flags reference target box
    wrapped, new_flags = wrap_atoms(real, target_lo, target_hi, image_flags=None)
    moved = 0
    for i, a in enumerate(d["atoms"]):
        if (abs(a["x"] - wrapped[i][0]) > 1e-9 or
            abs(a["y"] - wrapped[i][1]) > 1e-9 or
            abs(a["z"] - wrapped[i][2]) > 1e-9):
            moved += 1
        a["x"], a["y"], a["z"] = wrapped[i]
        a["ix"], a["iy"], a["iz"] = new_flags[i]
    return moved


def cell_overlap_check(A_coords, B_coords, B_mols, box_lo, box_hi, cutoff):
    """Return set of B mol_ids whose any atom is within `cutoff` of any A atom (min-image PBC).
    Uses cell list over A. O((N_A + N_B) * neighbors_per_cell)."""
    L = [box_hi[d] - box_lo[d] for d in range(3)]
    # Cell-list with (-1,0,1) stencil requires nx,ny,nz >= 3 so opposite-direction
    # neighbors are distinct under modulo wrap. For tiny boxes, fall back to nx=ny=nz=1
    # (visits all atoms once — slower but correct with PBC min-image).
    nx = max(1, int(L[0]/cutoff))
    ny = max(1, int(L[1]/cutoff))
    nz = max(1, int(L[2]/cutoff))
    if nx < 3 or ny < 3 or nz < 3:
        nx = ny = nz = 1
        print(f"  WARN: small box vs cutoff (L={L}, cutoff={cutoff}) — using single-cell scan", flush=True)
    A_cells = {}
    def cell_of(p):
        return (int((p[0]-box_lo[0])/L[0]*nx) % nx,
                int((p[1]-box_lo[1])/L[1]*ny) % ny,
                int((p[2]-box_lo[2])/L[2]*nz) % nz)
    for i, p in enumerate(A_coords):
        A_cells.setdefault(cell_of(p), []).append(i)
    to_delete = set()
    c2 = cutoff * cutoff
    for j, q in enumerate(B_coords):
        mol_j = B_mols[j]
        if mol_j in to_delete: continue
        cx, cy, cz = cell_of(q)
        hit = False
        for dx in (-1, 0, 1):
            if hit: break
            for dy in (-1, 0, 1):
                if hit: break
                for dz in (-1, 0, 1):
                    nbr = A_cells.get(((cx+dx)%nx, (cy+dy)%ny, (cz+dz)%nz))
                    if not nbr: continue
                    for i in nbr:
                        p = A_coords[i]
                        d2 = 0.0
                        for k in range(3):
                            dk = q[k] - p[k]
                            dk -= L[k] * round(dk / L[k])
                            d2 += dk*dk
                            if d2 > c2: break
                        if d2 < c2:
                            to_delete.add(mol_j); hit = True; break
                    if hit: break
    return to_delete


def merge(A, B, overlap_cutoff=3.0, box_lo=None, box_hi=None, wrap=True):
    """Main entry. A and B are structured dicts from io_lammps_ext.read().
    Returns merged dict ready for io_lammps_ext.write().
    A is "polymer-like" (kept all atoms, low IDs); B is "solvent-like" (overlapping mols deleted).
    """
    # Stage 2: canonicalize each
    canonicalize(A)
    canonicalize(B)

    # Stage 2b: validate B (solvent) box covers A (polymer) box per axis.
    # If solvent < polymer in any axis, union-merge would leave vacuum slabs
    # in the merged box where solvent doesn't reach — wrecks χ calculations.
    # We do NOT auto-tile because real solvent_centered.data files are not
    # perfectly periodic-tileable: replication creates atom overlaps at
    # tile boundaries that produce explosive SP energies.
    LA = [A["box_hi"][d] - A["box_lo"][d] for d in range(3)]
    LB = [B["box_hi"][d] - B["box_lo"][d] for d in range(3)]
    tol = 1e-3
    short = [d for d in range(3) if LB[d] + tol < LA[d]]
    if short:
        ax = ["x", "y", "z"]
        msg = ", ".join(f"{ax[d]}: B={LB[d]:.2f}<A={LA[d]:.2f}" for d in short)
        raise ValueError(
            f"Solvent (B) box smaller than polymer (A) box in axis {[ax[d] for d in short]}: {msg}. "
            f"Provide a solvent_centered.data with box ≥ polymer box per axis (typical workflow). "
            f"Auto-tiling is unsafe because packmol-style solvent files have boundary atoms "
            f"that overlap on replication, producing explosive SP energies."
        )

    # Stage 3: choose merged box (max per dim) BEFORE wrapping so image flags
    # are consistent with the merged box, not each input's own box.
    if box_lo is None or box_hi is None:
        box_lo = [min(A["box_lo"][d], B["box_lo"][d]) for d in range(3)]
        box_hi = [max(A["box_hi"][d], B["box_hi"][d]) for d in range(3)]

    # Stage 4: wrap both into the MERGED box (target_lo/hi); image flags now
    # reference the merged box dimensions so LAMMPS bond-image checks pass.
    if wrap:
        moved_A = wrap_pre_pass(A, target_lo=box_lo, target_hi=box_hi)
        moved_B = wrap_pre_pass(B, target_lo=box_lo, target_hi=box_hi)
        # After wrapping, A/B atoms are inside the merged box; update their stored box
        A["box_lo"] = list(box_lo); A["box_hi"] = list(box_hi)
        B["box_lo"] = list(box_lo); B["box_hi"] = list(box_hi)
    else:
        moved_A = moved_B = 0

    # Stage 5: overlap check (B mols within cutoff of A atoms)
    A_coords = [[a["x"], a["y"], a["z"]] for a in A["atoms"]]
    B_coords = [[a["x"], a["y"], a["z"]] for a in B["atoms"]]
    B_mols = [a["mol"] for a in B["atoms"]]
    to_delete = cell_overlap_check(A_coords, B_coords, B_mols, box_lo, box_hi, overlap_cutoff)
    print(f"  overlap check: {len(to_delete)} B mol(s) to delete", flush=True)

    # Filter B atoms by surviving mol
    B_kept_atoms = [a for a in B["atoms"] if a["mol"] not in to_delete]
    B_kept_atom_ids = {a["id"] for a in B_kept_atoms}
    B["atoms"] = B_kept_atoms
    # Filter bonds/angles/dihedrals/impropers in B
    def filter_topo(entries):
        return [e for e in entries if all(a in B_kept_atom_ids for a in e["atoms"])]
    B["bonds"] = [b for b in B["bonds"] if b["i"] in B_kept_atom_ids and b["j"] in B_kept_atom_ids]
    B["angles"] = filter_topo(B["angles"])
    B["dihedrals"] = filter_topo(B["dihedrals"])
    B["impropers"] = filter_topo(B["impropers"])

    # Stage 6: assemble — offset B and concatenate
    N_A = len(A["atoms"])
    M_A = max((a["mol"] for a in A["atoms"]), default=0)
    T_A_atom = A["n_atom_types"]
    T_A_bond = A["n_bond_types"]
    T_A_angle = A["n_angle_types"]
    T_A_dihed = A["n_dihedral_types"]
    T_A_imp = A["n_improper_types"]

    # Re-compact B mol IDs to 1..M_B_kept first
    B_mol_remap = {}
    new_mol_idx = 0
    for a in B["atoms"]:
        if a["mol"] not in B_mol_remap:
            new_mol_idx += 1
            B_mol_remap[a["mol"]] = new_mol_idx
    for a in B["atoms"]:
        a["mol"] = B_mol_remap[a["mol"]]
    M_B_kept = new_mol_idx

    # Re-compact B atom IDs to 1..N_B_kept
    B_atom_remap = {}
    for new_id, a in enumerate(B["atoms"], start=1):
        B_atom_remap[a["id"]] = new_id
        a["id"] = new_id
    def remap_atoms_in_topo(entries):
        for e in entries:
            e["atoms"] = tuple(B_atom_remap[x] for x in e["atoms"])
    for b in B["bonds"]:
        b["i"] = B_atom_remap[b["i"]]; b["j"] = B_atom_remap[b["j"]]
    remap_atoms_in_topo(B["angles"])
    remap_atoms_in_topo(B["dihedrals"])
    remap_atoms_in_topo(B["impropers"])

    # Build merged dict
    merged = {
        "title": "merged via python merge skill",
        "box_lo": box_lo, "box_hi": box_hi,
        "atoms": [], "bonds": [], "angles": [], "dihedrals": [], "impropers": [],
        "masses": {}, "pair_coeffs": [], "bond_coeffs": [],
        "angle_coeffs": [], "dihedral_coeffs": [], "improper_coeffs": [],
        "velocities_raw": [],
    }

    # Atoms: A first (unshifted), then B (shifted)
    for a in A["atoms"]: merged["atoms"].append(dict(a))
    for a in B["atoms"]:
        a2 = dict(a)
        a2["id"] = a["id"] + N_A
        a2["mol"] = a["mol"] + M_A
        a2["type"] = a["type"] + T_A_atom
        merged["atoms"].append(a2)

    # Bonds
    n = 0
    for b in A["bonds"]:
        n += 1; merged["bonds"].append({"id": n, "type": b["type"], "i": b["i"], "j": b["j"]})
    for b in B["bonds"]:
        n += 1; merged["bonds"].append({
            "id": n, "type": b["type"] + T_A_bond,
            "i": b["i"] + N_A, "j": b["j"] + N_A
        })

    def merge_topo(A_entries, B_entries, T_A):
        out = []; n = 0
        for e in A_entries:
            n += 1; out.append({"id": n, "type": e["type"], "atoms": e["atoms"]})
        for e in B_entries:
            n += 1; out.append({"id": n, "type": e["type"] + T_A,
                                "atoms": tuple(a + N_A for a in e["atoms"])})
        return out
    merged["angles"] = merge_topo(A["angles"], B["angles"], T_A_angle)
    merged["dihedrals"] = merge_topo(A["dihedrals"], B["dihedrals"], T_A_dihed)
    merged["impropers"] = merge_topo(A["impropers"], B["impropers"], T_A_imp)

    # Masses + Coeffs: concat A's then B's with type offset
    merged["masses"] = dict(A["masses"])
    for t, m in B["masses"].items():
        merged["masses"][t + T_A_atom] = m
    def merge_coeffs(A_lines, B_lines, T_A):
        out = list(A_lines)
        for t, rest in B_lines: out.append((t + T_A, rest))
        return out
    merged["pair_coeffs"] = merge_coeffs(A["pair_coeffs"], B["pair_coeffs"], T_A_atom)
    merged["bond_coeffs"] = merge_coeffs(A["bond_coeffs"], B["bond_coeffs"], T_A_bond)
    merged["angle_coeffs"] = merge_coeffs(A["angle_coeffs"], B["angle_coeffs"], T_A_angle)
    merged["dihedral_coeffs"] = merge_coeffs(A["dihedral_coeffs"], B["dihedral_coeffs"], T_A_dihed)
    merged["improper_coeffs"] = merge_coeffs(A["improper_coeffs"], B["improper_coeffs"], T_A_imp)

    # Header counts
    merged["n_atoms"] = len(merged["atoms"])
    merged["n_bonds"] = len(merged["bonds"])
    merged["n_angles"] = len(merged["angles"])
    merged["n_dihedrals"] = len(merged["dihedrals"])
    merged["n_impropers"] = len(merged["impropers"])
    merged["n_atom_types"] = T_A_atom + B["n_atom_types"]
    merged["n_bond_types"] = T_A_bond + B["n_bond_types"]
    merged["n_angle_types"] = T_A_angle + B["n_angle_types"]
    merged["n_dihedral_types"] = T_A_dihed + B["n_dihedral_types"]
    merged["n_improper_types"] = T_A_imp + B["n_improper_types"]
    return merged, {"moved_A": moved_A, "moved_B": moved_B,
                    "B_mols_deleted": len(to_delete),
                    "N_A": N_A, "N_B_kept": len(B["atoms"])}
