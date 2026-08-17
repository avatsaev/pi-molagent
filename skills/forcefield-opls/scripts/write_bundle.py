#!/usr/bin/env python3
"""
write_bundle.py <outdir>

Store the force field just computed for a basis oligomer, so any chain length of
the same monomer can be built from it without running LigParGen again.

Reads the finished run in <outdir> and writes the bundle beside the monomer.
"""

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bundle as B  # noqa: E402


def main():
    if len(sys.argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    out = Path(sys.argv[1]).resolve()
    plan = json.loads((out / "plan.json").read_text())
    info = plan.get("bundle") or {}
    if info.get("route") != "build":
        print("nothing to store: this run did not build a basis")
        return 0

    work = Path(plan["workdir"])
    named, ff = work / "final.mol2", work / "final.FF.txt"
    for f in (named, ff):
        if not f.is_file():
            print(f"refusing to store a bundle: {f} is missing", file=sys.stderr)
            return 3

    monomer_atoms = plan["input"]["atoms"]
    nb = info["basis_n"]
    try:
        roles = B.roles_from_basis(named, monomer_atoms, nb)
    except ValueError as e:
        print(f"refusing to store a bundle: {e}", file=sys.stderr)
        return 3

    bdir = Path(info["store"]) / info["id"]
    bdir.mkdir(parents=True, exist_ok=True)
    shutil.copy(ff, bdir / "FF.txt")
    shutil.copy(named, bdir / "basis.mol2")
    # VMD writes isotope-rounded masses, so rebuilding from FF.txt alone leaves
    # carbon at 12.000. The basis .lmp carries LigParGen's atomic weights and is
    # the reference that corrects them.
    basis_lmp = work / "final.lmp"
    if basis_lmp.is_file():
        shutil.copy(basis_lmp, bdir / "basis.lmp")
    (bdir / "roles.json").write_text(json.dumps(roles, indent=2) + "\n")

    poly = plan["polymer"]
    manifest = {
        "schema": B.SCHEMA,
        "key": info["key"],
        "built": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "monomer": plan["input"]["path"],
        "monomer_atoms": monomer_atoms,
        "basis_n": nb,
        "basis_atoms": plan["structure"]["atoms"],
        "head": poly["head"], "tail": poly["tail"], "regio": poly["regio"],
        "improper_style": plan["improper_style"],
        "charge_model": plan["charge_model"],
        # Geometry is recorded but is NOT part of the key: bonded parameters do
        # not depend on the conformer. CM1A charges do, slightly, so the values
        # the basis was built at are kept visible.
        "geometry": {"tacticity": poly["tacticity"],
                     "junction_dihedral": poly["junction_dihedral"],
                     "seed": poly["seed"]},
    }
    (bdir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

    (bdir / "README.md").write_text(f"""# Stored OPLS force field

For **{Path(manifest['monomer']).name}**, HEAD={manifest['head']},
TAIL={manifest['tail']}, regio={manifest['regio']}.

Built {manifest['built']} from a {nb}-mer basis of {manifest['basis_atoms']} atoms,
with `improper_style {manifest['improper_style']}` and {manifest['charge_model']}
charges.

## What this is for

A homopolymer has three atom environments: the first unit, an interior unit and
the last unit. Everything beyond that repeats, so these coefficients describe any
chain length of this monomer. `forcefield-opls` finds this directory
automatically and uses it instead of running LigParGen again.

## When it is used

Only on an exact match of monomer topology, HEAD, TAIL, regio, improper style,
charge model, and the pipeline that produced it. Anything else and a new bundle
is built beside this one; nothing here is overwritten.

## Geometry

The basis was built at tacticity {manifest['geometry']['tacticity']}, junction
dihedral {manifest['geometry']['junction_dihedral']}, seed {manifest['geometry']['seed']}.
Bonded terms do not depend on that. CM1A charges are computed on the geometry, so
they come from this conformer; pass `--fresh-bundle` to reparameterize if that
matters for your work.

## Files

- `FF.txt` — the coefficients, keyed by chemical-environment name
- `basis.mol2` — the basis oligomer, named
- `roles.json` — atom names for the first, interior and last unit
- `manifest.json` — the identity this bundle is valid for
""")
    print(f"BUNDLE={bdir}")
    print(f"  {nb}-mer basis, {manifest['basis_atoms']} atoms, "
          f"unit={roles['unit_atoms']} atoms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
