"""drift.py — shared drift-detection utility.

Used by Stage 02 (drift audit) AND Stage 01 (outlier classification: distinguish
random DFT noise from structural-rearrangement-induced PES discontinuities).
"""
import math
from pathlib import Path

try:
    from dihedral_geom import compute_dihedral, angular_distance
except ImportError:
    from .dihedral_geom import compute_dihedral, angular_distance


def parse_xyz_multi(path):
    """Parse multi-frame xyz. Returns list of frames; each frame = list of (xyz)."""
    frames = []
    with open(path) as f:
        lines = f.readlines()
    i = 0; n_lines = len(lines)
    while i < n_lines:
        try:
            n_atoms = int(lines[i].strip())
        except (ValueError, IndexError):
            i += 1; continue
        i += 2  # atom count + comment
        frame = []
        for j in range(n_atoms):
            if i + j >= n_lines: break
            parts = lines[i + j].split()
            if len(parts) < 4: break
            frame.append((parts[0], float(parts[1]), float(parts[2]), float(parts[3])))
        if len(frame) == n_atoms:
            frames.append(frame)
        i += n_atoms
    return frames


def drift_per_scan_step(xyz_path, key_dihedrals, scanned_quad=None):
    """For each scan step, compute the angular distance of each non-scanned key
    dihedral from its starting (step-0) value.

    Returns
    -------
    dict {atom_quad_str: list_of_drift_deg_per_step}
    plus 'max_drift_overall' and 'drift_zone_steps' (steps where any non-scanned
    dihedral exceeds 30°).
    """
    frames = parse_xyz_multi(xyz_path)
    if not frames:
        return {"frames": 0, "max_drift_overall": 0.0,
                "per_dihedral": {}, "drift_zone_steps": []}
    n_atoms = len(frames[0])
    out = {}
    max_overall = 0.0
    drift_zone = []
    for q in key_dihedrals:
        if scanned_quad and tuple(q) == tuple(scanned_quad):
            continue
        if any(a > n_atoms for a in q):
            continue
        phis = []
        for fr in frames:
            p = [fr[a-1][1:] for a in q]
            phis.append(compute_dihedral(*p))
        drift = [angular_distance(phi, phis[0]) for phi in phis]
        out[str(tuple(q))] = drift
        max_overall = max(max_overall, max(abs(d) for d in drift))
        for step_i, d in enumerate(drift):
            if abs(d) > 30.0 and step_i not in drift_zone:
                drift_zone.append(step_i)
    return {
        "frames": len(frames),
        "max_drift_overall": max_overall,
        "per_dihedral": out,
        "drift_zone_steps": sorted(drift_zone),
    }
