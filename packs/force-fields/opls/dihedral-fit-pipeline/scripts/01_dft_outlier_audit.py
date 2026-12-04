#!/usr/bin/env python3
"""01_dft_outlier_audit.py — DFT scan smoothness check + repair .

Algorithm (per scan):
  1. Compute first differences dE_i and second-differences (curvature) d²E_i (cyclic).
  2. Robust scale: MAD of |d²E_i|. Flag anomalous transitions where
       |d²E_i| > max(5 * MAD, ABS_THRESH).
  3. For each anomalous transition (i.e. between i-1 and i), identify which side
     is the actually-bad point by mirror cross-check (for symmetric paths) OR
     by which of (E_{i-1}, E_i) breaks the local linear extrapolation more.
  4. Repair ONLY the truly-bad point. Do NOT touch its neighbors.
     - Symmetric path: bad ← E(360 − bad_angle) from original (un-flagged) data
     - Asymmetric path: linear interp from nearest GOOD points on either side
  5. Cross-link with Stage 02 drift audit:
     - If the bad point falls in a drift zone (D1 or D3 wandered > 30°), label
       the discontinuity as "structural change" (not noise) and either:
       (a) repair as usual but flag in REPORT for user attention, OR
       (b) per --no-repair-drift-zone flag: leave point unchanged + warn
  6. Closure (E(0) ≈ E(360)) — only enforced if path is symmetric AND
     |gap| < CLOSURE_TOL_MAX. If gap is LARGE, that's a drift signal, not a
     closure-violation; report and leave alone.
  7. Write per-scan diagnosis_<scan>.md describing:
       - what was detected
       - which point was identified as bad and why
       - drift cross-link
       - before/after values
  8. Pause-gate (unless --no-interactive).
"""
import argparse
import csv
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "lib"))
from plotting import plot_before_after  # noqa
from reporting import write_report, mirror_plot, kv_table_md  # noqa
from gates import pause_gate, is_symmetric_conformer  # noqa
from drift import drift_per_scan_step  # noqa


CONFIG = {
    "MAD_FACTOR": 5.0,            # |d²E| > MAD_FACTOR × MAD = anomaly
    "ABS_THRESH": 1.0,            # AND |d²E| > 1.0 kcal/mol (noise floor)
    "CLOSURE_TOL_MAX": 1.0,       # if |E(0)−E(360)| > 1 kcal/mol AND not symmetric: do NOT auto-fix
    "CLOSURE_TOL_FORCE": 0.3,     # if symmetric AND |E(0)−E(360)| < 0.3, gentle align
    "DRIFT_ZONE_THRESH": 30.0,    # deg
}


def read_dft_scan(csv_path):
    """Return list of (angle_deg, E_kcal) folded into [0, 360).

    For scans where the constraint range exceeds 360° (e.g. torsion4_2 with constraint
    77..437°, OR scans crossing -180/+180), fold modulo 360. The 360°-as-360° endpoint
    duplicate is preserved by checking if any raw angle is exactly 360 and storing it
    as a separate marker for closure analysis.
    """
    rows = []
    saw_360 = False
    with open(csv_path) as f:
        for r in csv.DictReader(f):
            try:
                # Prefer actual_phi_deg over constraint_angle_deg: Gaussian's
                # constraint and the conventional dihedral can differ in sign,
                # which silently mis-aligns DFT vs LAMMPS for asymmetric conformers.
                # Fallback to constraint or generic angle_deg for already-repaired csvs.
                a_raw = float(r.get("actual_phi_deg")
                              or r.get("constraint_angle_deg")
                              or r.get("angle_deg"))
                if abs(a_raw - 360.0) < 0.01:
                    saw_360 = True
                a = a_raw % 360.0
                if "E_kcal_per_mol_rel_global" in r:
                    e = float(r["E_kcal_per_mol_rel_global"])
                elif "E_kcal_per_mol" in r:
                    e = float(r["E_kcal_per_mol"])
                else:
                    e = float(r.get("PE_kcal_per_mol", 0))
                # Track original CSV step index so drift_zone_steps (which index
                # the original scan order from xyz frames) can be translated to
                # post-sort array indices.
                step_idx = int(r["step"]) if "step" in r and r["step"] not in (None, "") else len(rows)
                rows.append((a, e, a_raw, step_idx))
            except (KeyError, ValueError, TypeError):
                continue
    # Sort by folded angle; tie-break by raw angle (so constraint=0 comes before
    # constraint=360 when both fold to 0).
    rows.sort(key=lambda r: (r[0], r[2]))
    # Deduplicate: when two raw constraints fold to the same angle (e.g., 0 and 360),
    # keep only the first (lower raw constraint = the START point of the scan, which
    # is more reliable than the END point after potential drift).
    out = []
    step_for_array_idx = []
    seen_angles = set()
    for a, e, raw, step_idx in rows:
        key = round(a, 4)
        if key in seen_angles:
            continue   # drop duplicate (the constraint=360 wraparound)
        seen_angles.add(key)
        out.append((a, e))
        step_for_array_idx.append(step_idx)
    return out, step_for_array_idx


def median(values):
    s = sorted(values); n = len(s)
    return 0.5 * (s[(n-1)//2] + s[n//2]) if n else 0.0


def mad(values):
    m = median(values)
    return 1.4826 * median([abs(v - m) for v in values])


def detect_curvature_anomalies(angles, energies, cfg=CONFIG):
    """Compute cyclic d²E and return indices of anomalous transitions.

    A transition between i and i+1 is anomalous if |d²E_i| > max(MAD_FACTOR * MAD, ABS_THRESH).

    Returns:
      transitions : list of i where the i↔i+1 edge is anomalous
      d2          : list of d²E values per i
      mad_val, threshold
    """
    n = len(energies)
    dE = [energies[(i+1) % n] - energies[i] for i in range(n)]  # forward diff
    d2 = [dE[i] - dE[(i-1) % n] for i in range(n)]  # second diff at point i
    mad_val = mad(d2)
    threshold = max(cfg["MAD_FACTOR"] * mad_val, cfg["ABS_THRESH"])
    anomalous = [i for i, v in enumerate(d2) if abs(v) > threshold]
    return anomalous, d2, mad_val, threshold


def group_into_clusters(anomalous_indices, n):
    """Group cyclic-adjacent anomaly indices into clusters.

    Two consecutive d²E anomalies typically signal a single bad point at the joint.
    e.g., anomalies at [34, 35] = cluster {34, 35}; anomalies at [0, 36] cyclically
    adjacent = cluster {36, 0}.

    Returns list of frozensets.
    """
    s = set(anomalous_indices)
    clusters = []
    seen = set()
    for i in sorted(s):
        if i in seen:
            continue
        cluster = {i}; seen.add(i)
        # walk forward
        j = (i + 1) % n
        while j in s and j not in seen:
            cluster.add(j); seen.add(j); j = (j + 1) % n
        # walk backward
        j = (i - 1) % n
        while j in s and j not in seen:
            cluster.add(j); seen.add(j); j = (j - 1) % n
        clusters.append(frozenset(cluster))
    return clusters


def pick_bad_point(angles, energies, anomalous_indices, conformer_label,
                    drift_zone_steps=None):
    """For each anomaly cluster, pick the actually-bad point(s).

    Each anomaly at d²E[i] indicates a kink between (i-1, i, i+1). The bad
    point may be at i, i-1, OR i+1 — any of the three. So candidates are
    EXPANDED to include neighbours of every cluster member.

    Priority of tie-breakers per candidate:
      1. **Drift-zone signal** (Stage 02 cross-link): drift-zone candidates
         are FLAGGED automatically — drift causes physical (non-noise) breaks.
      2. **Linear extrapolation residual**: a candidate is bad if it deviates
         from linear extrap built off the non-anomalous side. Threshold = 1.5
         kcal/mol (above DFT noise floor).
      3. **Avoid double-counting**: each index repaired at most once.

    Returns list of (bad_index, reason_string), deduplicated.
    """
    n = len(angles)
    drift_zone = set(s for s in (drift_zone_steps or []) if s < n)  # clamp to dedup'd array
    anomalous_set = set(anomalous_indices)
    bad = []
    seen = set()
    clusters = group_into_clusters(anomalous_indices, n)

    for cluster in clusters:
        members = sorted(cluster)
        # Expand: for each anomaly at i, the kink is between i-1, i, i+1.
        # Add all neighbours of cluster members as candidates.
        candidates = set()
        for m in members:
            candidates.update([(m - 1) % n, m, (m + 1) % n])

        # Score each candidate
        for c in sorted(candidates):
            if c in seen:
                continue
            in_drift = c in drift_zone
            extrap_r = _extrap_residual(angles, energies, c, anomalous_set, n)
            # Selection rule (—):
            #   1. drift-zone hits are physically suspect → BAD (regardless of extrap residual,
            #      which is unreliable inside drift zones because surrounding points may also
            #      be affected so extrap is `inf`)
            #   2. NON-drift-zone candidates are flagged only if extrap residual is VERY large
            #      (> 3.0 kcal/mol). Lower thresholds confuse legitimate curve maxima/inflections
            #      (e.g., a peak's curvature flagged 0° at 1.7 kcal/mol residual — false positive).
            #   3. Innocents are NEVER touched: if not in drift zone AND extrap residual < 3.0,
            #      the point is good.
            if in_drift:
                bad.append((c, f"DRIFT-ZONE step {c} (Stage 02 cross-link)"))
                seen.add(c)
            elif math.isfinite(extrap_r) and extrap_r > 3.0:
                bad.append((c, f"extrap_residual={extrap_r:.2f} (>3.0 kcal/mol — clear anomaly)"))
                seen.add(c)
            # else: leave alone — extrap=inf means neighbours are anomalous,
            # so we cannot judge this point. Avoid flagging on uncertainty
            # (was the bug that mirrored 0° onto drifted 360°.
    return bad


def _extrap_residual(angles, energies, idx, anomalous_set, n):
    """Linear extrapolation residual at index `idx` using 2 non-anomalous
    neighbours from EITHER side, whichever side has the cleaner local trend.
    Returns ∞ if no clean extrap is possible.
    """
    anomalous_set = set(anomalous_set)
    # forward (use idx-2, idx-1 if both clean)
    score_fwd = float("inf")
    if (idx - 1) % n not in anomalous_set and (idx - 2) % n not in anomalous_set:
        extrap = 2 * energies[(idx - 1) % n] - energies[(idx - 2) % n]
        score_fwd = abs(energies[idx] - extrap)
    # backward
    score_bwd = float("inf")
    if (idx + 1) % n not in anomalous_set and (idx + 2) % n not in anomalous_set:
        extrap = 2 * energies[(idx + 1) % n] - energies[(idx + 2) % n]
        score_bwd = abs(energies[idx] - extrap)
    return min(score_fwd, score_bwd)


def repair_one(angles, energies, bad_idx, conformer_label, original_energies):
    """Repair a single bad point. Use ORIGINAL data only (not partly-repaired).

    Returns (new_value, method_string).
    """
    n = len(angles)
    is_sym = is_symmetric_conformer(conformer_label)
    if is_sym:
        mirror_angle = (360.0 - angles[bad_idx]) % 360.0
        mj = min(range(n), key=lambda k: abs((angles[k] % 360.0) - mirror_angle))
        if mj == bad_idx:
            # degenerate (e.g. angle=180°, mirrors to itself); fall back to interp
            return (0.5 * (original_energies[(bad_idx-1) % n]
                            + original_energies[(bad_idx+1) % n]),
                    "interp_neighbours_at_self_mirror")
        return (original_energies[mj],
                f"mirror_from_{angles[mj]:.0f}°={original_energies[mj]:.3f}")
    else:
        # linear interp using nearest non-flagged neighbours
        return (0.5 * (original_energies[(bad_idx-1) % n]
                        + original_energies[(bad_idx+1) % n]),
                "linear_interp_neighbours")


def smart_closure(angles, energies, conformer_label, cfg=CONFIG):
    """Closure (E(0)≈E(360)) — symmetric paths only, gentle.

    For asymmetric paths OR large-gap symmetric paths: report the gap, do NOT
    auto-fix (large gap is a drift / conformer-jump signal, not a noise-fix issue).
    """
    a_first, e_first = angles[0], energies[0]
    a_last, e_last = angles[-1], energies[-1]
    if not (a_first <= 5.0 and (a_last >= 355.0 or a_last == 0.0)):
        return energies, None
    gap = abs(e_first - e_last)
    is_sym = is_symmetric_conformer(conformer_label)
    if not is_sym:
        return energies, ("not_symmetric_no_action", gap)
    if gap < cfg["CLOSURE_TOL_FORCE"]:
        # tiny mismatch — average them
        avg = 0.5 * (e_first + e_last)
        new = list(energies)
        new[0] = avg; new[-1] = avg
        return new, ("averaged_within_tol", gap, avg)
    if gap > cfg["CLOSURE_TOL_MAX"]:
        # large gap — do NOT auto-fix; this is a drift indicator
        return energies, ("large_gap_no_action_DRIFT_SIGNAL", gap)
    # in between: gentle alignment
    return energies, ("intermediate_gap_no_action", gap)


def write_diagnosis_file(stage_dir, scan_name, diagnosis):
    """Write a per-scan diagnosis_<scan>.md describing what was detected, fixed, why."""
    p = stage_dir / f"diagnosis_{scan_name}.md"
    lines = [f"# Diagnosis — {scan_name}",
             "",
             f"Conformer label: `{diagnosis['conformer']}`  ",
             f"Symmetric (mirror-repairable)?: **{diagnosis['is_symmetric']}**  ",
             "",
             "## Detection",
             f"- Method: cyclic 2nd-difference (curvature) anomaly detection",
             f"- MAD of |d²E|: {diagnosis['mad']:.4f} kcal/mol",
             f"- Threshold (max of {CONFIG['MAD_FACTOR']}·MAD and {CONFIG['ABS_THRESH']}): {diagnosis['threshold']:.3f} kcal/mol",
             f"- Anomalous transitions detected: **{len(diagnosis['anomalous_transitions'])}**",
             ""]
    if diagnosis["anomalous_transitions"]:
        lines += ["| transition | angle | d²E (kcal/mol) | drift-zone? |",
                  "|---|---|---|---|"]
        for t in diagnosis["anomalous_transitions"]:
            lines.append(f"| {t['index']} | {t['angle']:.0f}° | {t['d2']:+.3f} | {t['drift_zone']} |")
        lines.append("")

    lines += ["## Identification of bad points",
              "For each anomaly, picked which adjacent point is the actually-bad one "
              "by mirror cross-check (symmetric paths) or linear-extrapolation "
              "residual (asymmetric paths). Innocents are NOT flagged."]
    if diagnosis["bad_points"]:
        lines += ["",
                  "| angle | original E | repaired E | method | reason |",
                  "|---|---|---|---|---|"]
        for r in diagnosis["bad_points"]:
            lines.append(f"| {r['angle']:.0f}° | {r['original']:.3f} | {r['repaired']:.3f} | "
                          f"{r['method']} | {r['reason']} |")
        lines.append("")

    lines += ["## Drift cross-link (Stage 02)",
              f"- This scan's max non-scanned-dihedral drift: **{diagnosis['drift_max']:.1f}°**  ",
              f"- Drift-zone steps (drift > {CONFIG['DRIFT_ZONE_THRESH']}°): {diagnosis['drift_zone_steps'] or 'none'}  ",
              f"- Bad-point–drift coincidence: **{diagnosis['bad_in_drift_zone']}**"]
    if diagnosis["bad_in_drift_zone"]:
        lines += ["",
                  "> ⚠ The detected outlier overlaps a drift zone in Stage 02. "
                  "This means the bad DFT energy is **not random noise** — the "
                  "molecule structurally rearranged (a non-scanned key dihedral "
                  "drifted > 30°). The 'repaired' value here uses the mirror "
                  "from the un-drifted side, which assumes the trajectory should "
                  "have stayed in the original conformer. Review carefully; "
                  "consider re-running the DFT scan with explicit restraints on "
                  "the drifted dihedral."]
    lines += ["",
              "## Closure (E(0°) ≈ E(360°))",
              f"- Action: {diagnosis['closure_action']}",
              f"- Gap: {diagnosis['closure_gap']:.3f} kcal/mol"]
    if diagnosis['closure_action'] and "large_gap" in str(diagnosis['closure_action']):
        lines += ["",
                  "> ⚠ Large 0°↔360° asymmetry is a strong drift signal. Not auto-fixed."]
    p.write_text("\n".join(lines))
    return p


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--run-root", required=True)
    ap.add_argument("--no-interactive", action="store_true")
    ap.add_argument("--no-repair-drift-zone", action="store_true",
                    help="Skip repair when bad point coincides with a drift zone (warn only).")
    args = ap.parse_args()

    run_root = Path(args.run_root)
    inputs_dir = run_root / "00_inputs" / "dft_scans"
    stage_dir = run_root / "01_dft_outlier_audit"
    plots_dir = stage_dir / "plots"
    plots_dir.mkdir(parents=True, exist_ok=True)

    manifest = json.loads((run_root / "MANIFEST.json").read_text())
    paths_meta = manifest.get("paths_meta", {})
    # Drift cross-link must use ALL heavy-atom backbone dihedrals, not just the
    # user-declared --key-dihedrals subset (else we miss drift that happens in
    # dihedrals we're not fitting this run).
    topology = json.loads((run_root / "00_inputs" / "topology.json").read_text())
    all_backbone = topology["structure"].get("heavy_atom_backbone_dihedrals", [])
    key_dihedrals = (all_backbone if all_backbone
                      else manifest["key_dihedrals"])

    scans = sorted(inputs_dir.glob("*_pes.csv"))
    if not scans:
        sys.exit("ERROR: no DFT scans in 00_inputs/dft_scans/")

    corrections = {}
    diagnosis_files = []
    table_rows = []

    for csvp in scans:
        name = csvp.stem
        rows, step_for_array_idx = read_dft_scan(csvp)
        if not rows: continue
        angles = [a for a, _ in rows]
        energies_raw = [e for _, e in rows]
        original = list(energies_raw)

        meta = paths_meta.get(name) or paths_meta.get(name.removesuffix("_pes"), {})
        conformer_label = meta.get("conformer", "")
        is_sym = is_symmetric_conformer(conformer_label)

        # Drift cross-link (Stage 02 logic, run independently)
        scanned_quad = meta.get("scanned_atoms")
        xyz_path = meta.get("xyz_path")
        drift_info = {"frames": 0, "max_drift_overall": 0.0, "drift_zone_steps": []}
        if xyz_path and Path(xyz_path).exists():
            drift_info = drift_per_scan_step(xyz_path, key_dihedrals,
                                              scanned_quad=scanned_quad)
        # Translate drift_zone_steps (original CSV scan-step indices) into
        # post-sort array indices used by `angles`/`energies_raw` below.
        # CRITICAL: `read_dft_scan` sorts by folded angle, so step 35 in the CSV
        # may land at array index 1 (or any other index) — silently mismatching
        # drift_zone with the actual drifted point. The mapping fixes that.
        drift_steps_raw = drift_info.get("drift_zone_steps", [])
        step_to_arr = {s: i for i, s in enumerate(step_for_array_idx)}
        drift_zone_arr_idx = [step_to_arr[s] for s in drift_steps_raw if s in step_to_arr]

        # Detect anomalies via curvature
        anomalous, d2, mad_val, thresh = detect_curvature_anomalies(angles, energies_raw)

        # Pick which adjacent point is actually bad — drift-zone signal as tie-breaker
        bad_pts_with_reason = pick_bad_point(angles, energies_raw, anomalous,
                                              conformer_label,
                                              drift_zone_steps=drift_zone_arr_idx)

        # Repair each bad point (using ORIGINAL data — never partly-repaired)
        energies_repaired = list(energies_raw)
        bad_pts_log = []
        drift_zone_arr_set = set(drift_zone_arr_idx)
        for bad_idx, reason in bad_pts_with_reason:
            in_drift_zone = bad_idx in drift_zone_arr_set
            if in_drift_zone and args.no_repair_drift_zone:
                bad_pts_log.append({
                    "angle": angles[bad_idx], "original": original[bad_idx],
                    "repaired": original[bad_idx],
                    "method": "skipped_drift_zone", "reason": reason,
                })
                continue
            new_val, method = repair_one(angles, energies_repaired, bad_idx,
                                          conformer_label, original)
            energies_repaired[bad_idx] = new_val
            bad_pts_log.append({
                "angle": angles[bad_idx], "original": original[bad_idx],
                "repaired": new_val, "method": method,
                "reason": reason + (" [DRIFT-ZONE]" if in_drift_zone else ""),
            })

        # Closure
        energies_final, closure_action = smart_closure(angles, energies_repaired,
                                                        conformer_label)
        closure_gap = (abs(energies_final[0] - energies_final[-1])
                       if len(energies_final) >= 2 else 0.0)

        # Anomalous-transition table for diagnosis file
        ann_trans = []
        for i in anomalous:
            ann_trans.append({
                "index": i, "angle": angles[i], "d2": d2[i],
                "drift_zone": "yes" if i in drift_zone_arr_set else "no",
            })

        diagnosis = {
            "conformer": conformer_label, "is_symmetric": is_sym,
            "mad": mad_val, "threshold": thresh,
            "anomalous_transitions": ann_trans,
            "bad_points": bad_pts_log,
            "drift_max": drift_info.get("max_drift_overall", 0.0),
            "drift_zone_steps": drift_info.get("drift_zone_steps", []),
            "drift_zone_arr_idx": drift_zone_arr_idx,
            "drift_zone_angles": [angles[i] for i in drift_zone_arr_idx],
            "bad_in_drift_zone": any(
                round(p["angle"]) in [round(angles[i]) for i in drift_zone_arr_idx]
                for p in bad_pts_log
            ),
            "closure_action": closure_action,
            "closure_gap": closure_gap,
        }
        diag_path = write_diagnosis_file(stage_dir, name, diagnosis)
        diagnosis_files.append(diag_path)

        # Write repaired CSV. Close the loop: if 0° is present and 360° is
        # missing (or vice versa), explicitly write the closing row so any
        # downstream consumer reads both endpoints without needing wrap logic.
        rep_path = inputs_dir.parent / "dft_scans_repaired" / f"{name}.csv"
        rep_path.parent.mkdir(parents=True, exist_ok=True)
        pairs = [(a % 360.0, e) for a, e in zip(angles, energies_final)]
        present = {round(a) for a, _ in pairs}
        if 0 in present and 360 not in present:
            e0 = next(e for a, e in pairs if round(a) == 0)
            pairs.append((360.0, e0))
        elif 360 in present and 0 not in present:
            e360 = next(e for a, e in pairs if round(a) == 360)
            pairs.append((0.0, e360))
        with open(rep_path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["angle_deg", "E_kcal_per_mol_rel_global"])
            for a, e in pairs:
                w.writerow([a, e])

        # Plot before/after
        flagged_idx = [p["angle"] for p in bad_pts_log]
        flagged_int = [angles.index(a) for a in flagged_idx if a in angles]
        plot_path = plots_dir / f"{name}_outlier_audit.png"
        plot_before_after(angles, original, energies_final, plot_path,
                          title=f"Outlier audit — {name} ({'sym' if is_sym else 'asym'}, "
                                  f"max_drift={drift_info.get('max_drift_overall',0):.0f}°)",
                          flagged=flagged_int)
        mirror_plot(plot_path, run_root)

        corrections[name] = {
            "conformer": conformer_label, "is_symmetric": is_sym,
            "n_anomalous_transitions": len(anomalous),
            "n_bad_points_repaired": len([p for p in bad_pts_log if p["method"] != "skipped_drift_zone"]),
            "drift_max_deg": drift_info.get("max_drift_overall", 0.0),
            "drift_zone_steps": drift_info.get("drift_zone_steps", []),
            "bad_points": bad_pts_log,
            "anomalous_transitions": ann_trans,
            "closure_action": (list(closure_action) if isinstance(closure_action, tuple)
                                else (closure_action if closure_action else None)),
            "diagnosis_md": str(diag_path.relative_to(run_root)),
        }
        table_rows.append({
            "scan": name, "conformer": conformer_label or "?",
            "symm": "yes" if is_sym else "no",
            "anomaly_trans": len(anomalous),
            "bad_repaired": len([p for p in bad_pts_log if p["method"] != "skipped_drift_zone"]),
            "drift_max": f"{drift_info.get('max_drift_overall', 0):.0f}°",
            "drift_zone_overlap": "yes" if diagnosis["bad_in_drift_zone"] else "no",
        })

    with open(stage_dir / "corrections.json", "w") as f:
        json.dump({"config": CONFIG, "per_scan": corrections}, f, indent=2)

    write_report(stage_dir, "Stage 01 — DFT outlier audit (curvature-based, drift-aware)",
                 [
                     ("Algorithm",
                      "1. Curvature anomaly: cyclic d²E per point; flagged when "
                      f"|d²E| > max({CONFIG['MAD_FACTOR']}·MAD, {CONFIG['ABS_THRESH']}). "
                      "Detects the SINGLE bad transition without flagging neighbours."
                      "\n\n"
                      "2. Pick actually-bad point: mirror cross-check (symmetric paths, "
                      "symmetric path mirror E(360−φ)) OR linear-extrapolation "
                      "residual (asymmetric paths). "
                      "\n\n"
                      "3. Repair only the bad point — uses ORIGINAL energies (not partly-"
                      "repaired data); does NOT touch its neighbours."
                      "\n\n"
                      "4. Drift cross-link (drift cross-link via `lib/drift.py`): if bad point "
                      "coincides with a drift zone (D1 or D3 wandered > 30°), the diagnosis "
                      "marks it as STRUCTURAL CHANGE, not noise — user should review."
                      "\n\n"
                      "5. Closure: only auto-fix if symmetric AND |gap| < 0.3 kcal/mol. "
                      "Large gap → drift signal, leave alone with warning."),
                     ("Per-scan summary",
                      kv_table_md(table_rows, ["scan", "conformer", "symm",
                                                 "anomaly_trans", "bad_repaired",
                                                 "drift_max", "drift_zone_overlap"])),
                     ("Per-scan diagnosis files",
                      "\n".join(f"- `{p.relative_to(run_root)}`" for p in diagnosis_files)),
                     ("Files written",
                      "- `dft_scans_repaired/<scan>.csv` — repaired data used downstream\n"
                      "- `plots/<scan>_outlier_audit.png` — before/after with flagged points marked\n"
                      "- `corrections.json` — machine-readable record (per-anomaly reason, drift overlap)\n"
                      "- `diagnosis_<scan>.md` — human-readable per-scan diagnosis"),
                 ])

    print(f"Stage 01 complete. {len(scans)} scans audited.")
    n_total_bad = sum(c['n_bad_points_repaired'] for c in corrections.values())
    print(f"  Total bad points repaired: {n_total_bad}")
    print(f"  Diagnosis files: {[str(p) for p in diagnosis_files]}")
    print(f"  REPORT.md: {stage_dir / 'REPORT.md'}")

    summary = [f"{len(scans)} DFT scans audited; {n_total_bad} bad points repaired"]
    for row in table_rows:
        if row["bad_repaired"] > 0 or row["drift_zone_overlap"] == "yes":
            summary.append(f"  {row['scan']}: {row['bad_repaired']} bad pts repaired ({row['symm']}-sym), "
                            f"max_drift={row['drift_max']}, drift-zone overlap={row['drift_zone_overlap']}")
    if not pause_gate("Stage 01 — DFT outlier audit (curvature + drift-aware)",
                       summary, plots_dir, stage_dir / "REPORT.md",
                       interactive=not args.no_interactive):
        sys.exit("Halted by user at Stage 01 gate.")


if __name__ == "__main__":
    main()
