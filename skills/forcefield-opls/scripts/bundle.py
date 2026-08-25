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
from pathlib import Path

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
