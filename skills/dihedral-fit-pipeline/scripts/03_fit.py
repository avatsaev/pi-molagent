#!/usr/bin/env python3
"""03_fit.py — fit nharmonic coefficient candidates to ΔE = DFT − LAMMPS_zero.

Pure math (no SLURM). For each DFT scan, reads the smoothest LAMMPS_zero PES
chosen in stage 02 (best_choices.json), computes the residual, and fits
nharmonic at multiple N to expose the elbow. Two candidates per scan:
  half_A: fit on [0, 180]    applied to full range
  half_B: fit on [180, 360]  applied to full range

Per family (e.g., COCC, OCCO), aggregate all (scan × half) candidates.
NO winner picked here — that's the verification step's job.

Output: Fitting/
  - candidates.json       all candidate coef sets per family/scan/half
  - plots/rmse_vs_n_<scan>_<half>.png       elbow plot per (scan, half)
  - plots/fit_overlay_<scan>.png            DFT vs LAMMPS_zero+fit_A vs +fit_B
  - REPORT.md
"""
import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "lib"))
import nharmonic_fit as nh  # noqa
from lammps_runner import parse_new_txt  # noqa
from gates import pause_gate  # noqa
from reporting import write_report, mirror_plot, kv_table_md  # noqa
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


CONFIG = {
    "N_RANGE": list(range(4, 11)),    # try 4..10 by default
    "ELBOW_TOL": 0.02,                # kcal/mol — RMSE drop below this = elbow
    "N_MAX_HARD": 15,                 # extend up to here if still improving
}


def load_manifest(run_root):
    return json.loads((Path(run_root) / "MANIFEST.json").read_text())


def family_of(scanned_atoms, manifest):
    """Family label for a scan based on which key dihedral it belongs to."""
    paths_meta = manifest.get("paths_meta", {})
    for name, meta in paths_meta.items():
        if tuple(meta.get("scanned_atoms", [])) == tuple(scanned_atoms):
            return meta.get("family", "-".join(map(str, scanned_atoms)))
    return "-".join(map(str, scanned_atoms))


def read_dft_repaired(csv_path):
    rows = []
    with open(csv_path) as f:
        for r in csv.DictReader(f):
            try:
                a = float(r.get("angle_deg") or r.get("constraint_angle_deg")) % 360.0
                e = float(r.get("E_kcal_per_mol_rel_global") or r.get("E_kcal_per_mol"))
                rows.append((a, e))
            except (KeyError, ValueError, TypeError):
                continue
    return sorted(rows)


def residual_grid(dft_pts, lmp_pts):
    """Align DFT and LAMMPS PES on a common 0..360 grid via interpolation.

    Returns (angles, residual, dft_aligned).
    """
    dft_dict = dict(dft_pts)
    lmp_dict = dict(lmp_pts)
    common = sorted(set(dft_dict) & set(lmp_dict))
    if len(common) >= len(lmp_dict) - 2:
        residual = [dft_dict[a] - lmp_dict[a] for a in common]
        dft_aligned = [dft_dict[a] for a in common]
        return common, residual, dft_aligned
    dft_sorted = sorted(dft_pts)
    grid = sorted(lmp_dict)
    pts = [(dft_sorted[-1][0] - 360.0, dft_sorted[-1][1])] + dft_sorted + \
          [(dft_sorted[0][0] + 360.0, dft_sorted[0][1])]
    dft_interp = []
    for t in grid:
        for i in range(len(pts) - 1):
            x1, y1 = pts[i]; x2, y2 = pts[i+1]
            if x1 <= t <= x2:
                dft_interp.append(y1 + (y2-y1)*(t-x1)/(x2-x1) if x2 != x1 else y1)
                break
        else:
            dft_interp.append(None)
    keep = [i for i, v in enumerate(dft_interp) if v is not None]
    angles = [grid[i] for i in keep]
    residual = [dft_interp[i] - lmp_dict[grid[i]] for i in keep]
    dft_aligned = [dft_interp[i] for i in keep]
    return angles, residual, dft_aligned


def fit_half_with_elbow(angles, residual, half):
    """Sweep N from N_RANGE upward (extend to N_MAX_HARD if improving), fit nharmonic
    on the given half. Return (chosen_N, coefs_full, rmse_full, table).
    """
    table = []
    last_rmse = None
    for trial_n in CONFIG["N_RANGE"]:
        try:
            _, results = nh.pick_best_n(angles, residual, n_range=[trial_n],
                                         elbow_tol=CONFIG["ELBOW_TOL"], half=half)
            r = results[0]
            table.append({"n": r["n"], "rmse": r["rmse"]})
            if last_rmse is not None and (last_rmse - r["rmse"]) < CONFIG["ELBOW_TOL"]:
                break
            last_rmse = r["rmse"]
        except ValueError:
            continue
    while (len(table) >= 2
           and (table[-2]["rmse"] - table[-1]["rmse"]) >= CONFIG["ELBOW_TOL"]
           and table[-1]["n"] < CONFIG["N_MAX_HARD"]):
        try:
            _, results = nh.pick_best_n(angles, residual,
                                         n_range=[table[-1]["n"] + 1],
                                         elbow_tol=CONFIG["ELBOW_TOL"], half=half)
            r = results[0]
            table.append({"n": r["n"], "rmse": r["rmse"]})
        except ValueError:
            break

    if not table:
        return None, None, None, []

    chosen = table[-1]
    for i in range(len(table) - 1):
        if (table[i]["rmse"] - table[i+1]["rmse"]) < CONFIG["ELBOW_TOL"]:
            chosen = table[i]; break

    full = nh.half_range_winner(angles, residual, chosen["n"])
    if half == "left":
        return chosen["n"], full["A_coeffs"], full["A_rmse_full"], table
    else:
        return chosen["n"], full["B_coeffs"], full["B_rmse_full"], table


def plot_rmse_vs_n(table, path, label):
    if not table: return
    ns = [r["n"] for r in table]; rmses = [r["rmse"] for r in table]
    fig, ax = plt.subplots(figsize=(7, 4.5))
    ax.plot(ns, rmses, "o-", lw=2)
    ax.set_xlabel("N coefficients", fontsize=12)
    ax.set_ylabel("RMSE on half (kcal/mol)", fontsize=12)
    ax.set_title(label, fontsize=13, fontweight="bold")
    ax.grid(True, ls=":", alpha=0.4)
    plt.tight_layout(); plt.savefig(path, dpi=300, bbox_inches="tight"); plt.close(fig)


def plot_fit_overlay(angles, dft, lmp_zero, fit_A_curve, fit_B_curve, path, label,
                     rmse_A, rmse_B, n_A, n_B):
    fig, ax = plt.subplots(figsize=(11, 5.5))
    e_min = min(dft); dft_z = [e - e_min for e in dft]
    lmpA = [lmp_zero[i] + fit_A_curve[i] for i in range(len(angles))]
    lmpB = [lmp_zero[i] + fit_B_curve[i] for i in range(len(angles))]
    eA = min(lmpA); lmpA = [v - eA for v in lmpA]
    eB = min(lmpB); lmpB = [v - eB for v in lmpB]
    ax.plot(angles, dft_z, "o-", color="#1f77b4", lw=2.0, ms=6, label="DFT")
    ax.plot(angles, lmpA, "s--", color="#d62728", lw=1.7, ms=5,
            label=f"LAMMPS+fit_A (N={n_A}, RMSE_full={rmse_A:.3f})")
    ax.plot(angles, lmpB, "^--", color="#2ca02c", lw=1.7, ms=5,
            label=f"LAMMPS+fit_B (N={n_B}, RMSE_full={rmse_B:.3f})")
    ax.set_xlabel("scanned dihedral (deg)", fontsize=12)
    ax.set_ylabel("PE relative to min (kcal/mol)", fontsize=12)
    ax.set_title(label, fontsize=13, fontweight="bold")
    ax.set_xlim(0, 360); ax.grid(True, ls=":", alpha=0.4)
    ax.legend(loc="best", fontsize=10)
    plt.tight_layout(); plt.savefig(path, dpi=300, bbox_inches="tight"); plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-root", required=True)
    ap.add_argument("--no-interactive", action="store_true")
    args = ap.parse_args()

    run_root = Path(args.run_root)
    manifest = load_manifest(run_root)
    stage = run_root / "Fitting"
    plots_dir = stage / "plots"
    plots_dir.mkdir(parents=True, exist_ok=True)

    best_path = run_root / "02_lammps_initial_scan" / "best_choices.json"
    if not best_path.exists():
        sys.exit(f"ERROR: missing {best_path}; run stage 02 first.")
    best_choices = json.loads(best_path.read_text())
    repaired_dir = run_root / "00_inputs" / "dft_scans_repaired"

    candidates_by_family = {}
    table_rows = []

    for key, info in best_choices.items():
        dihedral = info["dihedral"]
        scan = info["scan"]
        T = int(info["T_init"]); K = int(info["K_max"])
        family = family_of(dihedral, manifest)

        scan_dir = run_root / "02_lammps_initial_scan" / f"{'-'.join(map(str,dihedral))}__{scan}__T{T}_K{K}"
        new_txt = scan_dir / "new.txt"
        if not new_txt.exists():
            print(f"[skip] {key}: no new.txt at {scan_dir}"); continue
        lmp_raw = parse_new_txt(new_txt)

        # LAMMPS angle1 and DFT actual_phi_deg use the SAME convention.
        lmp_pts = [((a % 360.0), e) for a, e in lmp_raw]
        e0 = min(e for _, e in lmp_pts)
        lmp_pts = sorted((a, e - e0) for a, e in lmp_pts)

        dft_csv = repaired_dir / f"{scan}.csv"
        dft_pts = read_dft_repaired(dft_csv)
        if not dft_pts:
            print(f"[skip] {key}: empty DFT csv"); continue
        e0d = min(e for _, e in dft_pts)
        dft_pts = [(a, e - e0d) for a, e in dft_pts]

        angles, residual, dft_aligned = residual_grid(dft_pts, lmp_pts)
        lmp_aligned = [dft_aligned[i] - residual[i] for i in range(len(angles))]
        r_min = min(residual); residual_z = [r - r_min for r in residual]

        nA, coefA, rmseA, tableA = fit_half_with_elbow(angles, residual_z, "left")
        nB, coefB, rmseB, tableB = fit_half_with_elbow(angles, residual_z, "right")

        plot_rmse_vs_n(tableA, plots_dir / f"rmse_vs_n_{scan}_halfA.png",
                       f"{scan} half_A [0,180]")
        plot_rmse_vs_n(tableB, plots_dir / f"rmse_vs_n_{scan}_halfB.png",
                       f"{scan} half_B [180,360]")
        mirror_plot(plots_dir / f"rmse_vs_n_{scan}_halfA.png", run_root)
        mirror_plot(plots_dir / f"rmse_vs_n_{scan}_halfB.png", run_root)

        fit_A_curve = nh.evaluate_nharmonic(np.array(coefA), np.array(angles)).tolist()
        fit_B_curve = nh.evaluate_nharmonic(np.array(coefB), np.array(angles)).tolist()
        plot_fit_overlay(angles, dft_aligned, lmp_aligned, fit_A_curve, fit_B_curve,
                         plots_dir / f"fit_overlay_{scan}.png",
                         f"Fit candidates — {scan}",
                         rmseA, rmseB, nA, nB)
        mirror_plot(plots_dir / f"fit_overlay_{scan}.png", run_root)

        candidates_by_family.setdefault(family, []).extend([
            {"family": family, "dihedral": dihedral, "scan": scan, "half": "A",
             "N": nA, "coeffs": coefA, "rmse_full": rmseA,
             "rmse_vs_n": tableA},
            {"family": family, "dihedral": dihedral, "scan": scan, "half": "B",
             "N": nB, "coeffs": coefB, "rmse_full": rmseB,
             "rmse_vs_n": tableB},
        ])
        table_rows.append({"family": family, "scan": scan,
                           "half_A_N": nA, "half_A_RMSE_full": f"{rmseA:.3f}",
                           "half_B_N": nB, "half_B_RMSE_full": f"{rmseB:.3f}"})

    (stage / "candidates.json").write_text(json.dumps(candidates_by_family, indent=2))

    summary_lines = []
    for fam, cands in candidates_by_family.items():
        summary_lines.append(f"{fam}: {len(cands)} candidates ({len(cands)//2} scans × 2 halves)")
    write_report(stage, "Stage 03 — Fit",
        [
            ("Algorithm",
             "For each DFT scan: residual = DFT − LAMMPS_zero (LAMMPS from stage 02's "
             "smoothest (T,K) per path). Fit nharmonic on the [0,180] half (coefs A) "
             "and [180,360] half (coefs B). For each half, sweep N from 4 upward and "
             "pick the elbow (smallest N where next-N RMSE drop < 0.02 kcal/mol)."),
            ("Per-scan summary",
             kv_table_md(table_rows, ["family", "scan", "half_A_N", "half_A_RMSE_full",
                                       "half_B_N", "half_B_RMSE_full"])),
            ("Per-family candidate count", "\n".join(f"- {l}" for l in summary_lines)),
            ("Outputs",
             "- `candidates.json` — all coefficient sets per family/scan/half\n"
             "- `plots/rmse_vs_n_<scan>_<half>.png` — elbow plot per half\n"
             "- `plots/fit_overlay_<scan>.png` — DFT vs LAMMPS+fit_A vs LAMMPS+fit_B"),
        ])

    n_cand_total = sum(len(v) for v in candidates_by_family.values())
    gate_lines = [f"{n_cand_total} candidate coefficient sets across {len(candidates_by_family)} families"]
    for fam, cands in candidates_by_family.items():
        gate_lines.append(f"  {fam}: {len(cands)} candidates")
    if not pause_gate("Stage 03 — Fit candidates ready",
                      gate_lines, plots_dir, stage / "REPORT.md",
                      interactive=not args.no_interactive):
        sys.exit("Halted by user at Stage 03 gate.")


if __name__ == "__main__":
    main()
