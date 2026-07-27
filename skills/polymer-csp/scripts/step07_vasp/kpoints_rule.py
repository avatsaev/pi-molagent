#!/usr/bin/env python3
"""Compute VASP KPOINTS struct-adapted mesh from POSCAR.

Rule: Ni = max(1, round(Rk / Li)) where Rk = 30 Å (calibrated for organic
crystals — see /xdisk/.../crystal/vasp/prepare_vasp.py).

For our pro_e_oeg-style polymer cells which have ONE elongated axis (~40 Å
polymer chain) and two short axes (~10-15 Å), the typical full mesh is
[2, 1, 3] = 6 k-points — already small.

Half-mesh would give [1, 1, 1] = Γ-only, which the multi-polymorph benchmark
proved RUINS ranking. So for these tight cells we ALWAYS use the full mesh.

Usage:
  python3 kpoints_rule.py <POSCAR> [Rk]    → prints "Nx Ny Nz" line
  python3 kpoints_rule.py <POSCAR> --write KPOINTS
"""
import sys


def compute_kmesh(poscar_path, Rk=30.0):
    L = open(poscar_path).readlines()
    scale = float(L[1].strip())
    vecs = [[float(x) * scale for x in L[i].split()[:3]] for i in (2, 3, 4)]
    lens = [(v[0]**2 + v[1]**2 + v[2]**2) ** 0.5 for v in vecs]
    return [max(1, round(Rk / l)) for l in lens], lens


def write_kpoints(mesh, out_path):
    with open(out_path, "w") as fh:
        fh.write("Automatic mesh\n")
        fh.write("0\n")
        fh.write("Gamma\n")
        fh.write(f"  {mesh[0]}  {mesh[1]}  {mesh[2]}\n")
        fh.write("  0  0  0\n")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: kpoints_rule.py <POSCAR> [Rk] OR <POSCAR> --write KPOINTS",
              file=sys.stderr)
        sys.exit(1)

    poscar = sys.argv[1]
    if len(sys.argv) >= 4 and sys.argv[2] == "--write":
        mesh, lens = compute_kmesh(poscar)
        write_kpoints(mesh, sys.argv[3])
        print(f"  lattice lengths: {[round(x,3) for x in lens]} Å")
        print(f"  k-mesh: {mesh} = {mesh[0]*mesh[1]*mesh[2]} kpts → {sys.argv[3]}")
    else:
        Rk = float(sys.argv[2]) if len(sys.argv) > 2 else 30.0
        mesh, lens = compute_kmesh(poscar, Rk)
        print(f"lattice lengths: {[round(x,3) for x in lens]} Å, Rk={Rk}")
        print(f"k-mesh: {mesh} = {mesh[0]*mesh[1]*mesh[2]} kpts")
