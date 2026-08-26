#!/usr/bin/env python3
"""
bundle.py — store and reuse a polymer's force field across chain lengths.

A homopolymer has three atom environments: the first unit, an interior unit, and
the last unit. Everything past that is repetition, which is why parameters stop
changing once one unit has neighbours on both sides -- measured on a real monomer
at N = 1, 2, 3 and 5, all giving identical parameter sets.

So a short basis oligomer is parameterized once and its coefficients are reused
for any chain length of the same monomer. The bundle lives beside the monomer:

    ps_monomer.mol  ->  ps_monomer.oplsff/<key>/

Reuse is only allowed on an exact key match. Reusing the wrong bundle would
produce a force field that is wrong but runs, so every uncertainty resolves to
"parameterize again", never to "use these numbers".
"""

import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent

SCHEMA = 2

# The scripts whose output the stored coefficients are. If any of them changes,
# stored numbers may no longer match freshly computed ones, so every bundle stops
# matching and is rebuilt. One rebuild after a pipeline edit; never a silent mix.
PIPELINE_FILES = [
    "opls-pipeline/scripts/06_index_merge.py",
    "opls-pipeline/scripts/11_apply_ff.py",
    "opls-pipeline/scripts/12_stitch_v2.py",
    "opls-pipeline/scripts/22_compress_nharmonic.py",
    "opls-pipeline/scripts/18_apply_harmonic_impropers.py",
    "opls-pipeline/scripts/23_dedupe_impropers.py",
    "opls-pipeline/scripts/17_fix_improper_centers.py",
    "polymer-builder/scripts/build_polymer.py",
    "forcefield-opls/scripts/bundle.py",
]


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def parse_mol2(path):
    """Return (atoms, bonds). atoms: [(id, sybyl)] in file order."""
    atoms, bonds, mode = [], [], None
    for line in Path(path).read_text(errors="replace").splitlines():
        t = line.strip()
        if t.startswith("@<TRIPOS>ATOM"):
            mode = "a"; continue
        if t.startswith("@<TRIPOS>BOND"):
            mode = "b"; continue
        if t.startswith("@<TRIPOS>"):
            mode = None; continue
        if not t or mode is None:
            continue
        f = t.split()
        if mode == "a" and len(f) >= 6 and f[0].isdigit():
            atoms.append((int(f[0]), f[5]))
        elif mode == "b" and len(f) >= 4 and f[0].isdigit():
            bonds.append((int(f[1]), int(f[2]), f[3]))
    return atoms, bonds


def fingerprint(mol2):
    """Topology hash of a monomer.

    Elements in file order plus every bond, so it ignores whitespace, atom names,
    comments, charges and coordinates -- a re-export of the same molecule still
    matches. It is deliberately sensitive to atom ORDER, because HEAD and TAIL
    are atom indices: reorder the file and index 106 is a different atom.
    """
    atoms, bonds = parse_mol2(mol2)
    els = ",".join(s.split(".")[0] for _, s in atoms)
    bs = ";".join(f"{min(a,b)}-{max(a,b)}:{o}" for a, b, o in sorted(
        (min(a, b), max(a, b), o) for a, b, o in bonds))
    return _sha(f"atoms:{els}|bonds:{bs}")


def pipeline_signature(skills_root):
    parts = []
    for rel in PIPELINE_FILES:
        p = Path(skills_root) / rel
        parts.append(f"{rel}:{_sha(p.read_text()) if p.is_file() else 'absent'}")
    return _sha("|".join(parts))[:16]


def make_key(monomer_mol2, head, tail, regio, improper_style, charge_model,
             skills_root):
    """Everything that must match for stored coefficients to still apply."""
    return {
        "monomer": fingerprint(monomer_mol2),
        "head": int(head), "tail": int(tail),
        "regio": regio,
        "improper_style": improper_style,
        "charge_model": charge_model,
        "pipeline": pipeline_signature(skills_root),
    }


def key_id(key):
    return _sha(json.dumps(key, sort_keys=True))[:12]


def store_dir(monomer_path):
    """Beside the monomer, named after it. Found from any output directory, and
    the monomer file itself is never touched."""
    p = Path(monomer_path)
    return p.with_name(p.stem + ".oplsff")


def find(monomer_path, key):
    """Return (bundle_dir, None) on an exact match, else (None, differences).

    differences is a list of "field: stored -> requested" for the closest stored
    bundle, so a mismatch can be explained rather than just reported.
    """
    store = store_dir(monomer_path)
    exact = store / key_id(key)
    if (exact / "manifest.json").is_file():
        return exact, None
    if not store.is_dir():
        return None, []
    diffs = []
    for d in sorted(store.iterdir()):
        man = d / "manifest.json"
        if not man.is_file():
            continue
        try:
            stored = json.loads(man.read_text()).get("key", {})
        except (json.JSONDecodeError, OSError):
            continue
        delta = [f"{k}: {stored.get(k)} -> {v}"
                 for k, v in key.items() if stored.get(k) != v]
        if not diffs or len(delta) < len(diffs):
            diffs = delta
    return None, diffs


def unit_layout(monomer_atoms, n_units):
    """Atom layout of a built N-mer.

    build_polymer.py emits N contiguous blocks of (M-2) atoms, then the two
    surviving terminal atoms. Verified against real builds at N = 1, 2, 3 and 5:
    (M-2)*N + 2 matched the atom count every time.
    """
    unit = monomer_atoms - 2
    return unit, unit * n_units + 2


def roles_from_basis(named_mol2, monomer_atoms, n_basis):
    """Chem-env names for the first unit, an interior unit, and the last unit.

    Verified that a 3-mer and a 5-mer of the same monomer carry byte-identical
    names for the first unit, for every interior unit, and for the last unit --
    so this is an index mapping, not a matching problem.
    """
    atoms = _named_atoms(named_mol2)
    names = [n for n, _ in atoms]
    qs = [q for _, q in atoms]
    unit, total = unit_layout(monomer_atoms, n_basis)
    if len(names) != total:
        raise ValueError(f"basis has {len(names)} atoms, expected {total} "
                         f"for a {n_basis}-mer of a {monomer_atoms}-atom monomer")
    if n_basis < 3:
        raise ValueError("a basis needs at least 3 units to contain an interior one")
    # Charges travel with the names. FF.txt carries coefficients only, so without
    # them the chain would keep whatever charges the builder copied from the
    # monomer -- on a 40-mer that came to -2.11 e against a basis of +0.09.
    # They are stored per position rather than per name because atoms sharing a
    # chemical environment do not share a charge: one name here covers 29
    # distinct values.
    return {
        "unit_atoms": unit,
        "monomer_atoms": monomer_atoms,
        "n_basis": n_basis,
        "first": names[:unit],
        "interior": names[unit:2 * unit],
        "last": names[(n_basis - 1) * unit:],
        "q_first": qs[:unit],
        "q_interior": qs[unit:2 * unit],
        "q_last": qs[(n_basis - 1) * unit:],
    }


def names_for(roles, n_units):
    """Names for every atom of an n_units-mer, in build order."""
    if n_units < 2:
        raise ValueError("chain length must be at least 2 to use a bundle")
    return (roles["first"]
            + roles["interior"] * (n_units - 2)
            + roles["last"])


def charges_for(roles, n_units):
    """Charges for every atom of an n_units-mer, in the same order as names_for."""
    if "q_interior" not in roles:
        raise ValueError("this bundle predates charge storage; rebuild it")
    if n_units < 2:
        raise ValueError("chain length must be at least 2 to use a bundle")
    return (roles["q_first"]
            + roles["q_interior"] * (n_units - 2)
            + roles["q_last"])


def _named_atoms(mol2):
    """[(atom_name, charge)] in file order. final.mol2 carries the chem-env name
    in the atom-name column and the atom's own charge in the last column."""
    out, mode = [], None
    for line in Path(mol2).read_text(errors="replace").splitlines():
        t = line.strip()
        if t.startswith("@<TRIPOS>ATOM"):
            mode = "a"; continue
        if t.startswith("@<TRIPOS>"):
            if mode == "a":
                break
            mode = None; continue
        if mode != "a" or not t:
            continue
        f = t.split()
        if len(f) >= 9 and f[0].isdigit():
            out.append((f[1], float(f[8])))
    return out


def apply_names(src_mol2, names, out_mol2, charges=None):
    """Write src_mol2 with its atom-name column replaced by `names`, and its
    charge column by `charges` when given.

    Nothing else changes: coordinates, Sybyl types, bonds and every other section
    are copied through untouched.
    """
    lines = Path(src_mol2).read_text(errors="replace").splitlines(keepends=True)
    out, mode, i = [], None, 0
    for line in lines:
        t = line.strip()
        if t.startswith("@<TRIPOS>ATOM"):
            mode = "a"; out.append(line); continue
        if t.startswith("@<TRIPOS>"):
            mode = None; out.append(line); continue
        f = t.split()
        if mode == "a" and len(f) >= 6 and f[0].isdigit():
            if i >= len(names):
                raise ValueError("more atoms in the structure than names to assign")
            new = re.sub(r"^(\s*\S+\s+)(\S+)", r"\g<1>" + names[i], line, count=1)
            if charges is not None:
                new = re.sub(r"(\S+)(\s*)$", f"{charges[i]:.4f}\\g<2>", new, count=1)
            out.append(new)
            i += 1
            continue
        out.append(line)
    if i != len(names):
        raise ValueError(f"assigned {i} names to a structure of {len(names)} atoms")
    Path(out_mol2).write_text("".join(out))


def cmd_write(argv):
    if len(argv) != 1:
        print("usage: bundle.py write <outdir>", file=sys.stderr)
        return 2
    out = Path(argv[0]).resolve()
    plan = json.loads((out / ".job" / "plan.json").read_text())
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
        roles = roles_from_basis(named, monomer_atoms, nb)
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
        "schema": SCHEMA,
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


def cmd_use(argv):
    if len(argv) != 2:
        print("usage: bundle.py use <outdir> <bundle>", file=sys.stderr)
        return 2
    out, bdir = Path(argv[0]).resolve(), Path(argv[1]).resolve()
    plan = json.loads((out / ".job" / "plan.json").read_text())
    work = Path(plan["workdir"])
    work.mkdir(parents=True, exist_ok=True)

    roles = json.loads((bdir / "roles.json").read_text())
    target = Path(plan["target"]["path"])
    n = plan["target"]["n_monomers"]

    names = names_for(roles, n)
    charges = charges_for(roles, n)
    named = work / "final.mol2"
    apply_names(target, names, named, charges)
    print(f"  named {len(names)} atoms of the {n}-mer from a "
          f"{roles['n_basis']}-mer basis, total charge "
          f"{sum(charges):+.4f}")

    shutil.copy(bdir / "FF.txt", work / "final.FF.txt")

    # 19_round_trip.sh is the existing named-mol2 + FF.txt -> lmp path.
    rt = HERE.parent.parent / "opls-pipeline" / "scripts" / "19_round_trip.sh"
    ref = bdir / "basis.lmp"
    cmd = ["bash", str(rt), str(named), str(work / "final.FF.txt"),
           str(work / "final.lmp"),
           "cvff" if plan["improper_style"] == "none" else plan["improper_style"]]
    if ref.is_file():
        cmd.append(str(ref))
    r = subprocess.run(cmd, capture_output=True, text=True)
    (out / "logs" / "round_trip.log").write_text((r.stdout or "") + (r.stderr or ""))
    if r.returncode != 0 or not (work / "final.lmp").is_file():
        print("applying the stored coefficients failed — see logs/round_trip.log",
              file=sys.stderr)
        return 3

    # The deliverable is now the target chain, not the basis that was
    # parameterized. The verification gate compares final.lmp's atom count
    # against plan["structure"], so that has to describe the target.
    atoms = parse_mol2(named)[0]
    # LigParGen never saw this chain -- it produced the basis. The whole-route
    # cross-check would otherwise compare the chain against the basis's file and
    # report every extra unit as a difference.
    plan["from_bundle"] = True
    plan["structure"] = {
        "path": str(named),
        "atoms": len(atoms),
        "heavy": sum(1 for _, s in atoms if s.split(".")[0].upper() != "H"),
        "formula": plan.get("structure", {}).get("formula", ""),
        "is_input": False,
    }
    (out / ".job" / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    print(f"  wrote {work / 'final.lmp'}  ({len(atoms)} atoms)")
    return 0


def main(argv):
    if not argv:
        print("usage: bundle.py write <outdir> | use <outdir> <bundle>", file=sys.stderr)
        return 2
    verb, rest = argv[0], argv[1:]
    if verb == "write":
        return cmd_write(rest)
    if verb == "use":
        return cmd_use(rest)
    print(f"bundle.py: unknown verb {verb!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
