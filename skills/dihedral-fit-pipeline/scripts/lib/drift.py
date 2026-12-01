"""drift.py — shared drift-detection utility.

Used by Stage 02 (drift audit) AND Stage 01 (outlier classification: distinguish
random DFT noise from structural-rearrangement-induced PES discontinuities).
"""
from data_file import parse_xyz_multi
from dihedral_geom import compute_dihedral, angular_distance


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
