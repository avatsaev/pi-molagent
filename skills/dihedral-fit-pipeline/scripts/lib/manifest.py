"""manifest.py — the run root's MANIFEST.json and the coefficient families of its paths_meta. Stdlib."""
import json
from pathlib import Path


def load_manifest(run_root):
    return json.loads((Path(run_root) / "MANIFEST.json").read_text())


def family_label(q, manifest):
    """The paths_meta family of key dihedral q, else its atoms joined by '-'."""
    for name, meta in manifest.get("paths_meta", {}).items():
        if tuple(meta.get("scanned_atoms", [])) == tuple(q):
            return meta.get("family", "-".join(map(str, q)))
    return "-".join(map(str, q))


def family_paths(family, manifest):
    """Unique (scan name without _pes, meta) pairs of this family."""
    out, seen = [], set()
    for name, meta in manifest.get("paths_meta", {}).items():
        if meta.get("family") != family:
            continue
        key = name.removesuffix("_pes")
        if key in seen:
            continue
        seen.add(key)
        out.append((key, meta))
    return out
